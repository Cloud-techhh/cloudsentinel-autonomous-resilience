import json
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import boto3
from jsonschema import ValidationError
from moto import mock_aws

from control_plane.orchestrator.providers import KubernetesSimulation, FisEvidence
from control_plane.orchestrator.recovery import History, Recovery, measure, TransientError

ROOT = Path("control-plane/orchestrator")
FLOW = json.loads((ROOT/"workflow.asl.json").read_text())
BASE = json.loads(Path("reports/eks-baseline-20261224.json").read_text())


def incident(signal="pod-termination"):
    return {"source":"cloudsentinel.dev", "detail-type":"CloudSentinel Incident v1",
            "detail":dict(incidentId=BASE["experiment_id"], workload=BASE["service"],
                          signal=signal, provider="kubernetes-simulation", failureAt=100, detectedAt=101)}


@mock_aws
class TestFlow(unittest.TestCase):
    def setUp(self):
        db = boto3.resource("dynamodb", region_name="ap-south-1",
                            aws_access_key_id="testing", aws_secret_access_key="testing")
        schema = json.loads(Path("control-plane/scoring/dynamodb-schema.json").read_text())
        keys = [schema["partitionKey"]["name"], schema["sortKey"]["name"]]
        self.history = History(db.create_table(TableName=schema["tableName"],
            BillingMode=schema["billingMode"],
            KeySchema=[dict(AttributeName=k, KeyType=t) for k,t in zip(keys, ["HASH","RANGE"])],
            AttributeDefinitions=[dict(AttributeName=k, AttributeType="S") for k in keys]))
        self.now = 0
        self.worker = Recovery(self.history, {"kubernetes-simulation":KubernetesSimulation()}, lambda:self.now)
        self.key = BASE["experiment_id"]

    def drive(self, state, execution="one", waiting=lambda:None):
        name = FLOW["StartAt"]
        for _ in range(150):
            node = FLOW["States"][name]
            kind = node["Type"]
            if kind in ("Succeed","Fail"):
                self.assertEqual(kind=="Succeed", state["status"] in ("passed","duplicate"))
                return state
            if kind == "Choice":
                name = next((c["Next"] for c in node["Choices"] if c["StringEquals"]==state["status"]),
                            node["Default"])
                continue
            if kind == "Wait":
                self.now += node["Seconds"]
                waiting()
            elif kind == "Task":
                retry = node["Retry"][0]
                for attempt in range(retry["MaxAttempts"]+1):
                    try:
                        state = self.worker.step(node["Parameters"]["Payload"]["phase"], state.copy(), execution)
                        break
                    except TransientError:
                        self.assertIn("TransientError",retry["ErrorEquals"])
                        if attempt == retry["MaxAttempts"]:
                            raise
                        self.now += retry["IntervalSeconds"] * retry["BackoffRate"]**attempt
            name = node["Next"]
        self.fail("unbounded workflow")

    def test_baseline(self):
        event = incident()
        start = datetime.fromisoformat(BASE["failure_started"]).timestamp()
        event["detail"].update(failureAt=start, detectedAt=start)
        self.worker.providers["kubernetes-simulation"] = KubernetesSimulation(baseline=BASE)
        result = self.drive(event)
        self.assertEqual(result["status"], "passed")
        self.assertEqual((result["rtoSeconds"], result["requests"], result["resilienceScore"]), (12.752,18,100))
        self.assertIsNone(result["detectionSeconds"])
        self.assertIsNone(result["rpoSeconds"])
        self.assertEqual(result["rpoStatus"],"N/A")
        self.assertEqual(self.history.read(self.key,"result")["status"],"passed")
        self.assertEqual(self.drive(event, "two")["status"], "duplicate")

    def test_stopped(self):
        result = self.drive(incident("health-failure"), waiting=lambda:self.history.put_once(self.key,"stop"))
        self.assertEqual(result["status"],"stopped")

    def test_bad_approval_times_out(self):
        self.history.put_once(self.key,"approval",decision="approved",runbook="restore-data-snapshot",
                              approver="reviewer",execution="other",expires=300)
        self.assertEqual(self.drive(incident("data-loss"))["status"],"timeout")

    def test_approved(self):
        def approve():
            self.history.put_once(self.key,"approval",decision="approved",runbook="restore-data-snapshot",
                                  approver="reviewer",execution="one",expires=100)
        result = self.drive(incident("data-loss"),waiting=approve)
        self.assertEqual((result["risk"],result["status"]),("high","passed"))

    def test_untrusted(self):
        event = incident()
        event["detail"]["humanApproved"] = True
        with self.assertRaises(ValidationError):
            self.drive(event)

    def test_breach(self):
        self.worker.providers["kubernetes-simulation"] = KubernetesSimulation(65)
        result = self.drive(incident())
        self.assertEqual((result["status"],result["requestFailures"]),("failed",3))
        self.assertLess(result["resilienceScore"],60)

    def test_fis_evidence(self):
        rows = [dict(original=["a","b"]),dict(experiment=self.key),dict(state=dict(status="completed")),
                dict(requests=10,failed=0),dict(active=["a","c"],ready=["a","c"]),dict(rto=10)]
        event = incident()
        event["detail"]["provider"]="aws-fis"
        self.worker.providers["aws-fis"]=FisEvidence(lambda _:rows)
        result=self.drive(event)
        self.assertEqual((result["detectionSeconds"],result["rtoSeconds"]),(1,11))

    def test_unhealthy_and_data_loss(self):
        d=incident("data-loss")["detail"]
        sample=KubernetesSimulation().observe(d)
        sample["checkpoint"]-=4
        self.assertEqual(measure(d,sample)["resilienceScore"],70)
        sample["ready"]=1
        self.assertFalse(measure(d,sample)["verified"])

    def test_route(self):
        rule = json.loads((ROOT/"eventbridge-rule.json").read_text())["Properties"]
        self.assertEqual(rule["State"], "DISABLED")
        pattern = rule["EventPattern"]
        def matches(event):
            return all(event[k] in pattern[k] for k in ("source","detail-type")) and all(
                event["detail"][k] in values for k,values in pattern["detail"].items())
        event = incident()
        self.assertTrue(matches(event))
        event["detail"]["workload"] = "other"
        self.assertFalse(matches(event))

    def test_retry(self):
        provider = Mock()
        provider.observe.side_effect = [TransientError(), KubernetesSimulation().observe(incident()["detail"])]
        self.worker.providers["kubernetes-simulation"] = provider
        self.assertEqual(self.drive(incident())["status"],"passed")
        self.assertEqual(provider.observe.call_count,2)
        self.assertEqual(self.now,1)

    def test_denied(self):
        self.history.put_once(self.key,"approval",decision="denied",runbook="restart-workload",
                              approver="reviewer",execution="one")
        self.assertEqual(self.drive(incident("health-failure"))["status"],"denied")

    def test_fis_disabled(self):
        event = incident()
        event["detail"]["provider"]="aws-fis"
        self.assertEqual(self.drive(event)["status"],"unsupported")
