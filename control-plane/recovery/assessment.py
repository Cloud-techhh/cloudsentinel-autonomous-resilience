"""Signed, observation-only bridge. No EKS credentials or recovery dispatch."""
import hashlib
import hmac
import json
import os
import re
import time

from control_plane.audit import AuditHashChain
from control_plane.telemetry.dependencies import Graph
from control_plane.telemetry.discovery import APP, CLUSTER
from control_plane.telemetry.prediction import predict

NS = "cloudsentinel-heal-test"
SCOPE = f"{CLUSTER}/{NS}/{APP}"
PREFIX = "heal/v1/"


def check(ok):
    if not ok:
        raise ValueError("invalid workload evidence")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def pod_status(status):
    ready = any(c.get("type") == "Ready" and c.get("status") == "True"
                for c in status.get("conditions", []))
    crash = any(c.get("state", {}).get("waiting", {}).get("reason") == "CrashLoopBackOff"
                for c in status.get("containerStatuses", []) + status.get("initContainerStatuses", []))
    return "crash" if crash else "ready" if ready else "unready"


def classify(samples, now):
    """Three consistent 15-second observations. Metrics are percentages of limits."""
    check(isinstance(samples, list) and 3 <= len(samples) <= 12)
    last = samples[-1]
    check(0 <= now - last["at"] <= 30)
    for index, row in enumerate(samples):
        check(set(row) == {"at","uid","generation","desired","pods","cpu","memory","endpoint","pdb"})
        check(type(row["at"]) is int and (not index or 12 <= row["at"]-samples[index-1]["at"] <= 18))
        check(type(row["generation"]) is int and row["generation"] > 0)
        check(type(row["desired"]) is int and 0 <= row["desired"] <= 3)
        check(type(row["endpoint"]) is bool and type(row["pdb"]) is bool)
        check(isinstance(row["pods"], dict) and len(row["pods"]) <= 4)
        check(all(re.fullmatch("[a-zA-Z0-9-]{1,64}", k) for k in [row["uid"], *row["pods"]]))
        check(all(v in ("ready","unready","crash") for v in row["pods"].values()))
        check(all(row[k] is None or type(row[k]) in (float,int) and 0 <= row[k] <= 100
                  for k in ("cpu","memory")))
        check(all(row[k] == last[k] for k in ("uid","generation","desired")))
    recent = samples[-3:]
    pods = last["pods"]
    desired = last["desired"]
    failed = [k for k,v in pods.items() if v != "ready"]
    stable = all(r["pods"] == pods for r in recent)
    safe = stable and all(r["endpoint"] and r["pdb"] for r in recent)
    graph = Graph()
    for uid in pods:
        graph.link("deployment:"+APP, "pod:"+uid, "controller UID via ReplicaSet", group="replicas")
    impact = graph.impact(*["pod:"+k for k in failed]) if failed else []
    saturation = [k for k in ("cpu","memory") if all(r[k] is not None and r[k]>=90 for r in recent)]
    forecasts = {k:predict([(r["at"],r[k]) for r in samples],now,15)["state"] for k in ("cpu","memory")}
    action = target = None
    if not stable:
        kind = "transition"
    elif failed:
        kind = "CrashLoopBackOff" if "crash" in pods.values() else "ReadinessFailed"
        if safe and not impact and desired == len(pods) == 2 and len(failed) == 1:
            action,target = "restart-workload",failed[0]
    elif desired != len(pods) or desired < 2:
        kind = "ReplicaDeficit" if len(pods) < max(2,desired) else "ReplicaDrift"
        if safe and desired == len(pods) == 1:
            action,target = "recover-replicas",last["uid"]
    elif not safe:
        kind = "UnsafeHealth"
    elif saturation:
        kind = "Saturation"
        if desired == 2:
            action,target = "scale-up",last["uid"]
    else:
        kind = "Healthy"
    return dict(kind=kind, action=action, target=target, impact=impact, saturation=saturation,
                forecasts=forecasts, scope=SCOPE, uid=last["uid"], generation=last["generation"],
                observed=last["at"], evidence=digest(samples), advisoryOnly=True)


def assess(event, now, collector, signing, table):
    check(len(collector)>=32 and len(signing)>=32 and collector!=signing)
    check(set(event)=={"scope","samples","signature"} and event["scope"]==SCOPE)
    expected=AuditHashChain(collector).sign(SCOPE,"observed","collector",event["samples"],None)
    check(hmac.compare_digest(event["signature"],expected))
    result=classify(event["samples"], now)
    episode=digest([SCOPE,result["uid"],result["generation"],result["kind"],result["target"]])
    key=PREFIX+"head"
    prior=table.get_item(Key={"id":key},ConsistentRead=True).get("Item")
    audit=AuditHashChain(signing)
    previous=None
    if prior:
        previous=prior["signature"]
        old=json.loads(prior["body"])
        check(hmac.compare_digest(previous,audit.sign(SCOPE,"assessment","observer",old,prior["previous"])))
        if result["observed"]<=old["observed"]:
            return {"status":"duplicate"}
        if episode==old["episode"] and result["observed"]-old["opened"]<300:
            result["opened"]=old["opened"]
    result.setdefault("opened",result["observed"])
    result["episode"]=episode
    result["incidentId"]="heal-"+digest([episode,result["opened"]])[:32]
    sig=audit.sign(SCOPE,"assessment","observer",result,previous)
    item=dict(id=key,body=json.dumps(result,sort_keys=True),signature=sig,previous=previous,expiresAt=now+14*86400)
    # One atomic head CAS and immutable-by-protocol evidence append. No actuator in this role.
    def put(data, condition, **kw):
        return {"Put":dict(TableName=table.name,Item=data,ConditionExpression=condition,**kw)}
    archive=dict(item,id=PREFIX+"audit/"+sig)
    cas=put(item,"signature = :prev",ExpressionAttributeValues={":prev":previous}) if prior else put(item,"attribute_not_exists(id)")
    try:
        table.meta.client.transact_write_items(TransactItems=[cas,put(archive,"attribute_not_exists(id)")])
    except table.meta.client.exceptions.TransactionCanceledException as exc:
        if any(r.get("Code")=="ConditionalCheckFailed" for r in exc.response.get("CancellationReasons",[])):
            return {"status":"contended"}
        raise
    status="suppressed" if result["opened"]!=result["observed"] else "assessed"
    return dict(status=status,report=result,signature=sig,previous=previous)


def handler(event, context):
    import boto3
    ssm=boto3.client("ssm")
    def key(name):
        param=ssm.get_parameter(Name="/cloudsentinel/dev/healing/"+name,WithDecryption=True)["Parameter"]
        check(param["Type"]=="SecureString")
        return param["Value"]
    return assess(event,int(time.time()),key("collector"),key("audit"),
                  boto3.resource("dynamodb").Table(os.environ["INBOX"]))
