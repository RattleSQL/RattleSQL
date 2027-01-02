"""Enumerate a small power-loss model using real writer bytes on disposable files."""
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from itertools import product
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

import batches
import crash
import shrink
import sql_crash
import test_delete_merge
import test_delete_overflow
import test_delete_tree
import test_index_delete
import test_index_insert
import test_index_reuse
import test_index_unique
import test_index_update
import test_insert_overflow
import test_integer_resize
import test_overflow_priority
import test_singleton
import test_split_chain
import test_table_root

SECTOR = 4096


@dataclass(frozen=True)
class Image:
    db: bytes
    log: bytes | None


def capture(folder, mode, steps, args=()):
    snapshots = {}
    path = folder / "transfer.db"
    log = folder / "transfer.db-journal"
    with crash.child(folder, mode, *args) as p:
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


def database_images(stable, pending):
    # A page-aligned length can persist independently of page data.
    # Extension exposes zeroes, lost truncation retains the previous tail.
    low, high = sorted((len(stable), len(pending)))
    crash.require(high - low in range(0, 5 * SECTOR, SECTOR), "unexpected resize")
    old = stable.ljust(high, b"\0")
    new = pending + stable[len(pending):]
    for length in range(low, high + 1, SECTOR):
        yield from persist(old[:length], new[:length])


def outcomes(frames, undo):
    start = frames["ready"].db
    final = frames["durable"].db
    draft = frames["records"].log
    hot = frames["armed"].log
    crash.require(len(hot) in (16408, 20512, 24616, 28720, 32824, 36928, 41032) and hot[1:] == draft[1:] and draft[0] == 0, "bad activation")
    crash.require(start != final and frames["synced"] == Image(final, hot), "missing database sync")
    for name, snapshot in frames.items():
        step = name.split()[0]
        db, log = snapshot.db, snapshot.log
        # The caller has durably created the fixture before the first checkpoint.
        if step in ("ready", "locked", "receipt", "armed", "synced", "durable"):
            yield step, snapshot, final if step == "durable" else start
        elif step == "draft":
            # Name absent, empty inode, or full extension with any subset of
            # its sectors present. Unwritten regions read back as zero.
            for candidate in (None, b"", *persist(bytes(len(draft)), draft, extension=True)):
                yield step, Image(start, candidate), start
        elif step in ("records", "published"):
            # After file sync but before directory sync, the name can still be lost.
            yield step, Image(start, None), start
            for data in persist(draft, log):
                yield step, Image(start, data), start
        elif step in ("header", "debit", "credit", "truncate") or step.startswith("write-"):
            crash.require(log == hot, "database write before durable journal")
            for data in database_images(start, db):
                yield step, Image(data, log), start
        elif step == "commit":
            # Unlink took effect in memory. Either directory state can persist.
            yield step, Image(final, hot), start
            yield step, Image(final, None), final
        else:
            raise AssertionError(step)

    # Recovery starts with a synced, uncommitted database and a durable journal.
    for step, snapshot in undo.items():
        if step in ("recover-locked", "verified", "undo-header", "undo-debit", "undo-credit", "undo-size") or (
                step.startswith("undo-") and step[5:].isdigit()):
            crash.require(snapshot.log == hot, "journal changed before recovery sync")
            for data in database_images(final, snapshot.db):
                yield step, Image(data, snapshot.log), start
        elif step == "undo-delete":
            yield step, Image(start, hot), start
            yield step, Image(start, None), start
        elif step in ("undo-synced", "recovered"):
            yield step, snapshot, start
        else:
            raise AssertionError(step)


