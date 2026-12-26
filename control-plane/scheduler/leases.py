from contextlib import closing
import sqlite3
from datetime import datetime, timedelta, timezone


class ExperimentLeaseManager:
    def __init__(self, database_path: str) -> None:
        self.database_path = database_path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def acquire(self, experiment_id: str, owner: str, lease_seconds: int = 300) -> bool:
        if lease_seconds < 1:
            raise ValueError("lease_seconds must be positive")
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=lease_seconds)).isoformat()

        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT owner,expires_at,lease_version FROM experiment_leases WHERE experiment_id=?",
                (experiment_id,),
            ).fetchone()
            if row:
                owner_name, expires_at, version = row
                if datetime.fromisoformat(expires_at) > now and owner_name != owner:
                    return False
                connection.execute(
                    "UPDATE experiment_leases SET owner=?,expires_at=?,lease_version=? WHERE experiment_id=?",
                    (owner, expires, version + 1, experiment_id),
                )
            else:
                connection.execute(
                    "INSERT INTO experiment_leases(experiment_id,owner,expires_at,lease_version) VALUES(?,?,?,1)",
                    (experiment_id, owner, expires),
                )
        return True

    def release(self, experiment_id: str, owner: str) -> bool:
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "DELETE FROM experiment_leases WHERE experiment_id=? AND owner=?",
                (experiment_id, owner),
            )
        return cursor.rowcount == 1
