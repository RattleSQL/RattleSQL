"""Replay six page writes on disposable job queues for the website."""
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


def record(root, split=False):
    path = root / "transfer.db"
    if split:
        update_demo.build_split(path)
        job, sql, writes = 2225, update_demo.SPLIT, (1, 6, 7, 8, 10, 12)
    else:
        update_demo.build_tree(path, "ASC", 1100, False)
        job, sql, writes = 1, update_demo.MOVE, (1, 3, 8, 9, 10, 11)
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
    crash.require(steps[6:-1] == cuts and len(after) == len(before) + (4096 if split else 0), steps)
    stops = []
    for cut in cuts:
        folder = crash.fork(root, cut)
        sequence.stop(folder, "commit", args, cut)
        # Observe the interrupted bytes before SQLite can consume the log.
        original = folder / path.name
        image = original.read_bytes()
        if split:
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
        if split:
            stop.update(recoveredPages=original.stat().st_size // 4096, priority=recovered)
        else:
            stop.update(recovered=recovered)
        stops.append(stop)
    if split:
        return dict(jobs=len(old), job=job, sqlitePages=reference.stat().st_size // 4096, stops=stops)
    return dict(jobs=len(old), bytes=len(before), stops=stops)


def check(data):
    saved = Path(__file__).resolve().parents[1] / ("site/split.json" if "job" in data else "site/priority.json")
    crash.require(data == json.loads(saved.read_text()), "review changed priority replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print a new recording")
    parser.add_argument("--split", action="store_true", help="record a split into a new page")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="rattlesql-priority-") as tmp:
        data = record(Path(tmp), args.split)
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        check(data)
        print(f"SQLite {sqlite3.sqlite_version} · {len(data['stops'])} stops matched the queue replay")
