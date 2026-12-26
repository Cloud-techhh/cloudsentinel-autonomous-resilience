import json
import os
import unittest
from unittest.mock import patch

import boto3
from moto import mock_aws

from control_plane.orchestrator.recovery import aws_history, control, handler
from tests.test_recovery_flow import incident


@mock_aws
class NativeTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, AWS_DEFAULT_REGION="ap-south-1", AWS_ACCESS_KEY_ID="testing",
                         AWS_SECRET_ACCESS_KEY="testing", OPERATOR="arn:aws:iam::123456789012:user/reviewer",
                         HISTORY="history", CLAIMS="claims", CONTROLS="controls")
        env.start()
        self.addCleanup(env.stop)
        db = boto3.resource("dynamodb")
        for name in ("history","claims","controls"):
            db.create_table(TableName=name, BillingMode="PAY_PER_REQUEST",
                KeySchema=[dict(AttributeName="incidentId",KeyType="HASH"),
                           dict(AttributeName="eventTimestamp",KeyType="RANGE")],
                AttributeDefinitions=[dict(AttributeName=k,AttributeType="S")
                                      for k in ("incidentId","eventTimestamp")])
        self.event = incident("health-failure")
        self.key = self.event["detail"]["incidentId"]
        self.state = self.invoke("DetectIncident", self.event)
        self.store = aws_history()

    def invoke(self, phase, state, execution="run"):
        return handler(dict(phase=phase,state=state,execution=execution),None)

    def decide(self, decision, actor=None, **extras):
        request = {"routeKey":"POST /control",
                   "authorizer":{"iam":{"userArn":actor or os.environ["OPERATOR"]}}}
        body = {"decision":decision,"incidentId":self.key,"execution":"run",**extras}
        return control(dict(requestContext=request,body=json.dumps(body)),None)["statusCode"]

    def test_reject_forgery(self):
        self.assertEqual(control({},None)["statusCode"],403)
        self.assertEqual(self.decide("approved","other"),403)
        self.assertEqual(self.decide("approved",approver="fake"),400)
        self.assertEqual(self.decide("approved",execution="other"),409)
        self.assertEqual(self.invoke("ExecuteRecovery",self.state)["status"],"pending")
        self.assertFalse(self.store.read(self.key,"approval"))
        with self.assertRaises(ValueError):
            self.invoke("ExecuteRecovery",self.state,"other")

    def test_approval_and_ttl(self):
        self.assertEqual(self.decide("approved"),200)
        self.assertEqual(self.decide("denied"),409)
        for phase in ["SelectRunbook","ExecuteRecovery","VerifyHealth","StoreResult"]:
            self.state = self.invoke(phase,self.state)
            json.dumps(self.state)
        self.assertEqual(self.state["status"],"passed")
        self.assertEqual(self.state["rpoStatus"],"N/A")
        self.assertEqual(self.decide("stop"),409)
        self.assertEqual(self.invoke("DetectIncident",self.event,"other")["status"],"duplicate")
        self.assertLess(self.store.read(self.key,"approval")["expiresAt"],
                        self.store.read(self.key,"claim")["expiresAt"])
        self.assertGreater(self.store.table.scan()["Items"][0]["expiresAt"],
                           self.store.read(self.key,"result")["expiresAt"])

    def test_stop(self):
        self.assertEqual(self.decide("approved"),200)
        self.assertEqual(self.decide("stop"),200)
        self.assertEqual(self.invoke("ExecuteRecovery", self.state)["status"],"stopped")

    def test_live_disabled(self):
        self.event["detail"]["provider"]="aws-fis"
        with self.assertRaises(ValueError):
            self.invoke("DetectIncident",self.event)
