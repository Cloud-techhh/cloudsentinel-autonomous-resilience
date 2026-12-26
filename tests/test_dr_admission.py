"""No AWS connections. Ephemeral fixture principals and signing keys only."""
import base64
import copy
import os
import unittest
from dataclasses import replace
from unittest.mock import Mock,patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from control_plane.recovery import dr_admission as a
from control_plane.recovery.ledger import Ledger,encode,Conflict
from control_plane.orchestrator import dr
from tests.test_postgres_dr import Memory


class ConditionalControls:
    def __init__(self):
        self.data={}

    def put_item(self,Item,ConditionExpression):
        key=Item['incidentId'],Item['eventTimestamp']
        if key in self.data or ConditionExpression!='attribute_not_exists(incidentId)':
            raise Conflict('duplicate')
        self.data[key]=copy.deepcopy(Item)

    def get_item(self,Key,ConsistentRead):
        if not ConsistentRead:
            raise AssertionError
        return {'Item':self.data[(Key['incidentId'],Key['eventTimestamp'])]}


class LocalTable:
    def __init__(self,rows):
        self.items={r['slot']:encode(dict(r,stream=a.RUN)) for r in rows}

    def get_item(self,Key,**kw):
        return {'Item':self.items.get(Key['slot']['S'],{})}

    def query(self,**kw):
        keys=sorted(self.items)
        if 'begins_with' in kw['KeyConditionExpression']:
            keys=[k for k in keys if k.startswith('T#')]
        start=kw.get('ExclusiveStartKey',0)
        page={'Items':[self.items[k] for k in keys[start:start+100]]}
        if start+100<len(keys):
            page['LastEvaluatedKey']=start+100
        return page


