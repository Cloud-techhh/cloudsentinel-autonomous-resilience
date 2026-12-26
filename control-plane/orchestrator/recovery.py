"""EventBridge -> Step Functions worker. All timestamps are UTC epoch seconds."""
import json
import math
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from jsonschema import Draft202012Validator

from control_plane.policy import evaluate_runbook
from control_plane.scoring import RPOResult, calculate_rto, evaluate_rto, resilience_score
from .providers import KubernetesSimulation
from .recovery_verifier import verify_recovery

SCHEMA = Draft202012Validator(json.loads(Path(__file__).with_name("incident.schema.json").read_text()))
RUNBOOKS = {"pod-termination": "verify-replicas", "health-failure": "restart-workload",
            "data-loss": "restore-data-snapshot"}


class TransientError(Exception):
    """Only retry failures that are safe to replay."""


class History:
    """Conditional DynamoDB writes. Control records are written by a separate operator."""
    def __init__(self, table, claims=None, controls=None):
        self.table = table
        self.claims = claims or table
        self.controls = controls or table

    def storage(self, slot):
        if slot in ("approval", "stop"):
            return self.controls, 86400
        if slot in ("claim", "result"):
            return self.claims, 7*86400
        return self.table, 30*86400

    def read(self, key, slot):
        return self.storage(slot)[0].get_item(Key=dict(incidentId=key, eventTimestamp=slot),
                                   ConsistentRead=True).get("Item", {})

    def put_once(self, key, slot, **values):
        table, ttl = self.storage(slot)
        item = dict(incidentId=key, eventTimestamp=slot, expiresAt=int(time.time())+ttl, **values)
        try:
            table.put_item(Item=json.loads(json.dumps(item, allow_nan=False), parse_float=Decimal),
                                ConditionExpression="attribute_not_exists(incidentId)")
            return item
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            return self.read(key, slot)

    def record(self, state):
        key = state["detail"]["incidentId"]
        stamp = datetime.now(timezone.utc).isoformat()
        self.put_once(key, stamp, workload=state["detail"]["workload"], **state)


def measure(detail, sample):
    if not math.isfinite(sample["recoveredAt"]) or (
            detail["signal"] == "data-loss" and not math.isfinite(sample["checkpoint"])):
        raise ValueError("invalid evidence")
    if sample["recoveredAt"] < detail["detectedAt"] or sample["requests"] <= 0:
        raise ValueError("invalid recovery interval or missing probes")
    verified = verify_recovery({"runbookId": "kubernetes-pod-replacement-v1",
        "incident": {"replacementReady": sample["replacement"] is True,
                     "readyReplicaCount": sample["ready"]}})["verified"]
    if detail["signal"] == "data-loss":
        verified = verified and sample.get("dataVerified") is True
    if not verified or sample["endpoint"] is not True:
        return {"status": "failed", "verified": False}
    rto = calculate_rto(detail["failureAt"], sample["recoveredAt"])
    rpo = (RPOResult(0, calculate_rto(sample["checkpoint"], detail["failureAt"]))
           if detail["signal"] == "data-loss" else None)
    rpo_ok = rpo is None or rpo.passed()
    ok = evaluate_rto(rto, 60)
    failed, total = sample["failures"], sample["requests"]
    score = resilience_score(ok, rpo_ok if rpo else None, failed, total)
    return dict(status="passed" if ok and rpo_ok and not failed else "failed",
                verified=True, rtoSeconds=rto, targetRtoSeconds=60, rpoSeconds=rpo.actual_seconds if rpo else None,
                rpoStatus="simulated" if rpo else "N/A",
                requestFailures=failed, requests=total, availability=100*(1-failed/total),
                readyReplicaCount=sample["ready"], resilienceScore=score)


