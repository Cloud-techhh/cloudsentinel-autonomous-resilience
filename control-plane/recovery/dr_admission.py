"""Local-only drill admission. Never accept a trust store or clock from the request."""
import base64
import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .dr_acceptance import Fence, coverage
from .ledger import Conflict
from .transactions import checksum

ACCOUNT = '000000000000'
REGION = 'ap-south-1'
RUN = 'csdr-drill-20261226-1000'
EXEC = f'arn:aws:states:{REGION}:{ACCOUNT}:execution:cloudsentinel-dev-dr:'+RUN[5:]
SOURCE = 'cloudsentinel-dev-dr-postgres'
TARGET = SOURCE+'-candidate'
RESOURCE = 'db-00000000000000000000000003'
SG = 'sg-00000000000000004'
SUBNET = 'cloudsentinel-dev-dr'
START = 1798279200
END = START+7200
US = 1_000_000
COUNT = 120
EPOCH = datetime(1970,1,1,tzinfo=timezone.utc)
SCOPE = dict(policy='dr-only-900-v2',account=ACCOUNT,region=REGION,stream=RUN,
             execution=EXEC,source=SOURCE,sourceId=RESOURCE,candidate=TARGET,
             start=START,end=END,subnet=SUBNET,group=SG,high=COUNT)


def check(ok):
    if not ok:
        raise Conflict('drill admission denied')


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def utc(us):
    return EPOCH+timedelta(microseconds=us)


def micros(value):
    check(value.tzinfo is not None)
    return (value-EPOCH)//timedelta(microseconds=1)


@dataclass(frozen=True)
class Trust:
    # Supplied only by the independent authority, never a Lambda input or table.
    operator: str
    writer: str
    custodian: str
    reviewer: str
    custodian_key: bytes
    reviewer_key: bytes
    policy_sha256: str

    def validate(self):
        actors=(self.operator,self.writer,self.custodian,self.reviewer)
        check(len(set(actors))==4 and all(re.fullmatch(
            f'arn:aws:iam::{ACCOUNT}:(role|user)/[A-Za-z0-9+=,.@_-]+',a) for a in actors))
        check(self.writer==f'arn:aws:iam::{ACCOUNT}:role/cloudsentinel-dev-dr-client-writer')
        check(self.custodian_key!=self.reviewer_key and re.fullmatch('[0-9a-f]{64}',self.policy_sha256))


def verify(trust, purpose, document, signature):
    trust.validate()
    check(purpose in ('custodian','reviewer'))
    actor=getattr(trust,purpose)
    payload=canonical([SCOPE['policy'],purpose,actor,document])
    Ed25519PublicKey.from_public_bytes(getattr(trust,purpose+'_key')).verify(
        base64.b64decode(signature,validate=True),payload)


def partition(role):
    check(role in ('custodian','reviewer'))
    return 'escrow-'+role+'-'+RUN


def deposit(history, trust, request, now):
    """Same AWS_IAM authorizer contract as recovery.control. No live route is registered."""
    trust.validate()
    ctx=request['requestContext']
    actor=ctx['authorizer']['iam']['userArn']
    role={trust.custodian:'custodian',trust.reviewer:'reviewer'}[actor]
    check(ctx['routeKey']=='POST /dr/'+role and ctx['accountId']==ACCOUNT)
    body=json.loads(request['body'])
    check(set(body)=={'document','signature'} and canonical(body).decode()==request['body'])
    doc=body['document']
    verify(trust,role,doc,body['signature'])
    check(canonical(doc['scope'])==canonical(SCOPE) and doc['policyHash']==trust.policy_sha256)
    if role=='reviewer':
        check(doc['witnessHash']==digest(signed(history,trust,'custodian')))
    check(START<=now<START+3600 and doc['issued_us']<=now*US<doc['expires_us'])
    check(history.read(RUN,'claim')['owner']==EXEC and not history.read(RUN,'stop'))
    slot='dr-'+role
    # Store signed bytes without DynamoDB number conversions. A collision is a rejection.
    history.controls.put_item(Item=dict(incidentId=partition(role),eventTimestamp=slot,actor=actor,
        signed=request['body'],expiresAt=END+30*86400),ConditionExpression='attribute_not_exists(incidentId)')


def signed(history, trust, role):
    item=history.controls.get_item(Key=dict(incidentId=partition(role),eventTimestamp='dr-'+role),
                                   ConsistentRead=True)['Item']
    check(item['actor']==getattr(trust,role) and item['expiresAt']>=END)
    body=json.loads(item['signed'])
    check(set(body)=={'document','signature'} and canonical(body).decode()==item['signed'])
    verify(trust,role,body['document'],body['signature'])
    return body['document']