def predict(binary, start, final, current, synced, would_persist):
    # The two flags describe the global decision. Every byte uses the same
    # flags. No expected output or journal contents travel to the model.
    images = (start, final, current)
    counts = [len(image) // SECTOR for image in images]
    packet = bytes([*counts, synced, would_persist]) + b"".join(images)
    return subprocess.check_output([binary, "model"], input=packet, timeout=10)


def prediction(frames, cut, image):
    # During undo, restored pages may be in any intermediate state. This is
    # another dirty state protected by the original journal. On the forward
    # path only a synced image with its journal gone can count as committed.
    synced = cut in ("synced", "commit", "durable")
    return predict(crash.WRITER, frames["ready"].db, frames["durable"].db, image.db,
                   synced, image.log is None or not synced)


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
                crash.require(prediction(frames, cut, image) == expected, "wrong model prediction")
                balances = crash.compare_recovery(dest)
                result = (dest / "transfer.db").read_bytes()
                crash.require(result == expected and sum(balances) == 100, (cut, balances))
            except Exception as exc:
                raise AssertionError(f"power model case {i}, after {cut}") from exc
            counts[cut] += 1
            seen.add(image)
        crash.require(sum(counts.values()) == 80 and len(counts) == 20, counts)
        return counts, len(seen)


def resize(shrinking, split=False):
    with TemporaryDirectory(prefix="rattlesql-resize-power-") as tmp:
        root = Path(tmp)
        if split:
            seed, changes = sql_crash.index_resize(shrinking)
            old_rows, new_rows = sql_crash.reference(seed, changes)
            direct = ["sql", seed, changes]
            op = ("delete", old_rows[-1][0]) if shrinking else ("insert", *new_rows[-1])
            typed = batches.encode(old_rows[::-1], [op])
            baseline = root / "baseline"
            baseline.mkdir()
        else:
            row = (-999, 123, shrink.LOG)
            rows = batches.START + [row] if shrinking else batches.START
            edits = [("delete", row[0])] if shrinking else [("insert", *row)]
            batches.complete(root, "commit", batches.encode([], [("insert", *item) for item in rows]))
            direct = batches.edit(2, edits)
            baseline = crash.fork(root, "baseline")
            old_rows, new_rows = sorted(rows), batches.reference(rows, edits)
        steps = batches.complete(baseline, "commit", direct)
        frames = capture(root, "commit", steps, direct)
        restart = direct if split else batches.restart(direct, steps[2])
        materialize(root / "undo", frames["synced"])
        control = crash.fork(root / "undo", "control")
        undo = capture(root / "undo", "recover", batches.complete(control, "recover", restart), restart)
        start, final = frames["ready"].db, frames["durable"].db
        if split:
            # Issue a receipt from the clean file before testing any damaged copies.
            clean = root / "clean"
            materialize(clean, Image(start, None))
            edit = batches.edit(1, [op])
            receipt = batches.complete(clean, "rollback", edit)[2]
            recoveries = [("typed", typed), ("receipt", batches.restart(edit, receipt))]
        delta = (SECTOR if shrinking else -SECTOR) * (2 if split else 1)
        crash.require(len(start) - len(final) == delta, "unexpected resize")
        lengths = set()
        counts, seen = Counter(), set()
        for i, (cut, image, expected) in enumerate(outcomes(frames, undo)):
            folder = root / str(i)
            materialize(folder, image)
            peer = crash.fork(folder, "sqlite")
            lengths.add(len(image.db) // SECTOR)
            wanted = old_rows if expected == start else new_rows
            try:
                crash.require(prediction(frames, cut, image) == expected, "wrong resize prediction")
                batches.complete(folder, "recover", restart)
                crash.require(not (folder / "transfer.db-journal").exists(), "journal remained")
                copies = [folder, peer]
                if split:
                    for name, request in recoveries:
                        batch = folder / name
                        materialize(batch, image)
                        batches.complete(batch, "recover", request)
                        crash.require(not (batch / "transfer.db-journal").exists(), f"{name} journal remained")
                        copies.append(batch)
                for path in copies:
                    crash.require(batches.compare(path, wanted) == expected, "unexpected database bytes")
            except Exception as exc:
                raise AssertionError(f"resize case {i}, shrinking={shrinking}, after {cut}") from exc
            counts[cut] += 1
            seen.add(image)
        if split:
            crash.require(lengths == {5, 6, 7}, lengths)
            expected_counts = (336, 24) if shrinking else (184, 23)
            crash.require(len(seen) == (187 if shrinking else 91), "unexpected index disk states")
        else:
            expected_counts = (177, 24) if shrinking else (121, 23)
        crash.require((sum(counts.values()), len(counts)) == expected_counts, counts)
        return counts, len(seen)


# Fixture, written pages, original size in pages, final freelist head and length.
EDITS = {
    **test_delete_merge.MERGES,
    "spill append": (test_insert_overflow.build_append, test_insert_overflow.APPEND, 3, 0, 0),
    "spill reuse": (test_insert_overflow.build_reuse, test_insert_overflow.REUSE, 10, 4, 1),
    "long job": (test_delete_overflow.build_finish, test_delete_overflow.WRITES, 10, 4, 3),
    "table maximum": (test_delete_tree.build_leaf, test_delete_tree.LEAF_PAGES, 8, 0, 0),
    "tied divider": (test_delete_tree.build_divider, test_delete_tree.DIVIDER_PAGES, 8, 0, 0),
    "unique": (test_index_unique.build_unique, test_integer_resize.WIDTH_PAGES, 5, 0, 0),
    "widen": (test_integer_resize.build_width, test_integer_resize.WIDTH_PAGES, 5, 0, 0),
    "widen reuse": (lambda p: test_integer_resize.build_width(p, 2), test_integer_resize.WIDTH_PAGES, 7, 0, 0),
    "long body": (test_overflow_priority.build_overflow, test_overflow_priority.WRITES, 10, 0, 0),
    "middle job": (test_index_delete.build_delete, test_index_delete.DELETE_PAGES, 3, 0, 0),
    "last job": (test_index_delete.build_drain, test_index_delete.DELETE_PAGES, 3, 0, 0),
    "first job": (test_index_delete.build_refill, test_index_delete.DELETE_PAGES, 3, 0, 0),
    "split": (test_index_update.build_split, (1, 4, 7, 8, 9, 10), 9, 0, 0),
    "three leaves": (test_split_chain.build_spare, test_split_chain.WRITES, 14, 0, 0),
    "reuse": (test_index_reuse.build_reuse, test_index_reuse.PAGES, 10, 0, 0),
    "free leaf": (test_index_reuse.build_leaf, test_index_reuse.LEAF_PAGES, 11, 10, 1),
    "merge": (test_singleton.build_merge, test_singleton.MERGE_PAGES, 14, 14, 1),
    "collapse": (test_singleton.build_collapse, test_singleton.COLLAPSE_PAGES, 8, 7, 2),
    "rotation": (test_singleton.build_eight, test_singleton.EIGHT_PAGES, 16, 15, 2),
    "repair": (test_singleton.build_remote, test_singleton.REMOTE_PAGES, 18, 17, 1),
    "two free": (test_index_insert.build_insert, test_index_insert.INSERT_PAGES, 7, 0, 0),
    "one free": (lambda p: test_index_insert.build_insert(p, 1), test_index_insert.INSERT_PAGES, 6, 0, 0),
    "no free": (lambda p: test_index_insert.build_insert(p, 0), test_index_insert.INSERT_PAGES, 5, 0, 0),
    # Redistribute both table leaves and copy their new divider. The index
    # takes two listed leaves from a surviving trunk, or appends both pages.
    "balance reuse": (lambda p: test_index_insert.build_balance(p, 4), tuple(range(1, 9)), 9, 6, 2),
    "balance append": (lambda p: test_index_insert.build_balance(p, 0), tuple(range(1, 8)), 5, 0, 0),
    "first table split": (test_table_root.build_root, test_table_root.ROOT_PAGES, 3, 0, 0),
    "four children": (test_table_root.build_roots, test_table_root.ROOTS_PAGES, 3, 0, 0),
    "three appended": (lambda p: test_table_root.build_roots(p, 1), test_table_root.ROOTS_PAGES, 4, 0, 0),
    "four reused": (lambda p: test_table_root.build_roots(p, 4), test_table_root.ROOTS_PAGES, 7, 0, 0),
    "third append": (test_index_insert.build_third, test_index_insert.THIRD_PAGES, 7, 0, 0),
    "third trunk": (lambda p: test_index_insert.build_third(p, 1), test_index_insert.THIRD_PAGES, 8, 0, 0),
    "fourth append": (test_index_insert.build_fourth, test_index_insert.FOURTH_PAGES, 9, 0, 0),
    "fourth reuse": (test_index_insert.build_fourth_reuse, test_index_insert.FOURTH_REUSE, 11, 10, 1),
    "third rotate": (test_index_insert.build_nine, tuple(range(1, 10)), 9, 8, 1),
    "both append": (test_index_insert.build_both, test_index_insert.BOTH_PAGES, 7, 0, 0),
    "both reuse": (lambda p: test_index_insert.build_both(p, 2), test_index_insert.BOTH_PAGES, 9, 0, 0),
}


def update_frames(root, kind="split"):
    path = root / "transfer.db"
    build, writes, pages, head, free = EDITS[kind]
    sql = build(path)
    saved = tuple(n for n in writes if n <= pages)
    args = [sql.split()[0].lower(), sql]
    steps = ["ready", "locked", "draft", "records", "published", "armed",
             *(f"write-{n}" for n in writes), "synced"]
    restore = ["recover-locked", "verified", *(f"undo-{n}" for n in saved)]
    if saved != writes:
        restore.append("undo-size")
    restore.extend(["undo-synced", "undo-delete", "recovered"])
    # A single edit has no restart receipt. Capture a real explicit rollback,
    # then commit on the restored file. Use the rollback capture through
    # sync so the journal keeps its original random seed throughout undo.
    rollback = capture(root, "rollback", steps + restore, args)
    commit = capture(root, "commit", steps + ["commit", "durable"], args)
    for step in steps:
        crash.require(commit[step].db == rollback[step].db, step)
    frames = {step: rollback[step] for step in steps}
    frames.update(commit=commit["commit"], durable=commit["durable"])
    start, final = frames["ready"].db, frames["durable"].db
    crash.require(len(frames["armed"].log) == SECTOR + len(saved) * (SECTOR + 8), "wrong journal size")
    crash.require(len(start) == pages * SECTOR, "unexpected original size")
    crash.require(final[32:40] == head.to_bytes(4, "big") + free.to_bytes(4, "big"), "wrong freelist")
    if saved != writes:
        crash.require(len(final) == writes[-1] * SECTOR, "wrong final size")
        tail = final[len(start):]
        crash.require(rollback[f"undo-{saved[-1]}"].db == start + tail, "missing untrimmed tail")
        crash.require(rollback["undo-size"].db == start, "missing truncation")
    else:
        crash.require(len(start) == len(final), "unexpected growth")
        crash.require(rollback[f"undo-{saved[-1]}"].db == start, "last undo did not restore the file")
    crash.require(rollback["recovered"] == Image(start, None), "rollback did not restore original bytes")
    return sql, frames, {step: rollback[step] for step in restore}


def update_index(kind):
    with TemporaryDirectory(prefix="rattlesql-update-power-") as tmp:
        root = Path(tmp)
        sql, frames, undo = update_frames(root, kind)
        start, final = frames["ready"].db, frames["durable"].db
        reference = root / "reference.db"
        reference.write_bytes(start)
        # A matching index cannot detect a missing or truncated description.
        ordered = test_index_update.ordered
        if kind in ("spill append", "spill reuse", "long job", "long body"):
            ordered = test_insert_overflow.contents
        with closing(sqlite3.connect(reference)) as db:
            original = ordered(db, "NOT INDEXED")
            crash.require(db.execute(sql).rowcount == 1, "expected one updated row")
            changed = ordered(db, "NOT INDEXED")
        counts, seen = Counter(), set()
        replays = 0
        lengths = set()
        for i, (cut, image, expected) in enumerate(outcomes(frames, undo)):
            lengths.add(len(image.db))
            folder = root / str(i)
            materialize(folder, image)
            try:
                crash.require(prediction(frames, cut, image) == expected, "wrong edit prediction")
                # Only a published journal has an independent byte replay.
                # SQLite alone opens and recovers the actual file pair.
                if image.log == frames["armed"].log:
                    replay = crash.replay(crash.journal_frame(image.db, image.log))
                    crash.require(replay.returncode == 0 and replay.stdout == start, replay.stderr)
                    replays += 1
                else:
                    crash.require(image.db == expected, "dirty database without a published journal")
                path = folder / "transfer.db"
                wanted = original if expected == start else changed
                with closing(sqlite3.connect(path)) as db:
                    crash.require(ordered(db, "NOT INDEXED") == wanted, "wrong table rows")
                    crash.require(ordered(db, 'INDEXED BY "by priority"') == wanted, "wrong index rows")
                    crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "bad index")
                crash.require(path.read_bytes() == expected, "wrong recovered bytes or length")
            except Exception as exc:
                raise AssertionError(f"{kind} case {i}, after {cut}") from exc
            counts[cut] += 1
            seen.add(image)
        crash.require(lengths == set(range(len(start), len(final) + 1, SECTOR)), lengths)
        # With a fixed length the counts depend on the number of
        # distinct changed pages. An append adds a separate size choice.
        fixed = {3: (80, 20, 43, 36), 4: (144, 22, 83, 68),
                 5: (272, 24, 163, 132), 6: (528, 26, 323, 260),
                 7: (1040, 28, 643, 516), 8: (2064, 30, 1283, 1028), 9: (4112, 32, 2563, 2052)}
        growth = {"widen": (184, 23, 91, 140), "unique": (184, 23, 91, 140),
                  "spill append": (184, 23, 91, 140),
                  "first table split": (184, 23, 91, 140), "four children": (568, 25, 283, 524),
                  "three appended": (608, 26, 307, 532),
                  "split": (432, 26, 227, 292), "third append": (432, 26, 227, 292),
                  "fourth append": (1680, 30, 899, 1156),
                  "both append": (1360, 29, 707, 1092), "one free": (224, 24, 115, 148),
                  "no free": (184, 23, 91, 140), "balance append": (688, 27, 355, 548)}
        totals = growth.get(kind, fixed[len(EDITS[kind][1])])
        crash.require((sum(counts.values()), len(counts), len(seen), replays) == totals,
                      (counts, len(seen), replays))
        return sql.split()[0], counts, len(seen), replays


def broken_split(checked, broken):
    with TemporaryDirectory(prefix="rattlesql-bad-split-") as tmp:
        root = Path(tmp)
        _, frames, _ = update_frames(root)
        start, final = frames["ready"].db, frames["durable"].db
        # Length and the first nine pages reached disk, but page ten did
        # not. Early journal deletion exposes a zero-filled index child.
        dirty = final[:-SECTOR] + bytes(SECTOR)
        crash.require(dirty in database_images(start, final), "unreachable split witness")
        for binary, name, expected in ((checked, "checked", start), (broken, "broken", dirty)):
            result = predict(binary, start, final, dirty, False, True)
            crash.require(result == expected, "unexpected split witness")
            path = root / (name + ".db")
            path.write_bytes(result)
            with closing(sqlite3.connect(path)) as db:
                priority, = db.execute("SELECT priority FROM tasks NOT INDEXED WHERE id=-2").fetchone()
                crash.require(priority == (773 if name == "checked" else 2090), "unexpected table priority")
                try:
                    index = test_index_update.ordered(db, 'INDEXED BY "by priority"')
                except sqlite3.DatabaseError as error:
                    crash.require(name == "broken" and "malformed" in str(error), error)
                    status = "malformed index"
                else:
                    crash.require(name == "checked" and index == test_index_update.ordered(db, "NOT INDEXED"),
                                  "missing index failure")
                    status = "both scans agree"
                print(f"{name:7} model   {len(result)//SECTOR} pages · job -2 priority {priority} · {status}")


def broken_balance(checked, broken):
    with TemporaryDirectory(prefix="rattlesql-bad-balance-") as tmp:
        root = Path(tmp)
        _, frames, _ = update_frames(root, "three leaves")
        start, final = frames["ready"].db, frames["durable"].db
        # The table reached storage. Every index page is still old.
        dirty = frames["write-8"].db
        crash.require(dirty in database_images(start, final), "unreachable balance witness")
        for binary, name, expected in ((checked, "checked", start), (broken, "broken", dirty)):
            result = predict(binary, start, final, dirty, False, True)
            crash.require(result == expected, "unexpected balance witness")
            path = root / (name + ".db")
            path.write_bytes(result)
            with closing(sqlite3.connect(path)) as db:
                def priority(hint):
                    return next(p for p, k in test_index_update.ordered(db, hint) if k == test_split_chain.BASE+742)
                table = priority("NOT INDEXED")
                index = priority('INDEXED BY "by priority"')
                crash.require((table == index) == (name == "checked"), "unexpected priority comparison")
                print(f"{name:7} model   job {test_split_chain.BASE+742} · table {table} · index {index}")


def broken_order(checked, broken):
    with TemporaryDirectory(prefix="rattlesql-bad-order-") as tmp:
        root = Path(tmp)
        frames = capture(root, "transfer", crash.CUTS)
        before, after, dirty = (frames[step].db for step in ("ready", "durable", "debit"))
        for binary, name, expected in ((checked, "checked", before), (broken, "broken", dirty)):
            result = predict(binary, before, after, dirty, False, True)
            crash.require(result == expected, "unexpected ordering witness")
            folder = root / name
            materialize(folder, Image(result, None))
            values = crash.sqlite(folder / "transfer.db")
            crash.require(values == (crash.OLD if name == "checked" else crash.HALF), values)
            print(f"{name:7} model   SQLite reads {crash.pair(values)} credits   integrity_check ok")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--contrast"]:
        broken_order(*sys.argv[2:])
        broken_split(*sys.argv[2:])
        broken_balance(*sys.argv[2:])
        raise SystemExit(0)
    counts, distinct = exercise()
    print(f"SQLite {sqlite3.sqlite_version} · model with {SECTOR}-byte atomic sectors")
    print(f"transfer: {sum(counts.values())} cases at {len(counts)} boundaries · {distinct} distinct disk images")
    for shrinking, split, name in ((False, False, "grow"), (True, False, "shrink"),
                                   (False, True, "index split"), (True, True, "index collapse")):
        cases, states = resize(shrinking, split)
        print(f"{name}: {sum(cases.values())} cases at {len(cases)} boundaries · {states} distinct disk images")
    print("Typed batches and receipts also recovered every SQL index split and collapse image.")
    print("Both engines matched the byte model. Every transfer kept 100 credits.")
    for kind in EDITS:
        operation, cases, states, replays = update_index(kind)
        print(f"{operation} {kind}: {sum(cases.values())} cases at {len(cases)} boundaries · {states} distinct disk images")
        print(f"SQLite recovery matched the byte model. RattleSQL replayed {replays} published journals in memory.")
    print("Control: omit the database sync before unlink and just 60 credits survive.")