class Recovery:
    def __init__(self, history, providers, clock=time.time):
        self.history, self.providers, self.clock = history, providers, clock

    def step(self, phase, state, execution):
        if phase == "DetectIncident":
            SCHEMA.validate(state)
            d = state["detail"]
            if not all(math.isfinite(d[k]) for k in ("failureAt", "detectedAt")):
                raise ValueError("invalid time")
            delay = calculate_rto(d["failureAt"], d["detectedAt"])
            claim = self.history.put_once(d["incidentId"], "claim", owner=execution,
                                          deadline=self.clock()+120, detail=d)
            if claim["owner"] != execution or self.history.read(d["incidentId"], "result"):
                return {"status": "duplicate"}
            state = dict(detail=d, detectionSeconds=delay, deadline=float(claim["deadline"]),
                         runbook=RUNBOOKS[d["signal"]], status="detected")
        d = state["detail"]
        key = d["incidentId"]
        if self.history.read(key, "stop"):
            state.update(status="stopped")
        elif self.clock() >= state["deadline"]:
            state.update(status="timeout")
        elif phase in ("SelectRunbook", "ExecuteRecovery"):
            book = RUNBOOKS[d["signal"]]
            approval = self.history.read(key, "approval")
            approved = (approval.get("decision") == "approved" and approval.get("runbook") == book
                        and approval.get("execution") == execution and approval.get("approver")
                        and approval.get("expires", 0) > self.clock())
            policy = evaluate_runbook(book, human_approved=bool(approved))
            state.update(status="allowed" if policy.allowed else "pending", risk=policy.risk.value,
                         policyDecision=policy.reason)
            if (approval.get("decision") == "denied" and approval.get("execution") == execution
                    and approval.get("runbook") == book):
                state.update(status="denied")
            elif phase == "ExecuteRecovery" and policy.allowed:
                provider = self.providers.get(d["provider"])
                if not provider or (book != "verify-replicas" and d["provider"] != "kubernetes-simulation"):
                    state.update(status="unsupported")
                else:
                    state.update(status="observed", sample=provider.observe(d))
        elif phase == "VerifyHealth":
            if state["sample"].get("baselineReplay"):
                state["detectionSeconds"] = None
            state.update(measure(d, state["sample"]))
        elif phase == "RecordError":
            state.update(status="failed")
        elif phase not in ("DetectIncident", "StoreResult"):
            raise ValueError("unknown phase")
        if phase == "StoreResult":
            saved = self.history.put_once(key, "result", status=state["status"], result=state,
                                          correlationKey="#".join(d[k] for k in ("workload","provider","signal")),
                                          failureAt=d["failureAt"])
            state = json.loads(json.dumps(saved["result"], default=float))
        self.history.record(state)
        return state


def handler(event, context):
    detail = event["state"]["detail"]
    if detail["provider"] != "kubernetes-simulation":
        raise ValueError("synthetic incidents only")
    history = aws_history()
    worker = Recovery(history, {"kubernetes-simulation": KubernetesSimulation()})
    from botocore.exceptions import ClientError, ConnectionError, ReadTimeoutError
    try:
        if event["phase"] != "DetectIncident":
            claim = history.read(detail["incidentId"], "claim")
            normalized = json.loads(json.dumps(detail), parse_float=Decimal)
            if claim.get("owner") != event["execution"] or claim.get("detail") != normalized:
                raise ValueError("execution does not own incident")
        result = worker.step(event["phase"], event["state"], event["execution"])
        print(json.dumps({"phase":event["phase"], "status":result["status"],
                          "incidentId":detail["incidentId"]}))
        return result
    except (ConnectionError, ReadTimeoutError) as exc:
        raise TransientError(str(exc)) from exc
    except ClientError as exc:
        if exc.response["Error"]["Code"] in {"ProvisionedThroughputExceededException",
                                             "ThrottlingException", "InternalServerError"}:
            raise TransientError(str(exc)) from exc
        raise

def aws_history():
    import boto3
    db = boto3.resource("dynamodb")
    return History(*(db.Table(os.environ[name]) for name in ("HISTORY","CLAIMS","CONTROLS")))


def control(event, context):
    """HTTP API v2 IAM authorizer supplies the operator identity, never the body."""
    request = event.get("requestContext", {})
    actor = request.get("authorizer", {}).get("iam", {}).get("userArn")
    if actor != os.environ["OPERATOR"] or request.get("routeKey") != "POST /control":
        return {"statusCode": 403}
    try:
        body = json.loads(event["body"])
        if not isinstance(body, dict) or set(body) != {"incidentId","execution","decision"}:
            raise ValueError
        key, execution, decision = body["incidentId"], body["execution"], body["decision"]
        if not all(isinstance(x,str) and x for x in body.values()) or decision not in ("approved","denied","stop"):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return {"statusCode": 400}
    history = aws_history()
    claim = history.read(key, "claim")
    if (claim.get("owner") != execution or claim["deadline"] <= time.time()
            or history.read(key, "result") or history.read(key, "stop")):
        return {"statusCode": 409}
    slot = "stop" if decision == "stop" else "approval"
    saved = history.put_once(key, slot, execution=execution, approver=actor,
                             runbook=RUNBOOKS[claim["detail"]["signal"]], decision=decision,
                             expires=float(claim["deadline"]), issuedAt=int(time.time()))
    return {"statusCode": 200 if saved["decision"] == decision and saved["execution"] == execution else 409}
