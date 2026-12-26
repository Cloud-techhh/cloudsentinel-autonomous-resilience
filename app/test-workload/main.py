import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
import threading
import time

_ready_state = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _ready_state
    _ready_state = True
    try:
        yield
    finally:
        _ready_state = False


app = FastAPI(title="CloudSentinel Test Workload", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "healthy"}


@app.get("/ready")
def readiness() -> JSONResponse:
    if not _ready_state:
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    return JSONResponse(status_code=200, content={"status": "ready"})


@app.get("/api/test")
def test_api() -> dict[str, object]:
    return {
        "service": "cloudsentinel-test-workload",
        "pod": os.getenv("HOSTNAME", "unknown"),
        "message": "resilience test endpoint",
    }


_metrics_lock = threading.Lock()
_request_total = 0
_request_failures = 0


@app.middleware("http")
async def count_requests(request: Request, call_next):
    global _request_total, _request_failures
    with _metrics_lock:
        _request_total += 1
    response = await call_next(request)
    if response.status_code >= 400:
        with _metrics_lock:
            _request_failures += 1
    return response


@app.get("/metrics")
def metrics() -> Response:
    with _metrics_lock:
        total = _request_total
        failures = _request_failures
    text = "\n".join([
        "# HELP cloudsentinel_workload_requests_total Total workload HTTP requests",
        "# TYPE cloudsentinel_workload_requests_total counter",
        f"cloudsentinel_workload_requests_total {total}",
        "# HELP cloudsentinel_workload_request_failures_total Failed workload HTTP requests",
        "# TYPE cloudsentinel_workload_request_failures_total counter",
        f"cloudsentinel_workload_request_failures_total {failures}",
    ]) + "\n"
    return Response(content=text, media_type="text/plain; version=0.0.4")
