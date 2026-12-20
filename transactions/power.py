"""Enumerate a small power-loss model using real writer bytes on disposable files."""
from collections import Counter
from dataclasses import dataclass
from itertools import product
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import crash

SECTOR = 4096


@dataclass(frozen=True)
class Image:
    db: bytes
    log: bytes | None


def capture(folder, mode, steps):
    snapshots = {}
    path = folder / "transfer.db"
    log = folder / "transfer.db-journal"
    with crash.child(folder, mode) as p:
        for step in steps:
            crash.step(p, step)
            snapshots[step] = Image(path.read_bytes(), log.read_bytes() if log.exists() else None)
            crash.resume(p)
        crash.require(p.wait(timeout=10) == 0, p.stderr.read())
    return snapshots


def persist(old, pending, *, extension=False):
    """Each changed sector can reach disk independently before the next sync."""
    crash.require(len(old) == len(pending), "fixed size required")
    choices = []
    for i in range(0, len(old), SECTOR):
        a = old[i:i + SECTOR]
        b = pending[i:i + SECTOR]
        choices.append([a] if a == b and not extension else [a, b])
    for sectors in product(*choices):
        yield b"".join(sectors)


def outcomes(frames, undo):
    start = frames["ready"].db
    final = frames["durable"].db
    draft = frames["records"].log
    hot = frames["armed"].log
    crash.require(len(hot) == 16408 and hot[1:] == draft[1:] and draft[0] == 0, "bad activation")
    crash.require(start != final and frames["synced"] == Image(final, hot), "missing database sync")
    for step, snapshot in frames.items():
        db, log = snapshot.db, snapshot.log
        # The caller has durably created the fixture before the first checkpoint.
        if step in ("ready", "locked", "armed", "synced", "durable"):
            yield step, snapshot, final if step == "durable" else start
        elif step == "draft":
            # Name absent, empty inode, or full extension with any subset of
            # its five sectors present. Unwritten regions read back as zero.
            for candidate in (None, b"", *persist(bytes(len(draft)), draft, extension=True)):
                yield step, Image(start, candidate), start
        elif step in ("records", "published"):
            # After file sync but before directory sync, the name can still be lost.
            yield step, Image(start, None), start
            for data in persist(draft, log):
                yield step, Image(start, data), start
        elif step in ("header", "debit", "credit"):
            crash.require(log == hot, "database write before durable journal")
            for data in persist(start, db):
                yield step, Image(data, log), start
        elif step == "commit":
            # Unlink took effect in memory. Either directory state can persist.
            yield step, Image(final, hot), start
            yield step, Image(final, None), final
        else:
            raise AssertionError(step)

    # Recovery starts with a synced, uncommitted database and a durable journal.
    for step, snapshot in undo.items():
        if step in ("recover-locked", "verified", "undo-header", "undo-debit", "undo-credit"):
            for data in persist(final, snapshot.db):
                yield step, Image(data, snapshot.log), start
        elif step == "undo-delete":
            yield step, Image(start, hot), start
            yield step, Image(start, None), start
        elif step in ("undo-synced", "recovered"):
            yield step, snapshot, start
        else:
            raise AssertionError(step)


def materialize(folder, image):
    folder.mkdir()
    with (folder / "transfer.db").open("xb") as out:
        out.write(image.db)
    if image.log is not None:
        with (folder / "transfer.db-journal").open("xb") as out:
            out.write(image.log)


def exercise():
    with TemporaryDirectory(prefix="rattlesql-power-") as tmp:
        root = Path(tmp)
        frames = capture(root, "transfer", crash.CUTS)
        materialize(root / "undo", frames["synced"])
        undo = capture(root / "undo", "recover", crash.UNDO)
        # Negative control. Allow unlink before the database sync. Only
        # the header and first transfer leaf made it to stable storage.
        lost = Image(frames["debit"].db, None)
        crash.require(lost.db in persist(frames["ready"].db, frames["credit"].db), "unreachable control")
        materialize(root / "broken", lost)
        crash.require(crash.sqlite(root / "broken/transfer.db") == crash.HALF, "missing ordering witness")
        seen = set()
        counts = Counter()
        for i, (cut, image, expected) in enumerate(outcomes(frames, undo)):
            dest = root / str(i)
            materialize(dest, image)
            try:
                balances = crash.compare_recovery(dest)
                result = (dest / "transfer.db").read_bytes()
                crash.require(result == expected and sum(balances) == 100, (cut, balances))
            except Exception as exc:
                raise AssertionError(f"power model case {i}, after {cut}") from exc
            counts[cut] += 1
            seen.add(image)
        crash.require(sum(counts.values()) == 80 and len(counts) == 20, counts)
        return counts, len(seen)


if __name__ == "__main__":
    counts, distinct = exercise()
    print(f"SQLite {sqlite3.sqlite_version} · model with {SECTOR}-byte atomic sectors")
    print(f"{sum(counts.values())} cases at {len(counts)} boundaries · {distinct} distinct disk images")
    print("Both engines recovered identical files. Every transfer kept 100 credits.")
    print("Control: omit the database sync before unlink and just 60 credits survive.")
