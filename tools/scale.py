"""A million-row smoke test, independent of machine speed or OS cache state."""
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from matrix import BINARY

CASES = [
    ("Count", "SELECT count(*) FROM events"),
    ("Point", "SELECT id, label FROM events WHERE id = 800001"),
    ("Gap", "SELECT id, label FROM events WHERE id = 800002"),
    ("Last ten", "SELECT id, label FROM events ORDER BY id DESC LIMIT 10"),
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


def measure(path, case, expected):
    name, sql = case
    run = subprocess.run([BINARY, path, "--stats", sql], text=True, capture_output=True,
                         timeout=120, check=True)
    if [json.loads(row) for row in run.stdout.splitlines()] != expected:
        raise ValueError(f"SQLite mismatch: {sql}")
    _, table = run.stderr.splitlines()
    stats = {k: int(v) for k, v in (s.split("=") for s in table.split())}
    pages = stats["pages_visited"]
    decoded = stats["records_decoded"]
    if name == "Count":
        if decoded != 0 or expected != [[1_000_000]] or pages + 1 != path.stat().st_size // 4096:
            raise ValueError(f"bad full scan: {table}")
    elif decoded != len(expected) or pages > (100 if name == "Range" else 8):
        raise ValueError(f"unexpected work: {name}, {table}")
    print(f"{name:12} {len(expected):>9,} {pages:>12,} {decoded:>14,}", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        answers = fixture(path)
        print(f"SQLite {sqlite3.sqlite_version} • 1,000,000 rows • {path.stat().st_size:,} bytes")
        print("Operation      Results  Table pages   Rows decoded")
        for case, rows in zip(CASES, answers):
            measure(path, case, rows)
