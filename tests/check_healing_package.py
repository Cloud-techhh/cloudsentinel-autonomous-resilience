"""Run with a clean import path pointing only at the built assessment zip and dependencies."""
import os
import time
import boto3
from moto import mock_aws
from control_plane.recovery import assessment as a

assert ".zip/" in a.__file__
with mock_aws():
    os.environ["INBOX"]="cloudsentinel-dev-monitor-inbox"
    db=boto3.resource("dynamodb")
    table=db.create_table(TableName=os.environ["INBOX"],BillingMode="PAY_PER_REQUEST",
        KeySchema=[dict(AttributeName="id",KeyType="HASH")],
        AttributeDefinitions=[dict(AttributeName="id",AttributeType="S")])
    ssm=boto3.client("ssm")
    for name,value in (("audit","b"*40),("collector","a"*40)):
        ssm.put_parameter(Name="/cloudsentinel/dev/healing/"+name,Type="SecureString",Value=value)
    now=int(time.time())
    rows=[dict(at=now-i,uid="demo",generation=1,desired=2,pdb=True,endpoint=True,
               pods={"a":"ready","b":"crash"},cpu=None,memory=None) for i in (30,15,0)]
    event=dict(scope=a.SCOPE,samples=rows,signature=a.AuditHashChain("a"*40).sign(a.SCOPE,"observed","collector",rows,None))
    result=a.handler(event,None)
    assert result["report"]["kind"]=="CrashLoopBackOff" and result["report"]["advisoryOnly"]
    assert a.handler(event,None)=={"status":"duplicate"}
    assert table.scan()["Count"]==2
    print("Packaged Lambda passed with mocked SSM and DynamoDB. Signed advisory only. Duplicate rejected.")
