import os
import tempfile
import unittest

from fastapi.testclient import TestClient


class APIIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        os.environ["CLOUDSENTINEL_DATABASE"] = os.path.join(temp.name, "api.db")
        os.environ["CLOUDSENTINEL_AUDIT_SECRET"] = "test-api-secret"

        from control_plane.api.app import app
        self.client = TestClient(app)

    def test_health_is_public(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "healthy")

    def test_create_complete_and_verify_audit(self) -> None:
        created = self.client.post("/v1/experiments", json={
            "failure_type": "pod-termination",
            "service": "cloudsentinel-test-workload",
            "runbook_id": "verify-replicas",
            "human_approved": False,
        }, headers={"Idempotency-Key": "test-key-1"})
        self.assertEqual(created.status_code, 201)
        experiment_id = created.json()["experiment_id"]

        repeated = self.client.post("/v1/experiments", json={
            "failure_type": "pod-termination",
            "service": "cloudsentinel-test-workload",
            "runbook_id": "verify-replicas",
            "human_approved": False,
        }, headers={"Idempotency-Key": "test-key-1"})
        self.assertEqual(repeated.status_code, 201)
        self.assertEqual(repeated.json()["experiment_id"], experiment_id)

        completed = self.client.post(f"/v1/experiments/{experiment_id}/result", json={
            "target_rto": 60,
            "actual_rto": 38,
            "target_rpo": 0,
            "actual_rpo": 0,
            "failed_requests": 0,
            "recovery_action": "verify-replicas",
        })
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(completed.json()["result"], "passed")

        audit = self.client.get(f"/v1/experiments/{experiment_id}/audit")
        self.assertEqual(audit.status_code, 200)
        self.assertTrue(audit.json()["valid"])

    def test_unknown_runbook_is_blocked(self) -> None:
        response = self.client.post("/v1/experiments", json={
            "failure_type": "pod-termination",
            "service": "cloudsentinel-test-workload",
            "runbook_id": "delete-everything",
            "human_approved": True,
        })
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
