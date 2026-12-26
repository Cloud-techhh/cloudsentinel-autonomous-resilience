import json
import unittest

from control_plane.ai import generate_mock_postmortem, validate_analysis_schema
from control_plane.policy import evaluate_runbook
from control_plane.recovery import count_failed_requests
from control_plane.simulation.recovery_simulation import simulate_pod_recovery


class RunbookPolicyTests(unittest.TestCase):
    def test_allowed_low_risk_runbook(self) -> None:
        decision = evaluate_runbook("verify-replicas")
        self.assertTrue(decision.allowed)
        self.assertFalse(decision.human_approval_required)

    def test_unknown_runbook_is_blocked(self) -> None:
        decision = evaluate_runbook("delete-everything")
        self.assertFalse(decision.allowed)
        self.assertIn("allowlist", decision.reason)

    def test_human_approval_path(self) -> None:
        blocked = evaluate_runbook("restore-data-snapshot", human_approved=False)
        allowed = evaluate_runbook("restore-data-snapshot", human_approved=True)
        self.assertFalse(blocked.allowed)
        self.assertTrue(blocked.human_approval_required)
        self.assertTrue(allowed.allowed)


class RecoveryVerificationTests(unittest.TestCase):
    def test_failed_request_count_is_validated(self) -> None:
        self.assertEqual(count_failed_requests(10, 8), 2)

    def test_succeeded_exceeds_attempted_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            count_failed_requests(3, 4)


class AIOutputTests(unittest.TestCase):
    def test_ai_output_schema_is_valid(self) -> None:
        result = generate_mock_postmortem({"actual_rto": 38.0, "target_rto": 60.0})
        self.assertTrue(validate_analysis_schema(result))

    def test_ai_output_schema_rejects_missing_field(self) -> None:
        invalid = {
            "probable_cause": "test",
            "impact": "test",
            "recommended_action": "test",
            "confidence": 0.5,
        }
        self.assertFalse(validate_analysis_schema(invalid))


class LocalSimulationTests(unittest.TestCase):
    def test_pod_recovery_and_policy_block_simulation(self) -> None:
        result = simulate_pod_recovery()
        self.assertTrue(result["approved_recovery"])
        self.assertTrue(result["ai_schema_valid"])
        self.assertFalse(result["high_risk_action"]["allowed"])


class ASLTests(unittest.TestCase):
    def test_workflow_definition_is_valid_json(self) -> None:
        with open("control-plane/orchestrator/workflow.asl.json", encoding="utf-8") as file:
            workflow = json.load(file)
        self.assertIn("DetectIncident", workflow["States"])
        self.assertIn("TriggerAIAnalysis", workflow["States"])


if __name__ == "__main__":
    unittest.main()
