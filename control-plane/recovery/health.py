import time
import urllib.error
import urllib.request


class RecoveryTimeoutError(TimeoutError):
    pass


def count_failed_requests(attempted: int, succeeded: int) -> int:
    if attempted < 0 or succeeded < 0:
        raise ValueError("attempted and succeeded counts cannot be negative")
    if succeeded > attempted:
        raise ValueError("succeeded count cannot exceed attempted count")
    return attempted - succeeded


def verify_health(
    endpoint: str,
    timeout_seconds: float = 60.0,
    retry_interval_seconds: float = 1.0,
    consecutive_successes: int = 2,
    http_timeout_seconds: float = 2.0,
    monotonic_clock=time.monotonic,
    sleep=time.sleep,
) -> tuple[bool, float, int]:
    if timeout_seconds < 0:
        raise ValueError("timeout_seconds cannot be negative")
    if retry_interval_seconds < 0:
        raise ValueError("retry_interval_seconds cannot be negative")
    if consecutive_successes < 1:
        raise ValueError("consecutive_successes must be at least 1")

    start = monotonic_clock()
    deadline = start + timeout_seconds
    consecutive = 0
    failed_requests = 0

    while True:
        successful = False
        try:
            request = urllib.request.Request(endpoint, method="GET")
            with urllib.request.urlopen(request, timeout=http_timeout_seconds) as response:
                successful = 200 <= response.status < 300
        except (urllib.error.URLError, TimeoutError):
            pass

        if successful:
            consecutive += 1
        else:
            consecutive = 0
            failed_requests += 1

        if consecutive >= consecutive_successes:
            return True, monotonic_clock() - start, failed_requests

        if monotonic_clock() >= deadline:
            raise RecoveryTimeoutError(
                f"health endpoint {endpoint} did not recover within {timeout_seconds} seconds"
            )
        sleep(retry_interval_seconds)
