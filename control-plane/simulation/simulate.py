import argparse
import json
from datetime import datetime, timedelta, timezone

from control_plane.orchestrator import ExperimentState, ExperimentStateModel
from control_plane.scoring import IncidentResult, RPOResult, calculate_rto, evaluate_rto, resilience_score


def simulate(mode: str, recovery_seconds: float) -> dict:
    if recovery_seconds < 0:
        raise ValueError("recovery_seconds cannot be negative")

    experiment = ExperimentStateModel(
        experiment_id=f"pod-termination-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
        failure_type="terminate_one_backend_pod",
        service="cloudsentinel-test-workload",
    )

    start = datetime.now(timezone.utc)
    experiment.start_failure(start)
    experiment.detect_recovery(start + timedelta(seconds=recovery_seconds))

    actual_rto = calculate_rto(start.timestamp(), (start + timedelta(seconds=recovery_seconds)).timestamp())
    rto_passed = evaluate_rto(actual_rto, 60.0)
    rpo = RPOResult(target_seconds=0, actual_seconds=0)

    if mode == "breach":
        actual_rto = max(actual_rto, 61.0)
        rto_passed = evaluate_rto(actual_rto, 60.0)

    failed_requests = 0 if actual_rto <= 60.0 else 3
    score = resilience_score(rto_passed, rpo.passed(), failed_requests, 100)
    passed = rto_passed and rpo.passed() and failed_requests == 0

    experiment.finish(passed, start + timedelta(seconds=actual_rto))
    incident = IncidentResult(
        experiment_id=experiment.experiment_id,
        failure_type=experiment.failure_type,
        service=experiment.service,
        target_rto=60.0,
        actual_rto=actual_rto,
        target_rpo=0,
        actual_rpo=rpo.actual_seconds,
        failed_requests=failed_requests,
        recovery_action="kubernetes-recreated-pod",
        result="passed" if passed else "failed",
        timestamp=experiment.recovered_at or start,
    )

    output = incident.to_dict()
    output["state"] = experiment.state.value
    output["resilience_score"] = score
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local CloudSentinel incident simulation")
    parser.add_argument("mode", choices=["failure-start", "delayed-recovery", "rto-pass", "rto-breach"])
    parser.add_argument("--recovery-seconds", type=float, default=45.0)
    args = parser.parse_args()

    recovery_seconds = args.recovery_seconds
    if args.mode == "failure-start":
        recovery_seconds = 0.0
    elif args.mode == "delayed-recovery":
        recovery_seconds = max(recovery_seconds, 30.0)
    elif args.mode == "rto-pass":
        recovery_seconds = min(recovery_seconds, 60.0)

    print(json.dumps(simulate("breach" if args.mode == "rto-breach" else "pass", recovery_seconds), indent=2))


if __name__ == "__main__":
    main()
