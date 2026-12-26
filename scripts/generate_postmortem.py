import argparse
import json
from pathlib import Path


def generate(result: dict) -> str:
    return f"""# Incident Postmortem

- Incident/experiment ID: {result.get('experiment_id', 'unknown')}
- Failure type: {result.get('failure_type', 'unknown')}
- Service: {result.get('service', 'unknown')}
- Failure start: {result.get('failure_started', 'unknown')}
- Recovered at: {result.get('recovered_at', 'unknown')}
- Target RTO: {result.get('target_rto', 'unknown')} seconds
- Actual RTO: {result.get('actual_rto', 'unknown')} seconds
- Target RPO: {result.get('target_rpo', 'unknown')} seconds
- Actual RPO: {result.get('actual_rpo', 'unknown')} seconds
- Failed requests: {result.get('failed_requests', 'unknown')}
- Final Ready replicas: {result.get('final_ready_replicas', 'unknown')}
- Recovery action: {result.get('recovery_action', 'unknown')}
- Result: {result.get('result', 'unknown')}

## Probable Cause

The incident result indicates a workload pod interruption and Kubernetes replacement behavior.

## Impact

No persistent data loss is expected for the stateless test workload.

## Follow-up Actions

- Preserve incident evidence.
- Review stop conditions.
- Improve monitoring and synthetic coverage.
- Select only an allowlisted runbook for future recovery.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a local CloudSentinel postmortem")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    result = json.loads(Path(args.input).read_text())
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(generate(result))
    print(str(output))


if __name__ == "__main__":
    main()
