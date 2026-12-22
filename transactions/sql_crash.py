"""Stop between the table and index writes. Ask SQLite who owns rank 50."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from batches import TABLE, compare, complete, interrupt
import crash
import sequence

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


class InterruptedQueue:
    """Crash after restoring the root, before either child exists."""

    def __init__(self, root):
        _, seed, insert, delete = queue_edits(True)
        self.args = ["sql", seed + insert, delete]
        self.scans = {}
        for query in ("SELECT * FROM jobs NOT INDEXED ORDER BY pk",
                      "SELECT priority,pk FROM jobs INDEXED BY queue ORDER BY priority DESC,pk"):
            before, after = reference(seed + insert, delete, query)
            crash.require((len(before), len(after)) == (186, 185), "queue fixture drift")
            self.scans[query] = before

        sequence.stop(root, "commit", self.args, "synced")
        control = crash.fork(root, "control")
        complete(control, "recover", self.args)
        self.original = (control / "transfer.db").read_bytes()
        sequence.stop(root, "recover", self.args, "undo-3")
        self.partial = (root / "transfer.db").read_bytes()
        self.journal = (root / "transfer.db-journal").read_bytes()
        crash.require((len(self.partial), self.partial[8192]) == (5 * 4096, 2), "expected dangling root")

    def check_retry(self, folder):
        # Fork before either engine opens the interrupted database.
        other = crash.fork(folder, "rattle")
        complete(other, "recover", self.args)
        for directory in (other, folder):
            path = directory / "transfer.db"
            journal = directory / "transfer.db-journal"
            if directory == other:
                crash.require(not journal.exists(), "RattleSQL left recovery to SQLite")
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
                for query, expected in self.scans.items():
                    crash.require(db.execute(query).fetchall() == expected, query)
                crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "queue integrity")
            crash.require(not journal.exists() and path.read_bytes() == self.original, "queue recovery drift")


def partial_queue_leaves(root, args, original):
    """Restart at undo-3 and let Linux write only a prefix of a missing leaf."""
    import resource
    import signal

    crash.require(signal.getsignal(signal.SIGXFSZ) == signal.SIG_IGN, "need EFBIG instead of SIGXFSZ")
    journal = (root / "transfer.db-journal").read_bytes()
    for page in (6, 7):
        for length in (1, 2048, 4095):
            limit = (page - 1) * 4096 + length
            folder = crash.fork(root, f"leaf-{page}-{length}")
            with crash.child(folder, "recover", *args, restore_signals=False) as p:
                crash.step(p, "recover-locked")
                resource.prlimit(p.pid, resource.RLIMIT_FSIZE, (limit, limit))
                out, err = p.communicate(b"+" * 32, timeout=10)
                crash.require(p.returncode == 1 and b"cannot restore" in err, (limit, out, err))
                crash.require(out.endswith(f"undo-{page - 1}\n".encode()), (limit, out))
            crash.require((folder / "transfer.db").read_bytes() == original[:limit], (limit, "wrong prefix"))
            crash.require((folder / "transfer.db-journal").read_bytes() == journal, "changed journal")
            yield folder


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
