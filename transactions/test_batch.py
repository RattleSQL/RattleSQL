"""Compare indexed batches and interrupted resizes against SQLite's own SQL."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

import crash

START = [(1, 50, "Io"), (2, 20, "Titan"), (-1, 40, "Europa")]
TABLE = "SELECT * FROM items ORDER BY id"
KEYS = "SELECT rank,id FROM items INDEXED BY by_rank WHERE rank BETWEEN 0 AND 9223372036854775807 ORDER BY rank"
CHANGES = {
    "insert": "INSERT INTO items VALUES (?1,?2,?3)",
    "update": "UPDATE items SET rank=?2,value=?3 WHERE id=?1",
    "delete": "DELETE FROM items WHERE id=?1",
}


def encode(rows, edits):
    return ["batch", *[str(v) for row in rows for v in row], "--",
            *[str(v) for edit in edits for v in edit]]


def reference(rows, edits):
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""CREATE TABLE items(id INTEGER PRIMARY KEY,
            rank INTEGER NOT NULL CHECK(rank >= 0), value TEXT NOT NULL);
            CREATE UNIQUE INDEX by_rank ON items(rank);""")
        db.executemany(CHANGES["insert"], rows)
        for op, *args in edits:
            db.execute(CHANGES[op], args)
        return db.execute(TABLE).fetchall()


def execute(folder, mode, args):
    return subprocess.run([crash.WRITER, mode, *args], cwd=folder, input=b"+" * 2048,
                          timeout=10, capture_output=True)


def complete(folder, mode, args):
    run = execute(folder, mode, args)
    crash.require(run.returncode == 0, run.stderr)
    return run.stdout.decode().splitlines()


def compare(folder, expected):
    dbfile = folder / "transfer.db"
    keys = sorted((rank, rowid) for rowid, rank, _ in expected)
    with closing(sqlite3.connect(dbfile.as_uri() + "?mode=rw", uri=True)) as db:
        crash.require(db.execute(TABLE).fetchall() == expected, "wrong logical rows")
        crash.require(db.execute(KEYS).fetchall() == keys, "wrong index keys")
        crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged image")
        size = db.execute("PRAGMA page_count").fetchone()[0] * 4096
    crash.require(dbfile.stat().st_size == size, "wrong file length")
    if not (folder / "transfer.db-journal").exists():
        for query, wanted in (([TABLE], expected), (["--index", "by_rank"], keys), ([KEYS], keys)):
            output = subprocess.check_output([crash.READER, dbfile, *query], timeout=10)
            crash.require([tuple(json.loads(line)) for line in output.splitlines()] == wanted, query)
    return dbfile.read_bytes()


def interrupt(folder, mode, args, steps, stop):
    with crash.child(folder, mode, *args) as p:
        for step in steps:
            crash.step(p, step)
            if step == stop:
                crash.kill(p)
                return
            crash.resume(p)
    raise AssertionError(stop)


class Batches(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-batch-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def trial(self, rows, edits, label, resize):
        args = encode(rows, edits)
        old = reference(rows, [])
        new = reference(rows, edits)
        base = self.root / label
        base.mkdir()
        steps = complete(base, "commit", args)
        committed = compare(base, new)
        self.assertIn("write-3", steps)  # index root
        self.assertEqual("truncate" in steps, resize == "shrink")
        abort = base / "abort"
        abort.mkdir()
        complete(abort, "rollback", args)
        original = compare(abort, old)
        self.assertEqual(len(original) < len(committed), resize == "grow")
        self.assertEqual(len(original) > len(committed), resize == "shrink")

        for stop in steps:
            with self.subTest(case=label, cut=stop):
                folder = base / stop
                folder.mkdir()
                interrupt(folder, "commit", args, steps, stop)
                done = stop in ("commit", "durable")
                expected = new if done else old
                other = crash.fork(folder, "rattle")
                complete(other, "recover", args)
                crash.require(not (other / "transfer.db-journal").exists(), "Rattle left a sidecar")
                self.assertEqual(compare(other, expected), committed if done else original)
                self.assertEqual(compare(folder, expected), committed if done else original)

        # Repeat every restore step after the file length has changed.
        source = base / "source"
        source.mkdir()
        interrupt(source, "commit", args, steps, "synced")
        restore = complete(crash.fork(source, "control"), "recover", args)
        self.assertEqual("undo-size" in restore, resize != "same")
        for stop in restore:
            with self.subTest(case=label, recovery=stop):
                folder = crash.fork(source, stop)
                interrupt(folder, "recover", args, restore, stop)
                other = crash.fork(folder, "rattle")
                complete(other, "recover", args)
                self.assertEqual(compare(folder, old), original)
                self.assertEqual(compare(other, old), original)

    def test_edits(self):
        self.trial(START, [("update", 1, 99, "雪"), ("delete", -1),
                           ("insert", 0, 40, "--"), ("delete", 99),
                           ("update", 88, -3, "missing")], "replace", "same")

    def test_extend_and_truncate(self):
        row = (-(1 << 63), (1 << 63) - 1, "t" * 18000)
        self.trial(START, [("insert", *row)], "extend", "grow")
        self.trial(START + [row], [("delete", row[0])], "truncate", "shrink")

    def test_constraints_are_immediate(self):
        for edits in [[("update", 2, 40, "duplicate"), ("delete", -1)],
                      [("insert", 1, 10, "duplicate")],
                      [("delete", 1), ("insert", 3, -1, "negative")]]:
            with self.subTest(edits=edits):
                with self.assertRaises(sqlite3.IntegrityError):
                    reference(START, edits)
                result = execute(self.root, "commit", encode(START, edits))
                self.assertEqual(result.returncode, 1)
                self.assertTrue(b"CHECK" in result.stderr or b"UNIQUE" in result.stderr)
                self.assertFalse(result.stdout)
                self.assertFalse(list(self.root.iterdir()))
