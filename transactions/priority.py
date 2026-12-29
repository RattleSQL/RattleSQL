"""Replay six page writes on a disposable 1,100-job queue for the website."""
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


def record(root):
    path = root / "transfer.db"
    update_demo.build_tree(path, "ASC", 1100, False)
    before = path.read_bytes()
    _, old = scans(path)
    reference = root / "reference.db"
    reference.write_bytes(before)
    with closing(sqlite3.connect(reference)) as db:
        db.execute(update_demo.MOVE)
        db.commit()
    _, new = scans(reference)
    args = ["update", update_demo.MOVE]
    clean = crash.fork(root, "clean")
    steps = batches.complete(clean, "commit", args)
    after = (clean / path.name).read_bytes()
    cuts = [f"write-{i}" for i in (1, 3, 8, 9, 10, 11)] + ["synced", "commit"]
    crash.require(steps[6:-1] == cuts and len(after) == len(before), steps)
    stops = []
    for cut in cuts:
        folder = crash.fork(root, cut)
        sequence.stop(folder, "commit", args, cut)
        # Observe the interrupted bytes before SQLite can consume the log.
        original = folder / path.name
        detached = folder / "detached.db"
        detached.write_bytes(original.read_bytes())
        index, table = scans(detached)
        priority, = [p for p, key in table if key == 1]

        expected = new if cut == "commit" else old
        crash.require(scans(original) == [expected, expected], cut)
        crash.require(original.read_bytes() == (after if cut == "commit" else before), cut)
        with closing(sqlite3.connect(original)) as db:
            crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], cut)
            recovered, = db.execute("SELECT priority FROM tasks WHERE id=1").fetchone()
        stops.append(dict(step=cut, table=priority, index=[p for p, key in index if key == 1],
                          rows=len(index), recovered=recovered))
    return dict(jobs=len(old), bytes=len(before), stops=stops)


def check(data):
    saved = Path(__file__).resolve().parents[1] / "site/priority.json"
    crash.require(data == json.loads(saved.read_text()), "review changed priority replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print a new recording")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="rattlesql-priority-") as tmp:
        data = record(Path(tmp))
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        check(data)
        print(f"SQLite {sqlite3.sqlite_version} · {len(data['stops'])} stops matched the queue replay")
