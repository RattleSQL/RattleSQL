"""Copy only disposable databases, using SQLite's read-only backup API."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys

from support import BINARY, ROOT, DatabaseCase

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
