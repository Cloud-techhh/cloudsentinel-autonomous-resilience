"""Skeleton Lambda-style recovery verifier. No AWS calls or recovery execution."""


def verify_recovery(event: dict, context: object | None = None) -> dict:
    incident = event.get("incident", {})
    runbook_id = event.get("runbookId")

    approved_runbooks = {"kubernetes-pod-replacement-v1"}
    if runbook_id not in approved_runbooks:
        return {"verified": False, "reason": "Runbook not approved"}

    return {
        "verified": bool(incident.get("replacementReady") and incident.get("readyReplicaCount") == 2),
        "runbookId": runbook_id,
    }
