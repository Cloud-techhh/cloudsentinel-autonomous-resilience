import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from control_plane.recovery import RecoveryTimeoutError, count_failed_requests, verify_health
from control_plane.scoring import (
    RPOResult,
    calculate_rto,
    evaluate_rto,
    resilience_score,
)


class RTOTests(unittest.TestCase):
    def test_rto_passes_at_target(self) -> None:
        self.assertEqual(calculate_rto(100.0, 160.0), 60.0)
        self.assertTrue(evaluate_rto(60.0, 60.0))

    def test_rto_breaches_target(self) -> None:
        self.assertFalse(evaluate_rto(61.0, 60.0))


class RecoveryTests(unittest.TestCase):
    def test_recovery_timeout(self) -> None:
        clock = iter([0.0, 0.0, 0.5, 1.0, 1.0, 1.5, 2.0]).__next__
        with patch("control_plane.recovery.health.urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(RecoveryTimeoutError):
                verify_health(
                    "http://127.0.0.1:8000/ready",
                    timeout_seconds=2.0,
                    retry_interval_seconds=0.5,
                    monotonic_clock=clock,
                    sleep=lambda _: None,
                )


class RPOTests(unittest.TestCase):
    def test_zero_data_loss_passes(self) -> None:
        self.assertTrue(RPOResult(target_seconds=0, actual_seconds=0).passed())

    def test_positive_data_loss_fails(self) -> None:
        self.assertFalse(RPOResult(target_seconds=0, actual_seconds=5).passed())


class RequestCountingTests(unittest.TestCase):
    def test_failed_request_count(self) -> None:
        self.assertEqual(count_failed_requests(attempted=20, succeeded=17), 3)


class ScoringTests(unittest.TestCase):
    def test_perfect_resilience_score(self) -> None:
        self.assertEqual(resilience_score(True, True, 0, 100), 100.0)

    def test_failed_rto_reduces_score(self) -> None:
        self.assertEqual(resilience_score(False, True, 0, 100), 60.0)


class TimestampTests(unittest.TestCase):
    def test_recovery_timestamps(self) -> None:
        start = datetime.now(timezone.utc)
        recovered = start + timedelta(seconds=45)
        actual = (recovered - start).total_seconds()
        self.assertEqual(actual, 45.0)


if __name__ == "__main__":
    unittest.main()
