import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional


class IncidentStore:
    def __init__(self, database_path: str = "data/cloudsentinel.db") -> None:
        self.database_path = database_path
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @contextmanager
    def _get_connection(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._lock, self._get_connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS incidents (
                    experiment_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    experiment_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    previous_hash TEXT,
                    signature TEXT NOT NULL,
                    FOREIGN KEY(experiment_id) REFERENCES incidents(experiment_id)
                );
                CREATE TABLE IF NOT EXISTS experiment_leases (
                    experiment_id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    lease_version INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS idempotency_keys (
                    idempotency_key TEXT PRIMARY KEY,
                    experiment_id TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    response_payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(experiment_id) REFERENCES incidents(experiment_id)
                );
                CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents(status);
                CREATE INDEX IF NOT EXISTS idx_audit_experiment ON audit_events(experiment_id, sequence);
            """)

    def create_incident(self, experiment_id: str, payload: dict) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        status = payload.get("status", "planned")
        with self._lock, self._get_connection() as connection:
            connection.execute(
                "INSERT INTO incidents(experiment_id,payload,status,created_at,updated_at) VALUES(?,?,?,?,?)",
                (experiment_id, json.dumps(payload, sort_keys=True), status, now, now),
            )
        return self.get_incident(experiment_id)

    def get_incident(self, experiment_id: str) -> Optional[dict]:
        with self._lock, self._get_connection() as connection:
            row = connection.execute(
                "SELECT payload,status,created_at,updated_at FROM incidents WHERE experiment_id=?",
                (experiment_id,),
            ).fetchone()
        if row is None:
            return None
        result = json.loads(row["payload"])
        result.update({"status": row["status"], "created_at": row["created_at"], "updated_at": row["updated_at"]})
        return result

    def update_incident(self, experiment_id: str, payload: dict, status: str) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._get_connection() as connection:
            cursor = connection.execute(
                "UPDATE incidents SET payload=?,status=?,updated_at=? WHERE experiment_id=?",
                (json.dumps(payload, sort_keys=True), status, now, experiment_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"unknown experiment: {experiment_id}")
        return self.get_incident(experiment_id)

    def list_incidents(self, limit: int = 100) -> list[dict]:
        limit = max(1, min(limit, 1000))
        with self._lock, self._get_connection() as connection:
            rows = connection.execute(
                "SELECT payload,status,created_at,updated_at FROM incidents ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {**json.loads(row["payload"]), "status": row["status"], "created_at": row["created_at"], "updated_at": row["updated_at"]}
            for row in rows
        ]

    def append_audit(self, experiment_id: str, event_type: str, actor: str, payload: dict, signature: str) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._get_connection() as connection:
            previous = connection.execute(
                "SELECT signature FROM audit_events WHERE experiment_id=? ORDER BY sequence DESC LIMIT 1",
                (experiment_id,),
            ).fetchone()
            previous_hash = previous["signature"] if previous else None
            cursor = connection.execute(
                "INSERT INTO audit_events(experiment_id,event_type,actor,payload,recorded_at,previous_hash,signature) VALUES(?,?,?,?,?,?,?)",
                (experiment_id, event_type, actor, json.dumps(payload, sort_keys=True), now, previous_hash, signature),
            )
            sequence = cursor.lastrowid
        return {"sequence": sequence, "experiment_id": experiment_id, "event_type": event_type, "recorded_at": now, "previous_hash": previous_hash}

    def list_audit(self, experiment_id: str) -> list[dict]:
        with self._lock, self._get_connection() as connection:
            rows = connection.execute(
                "SELECT sequence,experiment_id,event_type,actor,payload,recorded_at,previous_hash,signature FROM audit_events WHERE experiment_id=? ORDER BY sequence",
                (experiment_id,),
            ).fetchall()
        return [dict(row) | {"payload": json.loads(row["payload"])} for row in rows]

    def get_idempotency(self, idempotency_key: str) -> Optional[dict]:
        with self._lock, self._get_connection() as connection:
            row = connection.execute(
                "SELECT experiment_id,request_hash,response_payload,created_at FROM idempotency_keys WHERE idempotency_key=?",
                (idempotency_key,),
            ).fetchone()
        if row is None:
            return None
        return {
            "experiment_id": row["experiment_id"],
            "request_hash": row["request_hash"],
            "response_payload": json.loads(row["response_payload"]),
            "created_at": row["created_at"],
        }

    def store_idempotency(self, idempotency_key: str, experiment_id: str, request_hash: str, response_payload: dict) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._get_connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO idempotency_keys(idempotency_key,experiment_id,request_hash,response_payload,created_at) VALUES(?,?,?,?,?)",
                (idempotency_key, experiment_id, request_hash, json.dumps(response_payload, sort_keys=True), now),
            )
