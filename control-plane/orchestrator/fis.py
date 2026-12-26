"""One operator-approved dev run. Invoke from project root with python -m control_plane.orchestrator.fis."""
import argparse
import json
import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from control_plane.policy.advanced import evaluate_concurrency
from control_plane.scoring.score import resilience_score
from .recovery_verifier import verify_recovery

ACCOUNT = "000000000000"
REGION = "ap-south-1"
CLUSTER = "cloudsentinel-dev"
ROLE = CLUSTER + "-fis"
APP = "cloudsentinel-test-workload"
LABEL = "app.kubernetes.io/name=" + APP
ALARM = f"arn:aws:cloudwatch:{REGION}:{ACCOUNT}:alarm:{ROLE}"
CONTEXT = f"arn:aws:eks:{REGION}:{ACCOUNT}:cluster/{CLUSTER}"
DESIGN = Path("fis/pod-termination-experiment.json")


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def call(*args):
    return json.loads(subprocess.check_output(args, timeout=8, text=True) or "{}")


def aws(*args):
    return call("aws", "--profile", "cloudsentinel-admin", "--region", REGION,
                "--output", "json", *args)


def kube(*args):
    return call("kubectl", "--context", CONTEXT, "-n", "cloudsentinel-test", "get", *args)


def validate(template, approval, policy):
    require(policy["fisExecutionEnabled"] is True and policy["humanApprovalRequired"]
            and policy["maximumBlastRadius"] == 1 and policy["minimumEnvironment"] == "dev"
            and approval == template["id"], "disabled or missing template approval")
    require(template["roleArn"] == f"arn:aws:iam::{ACCOUNT}:role/{ROLE}"
            and template["stopConditions"] == [{"source": "aws:cloudwatch:alarm", "value": ALARM}],
            "unexpected role or alarm")
    require(set(template["targets"]) == {"workload"} and set(template["actions"]) == {"deleteOne"},
            "unexpected scope")
    target = template["targets"]["workload"]
    action = template["actions"]["deleteOne"]
    require(target["resourceType"] == "aws:eks:pod" and target["selectionMode"] == "COUNT(1)"
            and target["parameters"] == dict(clusterIdentifier=CLUSTER, namespace="cloudsentinel-test",
                                              selectorType="labelSelector", selectorValue=LABEL)
            and action["actionId"] == "aws:eks:pod-delete"
            and action["parameters"] == {"kubernetesServiceAccount": ROLE}
            and action["targets"] == {"Pods": "workload"}, "unsafe action")


def snapshot():
    dep = kube("deployment", APP, "-o", "json")
    require(dep["spec"]["replicas"] == 2, "unexpected desired count")
    owners = {r["metadata"]["uid"] for r in kube("rs", "-l", LABEL, "-o", "json")["items"]
              if any(o["uid"] == dep["metadata"]["uid"] and o.get("controller")
                     for o in r["metadata"].get("ownerReferences", []))}
    pods = kube("pods", "-l", LABEL, "-o", "json")["items"]
    ready, active, hosts = set(), set(), set()
    for pod in pods:
        meta = pod["metadata"]
        require(any(o["uid"] in owners and o.get("controller")
                    for o in meta.get("ownerReferences", [])), "foreign pod")
        if not meta.get("deletionTimestamp"):
            active.add(meta["uid"])
            if any(c["type"] == "Ready" and c["status"] == "True"
                   for c in pod["status"].get("conditions", [])):
                ready.add(meta["uid"])
                hosts.add(pod["spec"]["nodeName"])
    require(len(hosts) == len(ready), "ready pods share a node")
    return active, ready, len(pods)


def probe():
    return kube("--raw", f"/api/v1/namespaces/cloudsentinel-test/services/{APP}:80/proxy/ready")["status"] == "ready"


def heartbeat(healthy):
    aws("cloudwatch", "put-metric-data", "--namespace", "CloudSentinel/Dev",
        "--metric-data", f"MetricName=ServiceUnhealthy,Value={int(not healthy)},StorageResolution=1")


