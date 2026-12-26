"""Advisory-only scheduled CloudWatch collection and independent alert inbox."""
import hashlib
import json
import os
import time
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import BotoCoreError, ClientError

from .dependencies import Graph
from .discovery import CLUSTER, APP
from .incidents import Journal, normalize
from .prediction import cloudwatch,predict,risk,prometheus
from .warnings import publish


def encode(data):
    return json.loads(json.dumps(data,allow_nan=False),parse_float=Decimal)


def read_cloud(session, now):
    """Read only the named node group and its workers. No event-provided dimensions."""
    group=session.client("eks").describe_nodegroup(clusterName=CLUSTER,
        nodegroupName=CLUSTER+"-workers")["nodegroup"]
    names=[x["name"] for x in group["resources"]["autoScalingGroups"]]
    if not names:
        raise ValueError("missing dev autoscaling group")
    graph=Graph()
    capacity=graph.node("capacity:"+CLUSTER,boundary=True)
    instances=[]
    found=set()
    for item in session.client("autoscaling").describe_auto_scaling_groups(AutoScalingGroupNames=names)["AutoScalingGroups"]:
        if item["AutoScalingGroupName"] not in names:
            continue
        found.add(item["AutoScalingGroupName"])
        for i in item["Instances"]:
            if i["LifecycleState"]!="InService" or i["HealthStatus"]!="Healthy":
                continue
            instance=i["InstanceId"]
            instances.append(instance)
            ref="autoscaling:DescribeAutoScalingGroups/"+item["AutoScalingGroupName"]+"/"+instance
            graph.link(capacity,instance,ref,group="workers")
            zone=graph.node("az:"+i["AvailabilityZone"],singleton="Single availability zone")
            graph.link(instance,zone,ref+"/AvailabilityZone")
    if len(instances)==1:
        graph.node(instances[0],singleton="Only one healthy in-service worker")
    if not instances:
        graph.gaps.append("No healthy in-service workers")
    desired=group.get("scalingConfig",{}).get("desiredSize")
    active=group.get("status")
    pct=None
    health="unknown"
    if found==set(names) and desired and active:
        pct=min(100,len(instances)*100/desired)
        health=("critical" if not instances or active in ("DEGRADED","CREATE_FAILED") else
                "warning" if pct<100 else "healthy" if active=="ACTIVE" else "hold")
    readings=[normalize(CLUSTER+"-workers","HealthyCapacity","eks-asg",now,pct,health,
                        kind="live",sampled=now,impact=[])]
    cw=session.client("cloudwatch")
    risks=[]
    for instance in sorted(set(instances)):
        def load(metric):
            try:
                return cloudwatch(cw,"AWS/EC2",metric,{"InstanceId":instance},now-7200,now)
            except (BotoCoreError,ClientError,ValueError,KeyError) as error:
                graph.gaps.append(metric+": "+type(error).__name__)
                return []
        samples=load("CPUUtilization")
        obs=predict(samples,now,300)
        # Recovery simulation outcomes are never evidence of a live failure.
        r=risk(graph,instance,obs,[])
        risks.append(dict(r,metric="CPUUtilization"))
        state={"warning":"warning","saturated":"critical","unknown":"unknown",
               "normal":"healthy" if obs.get("clear") else "hold"}[obs["state"]]
        readings.append(normalize(instance,"CPUUtilization","cloudwatch",now,obs.get("current"),state,
                        kind="live",sampled=obs.get("observedAt"),impact=r["impactWaves"]))
        readings.append(availability(instance,"StatusCheckFailed","cloudwatch",load("StatusCheckFailed"),
                                     now,300,100,r["impactWaves"]))
    return dict(observed=now,graph=vars(graph),risks=risks,readings=readings,evidenceType="live")


def availability(node,metric,source,samples,now,step,multiplier,impact):
    points=[(t,v*multiplier) for t,v in samples if t<=now][-2:]
    state="unknown"
    if (len(points)==2 and points[1][0]-points[0][0]==step and
            all(0<=v<=100 for _,v in points)):
        state="critical" if min(v for _,v in points)>0 else "healthy" if max(v for _,v in points)==0 else "hold"
    return normalize(node,metric,source,now,points[-1][1] if state!="unknown" else None,state,
                     kind="live",sampled=points[-1][0] if points else None,impact=impact)


def local_scrape(now):
    # Loopback is local monitoring only. Never attribute these probes to EKS.
    try:
        points=prometheus('100 * (1 - min(up{job="cloudsentinel-test-workload"}))',now-1800,now)
    except (ValueError,OSError,KeyError):
        points=[]
    return availability("local:"+APP,"ScrapeUnavailable","prometheus-local",points,now,60,1,[])


def collect(event, context):
    now=int(time.time())//300*300
    snapshot=read_cloud(boto3,now)
    db=boto3.resource("dynamodb")
    snapshots=db.Table(os.environ["SNAPSHOTS"])
    risks=snapshot["risks"]
    if os.environ.get("TELEMETRY_HISTORY"):
        journal=Journal(db.Table(os.environ["TELEMETRY_HISTORY"]),"live")
        for reading in snapshot["readings"]:
            journal.record(reading)
    snapshots.put_item(Item=encode(dict(id="snapshot-"+str(now),**snapshot,expiresAt=now+14*86400)))
    for r in risks:
        obs=r["observation"]
        if obs["state"]=="unknown" or (obs["state"]=="normal" and not obs["clear"]):
            continue
        key=hashlib.sha256(f"{r['node']}:{now}".encode()).hexdigest()[:24]
        publish(boto3.client("events"),dict(incidentId="warning-"+key,observed=now,risk=r,evidenceType="live",
            status="clear" if obs["state"]=="normal" else "warning"))
    return {"observed":now,"workers":len(risks)}


def receive(event,context):
    if event.get("source")!="cloudsentinel.dev" or event.get("detail-type")!="CloudSentinel Early Warning v1":
        raise ValueError("unexpected route")
    d=event["detail"]
    r=d["risk"]
    now=int(time.time())
    observed=d["observed"]
    if not now-1800<=observed<=now+30 or d["status"] not in ("warning","clear"):
        raise ValueError("stale or malformed warning")
    table=boto3.resource("dynamodb").Table(os.environ["INBOX"])
    key="episode/"+r["node"]+"/"+r["metric"]
    previous=table.get_item(Key={"id":key},ConsistentRead=True).get("Item",{})
    if previous.get("observed",-1)>=observed:
        return "duplicate"
    clear=d["status"]=="clear"
    if clear and not r["observation"].get("clear"):
        raise ValueError("invalid clear")
    until=previous.get("until",0)
    emit=not clear and not previous.get("active") and observed>=until
    row=dict(id=key,observed=observed,expiresAt=now+14*86400,
             active=not clear and (emit or bool(previous.get("active"))),
             until=observed+1800 if emit else int(until))
    if emit:
        row["lastAlert"]=encode(d)
    elif "lastAlert" in previous:
        row["lastAlert"]=previous["lastAlert"]
    condition=Attr("observed").eq(previous["observed"]) if previous else Attr("id").not_exists()
    table.put_item(Item=row,ConditionExpression=condition)
    return "alert" if emit else "cleared" if clear else "suppressed"
