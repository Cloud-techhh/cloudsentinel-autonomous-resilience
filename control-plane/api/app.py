import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from control_plane.ai import generate_mock_postmortem
from control_plane.audit import AuditHashChain
from control_plane.api.security import ApiSecurity
from control_plane.policy import evaluate_runbook
from control_plane.store import IncidentStore


class ExperimentCreate(BaseModel):
    failure_type: str = Field(min_length=3, max_length=100)
    service: str = Field(min_length=3, max_length=200)
    runbook_id: str = Field(min_length=3, max_length=100)
    human_approved: bool = False


class ExperimentResult(BaseModel):
    target_rto: float = Field(gt=0)
    actual_rto: float = Field(ge=0)
    target_rpo: int = Field(ge=0)
    actual_rpo: int = Field(ge=0)
    failed_requests: int = Field(ge=0)
    recovery_action: str = Field(min_length=3)


store = IncidentStore(os.getenv("CLOUDSENTINEL_DATABASE", "data/cloudsentinel.db"))
audit = AuditHashChain()
security = ApiSecurity()
metrics_lock = threading.Lock()
metrics = {"experiment_created_total": 0, "experiment_completed_total": 0, "experiment_failed_total": 0}

app = FastAPI(title="CloudSentinel Local Control Plane", version="0.3.0")
app.middleware("http")(security.middleware)


@app.get("/health")
def health() -> dict:
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/metrics")
def prometheus_metrics() -> Response:
    with metrics_lock:
        created = metrics["experiment_created_total"]
        completed = metrics["experiment_completed_total"]
        failed = metrics["experiment_failed_total"]
    text = "\n".join([
        "# HELP cloudsentinel_experiment_created_total Experiment creation count",
        "# TYPE cloudsentinel_experiment_created_total counter",
        f"cloudsentinel_experiment_created_total {created}",
        "# HELP cloudsentinel_experiment_completed_total Experiment completion count",
        "# TYPE cloudsentinel_experiment_completed_total counter",
        f"cloudsentinel_experiment_completed_total {completed}",
        "# HELP cloudsentinel_experiment_failed_total Failed experiment count",
        "# TYPE cloudsentinel_experiment_failed_total counter",
        f"cloudsentinel_experiment_failed_total {failed}",
    ]) + "\n"
    return Response(content=text, media_type="text/plain; version=0.0.4")


@app.post("/v1/experiments", status_code=201)
def create_experiment(request: ExperimentCreate, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict:
    decision = evaluate_runbook(request.runbook_id, request.human_approved)
    if not decision.allowed:
        raise HTTPException(status_code=403, detail=decision.reason)

    request_hash = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
    if idempotency_key:
        cached = store.get_idempotency(idempotency_key)
        if cached:
            if cached["request_hash"] != request_hash:
                raise HTTPException(status_code=409, detail="idempotency key reused with different payload")
            return cached["response_payload"]

    experiment_id = str(uuid.uuid4())
    payload = {
        "experiment_id": experiment_id,
        "failure_type": request.failure_type,
        "service": request.service,
        "runbook_id": request.runbook_id,
        "status": "planned",
        "created_by": "api",
    }
    incident = store.create_incident(experiment_id, payload)

    events = store.list_audit(experiment_id)
    previous = events[-1]["signature"] if events else None
    signature = audit.sign(experiment_id, "experiment.created", "api", payload, previous)
    store.append_audit(experiment_id, "experiment.created", "api", payload, signature)

    if idempotency_key:
        store.store_idempotency(idempotency_key, experiment_id, request_hash, incident)

    with metrics_lock:
        metrics["experiment_created_total"] += 1
    return incident


@app.get("/v1/experiments")
def list_experiments(limit: int = 100, cursor: str | None = None) -> dict:
    incidents = store.list_incidents(max(1, min(limit, 1000)))
    if cursor:
        incidents = [incident for incident in incidents if incident["experiment_id"] != cursor]
    next_cursor = incidents[-1]["experiment_id"] if len(incidents) == limit else None
    return {"incidents": incidents, "next_cursor": next_cursor}


@app.get("/v1/experiments/{experiment_id}")
def get_experiment(experiment_id: str) -> dict:
    incident = store.get_incident(experiment_id)
    if not incident:
        raise HTTPException(status_code=404, detail="experiment not found")
    return incident


@app.post("/v1/experiments/{experiment_id}/result")
def complete_experiment(experiment_id: str, result: ExperimentResult) -> dict:
    incident = store.get_incident(experiment_id)
    if not incident:
        raise HTTPException(status_code=404, detail="experiment not found")

    rto_passed = result.actual_rto <= result.target_rto
    rpo_passed = result.actual_rpo <= result.target_rpo
    passed = rto_passed and rpo_passed and result.failed_requests == 0
    payload = {
        **incident,
        "target_rto": result.target_rto,
        "actual_rto": result.actual_rto,
        "target_rpo": result.target_rpo,
        "actual_rpo": result.actual_rpo,
        "failed_requests": result.failed_requests,
        "recovery_action": result.recovery_action,
        "result": "passed" if passed else "failed",
    }

    updated = store.update_incident(experiment_id, payload, "passed" if passed else "failed")
    events = store.list_audit(experiment_id)
    previous = events[-1]["signature"] if events else None
    signature = audit.sign(experiment_id, "experiment.completed", "api", payload, previous)
    store.append_audit(experiment_id, "experiment.completed", "api", payload, signature)

    postmortem = generate_mock_postmortem(payload)
    updated["mock_postmortem"] = postmortem
    with metrics_lock:
        metrics["experiment_completed_total"] += 1
        if not passed:
            metrics["experiment_failed_total"] += 1
    return updated


@app.get("/v1/experiments/{experiment_id}/audit")
def get_audit(experiment_id: str) -> dict:
    events = store.list_audit(experiment_id)
    valid = audit.verify_chain(events)
    return {"valid": valid, "events": events}
