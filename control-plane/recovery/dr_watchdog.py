"""Independent scheduled Lambda. Only a trusted drill manifest can identify a candidate."""
import json
import os
import re
import time
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REGION = 'ap-south-1'
ACCOUNT = '000000000000'
TARGET = 'cloudsentinel-dev-dr-postgres-candidate'
ARN = f'arn:aws:rds:{REGION}:{ACCOUNT}:db:{TARGET}'
TOPIC = f'arn:aws:sns:{REGION}:{ACCOUNT}:cloudsentinel-dr-cleanup'
DUE, PAGE, LIMIT = 5400, 6300, 7200


def check(rds, manifest, now, alert, stopped=False, claim=None):
    run, start = manifest['run'], int(manifest['started'])
    age = now - start
    if not re.fullmatch(r'csdr-[A-Za-z0-9_-]{1,75}',run) or age < 0:
        raise ValueError('invalid drill manifest')
    if not stopped and age < DUE:
        return 'armed'
    try:
        candidate, = rds.describe_db_instances(DBInstanceIdentifier=TARGET)['DBInstances']
    except ClientError as exc:
        if exc.response['Error']['Code'] != 'DBInstanceNotFound':
            raise
        # Keep polling for late creation until the operator reconciles the restore request.
        return 'absent'
    if age >= PAGE:
        alert('deadline-breached' if age >= LIMIT else 'cleanup-overdue')
    tags = {t['Key']: t['Value'] for t in candidate.get('TagList',[])}
    if not (candidate['DBInstanceIdentifier']==TARGET and candidate['DBInstanceArn']==ARN
            and manifest.get('resourceId') and candidate.get('DbiResourceId')==manifest['resourceId']
            and candidate.get('InstanceCreateTime') and start <= candidate['InstanceCreateTime'].timestamp() <= start+LIMIT
            and tags.get('DrillId')==run and tags.get('Project')=='CloudSentinel'
            and tags.get('ExpiresAt')==str(start+LIMIT) and tags.get('Temporary')=='true'):
        alert('ownership-unverified')
        return 'quarantined'
    state = candidate['DBInstanceStatus']
    if state == 'deleting':
        return 'deleting'
    if state in ('creating','backing-up','modifying'):
        return 'retry'
    if candidate['DeletionProtection']:
        alert('deletion-protected')
        return 'quarantined'
    # The IAM delete condition must independently require this run's resource tags.
    if claim and not claim():
        return 'retry-pending'
    rds.delete_db_instance(DBInstanceIdentifier=TARGET, SkipFinalSnapshot=True,
                           DeleteAutomatedBackups=True)
    return 'delete-requested'


def handler(event, context):
    # Ignore caller fields. The operator pins the run and start before any restore.
    run = os.environ['DRILL_ID']
    if not int(os.environ['DRILL_STARTED']):
        return 'unarmed'
    config = Config(region_name=REGION, connect_timeout=1, read_timeout=2,
                    retries={'mode':'standard','total_max_attempts':3})
    sns = boto3.client('sns',config=config)
    failed = []
    def alert(reason):
        data = json.dumps(dict(run=run, reason=reason, target=TARGET))
        print(data)
        try:
            sns.publish(TopicArn=TOPIC, Subject='CloudSentinel DR cleanup', Message=data)
        except Exception as exc:
            failed.append(exc)  # Never let a notification outage delay cleanup.
    try:
        dynamo = boto3.resource('dynamodb',config=config)
        def read(table,slot):
            return dynamo.Table('cloudsentinel-dev-recovery-'+table).get_item(
                Key=dict(incidentId=run,eventTimestamp=slot),ConsistentRead=True).get('Item',{})
        now = int(time.time())
        start = int(os.environ['DRILL_STARTED'])
        if now < start:
            return 'scheduled'
        stopped = False
        try:
            stopped = bool(read('controls','stop')) or bool(read('history','cleanup-request'))
        finally:
            if os.getenv('WRITER_GROUP'):
                try:
                    revoke(boto3.client('ec2',config=config),run,start,now,
                           dict(writer=os.environ['WRITER_GROUP'],replay=os.environ['REPLAY_GROUP']),stopped)
                except Exception as exc:
                    alert('access-revocation-error')
                    failed.append(exc)
        receipt = read('history','candidate-receipt')
        manifest = dict(run=run,started=start,resourceId=receipt.get('resourceId'))
        def claim():
            # A short conditional lease suppresses concurrent ticks and expires after a lost response.
            table = dynamo.Table('cloudsentinel-dev-recovery-history')
            try:
                table.put_item(Item=dict(incidentId='cleanup-'+run,eventTimestamp='lease',
                    retryAfter=now+120,expiresAt=now+86400),
                    ConditionExpression='attribute_not_exists(incidentId) OR retryAfter <= :now',
                    ExpressionAttributeValues={':now':now})
                return True
            except ClientError as error:
                if error.response['Error']['Code']!='ConditionalCheckFailedException':
                    raise
                return False
        result = check(boto3.client('rds',config=config),manifest,now,alert,stopped=stopped,claim=claim)
        print(json.dumps(dict(run=run,status=result)))
        if failed:
            raise failed[0]
        return result
    except Exception as exc:
        alert('cleanup-error-'+type(exc).__name__)
        raise


def temporary_rule(run, start, now, role, address):
    """Build a one-pod ingress request for an authorized operator, never grant from Lambda."""
    import ipaddress
    ip = ipaddress.IPv4Address(address)
    window = {'writer':900,'replay':5400}[role]
    if (not start or not start <= now < start+window or not re.fullmatch(r'csdr-[A-Za-z0-9_-]{1,75}',run)
            or ip not in ipaddress.ip_network('10.20.0.0/16')):
        raise ValueError('invalid client or window')
    expires = min(start+window,now+900)
    tags = dict(DrillId=run,Temporary='true',Client=role,ExpiresAt=str(expires))
    return dict(IpPermissions=[dict(IpProtocol='tcp',FromPort=5432,ToPort=5432,
                    IpRanges=[dict(CidrIp=str(ip)+'/32',Description=run+'-'+role)])],
                TagSpecifications=[dict(ResourceType='security-group-rule',
                    Tags=[dict(Key=k,Value=v) for k,v in tags.items()])])


def revoke(ec,run,start,now,groups,stopped):
    """Only revoke owned ingress by immutable rule ID. Re-read on each independent tick."""
    for role,group in groups.items():
        pages = ec.get_paginator('describe_security_group_rules').paginate(
            Filters=[dict(Name='group-id',Values=[group])])
        for page in pages:
            for rule in page['SecurityGroupRules']:
                tags = {t['Key']:t['Value'] for t in rule.get('Tags',[])}
                if (rule['IsEgress'] or rule['GroupId']!=group or tags.get('DrillId')!=run
                        or tags.get('Temporary')!='true' or tags.get('Client')!=role
                        or rule.get('Description')!=run+'-'+role):
                    continue
                deadline = min(int(tags.get('ExpiresAt','0')),start+(900 if role=='writer' else DUE))
                if stopped or now>=deadline:
                    ec.revoke_security_group_ingress(GroupId=group,SecurityGroupRuleIds=[rule['SecurityGroupRuleId']])
