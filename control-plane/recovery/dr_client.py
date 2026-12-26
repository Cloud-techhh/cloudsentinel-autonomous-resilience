"""Private synthetic drill clients. No restore API, caller-selected SQL or destination."""
import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import boto3
import psycopg
from botocore.config import Config

from .dr_acceptance import Fence, coverage, assess
from .ledger import Ledger, Conflict
from .transactions import ROWS, CHECK, checksum

SOURCE = 'cloudsentinel-dev-dr-postgres'
COUNT = 120
CONFIG = Config(region_name='ap-south-1', connect_timeout=2, read_timeout=5,
                retries={'total_max_attempts': 2})


def require(condition):
    if not condition:
        raise Conflict('drill precondition failed')


def identity(run, role):
    require(role in ('writer','replay') and re.fullmatch('csdr-drill-[a-z0-9-]{1,48}',run))
    schema = 'csdr_' + checksum(run)[:20]
    return schema, schema+'_'+role


def endpoint(db, run, role, start, group, receipt, intent):
    identifier = SOURCE if role=='writer' else SOURCE+'-candidate'
    require(db['DBInstanceIdentifier']==identifier and db['DBInstanceArn']==
            'arn:aws:rds:ap-south-1:000000000000:db:'+identifier)
    require(db['DBInstanceStatus']=='available' and db['StorageEncrypted'] and not db['PubliclyAccessible']
            and db['Engine']=='postgres' and db['DBSubnetGroup']['DBSubnetGroupName']=='cloudsentinel-dev-dr'
            and [g['VpcSecurityGroupId'] for g in db['VpcSecurityGroups']]==[group])
    if role=='replay':
        tags={t['Key']:t['Value'] for t in db['TagList']}
        require(tags.get('DrillId')==run and tags.get('ExpiresAt')==str(start+7200)
                and tags.get('Temporary')=='true' and tags.get('Project')=='CloudSentinel')
        require(receipt['resourceId']==db['DbiResourceId'] and receipt['nonce']==intent['nonce']
                and receipt['execution']=='arn:aws:states:ap-south-1:000000000000:execution:cloudsentinel-dev-dr:'+run[5:]
                and intent['stream']==run)
    host=db['Endpoint']['Address']
    require(host.startswith(identifier+'.') and host.endswith('.ap-south-1.rds.amazonaws.com')
            and db['Endpoint']['Port']==5432)
    return host


