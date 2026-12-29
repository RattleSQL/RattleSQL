"""Read a small work queue through both engines and change one priority."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import experimental

SCHEMA = """CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT);
            CREATE INDEX queue ON tasks(priority);"""
READS = [
    ("SELECT id,priority,body FROM tasks ORDER BY id", ()),
    ("SELECT id,body FROM tasks WHERE id=?", (1,)),
    ("SELECT priority,id FROM tasks INDEXED BY queue WHERE priority=? ORDER BY priority,id", (3,)),
    ("SELECT priority,id FROM tasks INDEXED BY queue WHERE priority=? ORDER BY priority,id", (7,)),
    ("SELECT id,body FROM tasks WHERE id=?", (-1,)),
]
MOVE = "UPDATE tasks SET priority=3 WHERE id=1"
BACK = "UPDATE tasks SET priority=7 WHERE id=1"

# Both full leaves lack two bytes for the incoming ten-byte entry.
SPLIT = "UPDATE tasks SET priority=3773 WHERE id=2225"
SPLIT_READS = [READS[0], (READS[1][0], (2225,)), (READS[2][0], (3773,)),
               (READS[3][0], (7448,)), READS[4]]


def build_split(path):
    # Load before indexing so that SQLite promotes job 2225 to the root.
    # Two leading leaves each hold 408 ten-byte entries and eight free bytes.
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""PRAGMA page_size=4096;
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT);""")
        db.executemany("INSERT INTO tasks VALUES(?,?,NULL)",
                       ((1000+i, 3773+3*i) for i in range(1400)))
        db.execute("CREATE INDEX queue ON tasks(priority)")
        db.commit()


def build(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO tasks VALUES(?,?,?)",
                       [(1, 7, "雪"), (2, 3, None), (3, 3, "")] +
                       [(i, 10 + i % 10, f"job {i}") for i in range(4, 101)])
        db.commit()


