import json
import os
import tempfile
import time
import unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import Mock,patch

from control_plane.orchestrator import dr
from control_plane.recovery import postgres as pg


class LocalTests(unittest.TestCase):
    def test_points(self):
        points=[dict(verified=v,wal=k,at=i) for i,(v,k) in enumerate(
            [(True,"a"),(True,"b"),(False,"c"),(True,"d")])]
        self.assertEqual(pg.select_point(points,2,{"a","b","c","d"}),points[1])
        self.assertEqual(pg.select_point(points,2,{"a","c"}),points[0])
        with self.assertRaises(RuntimeError):
            pg.select_point(points,3,set())

    def test_checksum_order_and_amount(self):
        self.assertNotEqual(pg.checksum([[1,2,3]]),pg.checksum([[1,2,4]]))
        self.assertNotEqual(pg.checksum([[1],[2]]),pg.checksum([[2],[1]]))

    def test_readiness(self):
        self.assertEqual(pg.readiness(1,0,False,True)["readiness"],0)
        self.assertLess(pg.readiness(1,61,True,True)["readiness"],100)
        self.assertEqual(pg.readiness(86400,1,True,True)["freshness"],0)

    def test_local_stop_and_approval(self):
        with tempfile.TemporaryDirectory() as path:
            with patch.object(pg,"ROOT",Path(path)):
                drill=pg.Drill({})
                with self.assertRaisesRegex(RuntimeError,"approval"):
                    drill.guard("failure")
                (Path(path)/"STOP").touch()
                with self.assertRaisesRegex(RuntimeError,"emergency"):
                    drill.guard()


class Memory:
    def __init__(self):
        self.rows={}
        self.events=[]

    def read(self,key,slot):
        return self.rows.get((key,slot),{})

    def put_once(self,key,slot,**values):
        return self.rows.setdefault((key,slot),values)

    def record(self,state):
        self.events.append(state)


@patch.dict(os.environ,RESTORE_ENABLED="true",LEDGER="fixture",SUBNET_GROUP="isolated",SECURITY_GROUP="sg-test")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.now=time.time()
        self.execution="arn:aws:states:ap-south-1:000000000000:execution:cloudsentinel-dev-dr:fixture"
        self.store=Memory()
        resource = patch.object(dr.boto3, "resource")
        self.table = resource.start().return_value.Table.return_value
        self.addCleanup(resource.stop)
        self.table.get_item.return_value = dict(Item=dict(sealed=True,ack=5,expiresAt=self.now+86400))
        self.rds=Mock()
        os.environ.update(DRILL_ID="csdr-fixture",DRILL_STARTED=str(int(self.now)))
        self.rds.restore_db_instance_to_point_in_time.return_value={"DBInstance":dict(
            DBInstanceIdentifier=dr.CANDIDATE,DbiResourceId="db-123",
            DBInstanceArn="arn:aws:rds:ap-south-1:000000000000:db:"+dr.CANDIDATE)}
        self.source=dict(DBInstanceIdentifier=dr.SOURCE,StorageEncrypted=True,Engine="postgres",
                         LatestRestorableTime=datetime.fromtimestamp(self.now-20,timezone.utc),
                         BackupRetentionPeriod=7)
        self.rds.describe_db_instances.return_value=dict(DBInstances=[self.source])

    def phase(self,phase):
        return dr.step(self.store,self.rds,dict(phase=phase,execution=self.execution),self.now)

    def approve(self):
        self.store.put_once("csdr-fixture","approval",execution=self.execution,runbook=dr.BOOK,
                            approver="test",decision="approved",expires=self.now+300)

    def test_default_disabled(self):
        with patch.dict(os.environ,RESTORE_ENABLED="false"):
            self.assertEqual(self.phase("open")["status"],"disabled")
        self.rds.describe_db_instances.assert_not_called()

    def test_stop(self):
        self.assertEqual(self.phase("open")["status"],"pending")
        self.approve()
        self.store.put_once("csdr-fixture","stop",decision="stop")
        self.assertEqual(self.phase("authorize")["status"],"stopped")
        self.rds.restore_db_instance_to_point_in_time.assert_not_called()

    def test_unready(self):
        self.phase("open")
        self.approve()
        self.source["LatestRestorableTime"]=datetime.fromtimestamp(self.now-121,timezone.utc)
        self.assertEqual(self.phase("authorize")["status"],"unready")
        self.rds.restore_db_instance_to_point_in_time.assert_not_called()

    def test_replay(self):
        self.phase("open")
        self.approve()
        self.assertEqual(self.phase("authorize")["status"],"restoring")
        self.assertEqual(self.phase("authorize")["status"],"manual-review")
        self.rds.restore_db_instance_to_point_in_time.assert_called_once()

    def test_expired(self):
        self.phase("open")
        self.approve()
        self.now+=500
        self.assertEqual(self.phase("authorize")["status"],"denied")
        self.rds.restore_db_instance_to_point_in_time.assert_not_called()

    def test_scope_and_quarantine(self):
        self.phase("open")
        self.approve()
        self.phase("authorize")
        args=self.rds.restore_db_instance_to_point_in_time.call_args.kwargs
        self.assertEqual(args["SourceDBInstanceIdentifier"],"cloudsentinel-dev-dr-postgres")
        self.assertFalse(args["PubliclyAccessible"])
        tags={t["Key"]:t["Value"] for t in args["Tags"]}
        self.assertEqual(tags,dict(Project="CloudSentinel",Temporary="true",DrillId="csdr-fixture",
                                  ExpiresAt=str(int(self.now)+7200)))
        self.assertEqual(self.store.read("csdr-fixture","candidate-receipt")["resourceId"],"db-123")
        self.rds.describe_db_instances.return_value=dict(DBInstances=[
            dict(DBInstanceStatus="available",DbiResourceId="db-123",PubliclyAccessible=False,StorageEncrypted=True)])
        result=self.phase("poll")
        self.assertEqual(result["status"],"requires-integrity-review")
        self.assertFalse(result["verified"])
        self.assertEqual(result["ledger"], dict(stream="csdr-fixture",watermark=5))

    def test_ledger_gate(self):
        self.phase("open")
        self.approve()
        self.table.get_item.return_value = dict(Item=dict(pending="unfinished"))
        self.assertEqual(self.phase("authorize")["reason"],"ledger-not-sealed")
        self.rds.restore_db_instance_to_point_in_time.assert_not_called()

    def test_foreign_workflow(self):
        self.execution="untrusted"
        with self.assertRaises(ValueError):
            self.phase("open")
