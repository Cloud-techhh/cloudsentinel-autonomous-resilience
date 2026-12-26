"""Isolated RDS restore preparation. No traffic changes, deletion, or failover permission."""
import os
import time
from datetime import datetime, timezone

import boto3
from botocore.config import Config

from control_plane.policy import evaluate_runbook
from .recovery import aws_history

SOURCE="cloudsentinel-dev-dr-postgres"
CANDIDATE=SOURCE+"-candidate"
BOOK="restore-data-snapshot"


def step(history, rds, event, now, *, admission=None):
    execution=event["execution"]
    prefix="arn:aws:states:ap-south-1:000000000000:execution:cloudsentinel-dev-dr:"
    if not execution.startswith(prefix):
        raise ValueError("foreign workflow")
    key="csdr-"+execution[len(prefix):]
    phase=event["phase"]
    def finish(status, **facts):
        data=dict(incidentId=key,status=status,**facts)
        history.record(dict(detail=dict(incidentId=key,workload=SOURCE,signal="data-loss"),
                            execution=execution,phase=phase,**{k:v for k,v in data.items() if k!="incidentId"}))
        if status not in ("pending","restoring"):
            history.put_once(key,"result",status=status,result=data)
        return data
    if phase=="open":
        claim=history.put_once(key,"claim",owner=execution,deadline=now+1800,
                               detail=dict(incidentId=key,workload=SOURCE,signal="data-loss"))
    else:
        claim=history.read(key,"claim")
    if claim.get("owner")!=execution:
        raise ValueError("claim mismatch")
    prior=history.read(key,"result")
    if prior:
        return prior["result"]
    if history.read(key,"stop"):
        return finish("stopped")
    if now>=claim["deadline"]:
        return finish("timeout")
    start = int(os.environ.get("DRILL_STARTED", "0"))
    if phase=="poll":
        receipt = history.read(key,"candidate-receipt")
        if not receipt or receipt.get("execution") != execution:
            return finish("manual-review")
        if not history.read(key,"restore-request"):
            raise ValueError("missing restore intent")
        db=rds.describe_db_instances(DBInstanceIdentifier=CANDIDATE)["DBInstances"][0]
        if db.get("DbiResourceId") != receipt["resourceId"]:
            return finish("unsafe-candidate")
        state=db["DBInstanceStatus"]
        if state=="available":
            if db["PubliclyAccessible"] or not db["StorageEncrypted"]:
                return finish("unsafe-candidate")
            intent = history.read(key, "restore-request")
            return finish("requires-integrity-review",candidate=CANDIDATE,verified=False,
                          ledger={k:intent[k] for k in ("stream","watermark") if k in intent})
        if state in ("failed","incompatible-restore","inaccessible-encryption-credentials"):
            return finish("failed")
        return finish("restoring",candidateState=state)
    if phase not in ("open","authorize"):
        raise ValueError("unknown phase")
    if os.environ.get("RESTORE_ENABLED")!="true":
        return finish("disabled")
    if key != os.environ.get("DRILL_ID") or not start or not start <= now < start+3600:
        return finish("unready", reason="outside-drill-window")
    approval=history.read(key,"approval")
    if not approval:
        return finish("pending")
    accepted=(approval.get("decision")=="approved" and approval.get("execution")==execution
              and approval.get("runbook")==BOOK and approval.get("approver") and approval.get("expires",0)>now)
    if not evaluate_runbook(BOOK,human_approved=bool(accepted)).allowed:
        return finish("denied")
    # Local review seam only. No runtime handler, environment flag or request can inject a verifier.
    drill = key.startswith("csdr-drill-")
    if admission is not None and not drill:
        return finish("denied",reason="wrong-drill")
    if drill:
        if admission is None:
            return finish("denied",reason="independent-admission-required")
        def verify(prior=None):
            source, = rds.describe_db_instances(DBInstanceIdentifier=SOURCE)["DBInstances"]
            backup,=rds.describe_db_instance_automated_backups(
                DBInstanceIdentifier=SOURCE)["DBInstanceAutomatedBackups"]
            if (backup["DBInstanceIdentifier"]!=SOURCE or backup["DbiResourceId"]!=source["DbiResourceId"]
                    or backup["Status"]!="active" or not backup["Encrypted"]):
                raise ValueError("unverified backup lineage")
            source=dict(source,EarliestRestorableTime=backup["RestoreWindow"]["EarliestTime"],
                        LatestRestorableTime=min(source["LatestRestorableTime"],backup["RestoreWindow"]["LatestTime"]))
            return admission.evaluate(history,execution,source,start,os.environ["SUBNET_GROUP"],
                                      os.environ["SECURITY_GROUP"],prior=prior)
        try:
            boundary=verify()
            point=datetime.fromisoformat(boundary["point"])
        except Exception:
            return finish("denied",reason="invalid-admission")
    else:
        if not os.environ.get("LEDGER"):
            return finish("unready", reason="ledger-not-configured")
        else:
            head = boto3.resource("dynamodb").Table(os.environ["LEDGER"]).get_item(
                Key={"stream": key, "slot": "HEAD"}, ConsistentRead=True).get("Item", {})
            if (head.get("sealed") is not True or head.get("pending") or head.get("ack", 0) < 1
                    or head.get("expiresAt", 0) <= now + 7200):
                return finish("unready", reason="ledger-not-sealed")
            boundary = dict(stream=key, watermark=int(head["ack"]))
        db=rds.describe_db_instances(DBInstanceIdentifier=SOURCE)["DBInstances"][0]
        point=db.get("LatestRestorableTime")
        if (not point or db["BackupRetentionPeriod"]<1 or not db["StorageEncrypted"]
                or db["DBInstanceIdentifier"]!=SOURCE or db["Engine"]!="postgres"
                or not 0<=now-point.timestamp()<=60):
            return finish("unready")
    # Conditional intent prevents reissuing an ambiguous restore on task redelivery.
    import uuid
    nonce=uuid.uuid4().hex
    boundary=dict(boundary,point=point.astimezone(timezone.utc).isoformat())
    intent=history.put_once(key,"restore-request",nonce=nonce,**boundary)
    if intent["nonce"]!=nonce:
        return finish("manual-review")
    if history.read(key,"stop") or time.time()>=approval["expires"]:
        return finish("stopped")
    if time.time() >= start+3600:
        return finish("stopped")
    tags=dict(Project="CloudSentinel",Temporary="true",DrillId=key,ExpiresAt=str(start+7200))
    if drill:
        try:
            saved=history.read(key,"restore-request")
            if saved.get("nonce")!=nonce or any(saved.get(k)!=v for k,v in boundary.items()):
                raise ValueError("intent mismatch")
            verify(boundary)
            # A second one-use claim blocks reissuance even if the intent is lost.
            dispatched=history.put_once(key,"dispatch",nonce=nonce,admitted_us=admission.clock(),
                                        witnessHash=boundary['witnessHash'],approvalHash=boundary['approvalHash'])
            if dispatched.get('nonce')!=nonce:
                return finish("manual-review")
            if history.read(key,"stop") or history.read(key,"cleanup-request") or admission.clock()>=boundary["deadlineUs"]:
                return finish("stopped")
        except Exception:
            return finish("denied",reason="admission-recheck-failed")
    response=rds.restore_db_instance_to_point_in_time(Tags=[dict(Key=k,Value=v) for k,v in tags.items()],SourceDBInstanceIdentifier=SOURCE,
        TargetDBInstanceIdentifier=CANDIDATE,RestoreTime=point,DBInstanceClass="db.t4g.micro",
        DBSubnetGroupName=os.environ["SUBNET_GROUP"],VpcSecurityGroupIds=[os.environ["SECURITY_GROUP"]],
        PubliclyAccessible=False,MultiAZ=False,StorageType="gp3",AutoMinorVersionUpgrade=True)
    candidate=response.get("DBInstance",{})
    resource=candidate.get("DbiResourceId")
    if (not resource or candidate.get("DBInstanceIdentifier") != CANDIDATE
            or candidate.get("DBInstanceArn") != "arn:aws:rds:ap-south-1:000000000000:db:"+CANDIDATE):
        return finish("manual-review")
    saved=history.put_once(key,"candidate-receipt",execution=execution,resourceId=resource,nonce=nonce)
    if saved.get("resourceId")!=resource or saved.get("nonce")!=nonce:
        return finish("manual-review")
    return finish("restoring",restoreTime=intent["point"])


def handler(event,context):
    rds=boto3.client("rds",region_name="ap-south-1",config=Config(retries={"total_max_attempts":1}))
    return step(aws_history(),rds,event,time.time())
