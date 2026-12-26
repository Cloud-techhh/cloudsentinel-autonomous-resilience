import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from control_plane.simulation.operations_demo import OperationsDemo


class Demo(unittest.TestCase):
    def setUp(self):
        self.demo = OperationsDemo()
        self.addCleanup(self.demo.close)
        self.pending = self.demo.start()
        self.key = self.pending["incidentId"]

    def test_round_trip(self):
        self.assertEqual(self.pending["classification"], "CrashLoopBackOff")
        self.assertEqual(self.pending["recommendation"], "restart-workload")
        with patch("subprocess.Popen", side_effect=AssertionError), patch("socket.socket.connect", side_effect=AssertionError):
            outcome = self.demo.decide(self.key, "approve")
        self.assertEqual(outcome["evidenceType"], "simulated")
        self.assertTrue(outcome["verified"])
        self.assertEqual(outcome["metrics"]["readyReplicaCount"], 2)
        self.assertEqual(outcome["metrics"]["rpoStatus"], "N/A")
        with self.assertRaises(ValueError):
            self.demo.decide(self.key, "approve")

    def test_deny_and_stop(self):
        with patch("control_plane.simulation.operations_demo.Healer.execute") as execute:
            self.assertEqual(self.demo.decide(self.key, "deny")["status"], "denied")
            self.assertEqual(self.demo.decide(self.demo.start()["incidentId"], "stop")["status"], "stopped")
            execute.assert_not_called()

    def test_stale_wrong_or_duplicate(self):
        with self.assertRaises(ValueError):
            self.demo.start()
        for key, decision in [("wrong","approve"), (self.key,"run")]:
            with self.assertRaises(ValueError):
                self.demo.decide(key, decision)
        with patch("time.time",return_value=self.pending["expiresAt"]):
            with self.assertRaises(ValueError):
                self.demo.decide(self.key,"approve")
        self.assertEqual(self.demo.status()["status"], "stopped")

    def test_concurrency(self):
        def approve(_):
            try:
                return self.demo.decide(self.key,"approve")["status"]
            except ValueError:
                return "replay"
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(approve, range(2)), ["passed", "replay"])

    def test_bad_chain(self):
        with patch("control_plane.audit.hash_chain.AuditHashChain.verify_chain", return_value=False):
            outcome = self.demo.decide(self.key,"approve")
        self.assertFalse(outcome["verified"])
        self.assertEqual(outcome["status"],"failed")

    def test_missing_dr_evidence(self):
        with patch("control_plane.simulation.operations_demo.verify",side_effect=RuntimeError):
            other=OperationsDemo()
            self.addCleanup(other.close)
            self.assertEqual(other.status()["drEvidence"]["status"],"unavailable")
