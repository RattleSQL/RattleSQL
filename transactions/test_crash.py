"""The process boundary matters. SQLite and the Rattle writer must have distinct locks."""
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

import crash


class CrashTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-tx-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "transfer.db"
        self.journal = self.folder / "transfer.db-journal"

    def test_each_kill(self):
        results = []
        for cut in crash.CUTS:
            with self.subTest(cut=cut):
                results.append(asdict(crash.run(cut)))
        replay = json.loads(Path("site/transfer.json").read_text())
        self.assertEqual(json.loads(json.dumps(results)), replay)

    def test_successful_return(self):
        with crash.child(self.folder) as p:
            for name in crash.CUTS:
                crash.step(p, name)
                crash.resume(p)
            self.assertEqual(p.wait(timeout=10), 0)
            self.assertEqual(p.stdout.read(), b"")
            self.assertEqual(p.stderr.read(), b"")
        self.assertFalse(self.journal.exists())
        self.assertEqual(crash.sqlite(self.path), crash.NEW)
        self.assertEqual(crash.rattle(self.path), crash.NEW)

    def test_writer_refuses_existing_paths(self):
        for suffix in ("", "-journal", "-wal", "-shm"):
            with self.subTest(suffix=suffix):
                path = self.folder / ("transfer.db" + suffix)
                path.write_bytes(b"untouched")
                result = subprocess.run([crash.WRITER, "transfer"], cwd=self.folder,
                                        stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(path.read_bytes(), b"untouched")
                self.assertEqual(list(self.folder.iterdir()), [path])
                path.unlink()

    def test_reader_holds_lock(self):
        with crash.child(self.folder) as p:
            crash.step(p, "ready")
            with closing(sqlite3.connect(self.path, timeout=0)) as db:
                db.execute("BEGIN")
                self.assertEqual(crash.balances(db.execute(crash.SQL)), crash.OLD)
                crash.resume(p)
                self.assertEqual(p.wait(timeout=10), 1)
                self.assertIn(b"database busy", p.stderr.read())
        self.assertFalse(self.journal.exists())
        self.assertEqual(crash.sqlite(self.path), crash.OLD)

    def test_sqlite_cannot_observe_partial_transfer(self):
        with crash.child(self.folder) as p:
            for name in crash.CUTS:
                crash.step(p, name)
                if name == "debit":
                    break
                crash.resume(p)
            for sql in (crash.SQL, "BEGIN IMMEDIATE"):
                with closing(sqlite3.connect(self.path, timeout=0)) as db:
                    with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                        db.execute(sql).fetchall()
            crash.kill(p)
        self.assertEqual(crash.sqlite(self.path), crash.OLD)

    def test_pipe_eof_cannot_commit(self):
        with crash.child(self.folder) as p:
            for name in crash.CUTS:
                crash.step(p, name)
                if name == "synced":
                    break
                crash.resume(p)
            p.stdin.close()
            self.assertEqual(p.wait(timeout=10), 1)
        self.assertTrue(self.journal.exists())
        self.assertEqual(crash.sqlite(self.path), crash.OLD)
