"""Compare covering seeks and table lookups with a forced RattleSQL table scan of the same file."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from matrix import BINARY

ROWS = 131_072
CASES = [
    ("Hit", "category, id", "= 42"),
    ("Open", "category, id", "> 1021"),
    ("Nulls", "id", "IS NULL"),
    ("Miss", "category, id", "= 2048"),
    ("Range", "category, id", "BETWEEN 17 AND 23"),
    ("Count", "count(*)", "BETWEEN 17 AND 23"),
]


def fixture(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""
            PRAGMA page_size=4096;
            CREATE TABLE events(id INTEGER PRIMARY KEY, category INTEGER, payload BLOB);
            WITH RECURSIVE n(i) AS (
                VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i < {ROWS}
            )
            INSERT INTO events
            SELECT i, CASE WHEN i%29 != 0 THEN (i*37)%1024 END, zeroblob(80) FROM n;
            CREATE INDEX by_category ON events(category);
        """)
        return [(name, f"SELECT {cols} FROM events", f"WHERE category {condition}",
                 sorted(db.execute(f"SELECT {cols} FROM events NOT INDEXED WHERE category {condition}")))
                for name, cols, condition in CASES]


def measure(path, sql, expected, root, ordered=False, table=None):
    proc = subprocess.run([BINARY, path, "--stats", sql], text=True, capture_output=True,
                          check=True, timeout=30)
    actual = [tuple(json.loads(line)) for line in proc.stdout.splitlines()]
    if not ordered:
        actual.sort()
    if actual != expected:
        raise ValueError(f"result mismatch for {sql}")
    schema, *trees = proc.stderr.splitlines()
    stats = [{k: int(v) for k, v in (field.split("=") for field in tree.split())} for tree in trees]
    roots = [root] if table is None else [root, table]
    if not schema.startswith("root=1 ") or [s["root"] for s in stats] != roots:
        raise ValueError(f"unexpected access path for {sql}: {trees}")
    work = [(s["pages_visited"], s["records_decoded"]) for s in stats]
    return work[0] if table is None else work


def lookups(path, roots):
    select = "SELECT id, payload FROM events"
    for clause in ("= 42 ORDER BY id", "= 2048 ORDER BY id", "= 42 ORDER BY id DESC LIMIT 5 OFFSET 90"):
        where = f"WHERE category {clause}"
        with closing(sqlite3.connect(path)) as db:
            rows = [(i, {"hex": b.hex()}) for i, b in db.execute(f"{select} NOT INDEXED {where}")]
        table, index = roots["events"], roots["by_category"]
        scan = measure(path, f"{select} NOT INDEXED {where}", rows, table, ordered=True)
        auto = measure(path, f"{select} {where}", rows, index, ordered=True, table=table)
        forced = measure(path, f"{select} INDEXED BY by_category {where}", rows, index, ordered=True, table=table)
        (ip, ir), (tp, tr) = auto
        if auto != forced or ip + tp >= scan[0] or tr != len(rows) or ir != len(rows) + (90 if "OFFSET" in clause else 0):
            raise ValueError(f"unexpected work for {where}: {scan}, {auto}, {forced}")
        if not rows and tp:
            raise ValueError("miss must not open the table")
        print(f"{clause}: scan {scan}, index {(ip, ir)}, table {(tp, tr)}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        cases = fixture(path)
        offset = "SELECT id FROM events ORDER BY id LIMIT 20 OFFSET 120000"
        after = "SELECT id FROM events WHERE id > 120000 ORDER BY id LIMIT 20"
        with closing(sqlite3.connect(path)) as db:
            page = db.execute(offset).fetchall()
            if page != db.execute(after).fetchall() or len(page) != 20:
                raise ValueError("pagination fixture changed")
            roots = dict(db.execute("SELECT name, rootpage FROM sqlite_schema"))
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • {path.stat().st_size:,} file bytes")
        print("Operation    Matches   Scan pages  Index pages   Scan decodes  Index decodes")
        for name, select, where, answer in cases:
            scan = measure(path, f"{select} NOT INDEXED {where}", answer, roots["events"])
            seek = measure(path, f"{select} INDEXED BY by_category {where}", answer, roots["by_category"])
            auto = measure(path, f"{select} {where}", answer, roots["by_category"])
            count = name == "Count"
            if scan[1] != ROWS or seek[1] != (0 if count else len(answer)) or seek[0] >= scan[0] or auto != seek:
                raise ValueError(f"{name} unexpected work: {scan}, {seek}, {auto}")
            matches = answer[0][0] if count else len(answer)
            print(f"{name:10} {matches:>9,} {scan[0]:>12,} {seek[0]:>12,} {scan[1]:>14,} {seek[1]:>14,}")
        print("Non-covering lookups (pages, records decoded)")
        lookups(path, roots)
        print("Same 20 rows starting at id 120001")
        skip = measure(path, offset, page, roots["events"], ordered=True)
        keyset = measure(path, after, page, roots["events"], ordered=True)
        if keyset[0] >= skip[0] or keyset[1] != len(page):
            raise ValueError(f"keyset failed to skip earlier leaves: {keyset} vs {skip}")
        for name, (pages, decoded) in (("OFFSET", skip), ("Keyset", keyset)):
            print(f"{name:10} {pages:>6,} table pages {decoded:>9,} records decoded")
