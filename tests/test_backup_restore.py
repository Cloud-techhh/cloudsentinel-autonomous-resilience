import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path


class BackupRestoreTests(unittest.TestCase):
    def test_backup_and_restore_database(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.db"
            backup = Path(directory) / "backup.db"
            restored = Path(directory) / "restored.db"

            with sqlite3.connect(source) as connection:
                connection.execute("CREATE TABLE incidents(id TEXT PRIMARY KEY, status TEXT)")
                connection.execute("INSERT INTO incidents VALUES('exp-1','passed')")

            shutil.copy2(source, backup)
            shutil.copy2(backup, restored)

            with sqlite3.connect(restored) as connection:
                row = connection.execute("SELECT id,status FROM incidents").fetchone()
            self.assertEqual(row, ("exp-1", "passed"))


if __name__ == "__main__":
    unittest.main()
