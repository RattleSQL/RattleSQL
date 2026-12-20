"""Copy only disposable databases, using SQLite's read-only backup API."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

from support import BINARY, PAGE_SIZES, ROOT, DatabaseCase

COPY = ROOT / "examples/snapshot.py"


class Snapshots(DatabaseCase):
    def take(self, error=False):
        folder = self.file.parent
        before = set(folder.iterdir())
        result = subprocess.run([sys.executable, COPY, self.file], cwd=folder, text=True,
                                capture_output=True, timeout=10)
        if error:
            self.assertEqual(result.returncode, 1, result)
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.startswith("snapshot: "), result.stderr)
            self.assertEqual(set(folder.iterdir()), before)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        path = Path(result.stdout.rstrip("\n"))
        self.assertEqual(set(folder.iterdir()) - before, {path.parent})
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertEqual(path.parent.stat().st_mode & 0o077, 0)
        self.assertEqual(path.read_bytes()[18:20], b"\x01\x01")
        return path

    def test_fresh_output_each_time(self):
        self.file = self.file.with_name("月 #1?.db")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, x BLOB)", 512,
                    [(42, bytes(range(256)) * 1024)])
        original = self.file.read_bytes()
        first, second = self.take(), self.take()
        self.assertNotEqual(first, second)
        for path in (first, second):
            self.assertEqual(subprocess.check_output([BINARY, path, "SELECT id FROM t"], timeout=10), b"[42]\n")
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                self.assertEqual(db.execute("SELECT x FROM t").fetchone(), (bytes(range(256)) * 1024,))
        self.assertEqual(self.file.read_bytes(), original)

    def test_committed_wal_overflow_at_every_page_size(self):
        sql = "SELECT id, name, body FROM t ORDER BY id"
        data = bytes(range(256))
        rows = [(-2**63, "雪", b""), (128, "Titan", data * 1024), (2**63 - 1, "月\0", data * 2048)]
        for size in PAGE_SIZES:
            with self.subTest(size=size):
                self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, body BLOB)", size, rows[:1])
                with closing(sqlite3.connect(self.file)) as db:
                    self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
                    db.executescript("PRAGMA wal_autocheckpoint=0; PRAGMA cache_size=3;")
                    db.execute("INSERT INTO t VALUES(?,?,?)", rows[1])
                    db.commit()
                    wal = Path(str(self.file) + "-wal")
                    committed = wal.stat().st_size
                    db.execute("INSERT INTO t VALUES(?,?,?)", rows[2])
                    self.assertGreater(wal.stat().st_size, committed)
                    first = self.take()
                    db.commit()
                    second = self.take()
                for path, count in ((first, 2), (second, 3)):
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as backup:
                        self.assertEqual(backup.execute("PRAGMA page_size").fetchone(), (size,))
                        self.assertEqual(backup.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                        self.assertEqual(backup.execute(sql).fetchall(), rows[:count])
                    lines = subprocess.check_output([BINARY, path, sql], timeout=15).splitlines()
                    expected = [[key, name, {"hex": body.hex()}] for key, name, body in rows[:count]]
                    self.assertEqual(list(map(json.loads, lines)), expected)

    def test_no_output_on_bad_input(self):
        self.take(error=True)
        self.assertFalse(self.file.exists())
        for bad in (b"", b"broken"):
            self.file.write_bytes(bad)
            self.take(error=True)
            self.assertEqual(self.file.read_bytes(), bad)
        self.create("PRAGMA encoding='UTF-16le'; CREATE TABLE t(x)")
        self.assertIn("UTF-8", self.take(error=True))

    def test_quick_check_discards_damaged_copy(self):
        self.create("CREATE TABLE t(x); INSERT INTO t VALUES (1)")
        damaged = bytearray(self.file.read_bytes())
        damaged[4096] = 0xff  # Invalid table root, but sqlite_schema is readable.
        self.file.write_bytes(damaged)
        self.take(error=True)
        self.assertEqual(self.file.read_bytes(), damaged)

    def test_refuse_second_hard_link(self):
        self.create("CREATE TABLE t(x)")
        self.file.with_name("other.db").hardlink_to(self.file)
        self.assertIn("hard link", self.take(error=True))

    def test_lock_refusal_does_not_interrupt_writer(self):
        self.create("CREATE TABLE t(x)")
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("BEGIN EXCLUSIVE")
            db.execute("INSERT INTO t VALUES (1)")
            self.assertIn("locked", self.take(error=True))
            self.assertTrue(db.in_transaction)
            db.commit()
        self.assertEqual(self.cli("SELECT * FROM t"), "[1]\n")
