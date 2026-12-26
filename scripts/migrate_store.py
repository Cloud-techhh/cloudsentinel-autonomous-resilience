import argparse
import sqlite3


MIGRATIONS = (
    "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_audit_recorded_at ON audit_events(recorded_at)",
)


def migrate(database: str) -> int:
    applied = 0
    with sqlite3.connect(database) as connection:
        connection.execute(MIGRATIONS[0])
        for version, statement in enumerate(MIGRATIONS[1:], start=1):
            exists = connection.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone()
            if not exists:
                connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(?, datetime('now'))", (version,))
                applied += 1
    return applied


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply local CloudSentinel SQLite migrations")
    parser.add_argument("--database", default="data/cloudsentinel.db")
    args = parser.parse_args()
    print({"applied_migrations": migrate(args.database)})


if __name__ == "__main__":
    main()
