import os
import secrets
import time
import unittest
from datetime import datetime,timezone
from unittest.mock import patch,Mock
import boto3
import psycopg
from psycopg import sql
from moto import mock_aws
from control_plane.recovery import dr_client as c
from control_plane.recovery.transactions import DDL
from scripts import dr_evidence

RUN='csdr-drill-local'


class Security(unittest.TestCase):
    def test_identity(self):
        self.assertNotEqual(c.identity(RUN,'writer')[1],c.identity(RUN,'replay')[1])
        for args in [('bad','writer'),(RUN,'admin')]:
            with self.assertRaises(c.Conflict):
                c.identity(*args)

    def test_secret_suppression(self):
        with patch.object(c,'execute',side_effect=ValueError('test-secret')):
            with self.assertRaises(RuntimeError) as caught:
                c.handler({},None)
            self.assertNotIn('test-secret',str(caught.exception))

    def test_no_input_override(self):
        with patch.dict(os.environ,DRILL_ID=RUN,CLIENT_ROLE='writer'):
            with self.assertRaises(c.Conflict):
                c.execute(dict(stream=RUN,operation='writer',host='other'),None)

    def test_target(self):
        target=c.SOURCE+'-candidate'
        db=dict(DBInstanceIdentifier=target,DBInstanceArn='arn:aws:rds:ap-south-1:000000000000:db:'+target,
                Engine='postgres',DBInstanceStatus='available',StorageEncrypted=True,PubliclyAccessible=False,
                DBSubnetGroup=dict(DBSubnetGroupName='cloudsentinel-dev-dr'),VpcSecurityGroups=[dict(VpcSecurityGroupId='sg')],
                DbiResourceId='db-123',TagList=[dict(Key=k,Value=v) for k,v in
                dict(DrillId=RUN,Temporary='true',Project='CloudSentinel',ExpiresAt='7300').items()],
                Endpoint=dict(Address=target+'.test.ap-south-1.rds.amazonaws.com',Port=5432))
        intent=dict(nonce='unique',stream=RUN)
        receipt=dict(resourceId='db-123',nonce='unique',execution='arn:aws:states:ap-south-1:000000000000:execution:cloudsentinel-dev-dr:'+RUN[5:])
        def validate():
            return c.endpoint(db,RUN,'replay',100,'sg',receipt,intent)
        self.assertEqual(validate(),db['Endpoint']['Address'])
        for field,value in [('TagList',[]),('DbiResourceId','db-999'),('DBInstanceIdentifier',c.SOURCE),
                            ('PubliclyAccessible',True),('StorageEncrypted',False)]:
            with patch.dict(db,{field:value}),self.assertRaises(c.Conflict):
                validate()


