"""Local operations view. No recovery provider, arbitrary report paths or cloud writes."""
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock
import json
import os
import time
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

from control_plane.scoring import resilience_score
from control_plane.simulation.operations_demo import OperationsDemo
from control_plane.telemetry.incidents import Journal, series, transition
from control_plane.telemetry.discovery import ACCOUNT, CLUSTER, REGION
from scripts.read_telemetry import snapshot

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT/"reports"
STATIC = ROOT/"dashboard"


def evidence(path):
    try:
        return json.loads((REPORTS/path).read_text())
    except (OSError, ValueError):
        return {}


def timestamp(iso):
    return int(datetime.fromisoformat(iso).timestamp())


class Readings:
    """One read per five minutes at most. External inputs cannot select a profile or resource."""
    def __init__(self, enabled=False):
        self.enabled = enabled
        self.lock = Lock()
        self.next = 0
        self.latest = None
        self.error = False

    def get(self):
        with self.lock:
            if self.enabled and time.monotonic() >= self.next:
                self.next = time.monotonic()+300
                try:
                    import boto3
                    self.latest = snapshot(boto3.Session(profile_name="cloudsentinel-admin",region_name=REGION))
                    self.error = False
                except Exception:
                    self.error = True
            row = self.latest or evidence("telemetry/live.json")
            age = int(time.time()) - row.get("retrievedAt",0)
            mode = "live" if self.latest and not self.error else "snapshot" if row else "unavailable"
            return dict(row, sourceMode=mode, stale=self.error or not 0<=age<=600,
                        liveReadFailed=self.error)


def archive(demo):
    recovery, recommendations, costs, audit = [], [], [], []
    baseline = evidence("eks-baseline-20261224.json")
    if baseline:
        n, failed = baseline["attempted_requests"],baseline["failed_requests"]
        rto,target = baseline["actual_rto"],baseline["target_rto"]
        recovery.append(dict(name="EKS pod replacement",at=timestamp(baseline["recovered_at"]),
                             status=baseline["result"],rtoSeconds=rto,targetSeconds=target,
                             score=resilience_score(rto<=target,None,failed,n) if n else None,
                             availability=100*(n-failed)/n if n else None,failedRequests=failed,
                             evidenceType="live",historical=True))
    for path, label in [("ai/success.json","Recovery workflow"),("local-ai/deployed/success.json","Indexed recovery")]:
        result=evidence(path).get("result",{}).get("result")
        if result:
            recovery.append(dict(name=label,at=int(result["detail"]["detectedAt"]),status=result["status"],
                rtoSeconds=float(result["rtoSeconds"]),targetSeconds=float(result["targetRtoSeconds"]),
                score=float(result["resilienceScore"]),availability=float(result["availability"]),
                failedRequests=int(result["requestFailures"]),evidenceType="synthetic",historical=True))
    for name,record in evidence("hardening/kind.json").items():
        audit.append(dict(at=int(record["audit"][-1]["payload"]["time"]),action="Kind · "+name,
                          status=record["outcome"],evidenceType="synthetic"))
    for event in evidence("healing/deployed/live/results.json").get("reports",[]):
        report=event["report"]
        audit.append(dict(at=report["observed"],action=report["kind"],status=event["status"],
                          evidenceType="synthetic",verification="historical HMAC key deleted"))
    dr=demo["drEvidence"]
    verified=dr["status"]=="verified"
    source=evidence("dr/csdr-3388118f7c4b/result.json") if verified else {}
    dr=dict(status=dr["status"],rtoSeconds=dr.get("rto"),rpoSeconds=dr.get("rpo"),
            score=source.get("resilienceScore"),integrity="Verified" if verified else "Unavailable",
            rows=dr.get("rows"),phases=dr.get("verifiedPhases"),evidenceType="synthetic" if verified else "unavailable",
            environment="Local PostgreSQL",awsRestoration="deferred")
    for path,title,kind in [("local-ai/inference.json","Pod recovery","simulated"),
                          ("dr/csdr-3388118f7c4b/advisory.json","PostgreSQL recovery","synthetic")]:
        doc=evidence(path)
        report=doc.get("report",doc)
        if report.get("status")=="advisory":
            analysis=report["analysis"]
            recommendations.append(dict(title=title,detail=analysis["probable_cause"]+". "+analysis["impact"],
                action=analysis["recommended_action"],provider="Ollama",evidenceType=kind,historical=True))
    for path,label,field in [("healing/deployed/live/usage.json","Assessment Lambda","estimatedLambdaUSD"),
                              ("dr/cancellation/cost.json","Cancelled DR safeguards","approximateUSDIncludingWatch")]:
        value=evidence(path).get(field)
        if value is not None:
            costs.append(dict(name=label,usd=value,period="historical estimate",evidenceType="live"))
    costs.append(dict(name="Telemetry extension",usd=0.28,period="monthly estimate",evidenceType="simulated"))
    metrics=demo["metrics"]
    if demo["incidentId"]:
        audit.append(dict(at=demo["expiresAt"]-120,action="Local recovery rehearsal",status=demo["status"],
                          evidenceType="simulated"))
        if metrics:
            recovery.append(dict(name="Local rehearsal",at=demo["expiresAt"]-120,status=demo["status"],
                rtoSeconds=metrics["rtoSeconds"],targetSeconds=metrics["targetRtoSeconds"],
                score=metrics["resilienceScore"],availability=metrics["availability"],
                failedRequests=metrics["requestFailures"],evidenceType="simulated"))
    graph=evidence("discovery/inventory.json")
    bench=evidence("hardening/held-out.json")
    return dict(recovery=sorted(recovery,key=lambda x:-x["at"]),audit=sorted(audit,key=lambda x:-x["at"]),
                recommendations=recommendations,dr=dr,costs=costs,
                discovery={k:graph[k] for k in ("graph","timestamp","singlePoints") if k in graph},
                benchmark={k:bench[k] for k in ("recall","falsePositiveRate","medianLeadSeconds","windows") if k in bench})


