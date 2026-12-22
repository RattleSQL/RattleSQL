"""Stop between the table and index writes. Ask SQLite who owns rank 50."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from batches import TABLE, compare, complete, interrupt
import crash

SCHEMA = """CREATE TABLE items(id INTEGER PRIMARY KEY,
    rank INTEGER NOT NULL CHECK(rank >= 0), value TEXT NOT NULL);
    CREATE UNIQUE INDEX by_rank ON items(rank);"""
INITIAL = SCHEMA + """
    INSERT INTO items VALUES(1,50,'Io'), (2,20,'Titan'), (-1,40,'Europa');"""
EDITS = """UPDATE items SET rank=99 WHERE id=1;
    UPDATE items SET rank=50 WHERE id=2;
    DELETE FROM items WHERE id=-1;
    INSERT INTO items VALUES(0,40,'Rhea');"""


def index_resize(shrinking):
    def values(i):
        return f"({-(1 << 63) + i},{(1 << 62) + i},'x')"

    initial = SCHEMA + "INSERT INTO items VALUES " + ",".join(map(values, range(185))) + ";"
    grow = "INSERT INTO items VALUES " + values(185) + ";"
    shrink = f"DELETE FROM items WHERE id={-(1 << 63) + 185};"
    return (initial + grow, shrink) if shrinking else (initial, grow)


def queue_edits(descending):
    """Share the exact queue images between the installed drivers and offline replay."""
    priority = 1 << 62
    seed = """CREATE TABLE jobs(pk INTEGER PRIMARY KEY,
        priority INTEGER NOT NULL CHECK(priority>=0), title TEXT NOT NULL);
        CREATE INDEX queue ON jobs(priority); INSERT INTO jobs VALUES """
    if descending:
        seed = seed.replace("jobs(priority)", "jobs(priority DESC)")
    seed += ",".join(f"({-(1 << 63)+i},{priority + (i % 3 if descending else 0)},'雪')"
                     for i in reversed(range(185))) + ";"
    edit = f"INSERT INTO jobs VALUES({(1 << 63)-1},{priority},'late');"
    # The fixed-width middle priority promotes its 32nd row into the DESC root.
    promoted = -(1 << 63) + 94
    return priority, seed, edit, f"DELETE FROM jobs WHERE pk={promoted};"


def reference(initial, edits, query=TABLE):
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(initial)
        old = db.execute(query).fetchall()
        db.executescript("BEGIN;" + edits + ";COMMIT;")
        return old, db.execute(query).fetchall()


def owners(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        result = []
        for access in ("NOT INDEXED", "INDEXED BY by_rank"):
            rows = db.execute(f"SELECT id FROM items {access} WHERE rank=50").fetchall()
            crash.require(len(rows) == 1, (access, rows))
            result.append(rows[0][0])
        return tuple(result)


def replay(root):
    args = ["sql", INITIAL, EDITS]
    old, new = reference(INITIAL, EDITS)
    steps = complete(root, "commit", args)
    crash.require(steps == ["ready", "locked", "draft", "records", "published", "armed",
                            "write-1", "write-2", "write-3", "synced", "commit", "durable"], steps)
    committed = compare(root, new)
    abort = root / "abort"
    abort.mkdir()
    complete(abort, "rollback", args)
    original = compare(abort, old)
    for cut in steps:
        folder = root / cut
        folder.mkdir()
        interrupt(folder, "commit", args, steps, cut)
        # Keep the journal intact for SQLite. Read a separate copy of
        # just the data file to expose the stale covering index.
        raw = folder / "alone.db"
        raw.write_bytes((folder / "transfer.db").read_bytes())
        table, index = owners(raw)
        crash.require(table == (2 if steps.index(cut) >= steps.index("write-2") else 1), cut)
        crash.require(index == (2 if steps.index(cut) >= steps.index("write-3") else 1), cut)
        other = crash.fork(folder, "rattle")
        complete(other, "recover", args)
        crash.require(not (other / "transfer.db-journal").exists(), "Rattle left a sidecar")
        done = cut in ("commit", "durable")
        expected, image, winner = (new, committed, 2) if done else (old, original, 1)
        for reopened in (folder, other):
            crash.require(compare(reopened, expected) == image, (cut, "unexpected bytes"))
            crash.require(owners(reopened / "transfer.db") == (winner, winner), (cut, "wrong owner"))
        yield cut, table, index, winner


if __name__ == "__main__":
    print("Who owns rank 50?  1 = Io, 2 = Titan")
    print("SIGKILL after    table only   index only   after recovery")
    with TemporaryDirectory(prefix="rattlesql-sql-") as tmp:
        for cut, table, index, winner in replay(Path(tmp)):
            print(f"{cut:15} {table:>8} {index:>12} {winner:>16}" + ("   mismatch without journal" if table != index else ""))
    print(f"SQLite {sqlite3.sqlite_version} and RattleSQL recovered identical files at all 12 stops.")