@patch.dict(os.environ,RESTORE_ENABLED='true',SUBNET_GROUP=a.SUBNET,SECURITY_GROUP=a.SG,DRILL_ID=a.RUN,DRILL_STARTED=str(a.START))
class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now=(a.START+960)*a.US
        clock=patch('time.time',side_effect=lambda:self.now/a.US)
        clock.start()
        self.addCleanup(clock.stop)
        self.keys={r:Ed25519PrivateKey.generate() for r in ['custodian','reviewer']}
        iam='arn:aws:iam::'+a.ACCOUNT+':'
        self.trust=a.Trust(iam+'user/test-operator',iam+'role/cloudsentinel-dev-dr-client-writer',
            iam+'user/test-witness',iam+'user/test-reviewer',
            *(k.public_key().public_bytes_raw() for k in self.keys.values()),'a'*64)
        self.h=Memory()
        self.h.controls=ConditionalControls()
        self.h.put_once(a.RUN,'claim',owner=a.EXEC,deadline=a.START+2400)
        self.h.put_once(a.RUN,'approval',execution=a.EXEC,decision='approved',runbook=dr.BOOK,
                        issuedAt=a.START+930,approver=self.trust.operator,expires=a.START+1400)
        self.rds=Mock()
        self.db=dict(DBSubnetGroup={'DBSubnetGroupName':a.SUBNET},
            VpcSecurityGroups=[dict(VpcSecurityGroupId='sg-00000000000000005')],DBInstanceIdentifier=a.SOURCE,DbiResourceId=a.RESOURCE,
            DBInstanceArn=f'arn:aws:rds:{a.REGION}:{a.ACCOUNT}:db:{a.SOURCE}',StorageEncrypted=True,
            DBInstanceStatus='available',Engine='postgres',PubliclyAccessible=False,BackupRetentionPeriod=1,
            EarliestRestorableTime=a.utc(a.START*a.US),LatestRestorableTime=a.utc(self.now-100*a.US))
        self.rds.describe_db_instances.return_value=dict(DBInstances=[self.db])
        self.backup=dict(DBInstanceIdentifier=a.SOURCE,DbiResourceId=a.RESOURCE,Status='active',Encrypted=True,
                         RestoreWindow=dict(EarliestTime=self.db['EarliestRestorableTime'],LatestTime=self.db['LatestRestorableTime']))
        self.rds.describe_db_instance_automated_backups.return_value=dict(DBInstanceAutomatedBackups=[self.backup])
        self.rds.restore_db_instance_to_point_in_time.return_value={'DBInstance':dict(
            DBInstanceIdentifier=a.TARGET,DbiResourceId='db-fixture',
            DBInstanceArn=f'arn:aws:rds:{a.REGION}:{a.ACCOUNT}:db:{a.TARGET}')}
        ttl=a.END+86400
        items=[dict(slot='HEAD',revision=241,sealed=True,ack=120)]
        rows=[]
        times=[]
        for i in range(1,121):
            ts=(a.START+120+i*5)*a.US
            ack=ts+1000
            rows.append([i,ts,100+i])
            times.append(ack)
            key=f'tx-{i}'
            d=a.checksum([a.RUN,key,ts,100+i])
            items.extend([dict(slot='K#'+key,digest=d,seq=i),
                dict(slot=f'T#{i:020}',digest=d,seq=i,ts=ts,key=key,amount=100+i),
                dict(slot=f'A#{i:020}',digest=d,committedUs=ack,proof=a.checksum([i,d,ack]))])
        self.dd=LocalTable([dict(r,expiresAt=ttl) for r in items])
        self.ledger=Ledger(self.dd,'local',a.RUN)
        point=(a.START+400)*a.US
        cutoff=(a.START+722)*a.US
        capture=dict(stream=a.RUN,cutoff_us=cutoff,receipts=[r+[t] for r,t in zip(rows,times)])
        self.obs=dict(capture=capture,captureHash=a.digest(capture),execution=a.EXEC,sourceId=a.RESOURCE,
            observed_us=self.now,heartbeat=True,notification=True,privateTLS=True,cleanupReady=True,
            candidateAbsent=True,operatorAuthorized=True,noIngressDrift=True,writerFenced=True,custodyLocked=True,clockTrusted=True,windowConfirmed=True,
            spentMicroUSD=24000,remainingMicroUSD=74500,reserveMicroUSD=1000)
        common=dict(scope=copy.deepcopy(a.SCOPE),policyHash=self.trust.policy_sha256,
            issued_us=self.now-10*a.US,expires_us=self.now+180*a.US)
        self.w=dict(common,custodian=self.trust.custodian,writer=self.trust.writer,point_us=point,
            cutoff_us=cutoff,revision=241,captureHash=a.digest(capture),
            evidence_digest=a.checksum([a.RUN,point,cutoff,rows,times]))
        self.ap=dict(copy.deepcopy(common),reviewer=self.trust.reviewer,operator=self.trust.operator,
                     decision='approved',witnessHash=a.digest(self.w))
        self.guard=a.Admission(self.trust,self.ledger,lambda:self.obs,lambda:self.now)
        self.store()

    def request(self,role,doc):
        actor=getattr(self.trust,role)
        sig=self.keys[role].sign(a.canonical([a.SCOPE['policy'],role,actor,doc]))
        return dict(requestContext=dict(authorizer=dict(iam=dict(userArn=actor)),accountId=a.ACCOUNT,
            routeKey='POST /dr/'+role),body=a.canonical(dict(document=doc,signature=base64.b64encode(sig).decode())).decode())

    def store(self):
        self.h.controls=ConditionalControls()
        for role,doc in [('custodian',self.w),('reviewer',self.ap)]:
            a.deposit(self.h,self.trust,self.request(role,doc),self.now/a.US)

    def invoke(self):
        return dr.step(self.h,self.rds,dict(execution=a.EXEC,phase='authorize'),self.now/a.US,admission=self.guard)

    def denied(self):
        self.h.rows.pop((a.RUN,'result'),None)
        self.assertIn(self.invoke()['status'],('denied','unready','stopped','timeout','manual-review'))
        self.rds.restore_db_instance_to_point_in_time.assert_not_called()

    def test_signed_and_once(self):
        self.assertEqual(self.invoke()['status'],'restoring')
        self.assertEqual(self.rds.restore_db_instance_to_point_in_time.call_args.kwargs['RestoreTime'],a.utc(self.w['point_us']))
        self.assertEqual(self.invoke()['status'],'manual-review')
        self.rds.restore_db_instance_to_point_in_time.assert_called_once()

    def test_disabled_without_trust(self):
        self.guard=None
        self.denied()

    def test_self_approval_or_key_reuse(self):
        for k,v in [('reviewer',self.trust.operator),('custodian',self.trust.writer),
                    ('reviewer_key',self.trust.custodian_key),('operator',self.trust.custodian)]:
            self.guard=replace(self.guard,trust=replace(self.trust,**{k:v}))
            self.denied()

    def test_forged_identity_and_duplicate_deposit(self):
        req=self.request('reviewer',self.ap)
        with self.assertRaises(Conflict):
            a.deposit(self.h,self.trust,req,self.now/a.US)
        req['requestContext']['authorizer']['iam']['userArn']=self.trust.operator
        with self.assertRaises(KeyError):
            a.deposit(self.h,self.trust,req,self.now/a.US)
        self.h.controls.data[(a.partition('reviewer'),'dr-reviewer')]['actor']=self.trust.operator
        self.denied()

    def test_signature_tamper(self):
        for r in self.keys:
            self.store()
            row=self.h.controls.data[(a.partition(r),'dr-'+r)]
            row['signed']=row['signed'].replace('000000000000','000000000001')
            self.denied()

    def test_missing_documents(self):
        for r in self.keys:
            self.store()
            del self.h.controls.data[(a.partition(r),'dr-'+r)]
            self.denied()

    def test_signed_wrong_scope(self):
        for field in a.SCOPE:
            doc=copy.deepcopy(self.w)
            doc['scope'][field]='wrong'
            self.h.controls.data[(a.partition('custodian'),'dr-custodian')]['signed']=self.request('custodian',doc)['body']
            self.ap['witnessHash']=a.digest(doc)
            self.h.controls.data[(a.partition('reviewer'),'dr-reviewer')]['signed']=self.request('reviewer',self.ap)['body']
            self.denied()

    def test_wrong_approval_and_stale_witness(self):
        for k,v in [('witnessHash','wrong'),('reviewer',self.trust.writer),('decision','denied'),
                    ('issued_us',self.now+1),('expires_us',self.now),('policyHash','b'*64)]:
            self.h.controls.data[(a.partition('reviewer'),'dr-reviewer')]['signed']=self.request('reviewer',dict(self.ap,**{k:v}))['body']
            self.denied()

    def test_tampered_source_or_range(self):
        for k,v in [('DbiResourceId','other'),('PubliclyAccessible',True),('StorageEncrypted',False),
                    ('LatestRestorableTime',a.utc(0))]:
            with patch.dict(self.db,{k:v}):
                self.denied()

    def test_missing_stale_or_unsafe_observation(self):
        for k in ['heartbeat','notification','privateTLS','cleanupReady','candidateAbsent','operatorAuthorized','noIngressDrift','writerFenced',
                  'custodyLocked','clockTrusted','windowConfirmed','observed_us','captureHash']:
            with patch.dict(self.obs,{k:False}):
                self.denied()

    def test_cost_time_and_stop(self):
        for k,v in [('reserveMicroUSD',0),('remainingMicroUSD',75001),('spentMicroUSD',-1)]:
            with patch.dict(self.obs,{k:v}):
                self.denied()
        with patch.dict(self.h.read(a.RUN,'claim'),deadline=a.START+1700):
            self.denied()
        self.h.put_once(a.RUN,'cleanup-request',stop=True)
        self.denied()

    def test_ledger_damage(self):
        for slot,k,v in [('HEAD','sealed',False),('HEAD','pending','x'),('HEAD','revision',99),
                         ('T#%020d'%1,'amount',900),('A#%020d'%2,'proof','bad'),('K#tx-1','seq',2),
                         ('A#%020d'%8,'expiresAt',0)]:
            with patch.dict(self.dd.items[slot],encode({k:v})):
                self.denied()
        with patch.dict(self.dd.items,{'K#orphan':encode(dict(stream=a.RUN,slot='K#orphan'))}):
            self.denied()
        del self.dd.items['T#%020d'%11]
        self.denied()

    def test_admission_race(self):
        def stop_after_first():
            self.obs['capture']['receipts'][0][2]=1
        previous=self.h.put_once
        def put(*args,**kw):
            value=previous(*args,**kw)
            if args[1]=='restore-request':
                stop_after_first()
            return value
        self.h.put_once=put
        self.denied()
        self.assertTrue(self.h.read(a.RUN,'restore-request'))

    def test_late_dispatch(self):
        calls=[]
        def delay():
            if calls:
                self.now+=190*a.US
                self.obs['observed_us']=self.now
            calls.append(1)
            return self.obs
        self.guard=replace(self.guard,observe=delay)
        self.denied()
        self.assertEqual(len(calls),2)

    def test_budget_boundary(self):
        self.assertEqual(a.latest_us((a.START+900)*a.US,a.END,a.END,a.END*a.US),(a.START+1795)*a.US)

    def test_replay_requires_signature_chain(self):
        self.assertEqual(self.invoke()['status'],'restoring')
        intent=self.h.read(a.RUN,'restore-request')
        receipt=self.h.read(a.RUN,'candidate-receipt')
        proof=a.replay_proof(self.h,self.trust,intent,receipt)
        self.assertEqual(proof['decision_us'],self.now)
        for k,v in [('nonce','bad'),('witnessHash','bad'),('approvalHash','bad'),
                    ('point','other'),('watermark',119),('evidenceDigest','other')]:
            with self.assertRaises(Conflict):
                a.replay_proof(self.h,self.trust,dict(intent,**{k:v}),receipt)
        del self.h.rows[(a.RUN,'restore-request')]
        self.assertEqual(self.invoke()['status'],'manual-review')
        self.rds.restore_db_instance_to_point_in_time.assert_called_once()

    def test_age_recomputed_even_for_resigned_records(self):
        self.now=(a.START+1100)*a.US
        self.obs['observed_us']=self.now
        for age in (896,900,901):
            w=dict(self.w,point_us=self.now-age*a.US)
            capture=self.obs['capture']['receipts']
            w['evidence_digest']=a.checksum([a.RUN,w['point_us'],w['cutoff_us'],[r[:3] for r in capture],[r[3] for r in capture]])
            self.w=w
            self.ap['witnessHash']=a.digest(w)
            self.store()
            self.denied()

    def test_forged_signature(self):
        for r in self.keys:
            self.store()
            item=self.h.controls.data[(a.partition(r),'dr-'+r)]
            item['signed']=item['signed'].replace('test-','test-x')
            self.denied()

    def test_stop_race(self):
        original=self.h.put_once
        def put(key,slot,**kw):
            result=original(key,slot,**kw)
            if slot=='dispatch':
                original(key,'stop',decision='stop')
            return result
        self.h.put_once=put
        self.denied()

    def test_backup_lineage_and_bounds(self):
        for field,value in [('DbiResourceId','wrong'),('Status','retained'),('Encrypted',False),
                            ('RestoreWindow',dict(EarliestTime=a.utc(self.now),LatestTime=a.utc(self.now)))]:
            with patch.dict(self.backup,{field:value}):
                self.denied()

    def test_operator_and_observer_failures(self):
        with patch.dict(self.h.read(a.RUN,'approval'),approver=self.trust.reviewer):
            self.denied()
        self.guard=replace(self.guard,observe=Mock(side_effect=TimeoutError))
        self.denied()

    def test_wrong_key_even_with_valid_arn(self):
        self.guard=replace(self.guard,trust=replace(self.trust,reviewer_key=Ed25519PrivateKey.generate().public_key().public_bytes_raw()))
        self.denied()

    def test_no_early_admission(self):
        self.now=(a.START+890)*a.US
        self.obs['observed_us']=self.now
        self.h.read(a.RUN,'approval')['issuedAt']=a.START+850
        self.w.update(issued_us=self.now-5*a.US,expires_us=self.now+100*a.US)
        self.ap.update(issued_us=self.now,expires_us=self.now+100*a.US,witnessHash=a.digest(self.w))
        self.store()
        self.denied()

    def test_no_replay_after_timeout(self):
        self.rds.restore_db_instance_to_point_in_time.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.invoke()
        self.assertEqual(self.invoke()['status'],'manual-review')
        self.rds.restore_db_instance_to_point_in_time.assert_called_once()

    def test_wrong_execution_and_window(self):
        for k,v in [('DRILL_STARTED',str(a.START+1)),('SUBNET_GROUP','other'),('SECURITY_GROUP','other')]:
            with patch.dict(os.environ,{k:v}):
                self.denied()
        with patch.dict(os.environ,DRILL_ID='csdr-drill-other'):
            execution=a.EXEC.replace('drill-20261226-1000','drill-other')
            self.h.put_once('csdr-drill-other','claim',owner=execution,deadline=a.START+2400)
            self.h.put_once('csdr-drill-other','approval',**dict(self.h.read(a.RUN,'approval'),execution=execution))
            outcome=dr.step(self.h,self.rds,dict(execution=execution,phase='authorize'),self.now/a.US,admission=self.guard)
            self.assertEqual(outcome['status'],'denied')
            self.rds.restore_db_instance_to_point_in_time.assert_not_called()

    def test_deny_only_partition_boundaries(self):
        from scripts.dr_custody_policy import boundaries
        principal=f'arn:aws:iam::{a.ACCOUNT}:role/cloudsentinel-dev-dr-test-'
        with self.assertRaises(Conflict):
            boundaries(principal+'broker',principal+'broker')
        policies=boundaries(principal+'a',principal+'b')
        self.assertEqual(len(policies['controls']['Statement']),8)
        for spec in policies.values():
            for st in spec['Statement']:
                self.assertEqual(st['Effect'],'Deny')
                self.assertIn(a.RUN,st['Condition']['ForAnyValue:StringEquals']['dynamodb:LeadingKeys'][0])
        self.assertEqual(policies['ledger']['Statement'][-1]['Condition']['DateGreaterThanEquals']['aws:CurrentTime'],
                         '2026-12-26T10:15:00Z')

    def test_delayed_admission_expiry_after_intent(self):
        with patch.dict(self.h.read(a.RUN,'claim'),deadline=a.START+1800):
            self.denied()

    def test_foreign_approval_route(self):
        req=self.request('reviewer',self.ap)
        req['requestContext']['routeKey']='POST /dr/custodian'
        with self.assertRaises(Conflict):
            a.deposit(self.h,self.trust,req,self.now/a.US)

    def test_exact_ledger_and_signature_custody(self):
        for field,value in [('captureHash','bad'),('evidence_digest','bad'),('revision',243),
                            ('writer',self.trust.custodian),('custodian',self.trust.reviewer)]:
            with patch.dict(self.w,{field:value}):
                self.ap['witnessHash']=a.digest(self.w)
                self.store()
                self.denied()

    def test_custody_archive(self):
        from scripts.dr_custody_policy import archive,retrieve
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            capture=self.obs['capture']
            name=archive(directory,capture)
            self.assertEqual(name,self.w['captureHash'])
            self.assertEqual(retrieve(directory,name),capture)
            with self.assertRaises(FileExistsError):
                archive(directory,capture)
            path=Path(directory)/name
            path.unlink()
            path.write_bytes(b'{}')
            path.chmod(0o400)
            with self.assertRaises(Conflict):
                retrieve(directory,name)
            path.unlink()
            path.symlink_to('other')
            with self.assertRaises(OSError):
                retrieve(directory,name)
            with self.assertRaises(Conflict):
                retrieve(directory,'../other')
