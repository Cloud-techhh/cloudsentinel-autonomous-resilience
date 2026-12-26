import json
import unittest
from datetime import datetime, timedelta, timezone

from control_plane.orchestrator import ExperimentState, ExperimentStateModel
from control_plane.scoring import IncidentResult


class ExperimentStateTests(unittest.TestCase):
    def test_valid_state_transition_sequence(self) -> None:
        experiment = ExperimentStateModel("exp-1", "pod-termination", "test-service")
        self.assertEqual(experiment.state, ExperimentState.PLANNED)

        start = datetime.now(timezone.utc)
        experiment.start_failure(start)
        self.assertEqual(experiment.state, ExperimentState.RUNNING)

        detected = start + timedelta(seconds=10)
        experiment.detect_recovery(detected)
        self.assertEqual(experiment.state, ExperimentState.RECOVERING)

        experiment.finish(passed=True, timestamp=detected + timedelta(seconds=28))
        self.assertEqual(experiment.state, ExperimentState.PASSED)

    def test_recovery_before_running_is_rejected(self) -> None:
        experiment = ExperimentStateModel("exp-2", "pod-termination", "test-service")
        with self.assertRaises(RuntimeError):
            experiment.detect_recovery()


class IncidentSchemaTests(unittest.TestCase):
    def test_incident_round_trip_contains_required_fields(self) -> None:
        timestamp = datetime.now(timezone.utc)
        incident = IncidentResult(
            experiment_id="exp-3",
            failure_type="pod-termination",
            service="test-service",
            target_rto=60.0,
            actual_rto=45.0,
            target_rpo=0,
            actual_rpo=0,
            failed_requests=0,
            recovery_action="kubernetes-recreated-pod",
            result="passed",
            timestamp=timestamp,
        )
        value = incident.to_dict()
        required = {
            "experiment_id", "failure_type", "service", "target_rto",
            "actual_rto", "target_rpo", "actual_rpo", "failed_requests",
            "recovery_action", "result", "timestamp",
        }
        self.assertEqual(set(value), required)
        self.assertEqual(value["timestamp"], timestamp.isoformat())


class DashboardTests(unittest.TestCase):
    def test_dashboard_contains_required_panels(self) -> None:
        with open("observability/grafana-dashboard.json", encoding="utf-8") as file:
            dashboard = json.load(file)
        titles = {panel["title"] for panel in dashboard["panels"]}
        expected = {
            "Current Resilience Score",
            "Actual vs Target RTO",
            "Experiment Pass / Fail",
            "Availability",
            "Recent Incidents",
        }
        self.assertTrue(expected.issubset(titles))


if __name__ == "__main__":
    unittest.main()
