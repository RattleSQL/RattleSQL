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


def build(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO tasks VALUES(?,?,?)",
                       [(1, 7, "雪"), (2, 3, None), (3, 3, "")] +
                       [(i, 10 + i % 10, f"job {i}") for i in range(4, 101)])
        db.commit()


def counter(path):
    # Closed, quiescent fixture only.
    return int.from_bytes(path.read_bytes()[24:28], "big")


def results(db):
    answers = []
    for sql, params in READS:
        cursor = db.execute(sql, params)
        answers.append(([c[0] for c in cursor.description],
                        [[(type(v), v) for v in row] for row in cursor.fetchall()]))
    return answers


def check(path, reference):
    import rattlesql
    with closing(sqlite3.connect(reference)) as db:
        expected = results(db)
    with closing(sqlite3.connect(path)) as db:
        if results(db) != expected or db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise AssertionError("SQLite disagrees after update")
    with closing(rattlesql.connect(path)) as db:
        if results(db) != expected:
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


if __name__ == "__main__":
    with TemporaryDirectory(prefix="rattlesql-update-demo-") as tmp:
        run(Path(tmp))