class History:
    def __init__(self):
        self.remote = os.getenv("CLOUDSENTINEL_HISTORY_READS") == "1"
        self.lock = Lock()
        self.states = {}
        self.events = []
        self.next = 0
        self.source = "preview"

    def page(self, view, cursor):
        if not self.remote:
            raise HTTPException(503, "History reads disabled")
        if cursor is not None and (len(cursor)>512 or not cursor.startswith(view+"/")):
            raise HTTPException(422, "Invalid cursor")
        try:
            import boto3
            session = boto3.Session(profile_name="cloudsentinel-admin", region_name=REGION)
            identity = session.client("sts").get_caller_identity()
            if identity["Arn"] != f"arn:aws:iam::{ACCOUNT}:user/cloudsentinel-admin":
                raise PermissionError
            table = session.resource("dynamodb").Table(CLUSTER+"-monitor-incidents")
            return Journal(table, "live").page(view, int(time.time()), cursor)
        except Exception:
            raise HTTPException(503, "History unavailable") from None

    def rows(self, telemetry):
        rows = []
        for kind in ("synthetic","simulated"):
            rows.extend(evidence("telemetry/"+kind+"-events.json").get("rows",[]))
        with self.lock:
            if self.remote and time.monotonic() >= self.next:
                self.next = time.monotonic()+300
                try:
                    self.events = self.page("event", None)["rows"]
                    self.source = "DynamoDB"
                except HTTPException:
                    self.events = []
                    self.source = "unavailable"
            if not self.remote and not telemetry["stale"] and telemetry["sourceMode"]=="live":
                for reading in telemetry.get("readings",[]):
                    key = series(reading)
                    state, change = transition(self.states.get(key), reading)
                    if state:
                        self.states[key] = state
                    if change:
                        self.events.append(dict(change,preview=True))
                self.events = self.events[-50:]
            rows.extend(self.events)
        return sorted(rows,key=lambda x:-x["observedAt"])


@asynccontextmanager
async def lifespan(application):
    application.state.demo=OperationsDemo()
    application.state.history=History()
    application.state.readings=Readings(os.getenv("CLOUDSENTINEL_LIVE_READS")=="1")
    try:
        yield
    finally:
        application.state.demo.close()


app=FastAPI(title="CloudSentinel local operations",version="1.0",lifespan=lifespan,
            docs_url=None,redoc_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1"])


@app.middleware("http")
async def browser_boundary(request:Request,call_next):
    origin=request.headers.get("origin")
    if (origin and origin!="http://"+request.headers.get("host","")) or (
        request.method=="POST" and (request.headers.get("x-cloudsentinel")!="dashboard" or
        request.headers.get("content-type","").split(";")[0]!="application/json")):
        return JSONResponse({"detail":"local JSON requests only"},status_code=403)
    response=await call_next(request)
    response.headers["Cache-Control"]="no-store"
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Content-Security-Policy"]=(
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    return response


@app.get("/",include_in_schema=False)
def home():
    return FileResponse(STATIC/"index.html")


@app.get("/dashboard.js",include_in_schema=False)
def javascript():
    return FileResponse(STATIC/"dashboard.js",media_type="text/javascript")


@app.get("/dashboard.css",include_in_schema=False)
def styles():
    return FileResponse(STATIC/"dashboard.css")


@app.get("/api/dashboard")
def dashboard():
    tele=app.state.readings.get()
    demo=app.state.demo.status()
    return dict(telemetry=tele,incidents=app.state.history.rows(tele),historySource=app.state.history.source,demo=demo,**archive(demo))


@app.get("/api/telemetry")
def telemetry():
    return app.state.readings.get()


@app.get("/api/incidents")
def incidents(evidenceType:Literal["live","synthetic","simulated"]|None=None):
    return [r for r in app.state.history.rows(telemetry()) if not evidenceType or r["evidenceType"]==evidenceType]


@app.get("/api/history")
def persisted(view:Literal["state","event"]="event", cursor:str|None=None):
    return app.state.history.page(view, cursor)


@app.get("/api/demo")
def rehearsal():
    return app.state.demo.status()


@app.get("/api/{module}")
def component(module:Literal["recovery","dr","audit","costs","recommendations","discovery","benchmark"]):
    return archive(rehearsal())[module]


class Start(BaseModel):
    model_config=ConfigDict(extra="forbid")


class Decision(Start):
    incidentId:str


@app.post("/api/demo/start")
def start(body:Start):
    try:
        return app.state.demo.start()
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc


@app.post("/api/demo/{decision}")
def decide(decision:Literal["approve","deny","stop"],body:Decision):
    try:
        return app.state.demo.decide(body.incidentId,decision)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc
