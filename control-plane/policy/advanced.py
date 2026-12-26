from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Iterable


class ApprovalDecision(str, Enum):
    APPROVED = "approved"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class Window:
    start_hour_utc: int
    end_hour_utc: int


@dataclass(frozen=True)
class ConcurrencyDecision:
    allowed: bool
    reason: str


def maintenance_window_allows(now: datetime, windows: Iterable[Window]) -> bool:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    utc_hour = now.astimezone(timezone.utc).hour
    return any(window.start_hour_utc <= utc_hour < window.end_hour_utc for window in windows)


def evaluate_concurrency(active_experiments: int, max_concurrent: int, active_service_experiments: int = 0, max_per_service: int = 1) -> ConcurrencyDecision:
    if active_experiments < 0 or max_concurrent < 1:
        return ConcurrencyDecision(False, "invalid concurrency configuration")
    if active_service_experiments >= max_per_service:
        return ConcurrencyDecision(False, "per-service concurrency limit reached")
    if active_experiments >= max_concurrent:
        return ConcurrencyDecision(False, "global concurrency limit reached")
    return ConcurrencyDecision(True, "concurrency capacity available")


def approval_required(risk: str, destructive: bool = False) -> bool:
    return destructive or risk in ("medium", "high")
