import argparse
import time
import urllib.request
import urllib.error


def send_request(endpoint: str, timeout: float) -> bool:
    try:
        with urllib.request.urlopen(endpoint, timeout=timeout) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, TimeoutError):
        return False


def run(endpoint: str, duration: float, interval: float, timeout: float) -> dict:
    start = time.monotonic()
    attempted = 0
    failed = 0
    while time.monotonic() - start < duration:
        attempted += 1
        if not send_request(endpoint, timeout):
            failed += 1
        time.sleep(interval)
    return {
        "endpoint": endpoint,
        "duration_seconds": round(time.monotonic() - start, 3),
        "attempted_requests": attempted,
        "failed_requests": failed,
        "success_requests": attempted - failed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CloudSentinel local synthetic traffic generator")
    parser.add_argument("--endpoint", default="http://127.0.0.1:8000/ready")
    parser.add_argument("--duration", type=float, default=60.0)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--timeout", type=float, default=2.0)
    args = parser.parse_args()
    print(run(args.endpoint, args.duration, args.interval, args.timeout))


if __name__ == "__main__":
    main()
