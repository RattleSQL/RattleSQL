"""Keep the table fixed and widen a moving COUNT from three rows to the whole table."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from corpus import fingerprint
from matrix import BINARY

ROWS = 65_536
RADII = (1, 128, ROWS // 2)
RUNS = 9


def query(radius):
    return (f"SELECT count(v) OVER (ORDER BY i ROWS BETWEEN {radius} PRECEDING AND {radius} FOLLOWING) "
            "FROM t ORDER BY i")


def sample(path, radius, expected, pages):
    begin = perf_counter()
    result = subprocess.run([BINARY, path, "--stats", query(radius)], capture_output=True,
                            check=True, text=True, timeout=30)
    elapsed = (perf_counter() - begin) * 1000
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    if rows != expected or any(type(row[0]) is not int for row in rows):
        raise ValueError(f"wrong count or storage class at radius {radius}")
    schema, table = result.stderr.splitlines()
    stats = {k: int(v) for k, v in (s.split("=") for s in table.split())}
    if not schema.startswith("root=1 ") or stats != {"root": 2, "pages_visited": pages, "records_decoded": ROWS}:
        raise ValueError(result.stderr)
    return elapsed


def main():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "counts.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("PRAGMA page_size=4096; CREATE TABLE t(i INTEGER PRIMARY KEY,v);"
                             f"WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<{ROWS}) "
                             "INSERT INTO t SELECT i,CASE WHEN i%3 THEN i END FROM s;")
            # The fresh file contains only the schema and one table tree.
            pages = db.execute("PRAGMA page_count").fetchone()[0] - 1
            expected = {r: [list(row) for row in db.execute(query(r))] for r in RADII}
        before = fingerprint(path)
        times = {r: [] for r in RADII}
        for i in range(RUNS + 1):
            shift = i % len(RADII)
            for r in RADII[shift:] + RADII[:shift]:
                ms = sample(path, r, expected[r], pages)
                if i:
                    times[r].append(ms)
        if before != fingerprint(path):
            raise ValueError("snapshot changed")
        print(f"SQLite {sqlite3.sqlite_version} · {ROWS:,} typed counts matched · {pages} table pages per query")
        print(f"{BINARY} · median of {RUNS} warm runs including process start and output")
        for radius, samples in times.items():
            width = min(ROWS, 2 * radius + 1)
            print(f"{width:6,} rows max · {median(samples):.2f} ms ({min(samples):.2f}–{max(samples):.2f})")


if __name__ == "__main__":
    main()