@contextmanager
def connection(host, run, role, expiry, secret):
    schema,user=identity(run,role)
    require(secret['username']==user and secret['password'] and secret['host']==host)
    ca=Path(os.environ['LAMBDA_TASK_ROOT'])/'rds.pem'
    with psycopg.connect(host=host, port=5432, user=user, password=secret['password'],
                         dbname='cloudsentineldr', sslmode='verify-full', sslrootcert=str(ca),
                         gssencmode='disable', connect_timeout=6, autocommit=True,
                         options=f'-c search_path={schema},pg_catalog -c statement_timeout=10000 -c lock_timeout=5000') as db:
        require(db.execute('SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()==(True,))
        sql="""SELECT current_schema(),current_user,rolsuper,rolcreaterole,rolcreatedb,
               extract(epoch from rolvaliduntil) FROM pg_roles WHERE rolname=current_user"""
        current,login,admin,roles,createdb,until=db.execute(sql).fetchone()
        require(current==schema and login==user and not any((admin,roles,createdb))
                and until is not None and time.time()<until<=expiry)
        yield db


def write(ledger, connect, guard, start):
    receipts=[]
    with connect() as db:
        require(not ledger.get('HEAD') and not db.execute(ROWS).fetchall())
        for i in range(1,COUNT+1):
            guard()
            stamp=time.time_ns()//1000
            seq, observed=ledger.submit(db,'tx-'+str(i),stamp,100+i)
            require(seq==i and stamp>=start*10**6)
            receipts.append([i,stamp,100+i,observed])
            if i<COUNT:
                time.sleep(5)
        guard()
        require(not db.execute(CHECK).fetchone()[0] and
                db.execute(ROWS).fetchall()==[tuple(r[:3]) for r in receipts])
        require(ledger.seal()==COUNT)
    return dict(stream=ledger.stream,cutoff_us=time.time_ns()//1000,receipts=receipts)


def replay(ledger, connect, guard, intent, proof, start):
    # The independent custodian pins evidence before restore. A caller cannot supply it.
    fence=Fence(ledger.stream,int(proof['point_us']),int(proof['cutoff_us']),
                int(proof['high']),proof['evidence_digest'])
    decision=int(proof['decision_us'])
    require(proof['verified'] is True and proof['stream']==ledger.stream
            and proof['independentVerifier'] and proof['high']==intent['watermark']==COUNT
            and start*10**6<=fence.point_us and decision<=time.time_ns()//1000
            and decision<=(start+3600)*10**6)
    point=datetime.fromisoformat(intent['point'])
    require(point.tzinfo is not None and round(point.timestamp()*1e6)==fence.point_us)
    verified=coverage(ledger,fence,decision)
    guard()
    with connect() as db:
        first=ledger.reconcile(db,COUNT,fence.cutoff_us,expected=verified,guard=guard)
    guard()
    with connect() as db:
        again=ledger.reconcile(db,COUNT,fence.cutoff_us,expected=verified,guard=guard,verify_only=True)
        digest=checksum(db.execute(ROWS).fetchall())
    guard()
    status=assess(verified,first,again,digest)
    return dict(status=status,native=first,repeated=again['replayed'],
                elapsedFromCutoffSeconds=(time.time_ns()//1000-fence.cutoff_us)/1e6)


def execute(event,context,*,custody=None):
    run,role=os.environ['DRILL_ID'],os.environ['CLIENT_ROLE']
    identity(run,role)
    require(event=={'stream':run,'operation':role})
    start,expiry=int(os.environ['DRILL_STARTED']),int(os.environ['CLIENT_EXPIRES'])
    require(start>0 and start<expiry<=start+(900 if role=='writer' else 5400))
    ddb=boto3.resource('dynamodb',config=CONFIG)
    def read(table,slot):
        return ddb.Table('cloudsentinel-dev-recovery-'+table).get_item(
            Key=dict(incidentId=run,eventTimestamp=slot),ConsistentRead=True).get('Item',{})
    def guard():
        now=time.time()
        require(start<=now<expiry-15 and context.get_remaining_time_in_millis()>15000)
        approval=read('controls','client-'+role)
        require(approval['stream']==run and approval['decision']=='approved'
                and approval['approver'] and now+15<approval['expires']<=expiry
                and not read('controls','stop') and not read('history','cleanup-request'))
    guard()
    identifier=SOURCE if role=='writer' else SOURCE+'-candidate'
    db,=boto3.client('rds',config=CONFIG).describe_db_instances(DBInstanceIdentifier=identifier)['DBInstances']
    intent=read('history','restore-request')
    host=endpoint(db,run,role,start,os.environ['DB_GROUP'],read('history','candidate-receipt'),intent)
    def connect():
        guard()
        result=boto3.client('secretsmanager',config=CONFIG).get_secret_value(
            SecretId=os.environ['CLIENT_SECRET'],VersionStage='AWSCURRENT')
        return connection(host,run,role,expiry,json.loads(result['SecretString']))
    ledger=Ledger(boto3.client('dynamodb',config=CONFIG),os.environ['LEDGER'],run)
    if role=='writer':
        require(not intent and time.time()+680<expiry)
        return write(ledger,connect,guard,start)
    # No live trust adapter is installed. An event cannot opt into the exception.
    require(custody is not None)
    from .dr_admission import RUN, START, replay_proof
    require(run==RUN and start==START)
    history,trust=custody
    proof=replay_proof(history,trust,intent,read('history','candidate-receipt'))
    return replay(ledger,connect,guard,intent,proof,start)


def handler(event,context):
    try:
        return execute(event,context)
    except Exception:
        # Never serialize a driver exception, credentials or caller input into Lambda logs.
        raise RuntimeError('Private drill client stopped. Quarantine and reconcile.') from None
