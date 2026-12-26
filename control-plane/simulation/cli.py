import argparse
import json

from control_plane.ai import generate_mock_postmortem
from control_plane.policy import evaluate_runbook
from control_plane.simulation.simulate import simulate


def main() -> None:
    parser = argparse.ArgumentParser(description="CloudSentinel local resilience simulator")
    subcommands = parser.add_subparsers(dest="command", required=True)

    pod = subcommands.add_parser("pod-failure", help="Simulate a pod termination recovery")
    pod.add_argument("--recovery-seconds", type=float, default=38.0)
    pod.add_argument("--mode", choices=["rto-pass", "rto-breach"], default="rto-pass")

    policy = subcommands.add_parser("policy-check", help="Check a runbook policy decision")
    policy.add_argument("runbook_id")
    policy.add_argument("--human-approved", action="store_true")

    args = parser.parse_args()

    if args.command == "policy-check":
        decision = evaluate_runbook(args.runbook_id, args.human_approved)
        print(json.dumps({
            "allowed": decision.allowed,
            "runbook_id": decision.runbook_id,
            "risk": decision.risk.value if decision.risk else None,
            "human_approval_required": decision.human_approval_required,
            "reason": decision.reason,
        }, indent=2))
        return

    mode = "breach" if args.mode == "rto-breach" else "pass"
    incident = simulate(mode, args.recovery_seconds)
    incident["mock_postmortem"] = generate_mock_postmortem(incident)
    print(json.dumps(incident, indent=2))


if __name__ == "__main__":
    main()
