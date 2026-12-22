"""Let the Linux kernel write real prefixes, then reject the rest with EFBIG."""
from pathlib import Path
import resource
import signal
from tempfile import TemporaryDirectory
import unittest

import batches
import crash
import sql_crash


class ShortWrites(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-short-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.assertEqual(signal.getsignal(signal.SIGXFSZ), signal.SIG_IGN)

    def limited(self, name, pause, limit, message, mode="transfer", advances=b""):
        folder = self.root / name
        folder.mkdir()
        events = crash.CUTS
        if mode == "recover":
            crash.stop_at(folder, "synced")
            events = crash.UNDO
        # Inherit CPython's ignored SIGXFSZ so the child sees the EFBIG result.
        # Lower the limit for this child only after setup and previous writes.
        with crash.child(folder, mode, restore_signals=False) as p:
            for event in events:
                crash.step(p, event)
                if event == pause:
                    break
                crash.resume(p)
            else:
                self.fail(f"missing checkpoint {pause}")
            prior = (folder / "transfer.db").read_bytes()
            resource.prlimit(p.pid, resource.RLIMIT_FSIZE, (limit, limit))
            out, err = p.communicate(b"+" * 12, timeout=10)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(out, advances)
            self.assertIn(message, err)
        return folder, prior

    def test_partial_draft(self):
        for size in (0, 2, 7, 8, 11, 12, 13, 14, 15, 16, 27, 4096, 8200, 16407):
            with self.subTest(size=size):
                folder, prior = self.limited(str(size), "locked", size, b"cannot write journal")
                self.assertEqual((folder / "transfer.db-journal").stat().st_size, size)
                self.assertEqual((folder / "transfer.db").read_bytes(), prior)
                self.assertEqual(crash.compare_recovery(folder), crash.OLD)

    def test_activation_is_one_byte(self):
        folder, _ = self.limited("zero", "records", 0, b"cannot publish journal")
        self.assertEqual((folder / "transfer.db-journal").read_bytes()[0], 0)
        self.assertEqual(crash.compare_recovery(folder), crash.OLD)
        # With one byte permitted, activation must finish. The first
        # database page then has a real one-byte partial write.
        folder, _ = self.limited("one", "records", 1, b"cannot write page", advances=b"published\narmed\n")
        self.assertEqual((folder / "transfer.db-journal").read_bytes()[0], 0xd9)
        self.assertEqual(crash.compare_recovery(folder), crash.OLD)

    def test_partial_database_and_restore(self):
        for mode, stops, goal, message in [
            ("transfer", ("armed", "header", "debit"), "durable", b"cannot write page"),
            ("recover", ("verified", "undo-header", "undo-debit"), "ready", b"cannot restore"),
        ]:
            oracle = self.root / goal
            oracle.mkdir()
            crash.stop_at(oracle, goal)
            target = (oracle / "transfer.db").read_bytes()
            for pause, page in zip(stops, (1, 3, 4)):
                start = (page - 1) * 4096
                for length in (1, 32, 2048, 4095):
                    with self.subTest(mode=mode, page=page, length=length):
                        limit = start + length
                        folder, prior = self.limited(f"{pause}-{length}", pause, limit, message, mode)
                        self.assertEqual((folder / "transfer.db").read_bytes(),
                                         prior[:start] + target[start:limit] + prior[limit:])
                        self.assertTrue((folder / "transfer.db-journal").exists())
                        self.assertEqual(crash.compare_recovery(folder), crash.OLD)

    def test_partial_extension(self):
        # In one direction the writer appends pages. In the other it has
        # already truncated the file and rollback must put them back.
        for grow in (True, False):
            rows, edits = batches.resize(grow)
            args = batches.encode(rows, edits)
            base = self.root / str(grow)
            base.mkdir()
            events = batches.complete(base, "rollback", args)
            original = (base / "transfer.db").read_bytes()
            target = "write" if grow else "undo"
            for page in range(4, 8):
                for length in (1, 2048, 4095):
                    with self.subTest(grow=grow, page=page, length=length):
                        limit = (page - 1) * 4096 + length
                        folder = base / str(limit)
                        folder.mkdir()
                        with crash.child(folder, "rollback", *args, restore_signals=False) as p:
                            for event in events:
                                crash.step(p, event)
                                if event == f"{target}-{page - 1}":
                                    break
                                crash.resume(p)
                            else:
                                self.fail("missing resize checkpoint")
                            resource.prlimit(p.pid, resource.RLIMIT_FSIZE, (limit, limit))
                            out, err = p.communicate(b"+" * 32, timeout=10)
                            self.assertEqual(p.returncode, 1)
                            self.assertEqual(out, b"")
                            self.assertIn(b"cannot write page" if grow else b"cannot restore", err)
                        self.assertEqual((folder / "transfer.db").stat().st_size, limit)
                        self.assertTrue((folder / "transfer.db-journal").exists())
                        self.assertEqual(batches.restored(folder, args, rows), original)

    def test_interrupted_queue_leaf_restore(self):
        queue = sql_crash.InterruptedQueue(self.root)
        for folder in sql_crash.partial_queue_leaves(self.root, queue.args, queue.original):
            with self.subTest(cut=folder.name):
                queue.check_retry(folder)