def latest_us(point, approval_expiry, claim_deadline, attestation_expiry):
    # Reserve 35 min before cleanup, 15 min for candidate observation, 5 s dispatch margin.
    return min(point+900*US,(START+3600)*US,(START+5400-2100)*US,
               int(approval_expiry*US),int(claim_deadline*US)-900*US,attestation_expiry)-5*US


@dataclass(frozen=True)
class Admission:
    trust: Trust
    ledger: object
    observe: object  # independent, read-only operational observations, not request fields
    clock: object = lambda: time.time_ns()//1000

    def evaluate(self, history, execution, source, start, subnet, group, *, prior=None):
        self.trust.validate()
        check((execution,self.ledger.stream,start,subnet,group)==(EXEC,RUN,START,SUBNET,SG))
        claim=history.read(RUN,'claim')
        approval=history.read(RUN,'approval')
        check(claim['owner']==EXEC and approval['execution']==EXEC and
              approval['approver']==self.trust.operator and approval['decision']=='approved'
              and approval['runbook']=='restore-data-snapshot')
        witness=signed(history,self.trust,'custodian')
        consent=signed(history,self.trust,'reviewer')
        for doc in (witness,consent):
            check(canonical(doc['scope'])==canonical(SCOPE) and doc['policyHash']==self.trust.policy_sha256)
            check(all(type(doc[k]) is int for k in ('issued_us','expires_us')))
        check(consent['decision']=='approved' and consent['witnessHash']==digest(witness)
              and consent['operator']==self.trust.operator and witness['writer']==self.trust.writer
              and consent['reviewer']==self.trust.reviewer and witness['custodian']==self.trust.custodian)
        point,cutoff=witness['point_us'],witness['cutoff_us']
        check(type(point) is int and type(cutoff) is int)
        check(START*US<=point<cutoff<=(START+900)*US and
              cutoff<=witness['issued_us']<=consent['issued_us']<=self.clock())
        check(0<witness['expires_us']-witness['issued_us']<=300*US and
              0<consent['expires_us']-consent['issued_us']<=300*US)
        check(approval['issuedAt']>=START and approval['issuedAt']*US<=consent['issued_us'])
        check(source['DBSubnetGroup']['DBSubnetGroupName']==SUBNET and
              [g['VpcSecurityGroupId'] for g in source['VpcSecurityGroups']]==['sg-00000000000000005'])
        check(source['DBInstanceIdentifier']==SOURCE and source['DbiResourceId']==RESOURCE
              and source['DBInstanceArn']==f'arn:aws:rds:{REGION}:{ACCOUNT}:db:{SOURCE}'
              and source['StorageEncrypted'] is True and source['PubliclyAccessible'] is False
              and source['DBInstanceStatus']=='available' and source['Engine']=='postgres'
              and source['BackupRetentionPeriod']>=1)
        check(micros(source['EarliestRestorableTime'])<=point<=micros(source['LatestRestorableTime']))
        high=witness['scope']['high']
        head=self.ledger.get('HEAD')
        check(type(witness['revision']) is int and head['revision']==witness['revision']==2*COUNT+1 and head['ack']==COUNT)
        fence=Fence(RUN,point,cutoff,high,witness['evidence_digest'])
        verified=coverage(self.ledger,fence,self.clock())
        check(self.ledger.get('HEAD')==head)
        obs=self.observe()
        check(all(obs[k] is True for k in ('heartbeat','notification','privateTLS','cleanupReady',
              'candidateAbsent','operatorAuthorized','noIngressDrift','writerFenced','custodyLocked','clockTrusted','windowConfirmed')))
        check(obs['execution']==EXEC and obs['sourceId']==RESOURCE and obs['captureHash']==witness['captureHash'])
        # Independent capture must be obtained outside the writer's control, never from its event.
        capture=obs['capture']
        check(digest(capture)==witness['captureHash'] and capture['stream']==RUN and
              capture['cutoff_us']==cutoff and len(capture['receipts'])==COUNT)
        rows,acks=[],[]
        for seq,row in enumerate(capture['receipts'],1):
            i,ts,amount,ack=row
            check(all(type(x) is int for x in row) and i==seq and amount==100+seq
                  and START*US<=ts<=ack<=cutoff and (not acks or ts>=acks[-1]))
            rows.append([i,ts,amount])
            acks.append(ack)
        check(checksum(rows)==verified['rowDigest'] and checksum(acks)==verified['receiptDigest'])
        verify_inventory(self.ledger,capture,self.clock())
        check(all(type(obs[k]) is int and obs[k]>=0 for k in ('spentMicroUSD','remainingMicroUSD','reserveMicroUSD')))
        # Floor from the last all-in estimate. Unknown/zero spend or no provision for the
        # two-hour candidate must never buy additional authorization headroom.
        check(obs['spentMicroUSD']>0 and obs['remainingMicroUSD']>=49179 and obs['reserveMicroUSD']>=1000)
        check(max(98556,obs['spentMicroUSD']+obs['remainingMicroUSD'])+obs['reserveMicroUSD']<=100000)
        bound=latest_us(point,approval['expires'],claim['deadline'],min(consent['expires_us'],witness['expires_us']))
        evidence=dict(stream=RUN,watermark=high,point=utc(point).isoformat(),
                      witnessHash=digest(witness),approvalHash=digest(consent),
                      evidenceDigest=fence.evidence_digest,deadlineUs=bound)
        if prior is not None:
            check(prior==evidence)
        check(not history.read(RUN,'stop') and not history.read(RUN,'cleanup-request'))
        check(self.ledger.get('HEAD')==head)
        now=self.clock()
        check(now>=(START+900)*US)
        check(type(obs['observed_us']) is int and 0<=now-obs['observed_us']<=15*US and now<bound and 60*US<now-point)
        return evidence


