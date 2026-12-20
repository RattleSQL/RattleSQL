"""Kill two writers with identical database bytes and no commit reply."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import batches
import crash
import sequence

EDITS = [("insert", 128, 80, "Touchdown confirmed.")]
QUERY = "SELECT value FROM items WHERE id=128"


def seed(folder):
    args = batches.encode([], [("insert", *row) for row in batches.START])
    batches.complete(folder, "commit", args)
    return batches.edit(2, EDITS)


def read(folder):
    path = folder / "transfer.db"
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        return db.execute(QUERY).fetchall()


def run():
    with TemporaryDirectory(prefix="rattlesql-reply-") as tmp:
        base = Path(tmp)
        direct = seed(base)
        expected = batches.reference(batches.START, EDITS)
        control = crash.fork(base, "control")
        batches.complete(control, "commit", direct)
        committed = batches.compare(control, expected)
        rows = []
        for cut, label in (("synced", "Database sync"), ("commit", "Journal deletion")):
            folder = crash.fork(base, cut)
            request = batches.restart(direct, sequence.stop(folder, "commit", direct, cut))
            crash.require((folder / "transfer.db").read_bytes() == committed, "expected identical images")
            target = crash.fork(folder, "retry")
            first = read(folder)
            crash.require(first == ([] if cut == "synced" else [(EDITS[0][3],)]), "unexpected first read")
            events = batches.complete(target, "retry", request)
            undo = sum(name.startswith("undo-") and name[5:].isdigit() for name in events)
            writes = sum(name.startswith("write-") for name in events)
            crash.require((undo, writes) == ((3, 3) if cut == "synced" else (0, 0)), "unexpected writes")
            final = read(target)
            crash.require(batches.compare(target, expected) == committed, "retry changed the outcome")
            again = batches.complete(target, "retry", request)
            crash.require(again == ["recover-locked", "already-committed"], again)
            crash.require(batches.compare(target, expected) == committed, "duplicate retry")
            rows.append((label, len(first), undo, writes, len(final)))
        return rows


if __name__ == "__main__":
    data = run()
    print(f"SQLite {sqlite3.sqlite_version} · Insert flight log 128 · Both writers die before replying")
    print("The two database files are byte-identical. Only one still has a journal.\n")
    print("SIGKILL after       SQLite sees     Undo       Apply      SQLite sees after retry")
    for cut, first, undo, writes, final in data:
        row = "row" if first == 1 else "rows"
        print(f"{cut:<20}{first} {row:<14}{undo} pages    {writes} pages    {final} row")
    print("\nA further retry wrote no pages. The log reads “Touchdown confirmed.”")
