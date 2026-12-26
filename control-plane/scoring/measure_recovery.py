from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class RecoveryResult:
    failure_start: datetime
    replacement_ready: datetime
    request_failures: int
    rto_seconds: float
    rpo_seconds: int
    target_rto_seconds: int

    @property
    def passed(self) -> bool:
        return self.request_failures == 0 and self.rto_seconds <= self.target_rto_seconds


def measure_recovery(
    failure_start: datetime,
    replacement_ready: datetime,
    request_failures: int,
    rpo_seconds: int = 0,
    target_rto_seconds: int = 60,
) -> RecoveryResult:
    if replacement_ready < failure_start:
        raise ValueError("replacement Ready timestamp cannot precede failure start")
    if request_failures < 0:
        raise ValueError("request_failures cannot be negative")

    rto_seconds = (replacement_ready - failure_start).total_seconds()
    return RecoveryResult(
        failure_start=failure_start,
        replacement_ready=replacement_ready,
        request_failures=request_failures,
        rto_seconds=rto_seconds,
        rpo_seconds=rpo_seconds,
        target_rto_seconds=target_rto_seconds,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Calculate a CloudSentinel recovery objective result")
    parser.add_argument("--failure-start", required=True, help="ISO-8601 UTC timestamp")
    parser.add_argument("--replacement-ready", required=True, help="ISO-8601 UTC timestamp")
    parser.add_argument("--request-failures", type=int, default=0)
    args = parser.parse_args()

    failure_start = datetime.fromisoformat(args.failure_start.replace("Z", "+00:00"))
    replacement_ready = datetime.fromisoformat(args.replacement_ready.replace("Z", "+00:00"))
    result = measure_recovery(
        failure_start=failure_start,
        replacement_ready=replacement_ready,
        request_failures=args.request_failures,
    )

    print(
        f"RTO={result.rto_seconds:.3f}s, RPO={result.rpo_seconds}s, "
        f"request_failures={result.request_failures}, target_passed={result.passed}"
    )
