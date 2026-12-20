"""Run reproducible transactions and restarts on the same inode."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import sys
from tempfile import TemporaryDirectory

import batches
import crash

# Prefer boundaries where integer widths and overflow placement change.
IDS = (-(2**63), -(2**56), -32769, -129, -1, 0, 1, 2, 127, 128, 255, 32768, 2**56, 2**63-1)
RANKS = (0, 1, 2, 127, 128, 255, 256, 32767, 32768, 8388608, 2**31, 2**47, 2**63-1)
SIZES = (0, 1, 57, 58, 480, 4050, 4096, 4097, 8192, 12000)
ACTIONS = (
    "commit", "rollback", "constraint", "write-1", "commit", "synced", "lost-ack", "draft",
    "commit", "write-3", "published", "constraint", "commit", "armed", "double", "rollback",
)


def changes(rng, rows, action):
    # Keep a small key space so inserts can reuse deleted keys and ranks.
    live = {k: rank for k, rank, _ in rows}
    edits = []
    for i in range(rng.randint(1, 4)):
        if live and i and rng.randrange(3) == 0:
            key = rng.choice(sorted(live))
            edits.append(("delete", key))
            del live[key]
            continue
        if live and (len(live) >= 9 or rng.randrange(2)):
            key = rng.choice(sorted(live))
            op = "update"
        else:
            key = rng.choice([k for k in IDS if k not in live])
            op = "insert"
        rank = rng.choice([r for r in RANKS if r not in live.values()])
        value = rng.choice(("", "雪", "⚑", "--", "a\nb", "O'Brien")) + "x" * rng.choice(SIZES)
        edits.append((op, key, rank, value))
        live[key] = rank
    if action == "write-3":
        # An edit can leave even a table root unchanged. Force an index
        # change with a rank absent from both the old and new sets.
        used = {rank for _, rank, _ in rows} | set(live.values())
        rank = next(r for r in range(1000, 1020) if r not in used)
        key = rng.choice([k for k in IDS if k not in live])
        edits.append(("insert", key, rank, "index witness"))
    if action == "constraint":
        key = rng.choice([k for k in IDS if k not in live])
        rank = rng.choice(sorted(live.values())) if live and rng.randrange(2) else -1
        edits.append(("insert", key, rank, "invalid"))
    return edits


def stop(folder, mode, args, target):
    # Check named protocol milestones as the child emits them. A timeout
    # or early process exit is never accepted as the requested crash.
    receipt = ""
    with crash.child(folder, mode, *args) as p:
        for _ in range(128):
            name = crash.next_event(p, target)
            if name.startswith("receipt "):
                receipt = name
            if name == target or (target == "receipt" and receipt):
                crash.kill(p)
                return receipt
            terminal = name in ("durable", "clean", "already-committed") or (name == "recovered" and mode != "retry")
            crash.require(not terminal, (target, name))
            crash.resume(p)
    raise AssertionError(f"too many steps before {target}")


def constraint(error):
    # Python 3.10 lacks sqlite_errorname. Only accept the two expected
    # SQLite failures. A different integrity error must fail the workload.
    code = getattr(error, "sqlite_errorname", None)
    for kind in ("UNIQUE", "CHECK"):
        if code == f"SQLITE_CONSTRAINT_{kind}" or (code is None and str(error).startswith(f"{kind} constraint failed:")):
            return kind
    raise AssertionError(f"unexpected constraint: {error}") from error


def step(folder, db, rng, version, action, counts, from_file):
    path, log = folder / "transfer.db", folder / "transfer.db-journal"
    old = path.read_bytes()
    rows = db.execute(batches.TABLE).fetchall()
    edits = changes(rng, rows, action)
    args = batches.edit(version, edits) if from_file else batches.encode(rows, edits, version=version)
    db.execute("BEGIN")
    try:
        batches.apply(db, edits)
    except sqlite3.IntegrityError as error:
        crash.require(action == "constraint", error)
        db.rollback()
        run = batches.execute(folder, "commit", args)
        kind = constraint(error)
        prior = b"ready\n" if from_file else b""
        crash.require(run.returncode == 1 and kind.encode() in run.stderr and run.stdout == prior, run.stderr)
        counts[kind] += 1
    else:
        crash.require(action != "constraint", "SQLite accepted invalid batch")
        if action in ("commit", "rollback"):
            batches.complete(folder, action, args)
        else:
            target = {"double": "synced", "lost-ack": "commit"}.get(action, action)
            receipt = stop(folder, "commit", args, target)
            if from_file:
                args = batches.restart(args, receipt)
            counts["kills"] += 1
            if action == "double":
                stop(folder, "recover", args, "undo-1")
                counts["kills"] += 1
        if action in ("commit", "lost-ack"):
            db.commit()
            version += 1
        else:
            db.rollback()
        counts[action] += 1
    expected = db.execute(batches.TABLE).fetchall()
    if action not in ("commit", "rollback", "constraint"):
        with TemporaryDirectory(dir=folder) as tmp:
            peer = crash.fork(folder, Path(tmp).relative_to(folder) / "sqlite")
            sqlite_bytes = batches.compare(peer, expected)
        batches.complete(folder, "recover", args)
        crash.require(path.read_bytes() == sqlite_bytes, "different recoveries")
        counts["restarts"] += 1
    crash.require(not log.exists(), "journal left over")
    new = batches.compare(folder, expected)
    crash.require(new[24:28] == new[92:96] == version.to_bytes(4, "big"), "wrong counter")
    if action not in ("commit", "lost-ack"):
        crash.require(old == new, "uncommitted bytes survived")
    if len(old) != len(new):
        counts["grow" if len(new) > len(old) else "shrink"] += 1
    counts["edits"] += len(edits)
    return version


def run(seed, steps, from_file=False):
    counts = Counter()
    rng = random.Random(seed)
    with TemporaryDirectory(prefix="rattlesql-history-") as tmp, closing(sqlite3.connect(":memory:")) as db:
        folder = Path(tmp)
        batches.initialize(db, batches.START)
        args = batches.encode([], [("insert", *row) for row in batches.START])
        batches.complete(folder, "commit", args)
        version = 2
        path = folder / "transfer.db"
        inode = path.stat().st_ino
        for i in range(steps):
            action = ACTIONS[i % len(ACTIONS)]
            try:
                version = step(folder, db, rng, version, action, counts, from_file)
                crash.require(path.stat().st_ino == inode, "database replaced")
            except Exception as error:
                mode = " --from-file" if from_file else ""
                raise AssertionError(f"{action} failed. Replay with --seed {seed} --steps {i + 1}{mode}") from error
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1949)
    parser.add_argument("--steps", type=int, default=1024, help="batches per database")
    parser.add_argument("--seeds", type=int, default=1, help="consecutive seeds starting at --seed")
    parser.add_argument("--json", action="store_true", help="print the combined counters as JSON")
    parser.add_argument("--from-file", action="store_true", help="omit prior rows during writes and restarts")
    args = parser.parse_args()
    if args.steps < 1 or args.seeds < 1:
        parser.error("--steps and --seeds must be positive")
    counts = Counter()
    for i in range(args.seeds):
        counts.update(run(args.seed + i, args.steps, args.from_file))
        if (i + 1) % 10 == 0:
            print(f"{i + 1}/{args.seeds} seeds passed", file=sys.stderr, flush=True)
    if args.json:
        print(json.dumps(dict(sqlite=sqlite3.sqlite_version, first_seed=args.seed, seeds=args.seeds,
                              steps_per_seed=args.steps, from_file=args.from_file, counts=counts), sort_keys=True))
        return
    print("Rows from locked file" if args.from_file else "Rows supplied by controller")
    label = f"seed {args.seed} · one database" if args.seeds == 1 else (
        f"seeds {args.seed}–{args.seed + args.seeds - 1} · {args.seeds} databases")
    print(f"SQLite {sqlite3.sqlite_version} · {label}")
    print(f"{args.steps * args.seeds} batches · {counts['edits']} attempted edits · "
          f"{counts['commit'] + counts['lost-ack']} commits ({counts['lost-ack']} lost replies)")
    print(f"{counts['grow']} extensions · {counts['shrink']} shrinks · "
          f"{counts['UNIQUE']} UNIQUE and {counts['CHECK']} CHECK failures")
    print(f"{counts['kills']} process kills · {counts['restarts']} byte-identical recoveries")
    print("Table, index, integrity and change counter checks passed after every batch.")


if __name__ == "__main__":
    main()
