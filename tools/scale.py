"""A million-row smoke test, independent of machine speed or OS cache state."""
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from matrix import BINARY

# Permute the 32 keys twice. Half are gaps. A LEFT JOIN must deliver
# all 64 positions even though only 16 distinct table records exist.
REQUEST_IDS = [800001 + i * 17 % 32 for i in range(64)]
REQUESTS = ", ".join(f"({i}, {key})" for i, key in enumerate(REQUEST_IDS))
# Repeat the same requests 64 times in one bound array. Keep the number
# of distinct IDs constant so the larger output need not read more pages.
JSON_IDS = json.dumps(REQUEST_IDS * 64)
JSON_BATCH = ("SELECT w.key,w.value,e.label FROM (SELECT key,value FROM json_each(?)) w "
              "LEFT JOIN events e ON e.id=w.value ORDER BY w.key")
CASES = [
    ("Count", "SELECT count(*) FROM events"),
    ("Summary", "SELECT count(label),count(*) FILTER (WHERE id<=1000000),"
                "sum(id),avg(id),total(id),count(*) OVER () FROM events"),
    ("Subquery", "SELECT count(*),sum(id),avg(id),count(*) OVER () FROM (SELECT id FROM events)"),
    ("Point", "SELECT id, label FROM events WHERE id = 800001"),
    ("Fraction", "SELECT id FROM events WHERE id BETWEEN 800000.5 AND 800001.5"),
    ("Noninteger", "SELECT id FROM events WHERE id=800001.5"),
    ("Gap", "SELECT id, label FROM events WHERE id = 800002"),
    ("Batch", f"SELECT w.column1,w.column2,e.label FROM (VALUES {REQUESTS}) w "
              "LEFT JOIN events e ON e.id=w.column2 ORDER BY w.column1"),
    ("Three roots", "SELECT a.id,b.label,c.id FROM events a JOIN events b USING(id) "
                    "LEFT JOIN events c ON c.id=b.id WHERE a.id IN (1,800001,800002,800003,1,1999999,NULL) "
                    "ORDER BY a.id DESC"),
    ("Last ten", "SELECT id, label FROM events ORDER BY id DESC LIMIT 10"),
    ("By label", "SELECT id, label FROM events ORDER BY label DESC, id LIMIT 3"),
    ("Range", "SELECT id FROM events WHERE id BETWEEN 888000 AND 889999 ORDER BY id DESC"),
    ("Limit zero", "SELECT * FROM events LIMIT 0"),
]


def fixture(path):
    db = sqlite3.connect(path)
    try:
        db.executescript("""
            PRAGMA page_size = 4096;
            CREATE TABLE events(id INTEGER PRIMARY KEY, label TEXT, payload BLOB);
            WITH RECURSIVE series(x) AS (
                VALUES(0)
                UNION ALL SELECT x + 1 FROM series WHERE x < 999999
            )
            INSERT INTO events SELECT 2*x + 1, printf('evt-%06d',x), zeroblob(80) FROM series;
        """)
        return [[list(row) for row in db.execute(sql)] for _, sql in CASES]
    finally:
        db.close()


def measure(path, case, expected, *args):
    name, sql = case
    run = subprocess.run([BINARY, path, "--stats", sql, *args], text=True, capture_output=True,
                         timeout=120, check=True)
    actual = [json.loads(row) for row in run.stdout.splitlines()]
    if actual != expected or any(list(map(type, a)) != list(map(type, b)) for a, b in zip(actual, expected)):
        raise ValueError(f"SQLite mismatch: {sql}")
    _, *lines = run.stderr.splitlines()
    roots = [{k: int(v) for k, v in (s.split("=") for s in line.split())} for line in lines]
    if len(roots) != (3 if name == "Three roots" else 1) or any(r["root"] != 2 for r in roots):
        raise ValueError(f"unexpected tree visits: {lines}")
    pages = sum(r["pages_visited"] for r in roots)
    decoded = sum(r["records_decoded"] for r in roots)
    if name == "Three roots":
        if len(expected) != 4 or any(r["records_decoded"] != 4 or r["pages_visited"] > 10 for r in roots):
            raise ValueError(f"expected four lookups in each tree: {lines}")
    elif name == "Noninteger":
        if expected or pages or decoded:
            raise ValueError(f"fractional equality must skip the tree: {lines}")
    elif name == "Count":
        if decoded != 0 or expected != [[1_000_000]] or pages + 1 != path.stat().st_size // 4096:
            raise ValueError(f"bad full scan: {lines}")
    elif name in ("Summary", "Subquery"):
        if len(expected) != 1 or decoded != 1_000_000 or pages + 1 != path.stat().st_size // 4096:
            raise ValueError(f"expected one pass over the summary input: {lines}")
    elif name == "By label":
        if len(expected) != 3 or decoded != 1_000_000 or pages + 1 != path.stat().st_size // 4096:
            raise ValueError(f"expected a full scan for the three largest labels: {lines}")
    elif name in ("Batch", "JSON batch"):
        size = 64 if name == "Batch" else 4096
        if (len(expected), sum(row[2] is None for row in expected)) != (size, size//2):
            raise ValueError("expected half the requests to miss")
        if decoded != 16 or not 0 < pages <= 6:
            raise ValueError(f"expected one shared path for nearby keys: {lines}")
    elif decoded != len(expected) or pages > (100 if name == "Range" else 8):
        raise ValueError(f"unexpected work: {name}, {lines}")
    print(f"{name:12} {len(expected):>9,} {pages:>12,} {decoded:>14,}", flush=True)
    return pages


def check_summaries(app, env):
    """Run both million-row summaries through the checked CLI and SDK."""
    from contextlib import closing
    from catalogue import measure as compare_clients
    from corpus import fingerprint
    from node_corpus import consumer

    node = consumer(app, env)
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        fixture(path)
        before = fingerprint(path)
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
            for name in ("Summary", "Subquery"):
                sql = dict(CASES)[name]
                answer, work = compare_clients(app, env, node, db, path, image, sql, [])
                if not answer or work != {"rows": 1, "pages": pages, "decoded": 1_000_000}:
                    raise ValueError(f"expected one scan for {name}: {work}")
                print(f"{name} · SQLite {sqlite3.sqlite_version}, CLI, Python and Node · {work} · {answer['rows'][0]}")
        if before != fingerprint(path):
            raise ValueError("summary fixture changed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        answers = fixture(path)
        print(f"SQLite {sqlite3.sqlite_version} • 1,000,000 rows • {path.stat().st_size:,} bytes")
        print("Operation      Results  Table pages   Rows decoded")
        for case, rows in zip(CASES, answers):
            pages = measure(path, case, rows)
            if case[0] == "Batch":
                db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
                try:
                    expected = [list(row) for row in db.execute(JSON_BATCH, (JSON_IDS,))]
                finally:
                    db.close()
                if measure(path, ("JSON batch", JSON_BATCH), expected, "text:" + JSON_IDS) != pages:
                    raise ValueError("repeating the same 32 probes changed the page count")
