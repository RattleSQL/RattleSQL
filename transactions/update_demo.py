"""Drain and refill an indexed queue, then change priorities on larger snapshots."""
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


def build_queue(path, jobs):
    if jobs == 1100:
        build_tree(path, "ASC", jobs, False)
        return 1, MOVE, READS, [1, 3, 8, 9, 10, 11]

    # Load before indexing to put the moving job in the root. Removing
    # job 1900 after indexing frees one slot in the third leaf only.
    job, pages = {
        1400: (2225, [1, 6, 7, 8, 9, 10]),
        1699: (2634, [1, 7, 8, 9, 10, 11, 12]),
        1700: (2634, [1, 7, 8, 9, 12, 14]),
    }[jobs]
    count = 1400 if jobs == 1400 else 1700
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""PRAGMA page_size=4096;
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT);""")
        db.executemany("INSERT INTO tasks VALUES(?,?,NULL)",
                       ((1000+i, 3773+3*i) for i in range(count)))
        db.execute("CREATE INDEX queue ON tasks(priority)")
        if jobs == 1699:
            db.execute("DELETE FROM tasks WHERE id=1900")
        db.commit()
    old = 3773 + 3 * (job - 1000)
    reads = [READS[0], (READS[1][0], (job,)), (READS[2][0], (3773,)),
             (READS[3][0], (old,)), READS[4]]
    return job, f"UPDATE tasks SET priority=3773 WHERE id={job}", reads, pages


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


def next_job(path):
    """Read one closed queue. Keep its counter with the decision until DELETE."""
    import rattlesql
    token = counter(path)
    rows = rattlesql.query(path, "SELECT priority,id FROM tasks INDEXED BY queue "
                                "WHERE priority IS NOT NULL ORDER BY priority,id LIMIT 1")
    return token, rows[0] if rows else None


def queue_schema(*, unique=False):
    kind = "UNIQUE INDEX" if unique else "INDEX"
    schema = f"""CREATE TABLE "work list"(ticket INTEGER PRIMARY KEY, priority INTEGER NOT NULL);
                CREATE {kind} "pick next" ON "work list"(priority);"""
    table = 'SELECT ticket,priority FROM "work list" NOT INDEXED ORDER BY ticket'
    index = ('SELECT priority,ticket FROM "work list" INDEXED BY "pick next" '
             'WHERE priority IS NOT NULL ORDER BY priority,ticket')
    return schema, table, index


def queue_scripts():
    """One more job makes both roots split on an 8-byte rowid boundary."""
    schema, table, index = queue_schema()
    base = 1 << 49
    rows = ",".join(f"({base+i},{base+i%17})" for i in range(185))
    initial = schema + 'INSERT INTO "work list" VALUES' + rows + ';'
    insert = f'INSERT INTO "work list" VALUES({base+185},{base})'
    return initial, insert, table, index


def fresh_queue(folder):
    """Create both images in RattleSQL, then let each writer use the committed file."""
    initial, insert, table, index = queue_scripts()
    path, reference = folder / "transfer.db", folder / "control.db"
    # Fresh SQL fixtures use exclusive creation. Only the new directory
    # passed by the demo is eligible. Use ordinary edits from here on.
    run = subprocess.run([experimental.WRITER, "commit", "sql", initial, insert],
                         cwd=folder, input=b"+" * 16, capture_output=True, timeout=30)
    if run.returncode or run.stdout.splitlines()[-1:] != [b"durable"]:
        raise AssertionError(run.stderr)
    inode = path.stat().st_ino
    with closing(sqlite3.connect(reference)) as db:
        db.executescript(initial + insert)
    reads = [(table, ()), (index, ())]
    check(path, reference, reads)
    base = 1 << 49
    actions = [
        (None, f'INSERT INTO "work list" VALUES({base-1},{base})'),
        (experimental.update, f'UPDATE "work list" SET priority={base+16} WHERE ticket={base-1}'),
        (experimental.delete, f'DELETE FROM "work list" WHERE ticket={base+185}'),
        (experimental.insert, insert),
    ]
    for token, (edit, sql) in enumerate(actions, 2):
        if edit is None:
            with closing(sqlite3.connect(path)) as db:
                db.execute(sql)
                db.commit()
        elif not edit(path, sql, expected_counter=token, experimental=True):
            raise AssertionError("expected a change")
        with closing(sqlite3.connect(reference)) as db:
            db.execute(sql)
            db.commit()
        check(path, reference, reads)
        if path.stat().st_ino != inode or counter(path) != token+1 or path.stat().st_size != 7*4096:
            raise AssertionError("unexpected file identity, counter or length")
    print("Created in RattleSQL · 187 jobs after SQLite and native edits · both scans agree in 28 KiB")


def lifecycle(folder):
    """Alternate writers on one file, checking both orderings after every commit."""
    path, reference = folder / "transfer.db", folder / "sqlite.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            PRAGMA auto_vacuum=NONE;
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL);
            CREATE INDEX queue ON tasks(priority);
        """)
    reference.write_bytes(path.read_bytes())
    inode = path.stat().st_ino
    # The index predicate covers every job because priority is NOT NULL.
    reads = [("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ()),
             ("SELECT priority,id FROM tasks INDEXED BY queue WHERE priority IS NOT NULL ORDER BY priority,id", ())]

    def read_queue():
        check(path, reference, reads)
        token, job = next_job(path)
        with closing(sqlite3.connect(reference)) as db:
            expected = db.execute("SELECT priority,id FROM tasks NOT INDEXED ORDER BY priority,id LIMIT 1").fetchone()
        if job != expected:
            raise AssertionError("wrong next job")
        return token, job

    # The first DELETE cancels a specific job. Later native deletes
    # choose the next job from the closed snapshot, including after reuse.
    actions = [
        (experimental.insert, "INSERT INTO tasks VALUES(1,3)"),
        (None, "INSERT INTO tasks VALUES(3,7)"),
        (experimental.insert, "INSERT INTO tasks VALUES(2,7)"),
        (None, "UPDATE tasks SET priority=8 WHERE id=3"),
        (experimental.update, "UPDATE tasks SET priority=3 WHERE id=2"),
        (None, "INSERT INTO tasks VALUES(4,7)"),
        (experimental.delete, "DELETE FROM tasks WHERE id=2"),
        (None, "DELETE FROM tasks WHERE id=4"),
        (experimental.delete, None),
        (None, "DELETE FROM tasks WHERE id=3"),
        (experimental.insert, "INSERT INTO tasks VALUES(1,10)"),
        (None, "UPDATE tasks SET priority=3 WHERE id=1"),
        (experimental.delete, None),
        (None, "INSERT INTO tasks VALUES(1,11)"),
        (experimental.delete, None),
    ]
    empty, retries = [], 0
    token, job = read_queue()
    for step, (edit, sql) in enumerate(actions, 1):
        before = path.read_bytes()
        if sql is None:
            if job is None:
                raise AssertionError("missing job")
            sql = f"DELETE FROM tasks WHERE id={job[1]}"
        if edit:
            # Never open another descriptor in this process under SQLite's lock.
            with closing(sqlite3.connect(path)) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    edit(path, sql, expected_counter=token, experimental=True)
                except experimental.Busy:
                    retries += 1
                else:
                    raise AssertionError("writer ignored a reserved lock")
                db.rollback()
            if path.read_bytes() != before:
                raise AssertionError("busy writer changed the queue")
            if not edit(path, sql, expected_counter=token, experimental=True):
                raise AssertionError("lost a queue edit")
        else:
            with closing(sqlite3.connect(path)) as db:
                db.execute(sql)
                db.commit()
        with closing(sqlite3.connect(reference)) as db:
            if db.execute(sql).rowcount != 1:
                raise AssertionError("reference edit missed the job")
            db.commit()
        following, job = read_queue()
        if following != token + 1 or path.stat().st_ino != inode or path.stat().st_size != 3*4096:
            raise AssertionError("unexpected counter, replacement or growth")
        token = following
        if job is None:
            empty.append(step)
    if empty != [10, 13, 15]:
        raise AssertionError("queue did not drain at expected commits")
    print(f"Alternating writers · {len(actions)} commits, {retries} busy retries, "
          f"{3*(len(actions)+1)} SDK reads · empty after commits {empty}")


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


def full_leaf(folder, jobs):
    # A reverse edit can leave the destination with different free space.
    path, reference = folder / "transfer.db", folder / "sqlite.db"
    _, sql, reads, pages = build_queue(path, jobs)
    before = path.read_bytes()
    token = counter(path)
    reference.write_bytes(before)
    check(path, reference, reads)
    with closing(sqlite3.connect(reference)) as db:
        db.execute(sql)
        db.commit()
    reference_size = reference.stat().st_size
    size = len(before) + (4096 if jobs == 1700 else 0)
    if reference_size != size:
        raise AssertionError("unexpected SQLite size")
    times = []
    for _ in range(20):
        path.write_bytes(before)
        start = perf_counter_ns()
        changed = experimental.update(path, sql, expected_counter=token, experimental=True)
        times.append((perf_counter_ns() - start) / 1e6)
        after = path.read_bytes()
        if not changed or len(after) != size or counter(path) != token + 1:
            raise AssertionError("unexpected commit size or change counter")
        writes = [1+i//4096 for i in range(0, size, 4096) if before[i:i+4096] != after[i:i+4096]]
        if writes != pages:
            raise AssertionError(f"expected writes to {pages}, changed {writes}")
        check(path, reference, reads)
    print(f"{jobs:,} jobs · {len(before)} → {size} bytes · SQLite {reference_size} bytes · changed pages {pages}")
    print(f"{len(times)} fresh copies · {(len(times)+1)*len(reads)} SDK reads agreed with SQLite")
    print(f"Commit including child startup · median {median(times):.2f} ms · p95 {sorted(times)[18]:.2f} ms")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="rattlesql-fresh-") as tmp:
        fresh_queue(Path(tmp))
    with TemporaryDirectory(prefix="rattlesql-queue-") as tmp:
        lifecycle(Path(tmp))
    with TemporaryDirectory(prefix="rattlesql-update-demo-") as tmp:
        run(Path(tmp))
    for jobs in (1100, 1400, 1699, 1700):
        with TemporaryDirectory(prefix="rattlesql-full-leaf-") as tmp:
            full_leaf(Path(tmp), jobs)
