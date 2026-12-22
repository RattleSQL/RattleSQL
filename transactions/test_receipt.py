"""Restart indexed writes with only two checksums, a generation and the edits."""
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import batches
import crash
import retry
import sequence
import sql_crash


def checksum(image):
    a = b = 0
    for x, y in struct.iter_unpack("<II", image):
        a = (a + b + x) % 2**32
        b = (b + a + y) % 2**32
    return (a << 32) | b


class Restart(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-receipt-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def setup_image(self, name, rows):
        base = self.root / name
        base.mkdir()
        seed = batches.encode([], [("insert", *row) for row in rows])
        batches.complete(base, "commit", seed)
        return base

    def check(self, folder, args, known, rows, image):
        sqlite = crash.fork(folder, "sqlite")
        supplied = crash.fork(folder, "supplied")
        batches.complete(folder, "recover", args)
        batches.complete(supplied, "recover", known)
        for path in (folder, supplied, sqlite):
            self.assertEqual(batches.compare(path, rows), image)
        self.assertEqual(batches.complete(folder, "recover", args), ["recover-locked", "clean"])

    def test_all_cuts_and_resizes(self):
        for grow in (False, True):
            self.resize(str(grow), *batches.resize(grow))

    def test_index_resize_and_retry(self):
        for shrinking in (False, True):
            rows, after = sql_crash.reference(*sql_crash.index_resize(shrinking))
            op = ("delete", rows[-1][0]) if shrinking else ("insert", *after[-1])
            self.assertEqual(batches.reference(rows, [op]), after)
            name = "collapse" if shrinking else "split"
            self.resize(name, rows, [op])
            self.retry_cuts(name + "-retry", rows, [op], "synced")

    def resize(self, name, rows, edits):
        before, after = sorted(rows), batches.reference(rows, edits)
        base = self.setup_image(name, rows)
        old = batches.compare(base, before)
        direct = batches.edit(2, edits)
        supplied = batches.encode(rows, edits, version=2)
        control = crash.fork(base, "control")
        events = batches.complete(control, "commit", direct)
        new = batches.compare(control, after)
        receipt = f"receipt {checksum(old)} {checksum(new)}"
        self.assertEqual(events[:3], ["ready", "locked", receipt])
        restart = batches.restart(direct, receipt)
        for cut in ["receipt", *events[3:]]:
            with self.subTest(case=name, cut=cut):
                folder = crash.fork(base, cut)
                self.assertEqual(sequence.stop(folder, "commit", direct, cut), receipt)
                done = cut in ("commit", "durable")
                self.check(folder, restart, supplied, after if done else before, new if done else old)
        hot = crash.fork(base, "hot")
        sequence.stop(hot, "commit", direct, "synced")
        events = batches.complete(crash.fork(hot, "control"), "recover", restart)
        self.assertIn("undo-size", events)
        for cut in events:
            with self.subTest(case=name, restart=cut):
                folder = crash.fork(hot, cut)
                sequence.stop(folder, "recover", restart, cut)
                self.check(folder, restart, supplied, before, old)

    def refuse(self, folder, args, reason):
        def files():
            return {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
        before = files()
        result = batches.execute(folder, "recover", args)
        self.assertEqual(result.returncode, 1)
        self.assertIn(reason, result.stderr)
        self.assertNotIn(b"verified", result.stdout)
        self.assertEqual(files(), before)

    def test_refuse_damaged_index_children(self):
        rows, after = sql_crash.reference(*sql_crash.index_resize(True))
        folder = self.setup_image("missing-children", rows)
        direct = batches.edit(2, [("delete", rows[-1][0])])
        restart = batches.restart(direct, sequence.stop(folder, "commit", direct, "truncate"))
        log = folder / "transfer.db-journal"
        journal = log.read_bytes()
        self.assertEqual((folder / "transfer.db").stat().st_size, 5 * 4096)
        # The deleted children now exist only in the journal. Change a byte
        # outside the sparse checksum and require refusal before any undo.
        offsets = {int.from_bytes(journal[i:i+4], "big"): i+4 for i in range(4096, len(journal), 4104)}
        for page in (6, 7):
            damaged = bytearray(journal)
            damaged[offsets[page] + 512] ^= 1
            log.write_bytes(damaged)
            self.refuse(folder, restart, b"starting receipt")
        log.write_bytes(journal)
        batches.complete(folder, "retry", restart)
        batches.compare(folder, after)

    def test_refuse_before_restore(self):
        rows, edits = batches.resize(False)
        folder = self.setup_image("refuse", rows)
        direct = batches.edit(2, edits)
        receipt = sequence.stop(folder, "commit", direct, "truncate")
        args = batches.restart(direct, receipt)
        log = folder / "transfer.db-journal"
        journal = log.read_bytes()
        self.refuse(folder, [*args[:2], "0", *args[3:]], b"starting receipt")
        self.refuse(folder, [*args[:3], "0", *args[4:]], b"ending receipt")
        self.refuse(folder, [*args[:-1], "1"], b"ending receipt")
        for offset, reason in ((8, b"header"), (16, b"header"), (4096, b"journal page"),
                               (8200, b"journal page"), (-1, b"checksum"), (-5, b"starting receipt")):
            with self.subTest(offset=offset):
                damaged = bytearray(journal)
                damaged[offset] ^= 1
                log.write_bytes(damaged)
                self.refuse(folder, args, reason)
        log.write_bytes(journal)
        # Once the final page and length are in place, losing the journal
        # looks exactly like a committed transaction. Check a separate copy.
        clean = crash.fork(folder, "no-journal")
        (clean / "transfer.db-journal").unlink()
        self.assertEqual(batches.complete(clean, "recover", args), ["recover-locked", "clean"])
        batches.compare(clean, batches.reference(rows, edits))
        batches.complete(folder, "recover", args)
        batches.compare(folder, sorted(rows))

    def test_missing_log_with_mixed_pages(self):
        rows, edits = batches.resize(False)
        folder = self.setup_image("missing", rows)
        direct = batches.edit(2, edits)
        args = batches.restart(direct, sequence.stop(folder, "commit", direct, "write-2"))
        (folder / "transfer.db-journal").unlink()
        self.refuse(folder, args, b"unexpected clean image")

    def test_unchanged_pages_must_also_match(self):
        rows, _ = batches.resize(False)
        folder = self.setup_image("unchanged", rows)
        direct = batches.edit(2, [("update", 2, 21, "Titan")])
        args = batches.restart(direct, sequence.stop(folder, "commit", direct, "synced"))
        db = folder / "transfer.db"
        image = db.read_bytes()
        db.write_bytes(image[:-1] + b"?")
        self.refuse(folder, args, b"starting receipt")

    def test_generated_history_from_image(self):
        self.assertEqual(sequence.run(1949, 64, from_file=True), sequence.run(1949, 64))

    def test_same_database_different_outcomes(self):
        self.assertEqual(retry.run(), [("Database sync", 0, 3, 3, 1), ("Journal deletion", 1, 0, 0, 1)])

    def test_retry_survives_another_kill(self):
        # The first attempt dies after writing everything. Kill its retry
        # at every recovery and write boundary. A third try must settle it.
        self.retry_cuts("retry", *batches.resize(False), "truncate")

    def retry_cuts(self, name, rows, edits, stop):
        base = self.setup_image(name, rows)
        direct = batches.edit(2, edits)
        original = crash.fork(base, "original")
        batches.complete(original, "commit", direct)
        expected = batches.reference(rows, edits)
        once = batches.compare(original, expected)
        args = batches.restart(direct, sequence.stop(base, "commit", direct, stop))
        control = crash.fork(base, "control")
        events = batches.complete(control, "retry", args)
        self.assertIn("recovered", events)
        self.assertIn("retry", events)
        self.assertEqual(events[-1], "durable")
        for cut in events:
            with self.subTest(case=name, cut=cut):
                folder = crash.fork(base, cut)
                sequence.stop(folder, "retry", args, cut)
                peer = crash.fork(folder, "sqlite")
                committed = cut in ("commit", "durable")
                batches.compare(peer, expected if committed else sorted(rows))
                result = batches.complete(folder, "retry", args)
                self.assertEqual(result[-1], "already-committed" if committed else "durable")
                self.assertEqual(batches.compare(folder, expected), once)
                result = batches.complete(folder, "retry", args)
                self.assertEqual(result, ["recover-locked", "already-committed"])
                self.assertEqual(batches.compare(folder, expected), once)

    def test_retry_keeps_lock_across_undo(self):
        direct = retry.seed(self.root)
        args = batches.restart(direct, sequence.stop(self.root, "commit", direct, "synced"))
        with crash.child(self.root, "retry", *args) as p:
            for name in ("recover-locked", "verified", "undo-1", "undo-2", "undo-3",
                         "undo-synced", "undo-delete", "recovered", "retry"):
                crash.step(p, name)
                if name in ("recovered", "retry"):
                    other = batches.execute(self.root, "retry", args)
                    self.assertEqual(other.returncode, 1)
                    self.assertIn(b"database busy", other.stderr)
                if name == "retry":
                    crash.kill(p)
                    break
                crash.resume(p)
        self.assertEqual(retry.read(self.root), [])
        batches.complete(self.root, "retry", args)
        self.assertEqual(retry.read(self.root), [("Touchdown confirmed.",)])

    def test_retry_refuses_stale_or_changed_plan(self):
        rows, edits = batches.resize(True)
        folder = self.setup_image("stale", rows)
        direct = batches.edit(2, edits)
        args = batches.restart(direct, sequence.stop(folder, "commit", direct, "receipt"))
        db = folder / "transfer.db"
        for request, message in (([*args[:-1], "different"], b"ending receipt"),
                                 (args, b"unexpected clean image")):
            before = db.read_bytes()
            result = batches.execute(folder, "retry", request)
            self.assertEqual(result.returncode, 1)
            self.assertIn(message, result.stderr)
            self.assertEqual(db.read_bytes(), before)
            self.assertFalse((folder / "transfer.db-journal").exists())
            if request != args:
                batches.complete(folder, "commit", batches.edit(2, [("delete", 1)]))