@unittest.skipUnless(os.getenv('CSDR_LOCAL_PORT') and os.getenv('LAMBDA_TASK_ROOT'),'requires local TLS fixture')
class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port=int(os.environ['CSDR_LOCAL_PORT'])
        cls.admin=psycopg.connect(host='127.0.0.1',port=cls.port,user='postgres',dbname='postgres',
                                 password=os.environ['POSTGRES_PASSWORD'],autocommit=True)
        cls.addClassCleanup(cls.admin.close)
        cls.admin.execute('CREATE DATABASE cloudsentineldr')
        cls.db=psycopg.connect(host='127.0.0.1',port=cls.port,user='postgres',dbname='cloudsentineldr',
                              password=os.environ['POSTGRES_PASSWORD'],autocommit=True)
        cls.addClassCleanup(cls.db.close)
        cls.expiry=int(time.time())+600
        cls.credentials={}
        schema=c.identity(RUN,'writer')[0]
        cls.db.execute(f'CREATE SCHEMA {schema}; SET search_path TO {schema};'+DDL)
        for role in ['writer','replay']:
            user=c.identity(RUN,role)[1]
            password=secrets.token_hex(20)
            cls.credentials[role]=dict(host='localhost',username=user,password=password)
            until=datetime.fromtimestamp(cls.expiry,timezone.utc).isoformat()
            cls.db.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} VALID UNTIL {}').format(
                sql.Identifier(user),sql.Literal(password),sql.Literal(until)))
            cls.db.execute(f'GRANT USAGE ON SCHEMA {schema} TO {user}; GRANT SELECT,INSERT ON transfers,entries TO {user}')
            if role=='replay':
                cls.db.execute(f'GRANT UPDATE ON transfers,entries TO {user}')
        connect=psycopg.connect
        patcher=patch.object(c.psycopg,'connect',side_effect=lambda **kw:connect(**dict(kw,port=cls.port)))
        patcher.start()
        cls.addClassCleanup(patcher.stop)

    def test_bad_hostname(self):
        with self.assertRaisesRegex(psycopg.OperationalError,'does not match|certificate'):
            with c.connection('127.0.0.1',RUN,'writer',self.expiry,dict(self.credentials['writer'],host='127.0.0.1')):
                self.fail('unverified host')

    def test_excessive_login_lifetime(self):
        with self.assertRaises(c.Conflict):
            with c.connection('localhost',RUN,'writer',self.expiry-60,self.credentials['writer']):
                self.fail('overlong login')

    @mock_aws
    def test_tls_recovery(self):
        dd=boto3.client('dynamodb',region_name='ap-south-1')
        dd.create_table(TableName='ledger',BillingMode='PAY_PER_REQUEST',
            KeySchema=[dict(AttributeName='stream',KeyType='HASH'),dict(AttributeName='slot',KeyType='RANGE')],
            AttributeDefinitions=[dict(AttributeName=k,AttributeType='S') for k in ('stream','slot')])
        ledger=c.Ledger(dd,'ledger',RUN)
        def connect(role):
            return c.connection('localhost',RUN,role,self.expiry,self.credentials[role])
        start=int(time.time())-200
        values=iter((start+i)*10**9 for i in (1,2,41,42,81,82,121,122,123))
        with patch.object(c,'COUNT',4),patch.object(dr_evidence,'COUNT',4),patch.object(c.time,'sleep'):
            with patch.object(c.time,'time_ns',side_effect=lambda:next(values)):
                capture=c.write(ledger,lambda:connect('writer'),Mock(),start)
            point=(start+10)*10**6
            proof=dr_evidence.verify_capture(ledger,capture,point,(start+124)*10**6,start)
            proof.update(verified=True,independentVerifier='test-custodian')
            self.db.execute('DELETE FROM entries WHERE id>1; DELETE FROM transfers WHERE id>1')
            intent=dict(watermark=4,point=datetime.fromtimestamp(point/1e6,timezone.utc).isoformat())
            with self.assertRaises(c.Conflict):
                c.replay(ledger,lambda:connect('replay'),Mock(),intent,dict(proof,evidence_digest='bad'),start)
            self.assertEqual(self.db.execute('SELECT count(*) FROM transfers').fetchone()[0],1)
            result=c.replay(ledger,lambda:connect('replay'),Mock(),intent,proof,start)
            self.assertEqual(result['status'],'integrity-verified')
            self.assertEqual(result['native']['replayed'],3)
            self.assertEqual(result["native"]["effectiveRpoSeconds"],1)
            self.assertEqual(result['repeated'],0)


class LeaseTests(unittest.TestCase):
    def test_lambda_lease_watchdog_compatibility(self):
        from scripts.dr_client_lease import ingress
        from control_plane.recovery.dr_watchdog import revoke
        client,db='sg-'+'1'*17,'sg-'+'2'*17
        data=ingress(RUN,'writer',100,950,200,client,db)
        perm=data['IpPermissions'][0]
        self.assertNotIn('IpRanges',perm)
        pair=perm['UserIdGroupPairs'][0]
        self.assertEqual(pair['GroupId'],client)
        ec=Mock()
        rule=dict(IsEgress=False,GroupId=db,SecurityGroupRuleId='sgr-mock',
                  Description=pair['Description'],Tags=data['TagSpecifications'][0]['Tags'])
        ec.get_paginator.return_value.paginate.return_value=[dict(SecurityGroupRules=[rule])]
        revoke(ec,RUN,100,949,{'writer':db},False)
        ec.revoke_security_group_ingress.assert_not_called()
        revoke(ec,RUN,100,950,{'writer':db},False)
        ec.revoke_security_group_ingress.assert_called_once_with(GroupId=db,SecurityGroupRuleIds=['sgr-mock'])
        with self.assertRaises(c.Conflict):
            ingress(RUN,'replay',100,5501,200,client,db)

    @patch.dict(os.environ,DRILL_ID=RUN,CLIENT_ROLE='writer',DRILL_STARTED='100',CLIENT_EXPIRES='1000')
    @patch.object(c.boto3,'client')
    @patch.object(c.boto3,'resource')
    def test_expired_before_secret(self,resource,client):
        with self.assertRaises(c.Conflict):
            c.execute(dict(stream=RUN,operation='writer'),Mock())
        client.assert_not_called()

    @patch.dict(os.environ,DRILL_ID=RUN,CLIENT_ROLE='writer',DRILL_STARTED='100',CLIENT_EXPIRES='1000')
    @patch.object(c.boto3,'client')
    @patch.object(c.boto3,'resource')
    def test_stop_before_secret(self,resource,client):
        resource.return_value.Table.return_value.get_item.side_effect=[
            dict(Item=dict(decision='approved',approver='operator',expires=990,stream=RUN)),dict(Item=dict(stop=True))]
        with patch.object(c.time,'time',return_value=120),self.assertRaises(c.Conflict):
            c.execute(dict(stream=RUN,operation='writer'),Mock(get_remaining_time_in_millis=lambda:820000))
        client.assert_not_called()
