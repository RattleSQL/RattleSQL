"""Compare indexed batches and interrupted resizes against SQLite's own SQL."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import crash
from batches import START, compare, complete, encode, execute, interrupt, reference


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
