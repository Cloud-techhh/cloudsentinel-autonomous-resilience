"""Local contract for a future Step Functions task. Deliberately absent from Lambda packages."""
import hmac
import json
import time
import uuid

from control_plane.audit import AuditHashChain
from control_plane.recovery.assessment import PREFIX, SCOPE, check, digest
from control_plane.recovery.healing import Approval, Healer

LOCK = {"incidentId":"heal-workload-v1","eventTimestamp":"lease"}


def current(inbox, key):
    check(len(key)>=32)
    head=inbox.get_item(Key={"id":PREFIX+"head"},ConsistentRead=True)["Item"]
    report=json.loads(head["body"])
    expected=AuditHashChain(key).sign(SCOPE,"assessment","observer",report,head["previous"])
    check(hmac.compare_digest(expected,head["signature"]) and report["scope"]==SCOPE)
    check(0<=time.time()-report["observed"]<=30)
    return report


def propose(history, inbox, key, execution, *, rollback=None):
    report=current(inbox,key)
    action,target=report["action"],report["target"]
    check(action in ("restart-workload","scale-up","recover-replicas"))
    if rollback is not None:
        check(action=="restart-workload")
        action,target="rollback-image",report["uid"]
    spec=dict(scope=SCOPE,uid=report["uid"],generation=str(report["generation"]),action=action,
              target=target,image=rollback,evidence=report["evidence"])
    incident=report["incidentId"]
    claim=history.put_once(incident,"claim",owner=execution,spec=spec,
                           deadline=report["observed"]+120)
    check(claim["owner"]==execution and claim["spec"]==spec)
    return incident,digest(spec)


def review(history, request, reviewer):
    """Reuse the IAM authorizer contract. No route is registered."""
    ctx=request["requestContext"]
    actor=ctx["authorizer"]["iam"]["userArn"]
    check(actor==reviewer and bool(actor) and ctx["routeKey"]=="POST /healing/control")
    data=json.loads(request["body"])
    check(set(data)=={"incidentId","execution","binding","decision"})
    incident=data["incidentId"]
    check(incident.startswith("heal-") and data["decision"] in ("approved","stop","denied"))
    claim=history.read(incident,"claim")
    check(claim["owner"]==data["execution"] and claim["spec"]["scope"]==SCOPE)
    check(data["binding"]==digest(claim["spec"]))
    slot="stop" if data["decision"]=="stop" else "approval"
    if slot=="approval":
        check(time.time()<claim["deadline"] and not history.read(incident,"stop"))
    nonce=uuid.uuid4().hex
    saved=history.put_once(incident,slot,execution=claim["owner"],decision=data["decision"],
                           binding=data["binding"],approver=actor,expires=int(claim["deadline"]),nonce=nonce)
    check(saved["nonce"]==nonce)


def execute(history,inbox,key,execution,incident,reviewer,client,path,*,known_good=None):
    """Injected local runner only. An unresolved dispatch leaves its resource lock held."""
    claim=history.read(incident,"claim")
    spec=claim["spec"]
    check(claim["owner"]==execution and spec["scope"]==SCOPE)
    if history.read(incident,"dispatch"):
        return "duplicate"
    table=history.claims
    token=uuid.uuid4().hex

    def stopped():
        return bool(history.read(incident,"stop") or history.read("heal-workload-v1","stop"))

    def approval(_):
        a=history.read(incident,"approval")
        check(a.get("approver")==reviewer and reviewer and a["decision"]=="approved")
        check(a["execution"]==execution and a["binding"]==digest(spec))
        check(time.time()<a["expires"]==claim["deadline"])
        check(not stopped())
        return Approval(incident,spec["action"],spec["target"],reviewer,float(a["expires"]),
                        int(spec["generation"]),spec["image"])

    def fresh():
        r=current(inbox,key)
        check(r["incidentId"]==incident and r["evidence"]==spec["evidence"])
        check(r["uid"]==spec["uid"] and r["generation"]==int(spec["generation"]))
        approval(incident)

    fresh()
    try:
        row=table.update_item(Key=LOCK,UpdateExpression="SET holder=:t",
            ConditionExpression="attribute_not_exists(holder) AND (attribute_not_exists(blockedUntil) OR blockedUntil<=:n)",
            ExpressionAttributeValues={":t":token,":n":int(time.time())},ReturnValues="ALL_NEW")["Attributes"]
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return "busy-or-open"
    def release(failures):
        table.update_item(Key=LOCK,ConditionExpression="holder=:t",
            UpdateExpression="SET failures=:f, blockedUntil=:u REMOVE holder",
            ExpressionAttributeValues={":f":failures,":u":int(time.time())+300 if failures>=2 else 0,":t":token})
    failures=int(row.get("failures",0))
    try:
        fresh()
    except Exception:
        release(failures)
        raise
    intent=history.put_once(incident,"dispatch",owner=execution,binding=digest(spec),nonce=token)
    if intent["nonce"]!=token:
        release(failures)
        return "duplicate"
    runner=Healer(client,path,approval,stopped,secret=key,known_good=known_good)
    status=runner.execute(incident,spec["action"],binding=spec)
    events=runner.store.list_audit(incident)
    check(events and runner.audit.verify_chain(events))
    saved=history.put_once(incident,"healing-audit",chain=json.dumps(events),nonce=token)
    check(saved["nonce"]==token)
    history.put_once(incident,"result",status=status,signature=events[-1]["signature"])
    release(0 if status=="passed" else failures+int(status in ("failed","rolled-back")))
    return status
