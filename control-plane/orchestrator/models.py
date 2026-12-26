from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class ExperimentState(str, Enum):
    PLANNED = "planned"
    RUNNING = "running"
    RECOVERING = "recovering"
    PASSED = "passed"
    FAILED = "failed"


@dataclass
class ExperimentStateModel:
    experiment_id: str
    failure_type: str
    service: str
    state: ExperimentState = ExperimentState.PLANNED
    failure_started: Optional[datetime] = None
    recovery_detected: Optional[datetime] = None
    recovered_at: Optional[datetime] = None

    def start_failure(self, timestamp: Optional[datetime] = None) -> None:
        self.state = ExperimentState.RUNNING
        self.failure_started = timestamp or datetime.now(timezone.utc)

    def detect_recovery(self, timestamp: Optional[datetime] = None) -> None:
        if self.state not in (ExperimentState.RUNNING, ExperimentState.RECOVERING):
            raise RuntimeError("recovery can only be detected while an experiment is running")
        self.state = ExperimentState.RECOVERING
        self.recovery_detected = timestamp or datetime.now(timezone.utc)

    def finish(self, passed: bool, timestamp: Optional[datetime] = None) -> None:
        self.state = ExperimentState.PASSED if passed else ExperimentState.FAILED
        if passed:
            self.recovered_at = timestamp or datetime.now(timezone.utc)
