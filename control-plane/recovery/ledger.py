"""One synthetic DR stream per isolated PostgreSQL schema. Connections use autocommit."""
import re
import time
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError
from .transactions import checksum, ROWS, CHECK


def encode(item):
    return {k: TypeSerializer().serialize(v) for k, v in item.items()}


def decode(item):
    return {k: TypeDeserializer().deserialize(v) for k, v in item.items()}


class Conflict(RuntimeError):
    pass


class Ledger:
    def __init__(self, client, table, stream):
        if not re.fullmatch(r'csdr-[A-Za-z0-9_-]{1,75}', stream):
            raise ValueError('invalid execution stream')
        self.client, self.table, self.stream = client, table, stream

    def get(self, slot):
        return decode(self.client.get_item(TableName=self.table, ConsistentRead=True,
                      Key=encode(dict(stream=self.stream, slot=slot))).get('Item', {}))

    def _commit(self, prior, head, *items):
        def put(item):
            return dict(Put=dict(TableName=self.table, Item=encode(dict(stream=self.stream, **item)),
                                 ConditionExpression='attribute_not_exists(#slot)',
                                 ExpressionAttributeNames={'#slot':'slot'}))
        change = put(dict(slot='HEAD', **head))
        if prior:
            change['Put'].update(ConditionExpression='#r = :old', ExpressionAttributeNames={'#r':'revision'},
                                 ExpressionAttributeValues=encode({':old': prior['revision']}))
        self.client.transact_write_items(TransactItems=[change, *map(put, items)])

    def _apply(self, db, row, deadline):
        i, ts, amount = row
        inserted = db.execute('INSERT INTO transfers VALUES (%s,%s,%s) ON CONFLICT(id) DO NOTHING', row).rowcount
        if db.execute('SELECT * FROM transfers WHERE id=%s', (i,)).fetchone() != row:
            raise Conflict('transaction mismatch')
        for leg in ((-1, 1) if inserted else ()):
            self._deadline(db, deadline)
            db.execute('INSERT INTO entries VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                       (i, leg, leg*amount))
        if db.execute('SELECT leg,amount FROM entries WHERE id=%s ORDER BY leg', (i,)).fetchall() != [(-1,-amount),(1,amount)]:
            raise Conflict('journal mismatch')

    @staticmethod
    def _deadline(db, deadline):
        ms = int((deadline-time.monotonic())*1000)
        if ms < 1:
            raise TimeoutError('recovery deadline')
        db.execute("SELECT set_config('statement_timeout', %s, true)", (str(ms),))

    def submit(self, db, key, ts_us, amount, timeout=30):
        """Retry with the identical key and payload after any ambiguous outcome."""
        if not db.autocommit or db.info.transaction_status != 0:
            raise ValueError('requires idle autocommit connection')
        if not re.fullmatch('[a-zA-Z0-9_-]{1,96}', key) or type(ts_us)!=int or type(amount)!=int or not (0<ts_us<2**63 and 0<amount<2**31):
            raise ValueError('invalid command')
        deadline = time.monotonic()+timeout
        digest = checksum([self.stream, key, ts_us, amount])
        with db.transaction():
            self._deadline(db, deadline)
            db.execute('SELECT pg_advisory_xact_lock(421901)')
            head = self.get('HEAD')
            binding = self.get('K#'+key)
            now = int(time.time())
            expires = int(head.get('expiresAt', now+4*86400))
            if now >= expires-3*86400:
                raise Conflict('rotate stream')
            if binding:
                if binding['digest'] != digest:
                    raise Conflict('idempotency collision')
                seq = int(binding['seq'])
                if seq <= head['ack']:
                    return self._receipt(seq, digest)
            elif head.get('pending') or head.get('sealed'):
                raise Conflict('resume pending command or rotate sealed stream')
            else:
                seq = int(head.get('ack',0))+1
                meta = dict(seq=seq, digest=digest, expiresAt=expires)
                self._commit(head, dict(revision=2*seq-1, ack=seq-1, pending=key, expiresAt=expires),
                             dict(slot='K#'+key, **meta),
                             dict(slot=f'T#{seq:020}', key=key, ts=ts_us, amount=amount, **meta))
            record = self.get(f'T#{seq:020}')
            if (record.get('digest'),record.get('key'),record.get('ts'),record.get('amount')) != (digest,key,ts_us,amount):
                raise Conflict('invalid intent')
            self._apply(db, (seq, ts_us, amount), deadline)
        observed = time.time_ns()//1000
        # A concurrent retry may already have acknowledged the same SQL commit.
        try:
            self._commit(dict(revision=2*seq-1), dict(revision=2*seq, ack=seq, expiresAt=expires),
                         dict(slot=f'A#{seq:020}', digest=digest, committedUs=observed,
                              proof=checksum([seq,digest,observed]), expiresAt=expires))
        except ClientError as exc:
            if exc.response['Error']['Code']!='TransactionCanceledException':
                raise
        return self._receipt(seq, digest)

    def _receipt(self, seq, digest):
        receipt = self.get(f'A#{seq:020}')
        if (receipt.get('digest') != digest or
                receipt.get('proof') != checksum([seq,digest,int(receipt.get('committedUs',0))])):

            raise Conflict('missing or conflicting receipt')
        return seq, int(receipt['committedUs'])

    def seal(self):
        head = self.get('HEAD')
        if not head.get('ack') or head.get('pending') or head['expiresAt'] <= time.time()+86400:
            raise Conflict('unreconciled or expired stream')
        if not head.get('sealed'):
            self._commit(head, dict(revision=head['revision']+1, ack=head['ack'],
                                    sealed=True, expiresAt=head['expiresAt']))
        return int(head['ack'])

    def reconcile(self, db, high, incident_us, timeout=60, *, expected=None, guard=None, verify_only=False):
        """Candidate only. Require an independently pinned, sealed watermark."""
        deadline = time.monotonic()+timeout
        if not db.autocommit or db.info.transaction_status != 0:
            raise Conflict('unsafe replay boundary')
        rows, commits = self.read_sealed(high, incident_us, deadline, timeout)
        if expected is not None and (expected['stream']!=self.stream or expected['high']!=high
                                     or checksum(rows)!=expected['rowDigest']
                                     or checksum(commits)!=expected['receiptDigest']):
            raise Conflict('evidence changed')
        with db.transaction():
            self._deadline(db,deadline)
            db.execute('LOCK TABLE transfers,entries IN EXCLUSIVE MODE')
            prefix = db.execute(ROWS).fetchall()
            n = len(prefix)
            if (verify_only and n!=high) or (expected is not None and n<expected['minimumPrefix']):
                raise Conflict('incomplete prefix')
            if prefix!=rows[:n] or db.execute(CHECK).fetchone()[0]:
                raise Conflict('invalid native prefix')
            for row in rows[n:]:
                if guard and row[0]%10==1:
                    guard()
                self._deadline(db,deadline)
                self._apply(db,row,deadline)
            self._deadline(db,deadline)
            if db.execute(ROWS).fetchall()!=rows or db.execute(CHECK).fetchone()[0]:
                raise Conflict('reconciliation failed')
            if guard:
                guard()
            self._deadline(db,deadline)
        return dict(timeBasis='durable receipt after SQL commit', nativeRows=n, replayed=high-n, acknowledged=high, sha256=checksum(rows),
                    nativeRpoSeconds=(incident_us-commits[n-1])/1e6 if n else None,
                    nativeMissing=high-n, effectiveMissing=0,
                    effectiveRpoSeconds=(incident_us-commits[-1])/1e6 if expected is not None else 0)

    def read_sealed(self, high, incident_us, deadline, retention):
        """Verify every payload, binding and receipt before touching SQL."""
        head = self.get('HEAD')
        if not (head.get('sealed') is True and not head.get('pending')
                and head['ack']==high and high>0 and head['expiresAt']>time.time()+retention):
            raise Conflict('unsafe replay boundary')
        rows, commits = [], []
        opts = dict(TableName=self.table, ConsistentRead=True, Limit=100,
                    KeyConditionExpression='#s = :s AND begins_with(#slot,:p)',
                    ExpressionAttributeNames={'#s':'stream','#slot':'slot'},
                    ExpressionAttributeValues=encode({':s':self.stream, ':p':'T#'}))
        while True:
            page = self.client.query(**opts)
            for raw in page['Items']:
                if time.monotonic() >= deadline:
                    raise TimeoutError('ledger read timeout')
                item = decode(raw)
                seq = len(rows)+1
                ts, amount = int(item['ts']), int(item['amount'])
                digest = checksum([self.stream,item['key'],ts,amount])
                binding = self.get('K#'+item['key'])
                if (ts!=item['ts'] or amount!=item['amount'] or item['slot']!=f'T#{seq:020}' or item['seq']!=seq or digest!=item['digest']
                        or binding.get('digest')!=digest or binding.get('seq')!=seq):
                    raise Conflict('gap or checksum mismatch')
                rows.append((seq, ts, amount))
                commits.append(self._receipt(seq,digest)[1])
            if 'LastEvaluatedKey' not in page:
                break
            opts['ExclusiveStartKey'] = page['LastEvaluatedKey']
        if len(rows)!=high or commits!=sorted(commits) or commits[-1]>incident_us:
            raise Conflict('invalid recovery horizon')
        return rows, commits
