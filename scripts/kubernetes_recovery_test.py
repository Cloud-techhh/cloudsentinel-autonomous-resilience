import argparse
import json
import subprocess
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone


def run(command: list[str]) -> str:
    return subprocess.run(command, check=True, text=True, capture_output=True).stdout.strip()


def get_pods(namespace: str) -> list[str]:
    output = run([
        "kubectl", "-n", namespace, "get", "pods",
        "-l", "app.kubernetes.io/name=cloudsentinel-test-workload",
        "-o", "jsonpath={range .items[*]}{.metadata.name}{'\\n'}{end}",
    ])
    return [name for name in output.splitlines() if name]


def ready_count(namespace: str) -> int:
    output = run([
        "kubectl", "-n", namespace, "get", "deployment", "cloudsentinel-test-workload",
        "-o", "jsonpath={.status.readyReplicas}",
    ])
    return int(output or 0)


def endpoint_ok(endpoint: str) -> bool:
    try:
        with urllib.request.urlopen(endpoint, timeout=1.0) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, TimeoutError):
        return False


def test(namespace: str, target_rto: float, health_endpoint: str) -> dict:
    pods = get_pods(namespace)
    if len(pods) < 2:
        raise RuntimeError(f"expected at least 2 pods, found {pods}")

    replacement_before = set(pods)
    failed_requests = 0
    attempted_requests = 0

    start = time.monotonic()
    failure_started = datetime.now(timezone.utc).isoformat()
    run(["kubectl", "-n", namespace, "delete", "pod", pods[0], "--wait=false"])

    deadline = start + target_rto
    recovered_at = None
    while time.monotonic() <= deadline:
        attempted_requests += 1
        if not endpoint_ok(health_endpoint):
            failed_requests += 1

        if ready_count(namespace) >= 2:
            current = set(get_pods(namespace))
            replacement_ready = current - replacement_before
            if replacement_ready:
                recovered_at = time.monotonic()
                break
        time.sleep(0.25)

    if recovered_at is None:
        actual_rto = target_rto
        result = "failed"
    else:
        actual_rto = round(recovered_at - start, 3)
        result = "passed" if actual_rto <= target_rto and failed_requests == 0 else "failed"

    return {
        "experiment_id": f"local-pod-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
        "failure_type": "pod-termination",
        "service": "cloudsentinel-test-workload",
        "target_rto": target_rto,
        "actual_rto": actual_rto,
        "target_rpo": 0,
        "actual_rpo": 0,
        "failed_requests": failed_requests,
        "attempted_requests": attempted_requests,
        "recovery_action": "kubernetes-recreated-pod",
        "result": result,
        "failure_started": failure_started,
        "recovered_at": datetime.now(timezone.utc).isoformat() if recovered_at is not None else None,
        "final_ready_replicas": ready_count(namespace),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local Kubernetes pod recovery test")
    parser.add_argument("--namespace", default="default")
    parser.add_argument("--target-rto", type=float, default=60.0)
    parser.add_argument("--health-endpoint", default="http://127.0.0.1:8001/ready")
    args = parser.parse_args()
    print(json.dumps(test(args.namespace, args.target_rto, args.health_endpoint), indent=2))


if __name__ == "__main__":
    main()
