"""Experiment sources. Recovery workers consume evidence and never inject a fault."""
from typing import Protocol

from control_plane.simulation.simulate import simulate


class ExperimentProvider(Protocol):
    def observe(self, incident: dict) -> dict: ...


class KubernetesSimulation:
    def __init__(self, seconds=38, baseline=None):
        self.seconds = seconds
        self.baseline = baseline

    def observe(self, incident):
        record = self.baseline or simulate("pass", self.seconds)
        if record["service"] != incident["workload"]:
            raise ValueError("unexpected workload")
        if self.baseline and (record["experiment_id"] != incident["incidentId"]
                              or record["failure_type"] != incident["signal"]):
            raise ValueError("unrelated evidence")
        if self.baseline:
            from datetime import datetime
            start = datetime.fromisoformat(record["failure_started"]).timestamp()
            recovered = datetime.fromisoformat(record["recovered_at"]).timestamp()
            if start != incident["failureAt"]:
                raise ValueError("baseline timestamp mismatch")
        else:
            recovered = incident["failureAt"] + record["actual_rto"]
        return dict(recoveredAt=recovered,
                    baselineReplay=bool(self.baseline),
                    ready=record.get("final_ready_replicas", 2),
                    replacement=record.get("recovered_at") is not None if self.baseline else True,
                    requests=record["attempted_requests"] if self.baseline else 100,
                    failures=record["failed_requests"], endpoint=record["failed_requests"] == 0 if self.baseline else True,
                    dataVerified=incident["signal"] == "data-loss" and not self.baseline,
                    checkpoint=(incident["failureAt"] - record["actual_rpo"]
                                if incident["signal"] == "data-loss" else None))


class FisEvidence:
    """Read the existing FIS runner's JSONL output through an injected trusted loader."""
    def __init__(self, load):
        self.load = load

    def observe(self, incident):
        rows = self.load(incident["incidentId"])
        original = set(rows[0]["original"])
        final = rows[-1]
        if rows[1]["experiment"] != incident["incidentId"] or "rto" not in final:
            raise ValueError("missing or unrelated FIS result")
        pods = next(r for r in reversed(rows) if "ready" in r)
        probes = next(r for r in reversed(rows) if "requests" in r)
        state = next(r["state"]["status"] for r in reversed(rows) if "state" in r)
        if state != "completed" or len(original) != 2:
            raise ValueError("incomplete FIS experiment")
        ready = set(pods["ready"])
        return dict(recoveredAt=incident["detectedAt"] + final["rto"],
                    ready=len(ready), replacement=len(ready-original) == 1 and ready == set(pods["active"]),
                    requests=probes["requests"], failures=probes["failed"],
                    endpoint=probes["failed"] == 0, checkpoint=None)
