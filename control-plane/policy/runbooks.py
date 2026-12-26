from dataclasses import dataclass
from enum import Enum
from typing import Literal


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


APPROVED_RUNBOOKS = {
    "restart-workload": RiskLevel.MEDIUM,
    "verify-replicas": RiskLevel.LOW,
    "verify-health-endpoint": RiskLevel.LOW,
    "mark-recovery-failed": RiskLevel.LOW,
    "restore-data-snapshot": RiskLevel.HIGH,
}


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    runbook_id: str
    risk: RiskLevel | None
    reason: str
    human_approval_required: bool = False


def evaluate_runbook(runbook_id: str, human_approved: bool = False) -> PolicyDecision:
    risk = APPROVED_RUNBOOKS.get(runbook_id)
    if risk is None:
        return PolicyDecision(False, runbook_id, None, "runbook is not allowlisted")

    requires_approval = risk in (RiskLevel.MEDIUM, RiskLevel.HIGH)
    if requires_approval and not human_approved:
        return PolicyDecision(
            False,
            runbook_id,
            risk,
            "human approval is required",
            human_approval_required=True,
        )

    return PolicyDecision(True, runbook_id, risk, "runbook is allowed")
