"""Issue #4. Successful single-writer transfer under the Linux disk rules A1–A7."""
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest

import crash
import power


def mixtures(stable, current):
    # The transfer never resizes the database or writes a byte twice.
    changed = [i for i, (a, b) in enumerate(zip(stable, current, strict=True)) if a != b]
    crash.require(len(changed) <= 4, "review transfer byte bound")
    for values in product(*[(stable[i], current[i]) for i in changed]):
        data = bytearray(stable)
        for i, value in zip(changed, values):
            data[i] = value
        yield bytes(data)


def journals(names, stable, current):
    """Project possible logs to absent, inactive, complete or damaged and active."""
    if False in names:
        yield "absent"
    if True not in names:
        return
    # A1/A2/A7. Before the first file sync every length from zero to
    # len(J) is possible. The draft only writes offsets >= 1. If the
    # marker can persist too, a one-byte file witnesses a torn hot log.
    if not stable or not stable[0]:
        yield "inactive"
    if current and current[0]:
        yield "complete"
        if not stable:
            yield "damaged"


def cuts(frames, omit=None):
    """One prefix per call. During writes use the post-write choices, during sync the prior ones."""
    stable = current = frames["ready"].db
    log = saved = b""
    names = {False}
    # Split the two syncs at 'armed' even though there is no pipe stop between them.
    for step in ("ready", "create", "draft", "records", "published", "marker", "armed",
                 "header", "debit", "credit", "synced", "close", "commit", "durable"):
        if step != omit:
            if step == "create":
                names.add(True)
            elif step in ("draft", "published"):
                log = frames[step].log
            elif step in ("records", "marker"):
                saved = log
            elif step == "armed":
                names = {True}
            elif step in ("header", "debit", "credit"):
                current = frames[step].db
            elif step == "synced":
                stable = current
            elif step == "commit":
                names.add(False)
            elif step == "durable":
                names = {False}
        yield step, set(product(mixtures(stable, current), journals(names, saved, log)))


def violations(frames, omit=None):
    old, new = frames["ready"].db, frames["durable"].db
    for step, states in cuts(frames, omit):
        for db, journal in states:
            if db not in (old, new) and journal != "complete":
                yield step, "unprotected"
            if journal == "damaged":
                yield step, "publication"
            if step == "durable" and (db != new or journal != "absent"):
                yield step, "durability"


class TransferBytes(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="transfer-bytes-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.frames = power.capture(self.root, "transfer", crash.CUTS)
        frames = self.frames
        old, new = frames["ready"].db, frames["durable"].db
        hot = frames["armed"].log
        self.assertEqual((len(old), len(new), len(hot), hot[0]), (16384, 16384, 16408, 0xd9))
        draft = b"\0" + hot[1:]
        for step in ("draft", "records"):
            self.assertEqual(frames[step], power.Image(old, draft))
        self.assertEqual(frames["published"], power.Image(old, hot))
        self.assertEqual(frames["armed"].db, old)
        offsets = [i for i, (a, b) in enumerate(zip(old, new)) if a != b]
        self.assertEqual(offsets, [27, 95, 10187, 14283])
        for step, end in (("header", 4096), ("debit", 12288), ("credit", 16384), ("synced", 16384)):
            self.assertEqual(frames[step], power.Image(new[:end] + old[end:], hot))
        self.assertEqual(frames["commit"], power.Image(new, None))
        self.assertEqual(frames["durable"], power.Image(new, None))

    def test_prefixes(self):
        frames = self.frames
        new = frames["durable"].db
        self.assertEqual(list(violations(frames)), [])
        states = dict(cuts(frames))
        old = frames["ready"].db
        for step, choices in (
            ("create", {"absent", "inactive"}),
            ("draft", {"absent", "inactive"}),
            ("records", {"absent", "inactive"}),
            ("published", {"absent", "inactive", "complete"}),
            ("marker", {"absent", "complete"}),
            ("armed", {"complete"}),
        ):
            self.assertEqual(states[step], {(old, choice) for choice in choices}, step)
        self.assertEqual([len(states[key]) for key in ("header", "debit", "credit")], [4, 8, 16])
        self.assertEqual(states["synced"], {(new, "complete")})
        self.assertEqual(states["commit"], {(new, "absent"), (new, "complete")})
        self.assertEqual(states["durable"], {(new, "absent")})

    def test_recover_every_mixture(self):
        states = dict(cuts(self.frames))
        hot = self.frames["armed"].log
        old = self.frames["ready"].db
        for i, (data, journal) in enumerate(sorted(states["credit"])):
            self.assertEqual(journal, "complete")
            dest = self.root / str(i)
            power.materialize(dest, power.Image(data, hot))
            self.assertEqual(crash.compare_recovery(dest), crash.OLD)
            self.assertEqual((dest / "transfer.db").read_bytes(), old)

    def test_omit_each_sync(self):
        frames = self.frames
        # Drop each sync individually in the transcript only.
        for omitted, step, failure in (("records", "published", "publication"),
                                       ("marker", "header", "unprotected"),
                                       ("armed", "header", "unprotected"),
                                       ("synced", "commit", "unprotected"),
                                       ("durable", "durable", "durability")):
            with self.subTest(omitted=omitted):
                self.assertIn((step, failure), set(violations(frames, omitted)))

    def test_missing_database_sync(self):
        frames = self.frames
        old, new = frames["ready"].db, frames["durable"].db
        # Persist only the debit. Even the change counter stays old.
        lost = old[:8192] + new[8192:12288] + old[12288:]
        self.assertEqual(sum(a != b for a, b in zip(old, lost)), 1)
        self.assertIn((lost, "absent"), dict(cuts(frames, "synced"))["durable"])
        dest = self.root / "lost"
        power.materialize(dest, power.Image(lost, None))
        path = dest / "transfer.db"
        self.assertEqual(crash.rattle(path), crash.HALF)
        self.assertEqual(crash.sqlite(path), crash.HALF)
        self.assertEqual(path.read_bytes(), lost)

    def test_refuse_unsafe_replay(self):
        old = self.frames["ready"].db
        draft = self.frames["draft"].log
        # A hole inside a draft sector is possible even with correct ordering.
        # The other two cases require omitting the records or marker sync.
        for db, log, reason in (
            (old, b"\0\0" + draft[2:], b"foreign draft sector"),
            (old, b"\xd9", b"unexpected recovery size"),
            (self.frames["header"].db, draft, b"changed image with inactive journal"),
        ):
            with self.subTest(reason=reason):
                dest = self.root / reason.decode()
                power.materialize(dest, power.Image(db, log))
                result = subprocess.run([crash.WRITER, "recover"], cwd=dest, input=b"+" * len(crash.UNDO),
                                        capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)
                self.assertEqual((dest / "transfer.db").read_bytes(), db)
                self.assertEqual((dest / "transfer.db-journal").read_bytes(), log)
