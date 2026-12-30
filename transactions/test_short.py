"""Let the Linux kernel write real prefixes, then reject the rest with EFBIG."""
from pathlib import Path
import resource
import signal
from tempfile import TemporaryDirectory
import unittest

import batches
import crash
import sql_crash
from test_index_insert import build_insert, INSERT_PAGES, PAGE
from test_index_reuse import journal
from test_table_root import build_roots, ROOTS_PAGES
from test_update import batches_copy, typed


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
        prior = self.limit_after(folder, events, pause, limit, message, mode, advances=advances)
        return folder, prior

    def limit_after(self, folder, events, pause, limit, message, mode, *args, advances=b""):
        # Inherit CPython's ignored SIGXFSZ so the child sees the EFBIG result.
        # Lower the limit for this child only after setup and previous writes.
        with crash.child(folder, mode, *args, restore_signals=False) as p:
            for event in events:
                crash.step(p, event)
                if event == pause:
                    break
                crash.resume(p)
            else:
                self.fail(f"missing checkpoint {pause}")
            prior = (folder / "transfer.db").read_bytes()
            resource.prlimit(p.pid, resource.RLIMIT_FSIZE, (limit, limit))
            out, err = p.communicate(b"+" * 32, timeout=10)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(out, advances)
            self.assertIn(message, err)
        return prior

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
                        message = b"cannot write page" if grow else b"cannot restore"
                        self.limit_after(folder, events, f"{target}-{page - 1}", limit, message, "rollback", *args)
                        self.assertEqual((folder / "transfer.db").stat().st_size, limit)
                        self.assertTrue((folder / "transfer.db-journal").exists())
                        self.assertEqual(batches.restored(folder, args, rows), original)

    def test_partial_root_split(self):
        # Stop inside each new child of one or both roots, with and
        # without a free trunk. Only old pages belong in the journal.
        for build, pages, free in (
            (build_insert, INSERT_PAGES, 0), (build_insert, INSERT_PAGES, 1),
            (build_roots, ROOTS_PAGES, 0), (build_roots, ROOTS_PAGES, 1),
        ):
            base = self.root / f"{build.__name__}-{free}"
            base.mkdir()
            original = base / "transfer.db"
            args = ["insert", build(original, free)]
            before = original.read_bytes()
            expected = typed(original, ("tasks",))
            saved = tuple(n for n in pages if n*PAGE <= len(before))
            clean = batches_copy(base, "clean")
            events = batches.complete(clean, "commit", args)
            after = (clean / "transfer.db").read_bytes()
            self.assertEqual(len(after), pages[-1]*PAGE)
            for page in pages[len(saved):]:
                start = (page-1)*PAGE
                pause = f"write-{page-1}"
                for length in (1, 2048, 4095):
                    with self.subTest(build=build.__name__, free=free, page=page, length=length):
                        limit = start + length
                        folder = batches_copy(base, str(limit))
                        prior = self.limit_after(folder, events, pause, limit, b"cannot write page", "commit", *args)
                        self.assertEqual(prior, after[:start])
                        path = folder / "transfer.db"
                        log = folder / "transfer.db-journal"
                        image, records = path.read_bytes(), log.read_bytes()
                        self.assertEqual(image, after[:limit])
                        # The offline reader requires whole pages. Replay a
                        # copy without the torn tail. SQLite gets the real pair.
                        replay = crash.replay(crash.journal_frame(image, records))
                        self.assertEqual(replay.returncode, 1)
                        self.assertIn(b"partial SQLite database page", replay.stderr)
                        self.assertEqual(replay.stdout, b"")
                        journal(self, records, image[:start], before, pause, saved)
                        self.assertEqual(typed(path, ("tasks",)), expected)  # includes integrity_check
                        self.assertEqual(path.read_bytes(), before)
                        self.assertFalse(log.exists())

    def test_interrupted_queue_leaf_restore(self):
        queue = sql_crash.InterruptedQueue(self.root)
        for folder in sql_crash.partial_queue_leaves(self.root, queue.args, queue.original):
            with self.subTest(cut=folder.name):
                queue.check_retry(folder)
