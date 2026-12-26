import os
import time
import unittest
from unittest.mock import Mock,patch
import boto3
from moto import mock_aws

from control_plane.telemetry import monitor
from control_plane.telemetry.incidents import Journal,normalize,transition


def reading(t,state,kind="synthetic"):
    return normalize("worker","CPUUtilization","cloudwatch",t,None if state=="unknown" else 92.5,
                     state,kind=kind,sampled=t)


class Measurements(unittest.TestCase):
    def test_series(self):
        with self.assertRaises(ValueError):
            reading(1,"healthy","")
        with self.assertRaises(ValueError):
            transition(reading(1,"warning"),reading(2,"healthy","live"))
        with self.assertRaises(ValueError):
            normalize("node","cpu","cloudwatch",1,float("nan"),"healthy",kind="live",sampled=1)

    def test_scrapes(self):
        for points,state in [([(940,100),(1000,100)],"critical"),([(940,0),(1000,100)],"hold"),
                             ([(100,0),(160,0)],"unknown"),([],"unknown")]:
            with patch.object(monitor,"prometheus",return_value=points):
                r=monitor.local_scrape(1000)
                self.assertEqual((r["environment"],r["health"]),("local",state))
        with patch.object(monitor,"prometheus",side_effect=OSError()):
            self.assertEqual(monitor.local_scrape(1000)["health"],"unknown")

    def test_worker_health(self):
        aws=Mock()
        client=aws.client.return_value
        client.describe_nodegroup.return_value={"nodegroup":{"status":"ACTIVE","scalingConfig":{"desiredSize":2},
            "resources":{"autoScalingGroups":[{"name":"approved"}]}}}
        workers=[dict(HealthStatus="Healthy",LifecycleState="InService",InstanceId="i-test",AvailabilityZone="a")]
        client.describe_auto_scaling_groups.return_value={"AutoScalingGroups":[
            dict(AutoScalingGroupName="approved",Instances=workers),dict(AutoScalingGroupName="other",Instances=workers)]}
        with patch.object(monitor,"cloudwatch",side_effect=[[(300*t,97) for t in range(1,13)],[(3300,1),(3600,1)]]):
            snap=monitor.read_cloud(aws,3600)
        self.assertEqual([x["health"] for x in snap["readings"]],["warning","critical","critical"])
        self.assertEqual(snap["risks"][0]["historyCount"],0)
        self.assertTrue(snap["readings"][1]["impactWaves"])
        workers.clear()
        self.assertEqual(monitor.read_cloud(aws,3600)["readings"][0]["health"],"critical")
        aws.resource.assert_not_called()
        client.put_events.assert_not_called()


@mock_aws
class History(unittest.TestCase):
    def setUp(self):
        db=boto3.resource("dynamodb",region_name="ap-south-1")
        self.table=db.create_table(TableName="incidents",BillingMode="PAY_PER_REQUEST",
            KeySchema=[dict(AttributeName="pk",KeyType="HASH"),dict(AttributeName="sk",KeyType="RANGE")],
            AttributeDefinitions=[dict(AttributeName=k,AttributeType="S") for k in ["pk","sk"]])
        self.j=Journal(self.table,"synthetic")
        self.now=int(time.time())

    def test_lifecycle(self):
        t=self.now
        for i,(state,expected) in enumerate([("healthy","observed"),("warning","opened"),("critical","severity-changed"),
            ("critical","observed"),("unknown","observed"),("hold","observed"),("healthy","resolved"),("warning","opened")]):
            self.assertEqual(self.j.record(reading(t+i,state)),expected)
        self.assertEqual(self.j.record(reading(t,"healthy")),"duplicate")
        self.assertEqual(self.j.record(reading(t+7,"warning")),"duplicate")
        rows=self.j.page("event",t+7)["rows"]
        self.assertEqual(len(rows),4)
        self.assertEqual(len({r["incidentId"] for r in rows[1:]}),1)
        self.assertNotEqual(rows[0]["incidentId"],rows[-1]["incidentId"])
        self.assertEqual(rows[1]["resolvedAt"],t+6)
        self.assertEqual(self.j.page("state",t+700)["rows"][0]["health"],"unknown")
        self.assertFalse(self.j.page("event",t+91*86400)["rows"])
        self.assertFalse(rows[0]["assessmentSigned"])

    def test_pagination(self):
        self.j.record(reading(self.now,"warning"))
        self.j.record(reading(self.now+1,"healthy"))
        page=self.j.page("event",self.now+1,limit=1)
        self.assertEqual(page["rows"][0]["status"],"resolved")
        self.assertEqual(self.j.page("event",self.now+1,page["nextCursor"])["rows"][0]["status"],"open")

    def test_isolation(self):
        self.j.record(reading(self.now,"warning"))
        for kind in ("live","simulated"):
            other=Journal(self.table,kind)
            with self.assertRaises(ValueError):
                other.record(reading(self.now,"warning"))
            self.assertFalse(other.page("state",self.now)["rows"])
            self.assertEqual(other.record(reading(self.now,"warning",kind)),"opened")

    def test_race(self):
        r=reading(self.now,"critical")
        self.j.record(r)
        previous={"Item":{"data":self.j.page("state",self.now)["rows"][0]}}
        with patch.object(self.table,"get_item",side_effect=[{},previous]):
            self.assertEqual(self.j.record(r),"duplicate")
        self.assertEqual(len(self.j.page("event",self.now)["rows"]),1)

    def test_contract(self):
        from pathlib import Path
        import json
        import jsonschema
        schema=json.loads((Path(__file__).resolve().parents[1]/"contracts/telemetry-v1.schema.json").read_text())
        self.j.record(reading(self.now,"warning"))
        for view in ("state","event"):
            data=self.j.page(view,self.now)
            jsonschema.validate(data,schema)
            data["rows"][0]["assessmentSigned"]=True
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(data,schema)

    def test_scheduled_collector(self):
        from unittest.mock import patch
        db=boto3.resource("dynamodb",region_name="ap-south-1")
        db.create_table(TableName="snapshots",BillingMode="PAY_PER_REQUEST",
            KeySchema=[dict(AttributeName="id",KeyType="HASH")],
            AttributeDefinitions=[dict(AttributeName="id",AttributeType="S")])
        now=self.now//300*300
        row=reading(now,"warning","live")
        with patch.dict(os.environ,AWS_DEFAULT_REGION="ap-south-1",TELEMETRY_HISTORY="incidents",SNAPSHOTS="snapshots"),patch.object(
                monitor,"read_cloud",return_value=dict(observed=now,risks=[],graph={},readings=[row],evidenceType="live")):
            for _ in range(2):
                monitor.collect({"evidenceType":"simulated","readings":[]},None)
        result=Journal(self.table,"live").page("event",self.now)["rows"]
        self.assertEqual(len(result),1)
        self.assertFalse(self.j.page("event",self.now)["rows"])