def build_tree(path, direction, count, free):
    # CREATE INDEX after loading keeps both outer children after the table.
    # With free space, the destination has a tie and the middle child stays intact.
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""PRAGMA page_size=4096;
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT);""")
        db.executemany("INSERT INTO tasks VALUES(?,?,?)", [(1, 7, "first-job"), (2, 3, None)] +
                       [(i, 4 + i % 3, f"job {i}") for i in range(3, count + 1)])
        db.execute(f"CREATE INDEX queue ON tasks(priority {direction})")
        if free:
            db.execute("DELETE FROM tasks WHERE id BETWEEN 10 AND 90")
        db.commit()
        root, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='queue'").fetchone()
    return root


def counter(path):
    # Closed, quiescent fixture only.
    return int.from_bytes(path.read_bytes()[24:28], "big")


def results(db, reads):
    answers = []
    for sql, params in reads:
        cursor = db.execute(sql, params)
        answers.append(([c[0] for c in cursor.description],
                        [[(type(v), v) for v in row] for row in cursor.fetchall()]))
    return answers


def check(path, reference, reads=READS):
    import rattlesql
    with closing(sqlite3.connect(reference)) as db:
        expected = results(db, reads)
    with closing(sqlite3.connect(path)) as db:
        if results(db, reads) != expected or db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise AssertionError("SQLite disagrees after update")
    with closing(rattlesql.connect(path)) as db:
        if results(db, reads) != expected:
            raise AssertionError("SDK disagrees with SQLite")


def memory(folder, path, reference):
    # Python's fork can include the parent's RSS. Run an identical request
    # through the same small launcher as the release measurements instead.
    monitor = folder / "peak"
    source = Path(__file__).resolve().parents[1] / "tools/peak.c"
    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", source, "-o", monitor], check=True)
    peaks = []
    for sql in (MOVE, BACK, MOVE):
        result = subprocess.run([monitor, experimental.WRITER, "commit", "update", str(counter(path)), sql],
                                cwd=folder, input=b"+" * 12, capture_output=True, check=True, timeout=30)
        measured = re.fullmatch(rb"peak_kib=(\d+)\n", result.stderr)
        if not measured or result.stdout.splitlines()[-1:] != [b"durable"]:
            raise AssertionError("missing commit or peak RSS")
        peaks.append(int(measured[1]))
        with closing(sqlite3.connect(reference)) as db:
            db.execute(sql)
            db.commit()
        check(path, reference)
    print(f"Separate writer peak RSS in KiB · {peaks} · median {median(peaks)}")


def run(folder):
    path, reference = folder / "transfer.db", folder / "sqlite.db"
    build(path)
    reference.write_bytes(path.read_bytes())
    inode = path.stat().st_ino
    check(path, reference)
    times = []
    for sql in [MOVE, BACK] * 20:
        token = counter(path)
        start = perf_counter_ns()
        changed = experimental.update(path, sql, expected_counter=token, experimental=True)
        times.append((perf_counter_ns() - start) / 1e6)
        if not changed or counter(path) != token + 1 or path.stat().st_ino != inode:
            raise AssertionError("lost a commit")
        with closing(sqlite3.connect(reference)) as db:
            db.execute(sql)
            db.commit()
        check(path, reference)
    print(f"SQLite {sqlite3.sqlite_version} · {path.stat().st_size} bytes · {len(times)} commits")
    print(f"{(len(times)+1)*len(READS)} SDK reads agreed with SQLite including types, columns and order")
    print(f"Commit including child startup · median {median(times):.2f} ms · p95 {sorted(times)[37]:.2f} ms")
    memory(folder, path, reference)


def full_leaf(folder, split=False):
    # Each timed edit starts from the same 1,100-job image. A reverse
    # edit would leave the destination with a different amount of space.
    path, reference = folder / "transfer.db", folder / "sqlite.db"
    if split:
        build_split(path)
        sql, reads = SPLIT, SPLIT_READS
        pages = [1, 6, 7, 8, 10, 12]
    else:
        build_tree(path, "ASC", 1100, False)
        sql, reads = MOVE, READS
        pages = [1, 3, 8, 9, 10, 11]
    before = path.read_bytes()
    token = counter(path)
    reference.write_bytes(before)
    check(path, reference, reads)
    with closing(sqlite3.connect(reference)) as db:
        db.execute(sql)
        db.commit()
    reference_size = reference.stat().st_size
    times = []
    for _ in range(20):
        path.write_bytes(before)
        start = perf_counter_ns()
        changed = experimental.update(path, sql, expected_counter=token, experimental=True)
        times.append((perf_counter_ns() - start) / 1e6)
        after = path.read_bytes()
        size = len(before) + (4096 if split else 0)
        if not changed or len(after) != size or counter(path) != token + 1:
            raise AssertionError("unexpected commit size or change counter")
        writes = [1+i//4096 for i in range(0, size, 4096) if before[i:i+4096] != after[i:i+4096]]
        if writes != pages:
            raise AssertionError(f"expected writes to {pages}, changed {writes}")
        check(path, reference, reads)
    label = "Split · 1,400 jobs" if split else "Full leaf · 1,100 jobs"
    print(f"{label} · {len(before)} → {size} bytes · SQLite {reference_size} bytes · changed pages {pages}")
    print(f"{len(times)} fresh copies · {(len(times)+1)*len(reads)} SDK reads agreed with SQLite")
    print(f"Commit including child startup · median {median(times):.2f} ms · p95 {sorted(times)[18]:.2f} ms")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="rattlesql-update-demo-") as tmp:
        run(Path(tmp))
    with TemporaryDirectory(prefix="rattlesql-full-leaf-") as tmp:
        full_leaf(Path(tmp))
    with TemporaryDirectory(prefix="rattlesql-split-") as tmp:
        full_leaf(Path(tmp), split=True)
