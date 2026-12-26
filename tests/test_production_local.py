import tempfile
import unittest
from pathlib import Path

from control_plane.audit import AuditHashChain
from control_plane.scheduler import ExperimentLeaseManager
from control_plane.store import IncidentStore


class IncidentStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = str(Path(temp.name) / "cloudsentinel.db")
        self.store = IncidentStore(self.path)

    def test_incident_create_update_and_list(self) -> None:
        payload = {"experiment_id": "exp-1", "status": "planned"}
        created = self.store.create_incident("exp-1", payload)
        self.assertEqual(created["experiment_id"], "exp-1")

        updated = self.store.update_incident("exp-1", {**payload, "status": "passed"}, "passed")
        self.assertEqual(updated["status"], "passed")
        self.assertEqual(len(self.store.list_incidents()), 1)

    def test_audit_chain_verifies(self) -> None:
        payload = {"experiment_id": "exp-2", "status": "planned"}
        self.store.create_incident("exp-2", payload)
        chain = AuditHashChain(secret="test-secret")

        first_signature = chain.sign("exp-2", "experiment.created", "test", payload, None)
        self.store.append_audit("exp-2", "experiment.created", "test", payload, first_signature)

        events = self.store.list_audit("exp-2")
        self.assertTrue(chain.verify_chain(events))


class LeaseTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = str(Path(temp.name) / "leases.db")
        import sqlite3
        with sqlite3.connect(self.path) as connection:
            connection.execute("CREATE TABLE experiment_leases (experiment_id TEXT PRIMARY KEY,owner TEXT NOT NULL,expires_at TEXT NOT NULL,lease_version INTEGER NOT NULL DEFAULT 1)")
        self.leases = ExperimentLeaseManager(self.path)

    def test_only_one_owner_can_acquire_active_lease(self) -> None:
        self.assertTrue(self.leases.acquire("exp-1", "worker-a", 300))
        self.assertFalse(self.leases.acquire("exp-1", "worker-b", 300))
        self.assertTrue(self.leases.release("exp-1", "worker-a"))


if __name__ == "__main__":
    unittest.main()
