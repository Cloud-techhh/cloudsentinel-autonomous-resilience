from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True)
class RPOResult:
    target_seconds: int
    actual_seconds: int

    def passed(self) -> bool:
        return self.actual_seconds <= self.target_seconds


@dataclass(frozen=True)
class IncidentResult:
    experiment_id: str
    failure_type: str
    service: str
    target_rto: float
    actual_rto: float
    target_rpo: int
    actual_rpo: int
    failed_requests: int
    recovery_action: str
    result: Literal["passed", "failed"]
    timestamp: datetime

    def to_dict(self) -> dict:
        value = asdict(self)
        value["timestamp"] = self.timestamp.isoformat()
        return value