def verify_inventory(ledger, capture, now):
    """No writable aliases, orphaned keys, truncated receipts or unexpected records."""
    from .ledger import decode
    opts=dict(TableName=ledger.table,ConsistentRead=True,Limit=100,
              KeyConditionExpression='#s = :s',ExpressionAttributeNames={'#s':'stream'},
              ExpressionAttributeValues={':s':{'S':RUN}})
    inventory={}
    pages=0
    while True:
        pages+=1
        check(pages<=10)
        page=ledger.client.query(**opts)
        for raw in page['Items']:
            item=decode(raw)
            check(item['stream']==RUN and item['slot'] not in inventory)
            inventory[item['slot']]=item
            check(len(inventory)<=1+3*COUNT)
        if 'LastEvaluatedKey' not in page:
            break
        opts['ExclusiveStartKey']=page['LastEvaluatedKey']
    head=inventory.pop('HEAD')
    ttl=head['expiresAt']
    check(ttl>now//US+7200 and ttl==int(ttl))
    check(head==dict(stream=RUN,slot='HEAD',ack=COUNT,sealed=True,revision=2*COUNT+1,expiresAt=ttl))
    for i,stamp,amount,observed in capture['receipts']:
        key='tx-'+str(i)
        payload=checksum([RUN,key,stamp,amount])
        meta=dict(seq=i,digest=payload)
        for slot,values in [(f'T#{i:020}',dict(key=key,ts=stamp,amount=amount,**meta)),
                            ('K#'+key,meta),
                            (f'A#{i:020}',dict(digest=payload,committedUs=observed,
                                              proof=checksum([i,payload,observed])))]:
            check(inventory.pop(slot)==dict(stream=RUN,slot=slot,expiresAt=ttl,**values))
    check(not inventory)


def replay_proof(history,trust,intent,receipt):
    """Reverify the signed decision, not a verifier label or a caller-supplied clock."""
    witness=signed(history,trust,'custodian')
    decision=signed(history,trust,'reviewer')
    record=history.read(RUN,'dispatch')
    check(record['nonce']==receipt['nonce']==intent['nonce'] and receipt['execution']==EXEC)
    check(record['witnessHash']==intent['witnessHash']==decision['witnessHash']==digest(witness))
    check(record['approvalHash']==intent['approvalHash']==digest(decision))
    check(witness['custodian']==trust.custodian and witness['writer']==trust.writer
          and decision['operator']==trust.operator and decision['reviewer']==trust.reviewer)
    check(decision['decision']=='approved' and canonical(decision['scope'])==canonical(witness['scope'])==canonical(SCOPE)
          and decision['policyHash']==witness['policyHash']==trust.policy_sha256)
    check(intent['stream']==RUN and intent['watermark']==COUNT and
          intent['point']==utc(witness['point_us']).isoformat()
          and intent['evidenceDigest']==witness['evidence_digest'])
    admitted=int(record['admitted_us'])
    check(max(witness['issued_us'],decision['issued_us'],(START+900)*US)<=admitted<
          min(witness['expires_us'],decision['expires_us'],intent['deadlineUs']))
    return dict(stream=RUN,point_us=witness['point_us'],cutoff_us=witness['cutoff_us'],high=COUNT,
                evidence_digest=witness['evidence_digest'],decision_us=admitted,
                verified=True,independentVerifier=trust.custodian)
