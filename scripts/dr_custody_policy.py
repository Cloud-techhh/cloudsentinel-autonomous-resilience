"""Offline deny-only DynamoDB policy fragments for independent IAM review. No API calls."""
import re
from control_plane.recovery.dr_admission import ACCOUNT, RUN, REGION, partition, check


def boundaries(custodian_broker, reviewer_broker):
    base=f'arn:aws:dynamodb:{REGION}:{ACCOUNT}:table/cloudsentinel-dev-'
    writer=f'arn:aws:iam::{ACCOUNT}:role/cloudsentinel-dev-dr-client-writer'
    brokers=dict(custodian=custodian_broker,reviewer=reviewer_broker)
    check(len({writer,*brokers.values()})==3 and all(re.fullmatch(
        f'arn:aws:iam::{ACCOUNT}:role/cloudsentinel-dev-dr-[a-z0-9-]+',v) for v in brokers.values()))

    def restrictions(table,key,principal,expiry):
        def deny(actions,condition):
            return dict(Effect='Deny',Principal='*',Action=['dynamodb:'+a for a in actions],
                        Resource=base+table,Condition={'ForAnyValue:StringEquals':{'dynamodb:LeadingKeys':[key]},
                                                       **condition})
        return [
            deny(['DeleteItem','UpdateItem','BatchWriteItem','PartiQLDelete','PartiQLUpdate','PartiQLInsert'],{}),
            deny(['PutItem'],{'ArnNotEquals':{'aws:PrincipalArn':principal}}),
            deny(['PutItem'],{'DateLessThan':{'aws:CurrentTime':'2026-12-26T10:00:00Z'}}),
            deny(['PutItem'],{'DateGreaterThanEquals':{'aws:CurrentTime':expiry}}),
        ]
    policies={'ledger':restrictions('dr-ledger',RUN,writer,'2026-12-26T10:15:00Z'),'controls':[]}
    for role,arn in brokers.items():
        policies['controls'].extend(restrictions('recovery-controls',partition(role),arn,'2026-12-26T10:30:00Z'))
    return {name:dict(Version='2012-10-17',Statement=statements) for name,statements in policies.items()}


def archive(directory,capture):
    """Custodian-only local spool. Requires a separately controlled private directory."""
    import os
    from control_plane.recovery.dr_admission import canonical,digest
    name=digest(capture)
    fd=os.open(directory,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        check(os.fstat(fd).st_mode & 0o077 == 0 and os.fstat(fd).st_uid==os.geteuid())
        with os.fdopen(os.open(name,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,
                               0o400,dir_fd=fd),'wb') as out:
            out.write(canonical(capture))
            out.flush()
            os.fsync(out.fileno())
        os.fsync(fd)
    finally:
        os.close(fd)
    return name


def retrieve(directory,name):
    """Use only a signed capture hash. Fail on partial or substituted bytes."""
    import os,json,stat
    from control_plane.recovery.dr_admission import canonical,digest
    check(re.fullmatch('[0-9a-f]{64}',name))
    fd=os.open(directory,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        check(os.fstat(fd).st_mode & 0o077 == 0 and os.fstat(fd).st_uid==os.geteuid())
        with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),'rb') as src:
            info=os.fstat(src.fileno())
            check(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and
                  info.st_nlink==1 and stat.S_IMODE(info.st_mode)==0o400 and info.st_size<=1048576)
            data=src.read(1048577)
            capture=json.loads(data)
            check(canonical(capture)==data and digest(capture)==name)
            return capture
    finally:
        os.close(fd)
