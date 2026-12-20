"""Interrupt rollback itself. Verify that either engine can finish it."""
import fcntl
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import crash


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-undo-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "transfer.db"
        self.log = self.folder / "transfer.db-journal"

    def refuse(self, reason):
        before = self.path.read_bytes(), self.log.read_bytes()
        result = subprocess.run([crash.WRITER, "recover"], cwd=self.folder, input=b"+" * 8,
                                timeout=10, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn(reason, result.stderr)
        self.assertEqual(before, (self.path.read_bytes(), self.log.read_bytes()))

    def test_explicit_rollback(self):
        with crash.child(self.folder, "rollback") as p:
            for name in crash.CUTS:
                crash.step(p, name)
                if name == "ready":
                    original = self.path.read_bytes()
                crash.resume(p)
                if name == "synced":
                    break
            for name in crash.UNDO:
                crash.step(p, name)
                crash.resume(p)
            self.assertEqual(p.wait(timeout=10), 0)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(self.log.exists())
        self.assertEqual(crash.sqlite(self.path), crash.OLD)
        self.assertEqual(crash.rattle(self.path), crash.OLD)

    def test_kill_recovery_and_restart_both_engines(self):
        for death in ("debit", "credit", "synced"):
            source = self.folder / death
            source.mkdir()
            crash.stop_at(source, death)
            for stop in crash.UNDO:
                with self.subTest(writer=death, recovery=stop):
                    folder = crash.fork(source, stop)
                    with crash.child(folder, "recover") as p:
                        for name in crash.UNDO:
                            crash.step(p, name)
                            if name == stop:
                                crash.kill(p)
                                break
                            crash.resume(p)
                    other = crash.fork(folder, "sqlite")
                    path = folder / "transfer.db"
                    self.assertEqual(crash.sqlite(other / "transfer.db"), crash.OLD)
                    crash.recover(folder)
                    self.assertEqual(crash.rattle(path), crash.OLD)
                    self.assertEqual(path.read_bytes(), (other / "transfer.db").read_bytes())
                    self.assertEqual(crash.recover(folder), ("recover-locked", "clean"))

    def test_refuse_before_restoring_even_one_page(self):
        crash.stop_at(self.folder, "synced")
        original = self.log.read_bytes()
        # Includes a late checksum, an unsampled byte and the last page number.
        for offset, reason in [(0, b"header"), (11, b"header"), (15, b"checksum"),
                               (19, b"header"), (23, b"header"), (27, b"header"),
                               (4096 + 2 * 4104 + 3, b"journal page"),
                               (4100 + 2 * 4104 + 17, b"foreign journal"),
                               (-1, b"checksum")]:
            with self.subTest(offset=offset):
                log = bytearray(original)
                log[offset] ^= 1
                self.log.write_bytes(log)
                self.refuse(reason)
        for bad in (original[:-1], bytes(12) + original[12:], b"", original + b"x"):
            with self.subTest(length=len(bad)):
                self.log.write_bytes(bad)
                self.refuse(b"transaction:")
        self.log.write_bytes(original)
        self.assertEqual(crash.sqlite(self.path), crash.OLD)

    def test_draft_must_match_surviving_sectors(self):
        crash.stop_at(self.folder, "draft")
        draft = self.log.read_bytes()
        for offset in (3, 8180, 12296, 16407):
            with self.subTest(offset=offset):
                damaged = bytearray(draft)
                damaged[offset] ^= 1
                self.log.write_bytes(damaged)
                self.refuse(b"foreign draft sector")

    def test_foreign_database_or_wal(self):
        crash.stop_at(self.folder, "debit")
        wal = self.folder / "transfer.db-wal"
        wal.touch()
        self.refuse(b"sidecar")
        wal.unlink()
        original = self.path.read_bytes()
        self.path.write_bytes(original[:-1] + b"x")
        self.refuse(b"foreign database")

    def test_no_links(self):
        crash.stop_at(self.folder, "debit")
        for path in [self.log, self.path]:
            alternate = path.with_name("alias")
            os.link(path, alternate)
            self.refuse(b"unexpected recovery file")
            path.unlink()
            path.symlink_to(alternate)
            self.refuse(b"cannot open recovery file")
            path.unlink()
            alternate.rename(path)

    def test_recovery_respects_sqlite_shared_range(self):
        crash.stop_at(self.folder, "debit")
        before = self.path.read_bytes(), self.log.read_bytes()
        # SQLite itself would replay this journal on first read. Hold its
        # shared lock range directly. Do not open and close another database
        # handle here, as that releases this process's POSIX locks.
        with self.path.open("rb") as reader:
            fcntl.lockf(reader, fcntl.LOCK_SH, 510, 0x40000002)
            result = subprocess.run([crash.WRITER, "recover"], cwd=self.folder, input=b"+" * 8,
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"database busy", result.stderr)
        self.assertEqual(before, (self.path.read_bytes(), self.log.read_bytes()))
        self.assertEqual(crash.sqlite(self.path), crash.OLD)

    def test_no_journal_with_half_transfer(self):
        crash.stop_at(self.folder, "debit")
        self.log.unlink()
        before = self.path.read_bytes()
        result = subprocess.run([crash.WRITER, "recover"], cwd=self.folder, input=b"+" * 8,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"incomplete image", result.stderr)
        self.assertEqual(self.path.read_bytes(), before)
