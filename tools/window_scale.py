"""Keep the table fixed and widen moving counts, sums and extrema from three rows to the whole table."""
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


def query(function, radius):
    return (f"SELECT {function}(v) OVER (ORDER BY i ROWS BETWEEN {radius} PRECEDING AND {radius} FOLLOWING) "
            "FROM t ORDER BY i")


def sample(path, function, radius, expected, pages):
    begin = perf_counter()
    result = subprocess.run([BINARY, path, "--stats", query(function, radius)], capture_output=True,
                            check=True, text=True, timeout=30)
    elapsed = (perf_counter() - begin) * 1000
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    if rows != expected or any(type(row[0]) is not int for row in rows):
        raise ValueError(f"wrong {function} or storage class at radius {radius}")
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
            cases = [(fn, radius) for radius in RADII for fn in ("count", "sum", "min", "max")]
            expected = {case: [list(row) for row in db.execute(query(*case))] for case in cases}
        before = fingerprint(path)
        times = {case: [] for case in cases}
        for i in range(RUNS + 1):
            shift = i % len(cases)
            for case in cases[shift:] + cases[:shift]:
                ms = sample(path, *case, expected[case], pages)
                if i:
                    times[case].append(ms)
        if before != fingerprint(path):
            raise ValueError("snapshot changed")
        print(f"SQLite {sqlite3.sqlite_version} · {ROWS:,} typed counts, sums, minima and maxima matched per width · {pages} table pages per query")
        print(f"{BINARY} · median of {RUNS} warm runs including process start and output")
        for (function, radius), samples in times.items():
            width = min(ROWS, 2 * radius + 1)
            print(f"{function:5} · {width:6,} rows max · {median(samples):.2f} ms ({min(samples):.2f}–{max(samples):.2f})")


if __name__ == "__main__":
    main()
