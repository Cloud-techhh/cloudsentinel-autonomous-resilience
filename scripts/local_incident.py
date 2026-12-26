import argparse
import json
import urllib.request
import urllib.error


def request(method: str, url: str, payload: dict | None = None, api_key: str = "local-development-api-key") -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": "application/json",
        "X-API-Key": api_key,
    })
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.loads(response.read())


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local incident end-to-end through the control-plane API")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--api-key", default="local-development-api-key")
    parser.add_argument("--actual-rto", type=float, required=True)
    parser.add_argument("--failed-requests", type=int, default=0)
    parser.add_argument("--idempotency-key", default="local-end-to-end-1")
    args = parser.parse_args()

    req = urllib.request.Request(
        f"{args.base_url}/v1/experiments",
        data=json.dumps({
            "failure_type": "pod-termination",
            "service": "cloudsentinel-test-workload",
            "runbook_id": "verify-replicas",
            "human_approved": False,
        }).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-API-Key": args.api_key, "Idempotency-Key": args.idempotency_key},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            incident = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise SystemExit(error.read().decode())

    experiment_id = incident["experiment_id"]
    completed = request("POST", f"{args.base_url}/v1/experiments/{experiment_id}/result", {
        "target_rto": 60.0,
        "actual_rto": args.actual_rto,
        "target_rpo": 0,
        "actual_rpo": 0,
        "failed_requests": args.failed_requests,
        "recovery_action": "verify-replicas",
    }, args.api_key)
    audit = request("GET", f"{args.base_url}/v1/experiments/{experiment_id}/audit", None, args.api_key)

    print(json.dumps({"incident": completed, "audit_valid": audit["valid"]}, indent=2))


if __name__ == "__main__":
    main()
