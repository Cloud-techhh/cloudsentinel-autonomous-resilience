"""Process-local rehearsal. No cloud client, kubeconfig, shell or recovery credentials."""
from copy import deepcopy
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid

from control_plane.orchestrator.providers import KubernetesSimulation
from control_plane.orchestrator.recovery import measure
from control_plane.recovery.assessment import classify
from control_plane.recovery.healing import Approval, Healer
from control_plane.telemetry.discovery import APP
from scripts.verify_dr_evidence import verify


def _postgres():
    folder = Path(__file__).resolve().parents[2] / "reports/dr/csdr-3388118f7c4b"
    meta = dict(environment="historical local PostgreSQL", evidenceType="synthetic", run=folder.name)
    try:
        # SQLite may allocate sidecars even on a read-only connection.
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("result.json", "ledger.jsonl", "audit.json", "audit.sqlite"):
                shutil.copyfile(folder / name, Path(tmp) / name)
            return dict(meta, status="verified", **verify(Path(tmp)))
    except (OSError, sqlite3.Error, RuntimeError, ValueError, KeyError, IndexError, TypeError):
        return dict(meta, status="unavailable")


class _Replicas:
    def __init__(self):
        self.replaced = False

    def observe(self):
        pods = {"survivor": {"ready": True}}
        pods["replacement" if self.replaced else "failed"] = {"ready": self.replaced}
        return dict(uid="fixture", generation=1, desired=2, pods=pods, endpoint=True, pdbMinimum=1)

    def evict(self, uid, pod):
        if self.replaced or uid != "failed" or pod["ready"]:
            raise RuntimeError("unexpected target")
        self.replaced = True


class OperationsDemo:
    """A simulated operator decision has no authority outside this in-memory workload."""
    def __init__(self):
        self._lock = threading.RLock()
        self._tmp = tempfile.TemporaryDirectory()
        self._dr = _postgres()
        self._state = self._empty()

    def close(self):
        with self._lock:
            self._tmp.cleanup()

    def _empty(self):
        return dict(incidentId=None, status="idle", evidenceType="simulated", classification=None,
                    recommendation=None, steps=[], verified=False, metrics={}, drEvidence=self._dr)

    def _step(self, stage, detail, status="passed"):
        self._state["steps"].append(dict(stage=stage, status=status, detail=detail))

    def status(self):
        with self._lock:
            if self._state["status"] == "pending" and time.time() >= self._state["expiresAt"]:
                self._state["status"] = "stopped"
                self._step("Approval", "Decision expired. No remediation attempted.", "stopped")
            return deepcopy(self._state)

    def start(self):
        with self._lock:
            if self.status()["status"] == "pending":
                raise ValueError("An incident is already pending")
            now = int(time.time())
            rows = [dict(uid="fixture", generation=1, at=now-offset, desired=2,
                         pods={"survivor":"ready", "failed":"crash"}, cpu=43, memory=48,
                         endpoint=True, pdb=True) for offset in (30, 15, 0)]
            report = classify(rows, now)
            if report["action"] != "restart-workload" or report["target"] != "failed" or report["impact"]:
                raise ValueError("Unsafe recovery recommendation")
            self._state = dict(self._empty(), incidentId="demo-"+uuid.uuid4().hex,
                               status="pending", classification=report["kind"],
                               recommendation=report["action"], expiresAt=now+120)
            self._step("Detection", "One crash-looping replica across three simulated observations.")
            self._step("Recommendation", "Replace only the unhealthy replica. One ready survivor remains.")
            return self.status()

    def decide(self, incident_id, decision):
        with self._lock:
            state = self.status()
            if (state["status"] != "pending" or state["incidentId"] != incident_id
                    or decision not in ("approve", "deny", "stop")):
                raise ValueError("Invalid or expired simulation decision")
            if decision != "approve":
                outcome = "denied" if decision == "deny" else "stopped"
                self._state["status"] = outcome
                self._step("Approval", "No replica was changed.", outcome)
                return self.status()
            self._state["status"] = "failed"  # consume approval even if processing fails
            self._step("Approval", "Local simulation approved. No AWS permissions granted.")
            decision_at = time.time()
            approval = Approval(incident_id, state["recommendation"], "failed",
                                "simulated-operator", state["expiresAt"])
            replicas = _Replicas()
            runner = Healer(replicas, Path(self._tmp.name)/"simulation.sqlite",
                            lambda key: approval if key == incident_id else None,
                            lambda: time.time() >= state["expiresAt"], timeout=2)
            result = runner.execute(incident_id, approval.action, binding={"uid":"fixture","generation":1})
            trail = runner.store.list_audit(incident_id)
            if not trail or not runner.audit.verify_chain(trail) or result != "passed" or not replicas.replaced:
                self._step("Recovery", "Policy, audit or health check failed.", "failed")
                return self.status()
            self._step("Recovery", "One simulated replica replaced. Local audit chain verified.")
            incident = dict(workload=APP, incidentId=incident_id, signal="health-failure",
                            failureAt=decision_at, detectedAt=decision_at)
            sample = KubernetesSimulation().observe(incident)
            sample.update(ready=sum(p["ready"] for p in replicas.observe()["pods"].values()),
                          replacement=replicas.replaced, endpoint=replicas.observe()["endpoint"])
            metrics = measure(incident, sample)
            ok = metrics["status"] == "passed" and metrics["verified"]
            self._state.update(status="passed" if ok else "failed", verified=ok, metrics=metrics)
            self._step("Verification", "Two replicas ready. RTO is modeled from the approval event."
                       if ok else "Recovery target missed.", self._state["status"])
            return self.status()
