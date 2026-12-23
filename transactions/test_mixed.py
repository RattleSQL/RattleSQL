"""Keep a SQLite connection warm while the two engines take turns writing."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import batches
import crash
import sequence


class Mixed(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-mixed-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "transfer.db"
        self.log = self.root / "transfer.db-journal"
        batches.complete(self.root, "commit", batches.encode([], [("insert", *r) for r in batches.START]))
        self.inode = self.path.stat().st_ino
        self.db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=0)
        self.addCleanup(self.db.close)
        self.preparations = 0

        def authorize(action, *_):
            if action == sqlite3.SQLITE_SELECT:
                self.preparations += 1
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(authorize)
        self.db.execute("PRAGMA journal_mode=DELETE").fetchall()
        self.assertEqual(self.db.execute(batches.CUTOFF, (50, 0)).fetchall(), [(1, 50)])
        self.assertEqual(self.db.execute(batches.TABLE).fetchall(), sorted(batches.START))

    def native(self, edits):
        batches.apply(self.db, edits)
        self.db.commit()
        self.assertFalse(self.db.in_transaction)

    def read(self):
        # Let the cached aggregate be the first read, including on a hot journal.
        count = self.preparations
        actual = self.db.execute(batches.CUTOFF, (50, 0)).fetchall()
        self.assertEqual(self.preparations, count)
        rows = self.db.execute(batches.TABLE).fetchall()
        rank, key = max((rank, key) for key, rank, _ in rows if rank <= 50)
        self.assertEqual(actual, [(key, rank)])
        keys = self.db.execute(batches.KEYS).fetchall()
        self.assertEqual(keys, sorted((rank, key) for key, rank, value in rows))
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertEqual(self.inode, self.path.stat().st_ino)
        return rows

    def test_alternating_writers_with_cached_statement(self):
        rows = batches.START
        for i in range(12):
            native = [("update", 1, 51, f"a{i:x}")]
            self.native(native)
            rows = batches.reference(rows, native)
            self.assertEqual(self.read(), rows)
            changes = [("update", 1, 50, f"b{i:x}")]
            prior = self.db.execute("PRAGMA data_version").fetchone()
            batches.complete(self.root, "commit", batches.edit(3 + 2 * i, changes))
            rows = batches.reference(rows, changes)
            self.assertEqual(self.read(), rows)
            self.assertNotEqual(self.db.execute("PRAGMA data_version").fetchone(), prior)
        self.db.close()
        image = batches.compare(self.root, rows)
        self.assertEqual(int.from_bytes(image[24:28], "big"), 26)
        self.assertEqual(image[96:100], bytes(4))

    def test_hot_journal_restores_original_sqlite_version(self):
        self.native([("update", 1, 51, "Aa")])
        old_rows = self.read()
        old = self.path.read_bytes()
        self.assertNotEqual(old[96:100], bytes(4))
        changes = [("update", 1, 50, "Bb"), ("insert", 4, 5, "q" * 18000)]
        direct = batches.edit(3, changes)
        batches.complete(self.root, "rollback", direct)
        self.assertEqual(self.path.read_bytes(), old)
        for stop in ("write-1", "write-3", "synced", "commit"):
            with self.subTest(stop=stop):
                receipt = sequence.stop(self.root, "commit", direct, stop)
                other = crash.fork(self.root, stop)
                batches.complete(other, "recover", batches.restart(direct, receipt))
                expected = batches.reference(old_rows, changes) if stop == "commit" else old_rows
                self.assertEqual(self.read(), expected)
                self.assertFalse(self.log.exists())
                image = batches.compare(other, expected)
                self.assertEqual(self.path.read_bytes(), image)
                if stop != "commit":
                    self.assertEqual(image, old)

    def test_version_exception_is_exactly_four_bytes(self):
        self.native([("update", 1, 51, "Aa")])
        self.db.close()
        start = self.path.read_bytes()
        for offset, replacement in ((92, bytes(4)), (96, (4000000).to_bytes(4, "big")),
                                    (96, (2999999).to_bytes(4, "big")), (72, b"X")):
            with self.subTest(offset=offset, replacement=replacement):
                image = start[:offset] + replacement + start[offset + len(replacement):]
                self.path.write_bytes(image)
                rejected = batches.execute(self.root, "commit", batches.edit(3, [("delete", 2)]))
                self.assertEqual(rejected.returncode, 1)
                self.assertIn(b"noncanonical", rejected.stderr)
                self.assertEqual(self.path.read_bytes(), image)
                self.assertFalse(self.log.exists())

    def test_refuse_noncanonical_native_layout(self):
        # Deleting the middle row leaves SQLite's free space layout.
        self.native([("delete", 1)])
        old = self.path.read_bytes()
        rejected = batches.execute(self.root, "commit", batches.edit(3, [("delete", 2)]))
        self.assertEqual(rejected.returncode, 1)
        self.assertIn(b"noncanonical", rejected.stderr)
        self.assertEqual(self.path.read_bytes(), old)
        self.assertFalse(self.log.exists())
