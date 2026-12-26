import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import os
import boto3
from moto import mock_aws
from control_plane.recovery.ledger import Ledger, Conflict, encode
from control_plane.recovery.postgres import DDL, ROWS


@unittest.skipUnless(os.getenv("CSDR_LOCAL_PORT"), "requires disposable loopback Postgres")
class LedgerTests(unittest.TestCase):
    def connect(self):
        import psycopg
        return psycopg.connect(host='127.0.0.1', port=int(os.environ['CSDR_LOCAL_PORT']),
                               user='postgres', dbname='postgres', autocommit=True,
                               password=os.environ['POSTGRES_PASSWORD'])

    def setUp(self):
        mock = mock_aws()
        mock.start()
        self.addCleanup(mock.stop)
        client = boto3.client('dynamodb', region_name='ap-south-1')
        client.create_table(TableName='ledger', BillingMode='PAY_PER_REQUEST',
            KeySchema=[dict(AttributeName='stream',KeyType='HASH'),dict(AttributeName='slot',KeyType='RANGE')],
            AttributeDefinitions=[dict(AttributeName=k,AttributeType='S') for k in ('stream','slot')])
        self.l = Ledger(client,'ledger','csdr-fixture')
        self.db = self.connect()
        self.addCleanup(self.db.close)
        self.db.execute('CREATE SCHEMA ledger_test; SET search_path TO ledger_test;'+DDL)
        self.addCleanup(self.db.execute,'DROP SCHEMA ledger_test CASCADE')

    def write(self):
        return self.l.submit(self.db,'one',100,25)

    def test_duplicate_and_collision(self):
        self.assertEqual(self.write(),self.write())
        with self.assertRaises(Conflict):
            self.l.submit(self.db,'one',100,26)

    def test_partial_sql(self):
        with patch.object(self.l,'_apply',side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.write()
        self.assertEqual(self.db.execute(ROWS).fetchall(),[])
        with self.assertRaises(Conflict):
            self.l.seal()
        self.assertEqual(self.write()[0],1)

    def test_interrupted_ack(self):
        original = self.l._commit
        with patch.object(self.l,'_commit',side_effect=lambda p,h,*i: original(p,h,*i)
                          if h['ack']==0 else (_ for _ in ()).throw(TimeoutError())), self.assertRaises(TimeoutError):
            self.write()
        self.assertEqual(self.db.execute(ROWS).fetchall(),[(1,100,25)])
        self.assertEqual(self.write()[0],1)

    def test_missing_and_corrupt(self):
        self.write()
        self.l.seal()
        record = self.l.get('T#'+str(1).zfill(20))
        for amount in (26,None):
            if amount:
                self.l.client.put_item(TableName='ledger',Item=encode(dict(record,amount=amount)))
            else:
                self.l.client.delete_item(TableName='ledger',Key=encode({k:record[k] for k in ('stream','slot')}))
            with self.assertRaises(Conflict):
                self.l.reconcile(self.db,1,time.time_ns()//1000)

    def test_timeout_and_mismatch(self):
        self.write()
        self.l.seal()
        with self.assertRaises(TimeoutError):
            self.l.reconcile(self.db,1,time.time_ns()//1000,0)
        self.db.execute('UPDATE entries SET amount=7')
        with self.assertRaises(Conflict):
            self.l.reconcile(self.db,1,time.time_ns()//1000)

    def test_concurrent(self):
        def worker(replay):
            with self.connect() as db:
                db.execute('SET search_path TO ledger_test')
                if replay:
                    return self.l.reconcile(db,1,time.time_ns()//1000)['replayed']
                return self.l.submit(db,'one',100,25)
        with ThreadPoolExecutor(2) as pool:
            a,b=pool.map(worker,[False,False])
            self.assertEqual(a,b)
            self.l.seal()
            self.db.execute('TRUNCATE entries,transfers')
            self.assertEqual(sorted(pool.map(worker,[True,True])),[0,1])

    def test_ordered_recovery(self):
        _,first=self.write()
        for i in range(2,5):
            self.l.submit(self.db,str(i),i*100,25)
        self.l.seal()
        self.db.execute('DELETE FROM entries WHERE id>1; DELETE FROM transfers WHERE id>1')
        incident=time.time_ns()//1000
        result=self.l.reconcile(self.db,4,incident)
        self.assertEqual(result['nativeRpoSeconds'],(incident-first)/1e6)
        self.assertEqual(result['effectiveRpoSeconds'],0)
        self.assertEqual(result['replayed'],3)
        self.assertEqual(self.l.reconcile(self.db,4,incident)['replayed'],0)

    def test_rollback_mid_replay(self):
        self.write()
        self.l.submit(self.db,'two',200,30)
        self.l.seal()
        self.db.execute('TRUNCATE entries,transfers')
        original=self.l._apply
        def interrupted(db,row,deadline):
            original(db,row,deadline)
            if row[0]==2:
                raise TimeoutError
        with patch.object(self.l,'_apply',side_effect=interrupted),self.assertRaises(TimeoutError):
            self.l.reconcile(self.db,2,time.time_ns()//1000)
        self.assertEqual(self.db.execute(ROWS).fetchall(),[])

    def test_lost_response(self):
        with patch.object(self.l,'_receipt',side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.write()
        self.assertEqual(self.write()[0],1)
        self.assertEqual(len(self.db.execute(ROWS).fetchall()),1)

    def test_offline_drill_coverage(self):
        from control_plane.recovery.dr_acceptance import Fence,coverage,assess,checksum
        self.l.stream='csdr-drill-local'
        start=time.time_ns()//1000-130_000_000
        receipts=[]
        for i in range(4):
            t=start+40_000_000*i
            with patch('control_plane.recovery.ledger.time.time_ns',return_value=t*1000):
                receipts.append(self.l.submit(self.db,str(i),t-100,25)[1])
        rows=self.db.execute(ROWS).fetchall()
        point,cutoff=start+1_000_000,start+121_000_000
        fence=Fence(self.l.stream,point,cutoff,4,checksum([self.l.stream,point,cutoff,rows,receipts]))
        with self.assertRaises(Conflict):
            coverage(self.l,fence,start+130_000_000)
        self.l.seal()
        verified=coverage(self.l,fence,start+130_000_000)
        self.db.execute('DELETE FROM entries WHERE id>1; DELETE FROM transfers WHERE id>1')
        first=self.l.reconcile(self.db,4,cutoff)
        self.assertEqual(first['nativeRpoSeconds'],121)
        with self.connect() as db:
            db.execute('SET search_path TO ledger_test')
            repeat=self.l.reconcile(db,4,cutoff)
            self.assertEqual(assess(verified,first,repeat,checksum(db.execute(ROWS).fetchall())),'integrity-verified')
        self.l.client.delete_item(TableName='ledger',Key=encode(dict(stream=self.l.stream,slot=f'A#{2:020}')))
        with self.assertRaises(Conflict):
            coverage(self.l,fence,start+130_000_000)
