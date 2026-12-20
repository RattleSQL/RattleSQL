"""Keep the table fixed and widen moving counts, sums and extrema from three rows to the whole table."""
import argparse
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


def query(function, radius, filtered=False):
    aggregate = f"{function}(v)"
    if filtered:
        key = "*" if function == "count" else "i"
        aggregate = f"{function}({key}) FILTER (WHERE v IS NOT NULL)"
    return (f"SELECT {aggregate} OVER (ORDER BY i ROWS BETWEEN {radius} PRECEDING AND {radius} FOLLOWING) "
            "FROM t ORDER BY i")


def sample(path, function, radius, expected, pages, filtered):
    begin = perf_counter()
    result = subprocess.run([BINARY, path, "--stats", query(function, radius, filtered)], capture_output=True,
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--filtered", action="store_true", help="filter out every third row without moving the frame")
    filtered = parser.parse_args().filtered
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "counts.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("PRAGMA page_size=4096; CREATE TABLE t(i INTEGER PRIMARY KEY,v);"
                             f"WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<{ROWS}) "
                             "INSERT INTO t SELECT i,CASE WHEN i%3 THEN i END FROM s;")
            # The fresh file contains only the schema and one table tree.
            pages = db.execute("PRAGMA page_count").fetchone()[0] - 1
            cases = [(fn, radius) for radius in RADII for fn in ("count", "sum", "min", "max")]
            # v holds i except on every third row, where it is NULL.
            # Aggregating v in SQLite is an independent reference for
            # the filtered rowid and COUNT(*) even on older SQLite builds.
            expected = {case: [list(row) for row in db.execute(query(*case))] for case in cases}
        before = fingerprint(path)
        times = {case: [] for case in cases}
        for i in range(RUNS + 1):
            shift = i % len(cases)
            for case in cases[shift:] + cases[:shift]:
                ms = sample(path, *case, expected[case], pages, filtered)
                if i:
                    times[case].append(ms)
        if before != fingerprint(path):
            raise ValueError("snapshot changed")
        if filtered:
            print("FILTER (WHERE v IS NOT NULL) on COUNT(*) and rowid aggregates · SQLite reference uses nullable v")
        print(f"SQLite {sqlite3.sqlite_version} · {ROWS:,} typed counts, sums, minima and maxima matched per width · {pages} table pages per query")
        print(f"{BINARY} · median of {RUNS} warm runs including process start and output")
        for (function, radius), samples in times.items():
            width = min(ROWS, 2 * radius + 1)
            print(f"{function:5} · {width:6,} rows max · {median(samples):.2f} ms ({min(samples):.2f}–{max(samples):.2f})")


if __name__ == "__main__":
    main()
