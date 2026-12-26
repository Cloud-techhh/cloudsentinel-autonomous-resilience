import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from control_plane.operations import app, History, Readings
from control_plane.telemetry.incidents import normalize


class Operations(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CLOUDSENTINEL_HISTORY_READS="0", CLOUDSENTINEL_LIVE_READS="0"))
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8765"))
        self.headers = {"X-CloudSentinel": "dashboard"}

    def test_offline(self):
        with patch("boto3.Session", side_effect=AssertionError):
            res = self.client.get("/api/dashboard")
            self.assertEqual(res.headers["cache-control"], "no-store")
            self.assertEqual(res.json()["telemetry"]["sourceMode"], "snapshot")
            for name in ("discovery", "audit", "costs", "recommendations", "dr", "benchmark", "recovery"):
                self.assertEqual(self.client.get("/api/"+name).json(), res.json()[name])
            self.assertEqual(self.client.get("/api/history").status_code, 503)
            self.assertEqual(self.client.get("/api/incidents?evidenceType=live").json(), [])

    def test_boundary(self):
        path = "/api/demo/start"
        self.assertEqual(self.client.get("/",headers={"host":"attacker.invalid"}).status_code,400)
        self.assertEqual(self.client.post(path,json={}).status_code,403)
        self.assertEqual(self.client.post(path,json={},headers=dict(self.headers,origin="https://other.invalid")).status_code,403)
        self.assertEqual(self.client.post(path,json={"live":True},headers=self.headers).status_code,422)
        self.assertEqual(self.client.post("/api/demo/execute",json={},headers=self.headers).status_code,422)

    def test_rehearsal(self):
        def post(action, **body):
            return self.client.post("/api/demo/"+action,headers=self.headers,json=body)
        key = post("start").json()["incidentId"]
        self.assertEqual(post("approve",incidentId="unbound").status_code,409)
        self.assertTrue(post("approve",incidentId=key).json()["verified"])
        self.assertEqual(post("approve",incidentId=key).status_code,409)

    def test_read_failure_is_cached(self):
        readings = Readings(True)
        with patch("boto3.Session",side_effect=PermissionError) as session:
            self.assertTrue(readings.get()["stale"])
            self.assertTrue(readings.get()["liveReadFailed"])
            session.assert_called_once()

    def test_preview(self):
        h = History()
        for t, state in enumerate(["warning","warning","unknown","healthy"],1):
            r = normalize("test","CPUUtilization","cloudwatch",t,91 if state=="warning" else None if state=="unknown" else 10,
                          state,kind="live",sampled=t)
            rows = h.rows(dict(sourceMode="live",stale=False,readings=[r]))
        preview = [r for r in rows if r.get("preview")]
        self.assertEqual([r["transition"] for r in preview],["resolved","opened"])
        self.assertEqual(len({r["incidentId"] for r in preview}),1)

    def test_history_boundary(self):
        h = app.state.history
        h.remote = True
        with patch("boto3.Session") as session:
            self.assertEqual(self.client.get("/api/history?cursor=state/x").status_code,422)
            session.assert_not_called()
            self.assertEqual(self.client.get("/api/history").status_code,503)
            session.return_value.resource.assert_not_called()
