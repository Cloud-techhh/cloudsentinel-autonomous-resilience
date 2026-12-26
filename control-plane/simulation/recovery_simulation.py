import json

from control_plane.ai import generate_mock_postmortem, validate_analysis_schema
from control_plane.policy import evaluate_runbook


def simulate_pod_recovery() -> dict:
    incident = {
        "experiment_id": "local-pod-001",
        "failure_type": "pod-termination",
        "service": "cloudsentinel-test-workload",
        "target_rto": 60.0,
        "actual_rto": 38.0,
        "target_rpo": 0,
        "actual_rpo": 0,
        "failed_requests": 0,
        "recovery_action": "verify-replicas",
        "result": "passed",
    }

    decision = evaluate_runbook("verify-replicas")
    postmortem = generate_mock_postmortem(incident)
    blocked = evaluate_runbook("restore-data-snapshot", human_approved=False)

    return {
        "incident": incident,
        "approved_recovery": decision.allowed,
        "postmortem": postmortem,
        "ai_schema_valid": validate_analysis_schema(postmortem),
        "high_risk_action": {
            "runbook_id": blocked.runbook_id,
            "allowed": blocked.allowed,
            "reason": blocked.reason,
        },
    }


def main() -> None:
    print(json.dumps(simulate_pod_recovery(), indent=2))


if __name__ == "__main__":
    main()
