"""Drive the isolated indexed writer and an independent SQLite reference."""
from contextlib import closing
import json
import sqlite3
import subprocess

import crash

START = [(1, 50, "Io"), (2, 20, "Titan"), (-1, 40, "Europa")]
TABLE = "SELECT * FROM items ORDER BY id"
KEYS = "SELECT rank,id FROM items INDEXED BY by_rank WHERE rank BETWEEN 0 AND 9223372036854775807 ORDER BY rank"
# Rank 51 loses to 40 under this cutoff. Rank 50 wins after the external commit.
CUTOFF = "SELECT id,max(rank) FILTER (WHERE rank<=?) FROM items INDEXED BY by_rank WHERE rank>=?"
CHANGES = {
    "insert": "INSERT INTO items VALUES (?1,?2,?3)",
    "update": "UPDATE items SET rank=?2,value=?3 WHERE id=?1",
    "delete": "DELETE FROM items WHERE id=?1",
}


PENDING_WRITER = crash.SQLITE_CHILD + """
db = sqlite3.connect('file:transfer.db?mode=rw', uri=True, timeout=0)
pause('opened')
db.execute('BEGIN IMMEDIATE')
pause('reserved')
db.execute("UPDATE items SET rank=51, value='Aa' WHERE id=1")
for attempt in range(int(sys.argv[2])):
    try:
        db.commit()
    except sqlite3.OperationalError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_BUSY or not db.in_transaction:
            raise
    else:
        raise RuntimeError('commit passed a live reader')
    pause('pending')
if sys.argv[1] == 'commit':
    db.commit()
else:
    db.rollback()
db.close()
"""


def encode(rows, edits, *, version=None):
    mode = ["batch"] if version is None else ["existing", str(version)]
    return [*mode, *[str(v) for row in rows for v in row], "--",
            *[str(v) for edit in edits for v in edit]]


def edit(version, edits):
    return ["edit", str(version), *[str(v) for change in edits for v in change]]


def restart(args, receipt):
    fields = receipt.split()
    crash.require(len(fields) == 3 and fields[0] == "receipt", "missing edit receipt")
    return [*args[:2], *fields[1:], *args[2:]]


def initialize(db, rows):
    db.executescript("""CREATE TABLE items(id INTEGER PRIMARY KEY,
        rank INTEGER NOT NULL CHECK(rank >= 0), value TEXT NOT NULL);
        CREATE UNIQUE INDEX by_rank ON items(rank);""")
    db.executemany(CHANGES["insert"], rows)
    db.commit()


def apply(db, edits):
    for op, *args in edits:
        db.execute(CHANGES[op], args)


def reference(rows, edits):
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db, rows)
        apply(db, edits)
        return db.execute(TABLE).fetchall()


def execute(folder, mode, args):
    # A spilled description may return thousands of pages. Leave room
    # for all writes, their undo and the fixed protocol checkpoints.
    return subprocess.run([crash.WRITER, mode, *args], cwd=folder, input=b"+" * (2 * 16384 + 32),
                          timeout=10, capture_output=True)


def complete(folder, mode, args):
    run = execute(folder, mode, args)
    crash.require(run.returncode == 0, run.stderr)
    return run.stdout.decode().splitlines()


def compare(folder, expected):
    dbfile = folder / "transfer.db"
    keys = sorted((rank, rowid) for rowid, rank, _ in expected)
    with closing(sqlite3.connect(dbfile.as_uri() + "?mode=rw", uri=True)) as db:
        crash.require(db.execute(TABLE).fetchall() == expected, "wrong logical rows")
        crash.require(db.execute(KEYS).fetchall() == keys, "wrong index keys")
        crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged image")
        size = db.execute("PRAGMA page_count").fetchone()[0] * 4096
    crash.require(dbfile.stat().st_size == size, "wrong file length")
    if not (folder / "transfer.db-journal").exists():
        for query, wanted in (([TABLE], expected), (["--index", "by_rank"], keys), ([KEYS], keys)):
            output = subprocess.check_output([crash.READER, dbfile, *query], timeout=10)
            crash.require([tuple(json.loads(line)) for line in output.splitlines()] == wanted, query)
    return dbfile.read_bytes()


def interrupt(folder, mode, args, steps, stop):
    with crash.child(folder, mode, *args) as p:
        for step in steps:
            crash.step(p, step)
            if step == stop:
                crash.kill(p)
                return
            crash.resume(p)
    raise AssertionError(stop)


def resize(grow):
    extra = (-999, 123, "z" * 18000)
    if grow:
        return START, [("insert", *extra)]
    return START + [extra], [("delete", extra[0])]


def restored(folder, args, rows):
    """Check the two independent reopens, including all index and overflow bytes."""
    expected = sorted(rows)
    peer = crash.fork(folder, "sqlite")
    complete(folder, "recover", args)
    crash.require(not (folder / "transfer.db-journal").exists(), "journal left over")
    original = compare(folder, expected)
    crash.require(compare(peer, expected) == original, "recovery paths disagree")
    return original