def preflight(tid, approval):
    require(aws("sts", "get-caller-identity")["Arn"] ==
            f"arn:aws:iam::{ACCOUNT}:user/cloudsentinel-admin", "wrong identity")
    template = aws("fis", "get-experiment-template", "--id", tid)["experimentTemplate"]
    validate(template, approval, json.loads(DESIGN.read_text())["executionPolicy"])
    experiments = aws("fis", "list-experiments")["experiments"]
    require(evaluate_concurrency(sum(e["state"]["status"] not in {"completed", "failed", "stopped"}
                                     for e in experiments), 1).allowed, "another experiment active")
    nodes = kube("nodes", "-o", "json")["items"]
    require(nodes and all(any(c["type"] == "Ready" and c["status"] == "True"
                              for c in n["status"]["conditions"]) for n in nodes), "node unavailable")
    original, ready, total = snapshot()
    require(total == len(ready) == 2 and probe(), "workload not redundant")
    return original


def timeout_handler(*_):
    raise TimeoutError("experiment deadline")


def run(tid, approval):
    original = preflight(tid, approval)
    for _ in range(15):
        require(probe(), "service unhealthy")
        heartbeat(True)
        alarm = aws("cloudwatch", "describe-alarms", "--alarm-names", ROLE)["MetricAlarms"][0]
        require(alarm["AlarmArn"] == ALARM and alarm["MetricName"] == "ServiceUnhealthy"
                and alarm["Namespace"] == "CloudSentinel/Dev" and alarm["Period"] == 10
                and alarm["EvaluationPeriods"] == alarm["Threshold"] == 1
                and alarm["Statistic"] == "Maximum" and alarm["TreatMissingData"] == "breaching"
                and alarm["ComparisonOperator"] == "GreaterThanOrEqualToThreshold"
                and not alarm.get("Dimensions"), "unsafe stop alarm")
        if alarm["StateValue"] == "OK":
            break
        time.sleep(2)
    else:
        raise RuntimeError("stop alarm not OK")
    require(original == preflight(tid, approval), "pods changed")
    path = Path("reports") / f"fis-{tid}.jsonl"
    with path.open("x") as log:
        def record(**event):
            print(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(), **event)), file=log, flush=True)

        record(template=tid, original=sorted(original))
        start = time.monotonic()
        eid = aws("fis", "start-experiment", "--experiment-template-id", tid,
                  "--client-token", "cloudsentinel-once-" + tid)["experiment"]["id"]
        completed = False
        previous = signal.signal(signal.SIGALRM, timeout_handler)
        try:
            signal.setitimer(signal.ITIMER_REAL, max(0.001, 60 - (time.monotonic()-start)))
            record(experiment=eid)
            detected = recovered = None
            count = failures = 0
            while time.monotonic() - start < 60:
                state = aws("fis", "get-experiment", "--id", eid)["experiment"]["state"]
                completed = state["status"] == "completed"
                record(state=state)
                require(state["status"] in {"initiating", "running", "completed"}, "FIS aborted")
                count += 1
                try:
                    ok = probe()
                except (subprocess.SubprocessError, ValueError, KeyError):
                    ok = False
                failures += int(not ok)
                record(requests=count, failed=failures, availability=100*(count-failures)/count)
                require(ok, "service failure")
                active, ready, _ = snapshot()
                now = time.monotonic()
                record(active=sorted(active), ready=sorted(ready))
                require(ready and len(original-active) <= 1, "redundancy lost")
                if original-active and detected is None:
                    detected = now
                    record(detection_from_start=now-start)
                verified = verify_recovery({"runbookId": "kubernetes-pod-replacement-v1",
                    "incident": {"replacementReady": bool(ready-original), "readyReplicaCount": len(ready)}})["verified"]
                if detected and verified and active == ready:
                    recovered = recovered or now
                    if completed:
                        elapsed = recovered-detected
                        record(rto=elapsed, target=60, score=resilience_score(elapsed <= 60, True, failures, count))
                        require(elapsed <= 60, "RTO missed")
                        return
                else:
                    recovered = None
                require(not detected or recovered or now-detected <= 60, "recovery timeout")
                heartbeat(True)
                time.sleep(0.5)
            raise TimeoutError("experiment deadline")
        except BaseException as error:
            signal.setitimer(signal.ITIMER_REAL, 0)
            try:
                if not completed:
                    record(stop=aws("fis", "stop-experiment", "--id", eid)["experiment"]["state"])
            finally:
                record(error=str(error))
                heartbeat(False)
            raise
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("template")
    parser.add_argument("--approved-template", required=True)
    args = parser.parse_args()
    os.environ["AWS_PROFILE"] = "cloudsentinel-admin"
    os.environ["AWS_REGION"] = REGION
    run(args.template, args.approved_template)
