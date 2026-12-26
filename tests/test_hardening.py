import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

import boto3
from moto import mock_aws

from control_plane.recovery.healing import Approval,Healer,LOCK
from control_plane.telemetry.monitor import receive,collect
from control_plane.telemetry.prediction import predict


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.approvals={}
        self.stop=False
        self.client=Mock()
        self.h=Healer(self.client,Path(tmp.name)/"db",self.approvals.get,lambda:self.stop)
        self.before=dict(uid="deployment",desired=2,generation=1,
                         pods={"bad":{"ready":False},"good":{"ready":True}})
        self.client.observe.return_value=self.before
        self.approve("i")

    def approve(self,i):
        self.approvals[i]=Approval(i,"restart-workload","bad","operator",time.time()+120)

    def test_reject_predictions(self):
        self.assertEqual(self.h.execute("i","restart-workload","forecast"),"blocked")
        self.client.evict.assert_not_called()

    def test_duplicate(self):
        self.assertEqual(self.h.execute("unknown","restart-workload"),"blocked")
        self.assertEqual(self.h.execute("unknown","restart-workload"),"duplicate")
        self.client.evict.assert_not_called()

    def test_healthy_or_unavailable(self):
        for k,healthy in enumerate([True,False]):
            key=str(k)
            self.approve(key)
            for pod in self.before["pods"].values():
                pod["ready"]=healthy
            self.assertEqual(self.h.execute(key,"restart-workload"),"blocked")
        self.client.evict.assert_not_called()

    def test_stop_before_write(self):
        self.h.stop=Mock(side_effect=[False,True])
        self.assertEqual(self.h.execute("i","restart-workload"),"blocked")
        self.client.evict.assert_not_called()

    def test_bad_scope(self):
        self.assertEqual(self.h.execute("i","scale-up"),"blocked")
        self.client.scale.assert_not_called()

    def test_busy(self):
        self.h.leases.acquire(LOCK,"other")
        self.assertEqual(self.h.execute("i","restart-workload"),"busy")
        self.client.evict.assert_not_called()

    def test_breaker(self):
        self.client.evict.side_effect=RuntimeError("fixture error")
        for key,expected in [("a","failed"),("b","failed"),("c","blocked")]:
            self.approve(key)
            self.assertEqual(self.h.execute(key,"restart-workload"),expected)
        self.assertEqual(self.client.evict.call_count,2)
        self.assertTrue(self.h.circuit())
        chain=self.h.store.list_audit("b")
        self.assertTrue(self.h.audit.verify_chain(chain))
        chain[0]["payload"]["action"]="modified"
        self.assertFalse(self.h.audit.verify_chain(chain))


class DetectorTests(unittest.TestCase):
    def test_step(self):
        points=[(i*60,20 if i<12 else 98) for i in range(15)]
        self.assertEqual(predict(points,720)["state"],"normal")
        self.assertEqual(predict(points,780)["state"],"saturated")
        self.assertTrue(predict(points,840)["changePoint"])

    def test_plateau(self):
        d=predict([(t*60,min(82,50+4*t)) for t in range(16)],900)
        self.assertTrue(d["plateau"])
        self.assertIsNone(d["forecastSeconds"])
        self.assertFalse(d["clear"])

    def test_stale(self):
        self.assertEqual(predict([(t*60,90) for t in range(12)],900)["state"],"unknown")


@mock_aws
@patch.dict(os.environ,AWS_DEFAULT_REGION="ap-south-1",INBOX="inbox")
class MonitorTests(unittest.TestCase):
    def test_cooldown(self):
        db=boto3.resource("dynamodb")
        db.create_table(TableName="inbox",BillingMode="PAY_PER_REQUEST",
            KeySchema=[dict(AttributeName="id",KeyType="HASH")],
            AttributeDefinitions=[dict(AttributeName="id",AttributeType="S")])
        def send(t,clear=False):
            detail=dict(observed=t,status="clear" if clear else "warning",
                        risk=dict(node="i-one",metric="cpu",observation=dict(clear=clear)))
            with patch("control_plane.telemetry.monitor.time.time",return_value=t):
                return receive({"source":"cloudsentinel.dev","detail-type":"CloudSentinel Early Warning v1",
                                "detail":detail},None)
        now=int(time.time())
        self.assertEqual(send(now),"alert")
        self.assertEqual(send(now),"duplicate")
        self.assertEqual(send(now+300,True),"cleared")
        self.assertEqual(send(now+600),"suppressed")
        self.assertEqual(send(now+1800),"alert")
        self.assertEqual(send(now+3600),"suppressed")

    @patch.dict(os.environ,SNAPSHOTS="snapshots")
    @patch("control_plane.telemetry.monitor.boto3")
    @patch("control_plane.telemetry.monitor.cloudwatch")
    def test_collector(self,cw,aws):
        client=aws.client.return_value
        client.describe_nodegroup.return_value={"nodegroup":{"resources":{"autoScalingGroups":[{"name":"workers"}]}}}
        client.describe_auto_scaling_groups.return_value={"AutoScalingGroups":[dict(AutoScalingGroupName="workers",
            Instances=[dict(HealthStatus="Healthy",LifecycleState="InService",InstanceId="i-test",AvailabilityZone="one")])]}
        table=aws.resource.return_value.Table.return_value
        table.query.return_value={"Items":[]}
        client.put_events.return_value={"FailedEntryCount":0,"Entries":[{"EventId":"mock"}]}
        now=int(time.time())//300*300
        cw.return_value=[(now-i*300,97) for i in reversed(range(12))]
        self.assertEqual(collect({},None)["workers"],1)
        table.put_item.assert_called_once()
        self.assertEqual(client.put_events.call_args.kwargs["Entries"][0]["DetailType"],"CloudSentinel Early Warning v1")
