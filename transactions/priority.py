"""Replay interrupted page writes on disposable job queues for the website."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import batches
import crash
import sequence
import update_demo


def scans(path):
    with closing(sqlite3.connect(path)) as db:
        return [db.execute(f"SELECT priority,id FROM tasks {hint} ORDER BY priority,id").fetchall()
                for hint in ("INDEXED BY queue", "NOT INDEXED")]


def record_queue(root, jobs):
    path = root / "transfer.db"
    job, sql, _, writes = update_demo.build_queue(path, jobs)
    before = path.read_bytes()
    _, old = scans(path)
    reference = root / "reference.db"
    reference.write_bytes(before)
    with closing(sqlite3.connect(reference)) as db:
        crash.require(db.execute(sql).rowcount == 1, sql)
        db.commit()
    _, new = scans(reference)
    args = ["update", sql]
    clean = crash.fork(root, "clean")
    steps = batches.complete(clean, "commit", args)
    after = (clean / path.name).read_bytes()
    cuts = [f"write-{i}" for i in writes] + ["synced", "commit"]
    crash.require(len(old) == jobs and steps[6:-1] == cuts, steps)
    crash.require(len(after) == len(before) + (4096 if jobs == 1700 else 0), jobs)
    stops = []
    partial = bytearray(before)
    for i, cut in enumerate(cuts):
        folder = crash.fork(root, cut)
        sequence.stop(folder, "commit", args, cut)
        # Observe the interrupted bytes before SQLite can consume the log.
        original = folder / path.name
        image = original.read_bytes()
        if i < len(writes):
            offset = (writes[i] - 1) * 4096
            partial[offset:offset+4096] = after[offset:offset+4096]
        crash.require(image == partial, cut)
        if jobs != 1100:
            # The header can already name a page the writer has not created.
            # Only inspect the bytes until SQLite has replayed the journal.
            stop = dict(step=cut, header=int.from_bytes(image[28:32], "big"), pages=len(image) // 4096)
        else:
            detached = folder / "detached.db"
            detached.write_bytes(image)
            index, table = scans(detached)
            priority, = [p for p, key in table if key == job]
            stop = dict(step=cut, table=priority, index=[p for p, key in index if key == job], rows=len(index))

        expected = new if cut == "commit" else old
        crash.require(scans(original) == [expected, expected], cut)
        crash.require(original.read_bytes() == (after if cut == "commit" else before), cut)
        with closing(sqlite3.connect(original)) as db:
            crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], cut)
            recovered, = db.execute("SELECT priority FROM tasks WHERE id=?", (job,)).fetchone()
        if jobs != 1100:
            stop.update(recoveredPages=original.stat().st_size // 4096, priority=recovered)
        else:
            stop.update(recovered=recovered)
        stops.append(stop)
    if jobs != 1100:
        return dict(jobs=jobs, job=job, beforePages=len(before) // 4096,
                    sqlitePages=reference.stat().st_size // 4096, stops=stops)
    return dict(jobs=len(old), bytes=len(before), stops=stops)


def record(root, split=False):
    if not split:
        return record_queue(root, 1100)
    queues = []
    for jobs in (1400, 1699, 1700):
        folder = root / str(jobs)
        folder.mkdir(mode=0o700)
        queues.append(record_queue(folder, jobs))
    return dict(queues=queues)


def check(data):
    saved = Path(__file__).resolve().parents[1] / ("site/split.json" if "queues" in data else "site/priority.json")
    crash.require(data == json.loads(saved.read_text()), "review changed priority replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print a new recording")
    parser.add_argument("--split", action="store_true", help="compare redistribution and a page split")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="rattlesql-priority-") as tmp:
        data = record(Path(tmp), args.split)
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        check(data)
        count = sum(len(item["stops"]) for item in data.get("queues", [data]))
        print(f"SQLite {sqlite3.sqlite_version} · {count} stops matched the queue replay")
