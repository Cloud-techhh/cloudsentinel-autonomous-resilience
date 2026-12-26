"""Dashboard telemetry only. No assessment admission, signing or recovery routes."""
import hashlib
import json
import math
from decimal import Decimal

from boto3.dynamodb.conditions import Key

from .discovery import ACCOUNT,CLUSTER,REGION

KINDS=("live","synthetic","simulated")
DOMAIN=f"telemetry/v1/{ACCOUNT}/{REGION}/{CLUSTER}/"
VERSION="cloudsentinel.telemetry.v1"


def wire(value):
    return json.loads(json.dumps(value,allow_nan=False,default=lambda n: int(n) if isinstance(n,Decimal)
                                  and n==int(n) else float(n)))


def partition(kind):
    if kind not in KINDS:
        raise ValueError("explicit evidence type required")
    return DOMAIN+kind


def token(fields):
    return hashlib.sha256(json.dumps(fields,sort_keys=True,allow_nan=False).encode()).hexdigest()[:32]


def normalize(resource, metric, source, observed, value, state, *, kind, sampled=None, impact=None):
    """Only trusted collection code sets provenance. Unavailable observations cannot clear incidents."""
    partition(kind)
    if source not in ("cloudwatch","eks-asg","prometheus-local"):
        raise ValueError("unknown source")
    if not resource or not metric or type(observed) is not int or observed<=0:
        raise ValueError("missing identity or time")
    if state not in ("healthy","warning","critical","unknown","hold"):
        raise ValueError("unknown state")
    if value is not None and (type(value) not in (float,int) or not math.isfinite(value) or not 0<=value<=100):
        raise ValueError("invalid percentage")
    if state!="unknown" and (value is None or type(sampled) is not int or not 0<sampled<=observed):
        raise ValueError("missing measurement")
    if sampled is not None and (type(sampled) is not int or not 0<sampled<=observed):
        raise ValueError("invalid measurement time")
    if sampled is not None and observed-sampled>(90 if source=="prometheus-local" else 450):
        value,state=None,"unknown"
    return dict(schemaVersion=VERSION,evidenceType=kind,source=source,
                environment="local" if source=="prometheus-local" else CLUSTER,
                resource=resource,metric=metric,observedAt=observed,sampledAt=sampled,
                value=value,unit="percent",health=state,impactWaves=impact or [],
                assessmentSigned=False,advisoryOnly=True)


def series(record):
    return token([record[k] for k in ("evidenceType","environment","source","resource","metric")])


def transition(previous, reading):
    """Keep a stable incident ID until positive recovery, even across missing samples."""
    now=reading["observedAt"]
    if previous and (series(previous)!=series(reading) or reading["evidenceType"]!=previous["evidenceType"]):
        raise ValueError("series mismatch")
    if previous and previous["observedAt"]>=now:
        return None,None
    prior=previous or {}
    active=prior.get("status")=="open"
    state=reading["health"]
    change=None
    status="open" if active else "idle"
    incident=prior.get("incidentId") if active else None
    opened=prior.get("openedAt") if active else None
    severity=prior.get("severity") if active else None
    if state in ("warning","critical"):
        if not active:
            status,change,opened="open","opened",now
            incident="telemetry-"+token([series(reading),opened])
        elif severity!=state:
            change="severity-changed"
        severity=state
    elif state=="healthy" and active:
        change,status="resolved","resolved"
    row=dict(reading,status=status,incidentId=incident,openedAt=opened,severity=severity,
             resolvedAt=now if change=="resolved" else None)
    return row,dict(row,transition=change) if change else None


class Journal:
    """DynamoDB Table resource. Conditional state and transition are one atomic write."""
    def __init__(self, table, kind):
        self.table=table
        self.pk=partition(kind)

    def record(self, reading):
        if partition(reading["evidenceType"])!=self.pk:
            raise ValueError("evidence mismatch")
        sk="state/"+series(reading)
        for _ in range(3):
            item=self.table.get_item(Key=dict(pk=self.pk,sk=sk),ConsistentRead=True).get("Item")
            old=wire(item["data"]) if item else None
            row,event=transition(old,reading)
            if row is None:
                return "duplicate"
            def put(key,data,**kwargs):
                fields=dict(pk=self.pk,sk=key,data=data)
                if key.startswith("event/"):
                    fields["expiresAt"]=reading["observedAt"]+90*86400
                elif data["status"]!="open":
                    fields["expiresAt"]=reading["observedAt"]+14*86400
                return {"Put":dict(TableName=self.table.name,
                                   Item=json.loads(json.dumps(fields,allow_nan=False),parse_float=Decimal),
                                   **kwargs)}
            cas=dict(ConditionExpression="attribute_not_exists(pk)")
            if old:
                cas=dict(ConditionExpression="#d.observedAt = :old",ExpressionAttributeNames={"#d":"data"},
                         ExpressionAttributeValues={":old":old["observedAt"]})
            ops=[put(sk,row,**cas)]
            if event:
                key="event/%012d/%s"%(event["observedAt"],event["incidentId"])
                ops.append(put(key,event,ConditionExpression="attribute_not_exists(pk)"))
            try:
                self.table.meta.client.transact_write_items(TransactItems=ops)
                return event["transition"] if event else "observed"
            except self.table.meta.client.exceptions.TransactionCanceledException as exc:
                if not any(r.get("Code") in ("ConditionalCheckFailed","TransactionConflict")
                           for r in exc.response.get("CancellationReasons",[])):
                    raise
        raise RuntimeError("telemetry contention")

    def page(self, view, now, cursor=None, limit=50):
        if view not in ("state","event") or not 1<=limit<=100:
            raise ValueError("invalid dashboard query")
        if cursor and not cursor.startswith(view+"/"):
            raise ValueError("wrong cursor")
        kwargs=dict(KeyConditionExpression=Key("pk").eq(self.pk)&Key("sk").begins_with(view+"/"),
                    ConsistentRead=True,ScanIndexForward=False,Limit=limit)
        if cursor:
            kwargs["ExclusiveStartKey"]=dict(pk=self.pk,sk=cursor)
        page=self.table.query(**kwargs)
        rows=[wire(i["data"]) for i in page["Items"] if i.get("expiresAt",now+1)>now]
        if view=="state":
            for row in rows:
                if now-row["observedAt"]>600:
                    row.update(health="unknown",value=None)
        return dict(schemaVersion=VERSION,asOf=now,view=view,rows=rows,
                    nextCursor=page.get("LastEvaluatedKey",{}).get("sk"))
