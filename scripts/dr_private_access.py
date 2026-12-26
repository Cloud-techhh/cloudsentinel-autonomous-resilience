"""Operator-only scoped access for a separately approved drill. No CLI or automatic execution."""
from contextlib import contextmanager
import time
from control_plane.recovery.dr_watchdog import temporary_rule, ACCOUNT, REGION, TARGET


@contextmanager
def private_window(session, role, pod, route_ip):
    if session.region_name != REGION or session.client('sts').get_caller_identity()['Account']!=ACCOUNT:
        raise ValueError('wrong account or region')
    cfg=session.client('lambda').get_function_configuration(FunctionName='cloudsentinel-dev-dr-watch')
    env=cfg['Environment']['Variables']
    run,start=env['DRILL_ID'],int(env['DRILL_STARTED'])
    events=session.client('events')
    if (cfg['State']!='Active' or not start or role not in ('writer','replay')
            or events.describe_rule(Name=cfg['FunctionName'])['State']!='ENABLED'
            or cfg['FunctionArn'] not in [t['Arn'] for t in events.list_targets_by_rule(Rule=cfg['FunctionName'])['Targets']]):
        raise ValueError('watchdog not armed')
    group=env[role.upper()+'_GROUP']
    spec=pod['spec']
    if (pod['metadata']['namespace']!='cloudsentinel-dr' or pod['metadata']['name']!='csdr-'+role
            or spec['serviceAccountName']!='csdr-'+role or spec.get('hostNetwork')
            or pod['status']['podIP']!=route_ip or pod['status']['phase']!='Running'
            or not 0<spec['activeDeadlineSeconds']<=840):
        raise ValueError('unverified private client')
    identifier=TARGET if role=='replay' else 'cloudsentinel-dev-dr-postgres'
    db,=session.client('rds').describe_db_instances(DBInstanceIdentifier=identifier)['DBInstances']
    if (db['DBInstanceIdentifier']!=identifier or db['PubliclyAccessible'] or not db['StorageEncrypted']
            or db['DBInstanceStatus']!='available' or [g['VpcSecurityGroupId'] for g in db['VpcSecurityGroups']]!=[group]):
        raise ValueError('wrong database boundary')
    ddb=session.resource('dynamodb')
    def read(table,slot):
        return ddb.Table('cloudsentinel-dev-recovery-'+table).get_item(
            Key=dict(incidentId=run,eventTimestamp=slot),ConsistentRead=True).get('Item',{})
    if read('controls','stop') or read('history','cleanup-request'):
        raise ValueError('cleanup in progress')
    if role=='replay' and read('history','candidate-receipt').get('resourceId')!=db['DbiResourceId']:
        raise ValueError('unregistered candidate')
    ec=session.client('ec2')
    sg,=ec.describe_security_groups(GroupIds=[group])['SecurityGroups']
    if sg['IpPermissions'] or sg['VpcId']!='vpc-00000000000000006':
        raise ValueError('group not isolated')
    now=int(time.time())
    opts=temporary_rule(run,start,now,role,route_ip)
    expiry=int(opts['TagSpecifications'][0]['Tags'][-1]['Value'])
    if now+spec['activeDeadlineSeconds']>expiry:
        raise ValueError('pod may outlive access')
    rule,=ec.authorize_security_group_ingress(GroupId=group,**opts)['SecurityGroupRules']
    try:
        yield dict(host=db['Endpoint']['Address'],sslmode='verify-full',deadline=expiry)
    finally:
        ec.revoke_security_group_ingress(GroupId=group,SecurityGroupRuleIds=[rule['SecurityGroupRuleId']])
