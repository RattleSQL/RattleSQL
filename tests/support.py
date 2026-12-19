"""Run the native binary against disposable, closed SQLite databases."""
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / os.getenv("RATTLESQL_BIN", ".local/rattlesql")
PAGE_SIZES = [1 << n for n in range(9, 17)]


class DatabaseCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "snapshot.db"

    def create(self, sql, size=4096, rows=()):
        self.file.unlink(missing_ok=True)
        db = sqlite3.connect(self.file)
        try:
            db.execute(f"PRAGMA page_size={size}")
            db.executescript(sql)
            if rows:
                db.executemany("INSERT INTO t VALUES(" + ",".join("?" * len(rows[0])) + ")", rows)
            db.commit()
        finally:
            db.close()

    def cli(self, *args, error=False):
        p = subprocess.run([BINARY, self.file, *args], capture_output=True,
                           text=True, timeout=10)
        self.assertEqual(p.returncode, int(error), (p.stderr, p.stdout[:300]))
        if error:
            self.assertEqual(p.stdout, "")
            self.assertTrue(p.stderr.startswith("rattlesql: "), p.stderr)
            return p.stderr
        self.assertEqual(p.stderr, "")
        return p.stdout
