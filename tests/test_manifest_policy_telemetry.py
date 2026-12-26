import unittest
from datetime import datetime, timezone

from control_plane.manifest import sign_manifest, verify_manifest
from control_plane.policy import Window, evaluate_concurrency, maintenance_window_allows
from control_plane.telemetry import configure_structured_logging, new_trace_id


class ManifestTests(unittest.TestCase):
    def test_signed_manifest_verifies(self) -> None:
        manifest = {"experimentId": "exp-1", "runbookId": "verify-replicas", "blastRadius": 1}
        signed = sign_manifest(manifest, "test-secret")
        self.assertTrue(verify_manifest(signed, "test-secret"))

    def test_tampered_manifest_is_rejected(self) -> None:
        signed = sign_manifest({"experimentId": "exp-1"}, "test-secret")
        signed["runbookId"] = "unknown"
        self.assertFalse(verify_manifest(signed, "test-secret"))


class PolicyTests(unittest.TestCase):
    def test_maintenance_window_allows_matching_hour(self) -> None:
        now = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
        self.assertTrue(maintenance_window_allows(now, [Window(9, 12)]))

    def test_maintenance_window_blocks_outside_window(self) -> None:
        now = datetime(2026, 1, 1, 18, tzinfo=timezone.utc)
        self.assertFalse(maintenance_window_allows(now, [Window(9, 12)]))

    def test_global_concurrency_limit(self) -> None:
        decision = evaluate_concurrency(3, 3, 0, 1)
        self.assertFalse(decision.allowed)

    def test_per_service_concurrency_limit(self) -> None:
        decision = evaluate_concurrency(1, 5, 1, 1)
        self.assertFalse(decision.allowed)


class TelemetryTests(unittest.TestCase):
    def test_trace_id_is_created(self) -> None:
        trace_id = new_trace_id()
        self.assertEqual(len(trace_id), 32)

    def test_structured_logger_is_configured(self) -> None:
        logger = configure_structured_logging()
        self.assertEqual(logger.name, "cloudsentinel")


if __name__ == "__main__":
    unittest.main()
