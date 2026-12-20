"""Reuse the same locked image. Reject stale plans before writing anything."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import crash
from batches import START, TABLE, compare, complete, encode, execute, reference


def existing(version, rows, edits):
    return encode(rows, edits, version=version)


class Existing(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-existing-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "transfer.db"
        self.log = self.root / "transfer.db-journal"
        complete(self.root, "commit", encode([], [("insert", *row) for row in START]))
        self.edits = [("update", 1, 11, "hello")]
        self.args = existing(2, START, self.edits)
        self.before = compare(self.root, reference(START, []))

    def reject(self, args, message):
        state = self.path.read_bytes()
        result = execute(self.root, "commit", args)
        self.assertEqual(result.returncode, 1)
        self.assertIn(message, result.stderr)
        self.assertEqual(state, self.path.read_bytes())
        self.assertFalse(self.log.exists())

    def test_rollback_retry_stale(self):
        inode = self.path.stat().st_ino
        complete(self.root, "rollback", self.args)
        self.assertEqual(self.path.read_bytes(), self.before)
        complete(self.root, "commit", self.args)
        new = reference(START, self.edits)
        compare(self.root, new)
        self.reject(self.args, b"starting image changed")
        self.reject(existing(2, new, self.edits), b"starting image changed")
        self.reject(existing(3, START, self.edits), b"starting image changed")
        complete(self.root, "commit", existing(3, new, [("delete", 1)]))
        self.assertEqual(self.path.stat().st_ino, inode)
        after = compare(self.root, reference(new, [("delete", 1)]))
        self.assertEqual(after[24:28], (4).to_bytes(4, "big"))
        self.assertEqual(after[24:28], after[92:96])

    def test_two_writers_and_sqlite(self):
        with crash.child(self.root, "commit", *self.args) as owner:
            crash.step(owner, "ready")
            with closing(sqlite3.connect(self.path, timeout=0)) as reader:
                reader.execute("BEGIN")
                reader.execute(TABLE).fetchall()
                contender = execute(self.root, "commit", self.args)
                self.assertIn(b"database busy", contender.stderr)
            crash.resume(owner)
            crash.step(owner, "locked")
            contender = execute(self.root, "commit", self.args)
            self.assertIn(b"database busy", contender.stderr)
            with closing(sqlite3.connect(self.path, timeout=0)) as reader:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    reader.execute(TABLE).fetchall()
            crash.kill(owner)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertFalse(self.log.exists())

    def test_sqlite_commits_while_writer_waits(self):
        with crash.child(self.root, "commit", *self.args) as writer:
            crash.step(writer, "ready")
            with closing(sqlite3.connect(self.path, timeout=0)) as peer:
                peer.execute("DELETE FROM items WHERE id = 2")
                peer.commit()
            changed = self.path.read_bytes()
            crash.resume(writer)
            self.assertEqual(writer.wait(timeout=10), 1)
            self.assertIn(b"starting image changed", writer.stderr.read())
        self.assertEqual(self.path.read_bytes(), changed)
        self.assertFalse(self.log.exists())
        compare(self.root, reference(START, [("delete", 2)]))

    def test_sidecar_appears_before_lock(self):
        for suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(suffix=suffix), crash.child(self.root, "commit", *self.args) as writer:
                crash.step(writer, "ready")
                sidecar = self.root / ("transfer.db" + suffix)
                sidecar.write_bytes(b"other process")
                crash.resume(writer)
                self.assertEqual(writer.wait(timeout=10), 1)
                self.assertIn(b"sidecar", writer.stderr.read())
                self.assertEqual(sidecar.read_bytes(), b"other process")
                sidecar.unlink()
                self.assertEqual(self.path.read_bytes(), self.before)

    def test_reject_aliases_and_damaged_images(self):
        alternate = self.root / "alias"
        os.link(self.path, alternate)
        self.reject(self.args, b"unexpected recovery file")
        self.path.unlink()
        self.path.symlink_to(alternate)
        self.reject(self.args, b"cannot open recovery file")
        self.path.unlink()
        alternate.rename(self.path)
        for index in (18, 56, 4095, 8191, -1):
            damaged = bytearray(self.before)
            damaged[index] ^= 1
            self.path.write_bytes(damaged)
            self.reject(self.args, b"starting image changed")

    def test_version_boundaries(self):
        for version in (0, -1, 2**32, 2**32 - 1):
            self.reject(existing(version, START, self.edits), b"change counter")
        before = bytearray(self.before)
        before[24:28] = before[92:96] = (2**32 - 2).to_bytes(4, "big")
        self.path.write_bytes(before)
        complete(self.root, "commit", existing(2**32 - 2, START, self.edits))
        after = compare(self.root, reference(START, self.edits))
        self.assertEqual(after[24:28], b"\xff" * 4)
        self.assertEqual(after[24:28], after[92:96])

    def test_read_rows_from_locked_image(self):
        changes = [("insert", -(1 << 63), (1 << 63) - 1, "雪" * 5000),
                   ("delete", 2), ("update", 1, 3, "--")]
        rows = reference(START, changes)
        direct = ["edit", "2", *[str(v) for edit in changes for v in edit]]
        known = crash.fork(self.root, "known")
        complete(known, "commit", existing(2, START, changes))
        complete(self.root, "rollback", direct)
        self.assertEqual(self.path.read_bytes(), self.before)
        complete(self.root, "commit", direct)
        self.assertEqual(compare(self.root, rows), compare(known, rows))
        self.reject(["edit", "2", "delete", "1"], b"stale")
        self.reject(["edit", "3", "insert", "7", "3", "duplicate"], b"UNIQUE")
        complete(self.root, "commit", ["edit", "3", "delete", str(-(1 << 63))])
        compare(self.root, reference(rows, [("delete", -(1 << 63))]))

    def test_memory_reader_does_not_release_process_lock(self):
        with crash.child(self.root, "commit", "edit", "2", "delete", "1") as writer:
            crash.step(writer, "ready")
            crash.resume(writer)
            crash.step(writer, "locked")
            with closing(sqlite3.connect(self.path, timeout=0)) as peer:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    peer.execute(TABLE).fetchall()
            crash.kill(writer)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_reject_noncanonical_image_and_wrong_index(self):
        for offset in (4095, 8192, -1):
            with self.subTest(offset=offset):
                changed = bytearray(self.before)
                changed[offset] ^= 1
                self.path.write_bytes(changed)
                self.reject(["edit", "2", "delete", "1"], b"noncanonical")
