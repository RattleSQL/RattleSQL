"""Kill a SQLite writer and compare offline WAL replay with SQLite's own recovery."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

import crash
from crash import require

TABLE = "SELECT id, rank, name, body FROM items ORDER BY id"
COVER = "SELECT rank,id FROM items INDEXED BY by_rank WHERE rank BETWEEN 0 AND 999 ORDER BY rank"

# The observer reads the files from a different process. No second open
# and close of the database can release the child's POSIX locks.
CONTROL = """
import sqlite3
import sys

def pause(event):
    print(event, flush=True)
    if sys.stdin.buffer.read(1) != b'+':
        raise RuntimeError('observer disconnected')
"""

GROW = CONTROL + """
size = int(sys.argv[1])
with open('source.db', 'xb'):
    pass
db = sqlite3.connect('source.db', timeout=0)
db.execute(f'PRAGMA page_size={size}')
db.execute('PRAGMA auto_vacuum=FULL')
if db.execute('PRAGMA journal_mode=WAL').fetchone() != ('wal',):
    raise RuntimeError('no WAL support')
db.executescript('''PRAGMA wal_autocheckpoint=0;
    CREATE TABLE items(id INTEGER PRIMARY KEY, rank INTEGER, name TEXT, body BLOB);
    CREATE UNIQUE INDEX by_rank ON items(rank);
    INSERT INTO items VALUES(1,10,'Io',X'FE');''')
if db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() != (0,0,0):
    raise RuntimeError('initial checkpoint failed')
pause('base')
db.execute("UPDATE items SET rank=20, name='Titan' WHERE id=1")
db.execute("INSERT INTO items VALUES(2,30,'Europa',?)", (bytes(range(256))*(size//128)+b'trailer',))
db.commit()
pause('grown')
"""

SHRINK = """
db.execute('DELETE FROM items WHERE id=2')
db.execute("UPDATE items SET rank=40, name='Rhea' WHERE id=1")
db.commit()
pause('shrunk')
"""

COMMITS = GROW + SHRINK

WRITER = COMMITS + """
db.execute('PRAGMA cache_size=3')
db.execute("UPDATE items SET rank=50, name='Callisto' WHERE id=1")
db.execute("INSERT INTO items VALUES(9,100,'Pending',zeroblob(?))", (size*18,))
if not db.in_transaction:
    raise RuntimeError('unexpected commit')
pause('spilled')
raise RuntimeError('expected SIGKILL')
"""


def capture(size):
    with TemporaryDirectory(prefix="rattlesql-wal-writer-") as tmp:
        folder = Path(tmp)
        db, wal = folder / "source.db", folder / "source.db-wal"
        with crash.child(folder, "-c", WRITER, str(size), writer=sys.executable) as child:
            crash.step(child, "base")
            base = db.read_bytes()
            require(wal.stat().st_size == 0, "checkpoint left WAL frames")
            crash.resume(child)
            crash.step(child, "grown")
            grow = wal.read_bytes()
            crash.resume(child)
            crash.step(child, "shrunk")
            committed = wal.read_bytes()
            crash.resume(child)
            crash.step(child, "spilled")
            crash.kill(child)
        tail = wal.read_bytes()
        require(db.read_bytes() == base, "unexpected checkpoint")
        require(committed.startswith(grow) and tail.startswith(committed), "WAL prefix changed")
        require(32 < len(grow) < len(committed) < len(tail), "missing commits or spill")
        width = size + 24
        for log in (grow, committed, tail):
            require((len(log) - 32) % width == 0, "partial capture")
        require([i + width for i in range(32, len(tail), width) if any(tail[i+4:i+8])]
                == [len(grow), len(committed)], "expected two commits")
        return base, grow, committed, tail


def packet(base, wal):
    return struct.pack(">II", len(base), len(wal)) + base + wal


def replay(base, wal):
    return subprocess.check_output([crash.WRITER, "wal"], input=packet(base, wal), timeout=10)


def compare(base, wal, pinned=None):
    image = replay(base, wal)
    with TemporaryDirectory(prefix="rattlesql-wal-reopen-") as tmp:
        folder = Path(tmp)
        path = folder / "copy.db"
        path.write_bytes(base)
        (folder / "copy.db-wal").write_bytes(wal)
        # SQLite must rebuild its own WAL index. No SHM from the writer.
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db, \
                closing(sqlite3.connect(":memory:")) as backup:
            db.backup(backup, pages=-1)
            require(backup.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "invalid backup")
            rows = backup.execute(TABLE).fetchall()
            keys = backup.execute(COVER).fetchall()
            if pinned is not None:
                require((rows, keys) == pinned, "backup differs from the live reader")
            require(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0), "checkpoint failed")
        require(path.read_bytes() == image, "Rattle and SQLite checkpoint images differ")
        # Leave both checkpoint images untouched. The CLI only accepts a
        # separate copy with rollback-mode read/write versions.
        require(image[18:20] == b"\x02\x02", "lost WAL header")
        copy = folder / "standalone.db"
        copy.write_bytes(image[:18] + b"\x01\x01" + image[20:])
        for command, expected in [([TABLE], rows), ([COVER], keys), (["--index", "by_rank"], keys)]:
            raw = subprocess.check_output([crash.READER, copy, *command], timeout=10)
            wanted = [[{"hex": v.hex()} if isinstance(v, bytes) else v for v in row] for row in expected]
            actual = [json.loads(line) for line in raw.splitlines()]
            require(actual == wanted, command)
            for row, target in zip(actual, wanted):
                require(list(map(type, row)) == list(map(type, target)), command)
        return len(image), tuple(r[2] for r in rows)


def demo():
    base, grow, committed, tail = capture(4096)
    print(f"SQLite {sqlite3.sqlite_version} · killed during transaction three · 4096-byte pages")
    print("WAL captured                       bytes   pages   visible names")
    for label, log in [("No frames", b""), ("Commit one", grow), ("One byte short of commit two", committed[:-1]),
                       ("Commit two", committed), ("Uncommitted pages after SIGKILL", tail)]:
        length, names = compare(base, log)
        print(f"{label:32} {len(log):7} {length//4096:7}   {', '.join(names)}")
    print("All five checkpoint images matched SQLite byte for byte.")


if __name__ == "__main__":
    demo()
