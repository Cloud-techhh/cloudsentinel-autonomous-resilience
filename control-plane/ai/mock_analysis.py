from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class AIAnalysis:
    probable_cause: str
    impact: str
    recommended_action: str
    prevention_steps: list[str]
    confidence: float

    def to_dict(self) -> dict:
        return {
            "probable_cause": self.probable_cause,
            "impact": self.impact,
            "recommended_action": self.recommended_action,
            "prevention_steps": self.prevention_steps,
            "confidence": self.confidence,
        }


def validate_analysis_schema(value: dict) -> bool:
    required = {
        "probable_cause",
        "impact",
        "recommended_action",
        "prevention_steps",
        "confidence",
    }
    if set(value) != required:
        return False
    if not isinstance(value["probable_cause"], str) or not isinstance(value["impact"], str):
        return False
    if not isinstance(value["recommended_action"], str):
        return False
    if not isinstance(value["prevention_steps"], list):
        return False
    if not all(isinstance(step, str) for step in value["prevention_steps"]):
        return False
    if not isinstance(value["confidence"], (int, float)):
        return False
    return 0.0 <= float(value["confidence"]) <= 1.0


def generate_mock_postmortem(incident: dict) -> dict:
    recovered = incident.get("actual_rto", 999) <= incident.get("target_rto", 60)
    result = {
        "probable_cause": "Kubernetes pod instance became unavailable; the predefined pod replacement path was exercised.",
        "impact": "One backend pod was unavailable, but the remaining replica preserved service availability." if recovered else "The workload did not meet the RTO objective and recovery impact exceeded the target.",
        "recommended_action": "No automated action: continue reviewing the Kubernetes pod replacement runbook." if recovered else "Verify the workload and invoke only the allowlisted verify-health-endpoint runbook.",
        "prevention_steps": [
            "Add disruption limits and review pod placement.",
            "Retain synthetic health checks during future experiments.",
            "Review node capacity and readiness probe thresholds.",
        ],
        "confidence": 0.82,
    }
    if not validate_analysis_schema(result):
        raise ValueError("mock AI analysis violates output schema")
    return result
