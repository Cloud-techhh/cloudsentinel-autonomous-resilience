"""Local SQLite warning outbox. Remote delivery is separate from discovery."""
import hashlib
import json

from control_plane.store.sqlite_store import IncidentStore
from .discovery import APP,BASE


class Snapshots(IncidentStore):
    def _initialize(self):
        super()._initialize()
        with self._get_connection() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS snapshots(
                observed INTEGER PRIMARY KEY, graph TEXT NOT NULL, risks TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS warning_state(
                resource TEXT PRIMARY KEY, observed INTEGER NOT NULL, active INTEGER NOT NULL);
            """)

    def persist(self,now,graph,risks):
        emitted=[]
        with self._get_connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO snapshots VALUES (?,?,?)",
                       (now,json.dumps(vars(graph)),json.dumps(risks,allow_nan=False)))
            for r in risks:
                resource=r["node"]+"/"+r["metric"]
                prev=db.execute("SELECT observed,active FROM warning_state WHERE resource=?",(resource,)).fetchone()
                state=r["observation"]["state"]
                if (prev and prev[0]>=now) or state=="unknown":
                    continue
                if prev and prev[1] and not r["observation"].get("clear", True):
                    continue
                active=state in ("warning","saturated")
                db.execute("INSERT OR REPLACE INTO warning_state VALUES (?,?,?)",(resource,now,active))
                if active and not (prev and prev[1]):
                    key="warning-"+hashlib.sha256(f"{resource}:{now}".encode()).hexdigest()[:24]
                    warning=dict(incidentId=key,status="warning",observed=now,risk=r)
                    db.execute("INSERT INTO incidents VALUES (?,?,?,?,?)",
                               (key,json.dumps(warning),"warning",str(now),str(now)))
                    emitted.append(warning)
        return emitted


def event_entry(warning, *, simulation=False):
    # Predictions must not be treated as observed failures. Only explicit test
    # replays can enter the existing approval-gated recovery route.
    if simulation:
        detail=dict(incidentId=warning["incidentId"],workload=APP,provider="kubernetes-simulation",
                    signal="health-failure",failureAt=warning["observed"],detectedAt=warning["observed"])
        kind="CloudSentinel Incident v1"
    else:
        detail=warning
        kind="CloudSentinel Early Warning v1"
    return dict(EventBusName=BASE,Source="cloudsentinel.dev",DetailType=kind,Detail=json.dumps(detail))


def publish(client, warning, *, simulation=False):
    response=client.put_events(Entries=[event_entry(warning,simulation=simulation)])
    if response["FailedEntryCount"]:
        raise RuntimeError("EventBridge delivery failed")
    return response["Entries"][0]["EventId"]
