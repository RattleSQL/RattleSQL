"""Hold two SQLite read marks while a writer checkpoints and reuses the log."""
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import crash
from crash import require
from wal_capture import COMMITS, COVER, TABLE, compare, replay

WRITER = COMMITS + """
for mode in ('PASSIVE', 'RESTART', 'RESTART', 'RESTART'):
    result = db.execute(f'PRAGMA wal_checkpoint({mode})').fetchone()
    pause(f'{mode} {result}')
db.execute("UPDATE items SET name='Dione' WHERE id=1")
db.commit()
pause('reused')
raise RuntimeError('expected SIGKILL')
"""

READER = crash.SQLITE_CHILD + """
import json
db = sqlite3.connect('file:source.db?mode=ro', uri=True, timeout=0)
def read():
    return [db.execute(query).fetchall() for query in sys.argv[1:]]
db.execute('BEGIN')
rows = read()
pause(json.dumps(rows, default=bytes.hex))
if rows != read():
    raise RuntimeError('pinned rows or index changed')
pause('unchanged')
db.rollback()
pause('released ' + ' '.join(row[2] for row in read()[0]))
db.close()
"""


def snapshot(reader, names):
    rows, keys = json.loads(crash.next_event(reader, "snapshot"))
    require([row[2] for row in rows] == names, "unexpected snapshot")
    return ([(i, rank, name, bytes.fromhex(body)) for i, rank, name, body in rows],
            [tuple(key) for key in keys])


def release(reader):
    for event in ("unchanged", "released Rhea"):
        crash.resume(reader)
        crash.step(reader, event)
    crash.resume(reader)
    require(reader.wait(timeout=10) == 0, reader.stderr.read())


def observe(size):
    with TemporaryDirectory(prefix="rattlesql-wal-readers-") as tmp:
        folder = Path(tmp)
        db, wal = folder / "source.db", folder / "source.db-wal"

        def reader():
            return crash.child(folder, "-c", READER, TABLE, COVER, writer=sys.executable)

        def advance(event):
            crash.resume(writer)
            crash.step(writer, event)

        with crash.child(folder, "-c", WRITER, str(size), writer=sys.executable) as writer:
            crash.step(writer, "base")
            base = db.read_bytes()
            advance("grown")
            grown = wal.read_bytes()
            with reader() as old:
                older = snapshot(old, ["Titan", "Europa"])
                advance("shrunk")
                committed = wal.read_bytes()
                require(committed.startswith(grown), "writer replaced a pinned frame")
                width = size + 24
                first, total = [(len(log) - 32) // width for log in (grown, committed)]
                require(0 < first < total, "expected two separate commits")
                with reader() as fresh:
                    newer = snapshot(fresh, ["Rhea"])
                    advance(f"PASSIVE {(0, total, first)}")
                    partial = db.read_bytes()
                    advance(f"RESTART {(1, total, first)}")
                    release(old)
                    # Every frame is backfilled but a reader still needs the WAL.
                    advance(f"RESTART {(1, total, total)}")
                    full = db.read_bytes()
                    release(fresh)
            advance(f"RESTART {(0, total, total)}")
            require(db.read_bytes() == full, "restart changed the checkpoint image")
            require(wal.read_bytes() == committed, "restart discarded the WAL before reuse")
            advance("reused")
            crash.kill(writer)

        reused = wal.read_bytes()
        require(db.read_bytes() == full, "unexpected checkpoint after restart")
        require(len(reused) == len(committed), "expected WAL space reuse")
        require(reused[16:24] != committed[16:24], "WAL salt did not change")
        end = 32
        while end < len(reused) and reused[end+8:end+16] == reused[16:24]:
            end += width
        require(32 < end < len(reused) and reused[end:] == committed[end:], "old tail missing")
        compare(base, grown, older)
        compare(base, committed, newer)
        require(replay(base, committed) == full, "complete checkpoint differs")
        # All early pages were superseded or freed. The checkpoint counter
        # advanced to the first read mark without changing a database byte.
        require(partial == base, "partial checkpoint changed the base file")
        require(compare(full, reused)[1] == ("Dione",), "stale WAL frames won")
        require(replay(full, reused) == replay(full, reused[:end]), "old tail changed the result")
        return first, total, (end - 32) // width


def demo():
    first, total, used = observe(4096)
    print(f"SQLite {sqlite3.sqlite_version} · 4096-byte pages · two pinned read transactions")
    print("Checkpoint   Frames backfilled   Older reader    Newer reader    Result")
    for mode, n, old, new, result in [
        ("PASSIVE", first, "Titan, Europa", "Rhea", "OK"),
        ("RESTART", first, "Titan, Europa", "Rhea", "busy"),
        ("RESTART", total, "released", "Rhea", "busy"),
        ("RESTART", total, "released", "released", "OK"),
    ]:
        print(f"{mode:11}  {n:2}/{total:<17}{old:16}{new:16}{result}")
    print(f"At {first}/{total} the base file still held Io. No database byte had changed.")
    print(f"Next commit reused {used} of {total} frames. SQLite and RattleSQL ignored "
          f"{total-used} stale frames and read Dione.")


if __name__ == "__main__":
    demo()
