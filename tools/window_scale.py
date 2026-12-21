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


def query(aggregate, radius):
    return (f"SELECT {aggregate} OVER (ORDER BY i ROWS BETWEEN {radius} PRECEDING AND {radius} FOLLOWING) "
            "FROM t ORDER BY i")


def sample(path, aggregate, radius, expected, pages, storage):
    begin = perf_counter()
    result = subprocess.run([BINARY, path, "--stats", query(aggregate, radius)], capture_output=True,
                            check=True, text=True, timeout=30)
    elapsed = (perf_counter() - begin) * 1000
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    if rows != expected or any(type(row[0]) is not storage for row in rows):
        raise ValueError(f"wrong {aggregate} or storage class at radius {radius}")
    schema, table = result.stderr.splitlines()
    stats = {k: int(v) for k, v in (s.split("=") for s in table.split())}
    if not schema.startswith("root=1 ") or stats != {"root": 2, "pages_visited": pages, "records_decoded": ROWS}:
        raise ValueError(result.stderr)
    return elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--numeric-text", action="store_true", help="compare moving sums across four input formats")
    mode.add_argument("--filtered", action="store_true", help="filter out every third row without moving the frame")
    args = parser.parse_args()
    # Each expression has an SQLite reference and an expected result type.
    expressions = {}
    if args.numeric_text:
        for column in ("v", "digits", "duration", "raw"):
            term = f"sum({column})"
            expressions[column] = (term, term, int if column in ("v", "digits") else float)
    else:
        for fn in ("count", "sum", "min", "max"):
            ref = f"{fn}(v)"
            key = "*" if fn == "count" else "i"
            term = f"{fn}({key}) FILTER (WHERE v IS NOT NULL)" if args.filtered else ref
            # v holds i except on every third row. Reference v directly
            # even where older SQLite versions ignore FILTER on extrema.
            expressions[fn] = (term, ref, int)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "counts.db"
        with closing(sqlite3.connect(path)) as db:
            fields = ",digits TEXT,duration TEXT,raw BLOB" if args.numeric_text else ""
            values = ",v,v||' ms',CAST(v AS BLOB)" if args.numeric_text else ""
            db.executescript(f"PRAGMA page_size=4096; CREATE TABLE t(i INTEGER PRIMARY KEY,v{fields});"
                             f"WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<{ROWS}), "
                             "source(i,v) AS (SELECT i,CASE WHEN i%3 THEN i END FROM s) "
                             f"INSERT INTO t SELECT i,v{values} FROM source;")
            # The fresh file contains only the schema and one table tree.
            pages = db.execute("PRAGMA page_count").fetchone()[0] - 1
            cases = [(key, radius) for radius in RADII for key in expressions]
            expected = {}
            for key, radius in cases:
                _, reference, storage = expressions[key]
                rows = [list(row) for row in db.execute(query(reference, radius))]
                if len(rows) != ROWS or any(type(row[0]) is not storage for row in rows):
                    raise ValueError(f"unexpected SQLite storage class for {reference}")
                if args.numeric_text and key != "v" and rows != expected["v", radius]:
                    raise ValueError(f"{reference} must sum to the same value as the integer column")
                expected[key, radius] = rows
        before = fingerprint(path)
        times = {case: [] for case in cases}
        for i in range(RUNS + 1):
            shift = i % len(cases)
            for case in cases[shift:] + cases[:shift]:
                aggregate, _, storage = expressions[case[0]]
                ms = sample(path, aggregate, case[1], expected[case], pages, storage)
                if i:
                    times[case].append(ms)
        if before != fingerprint(path):
            raise ValueError("snapshot changed")
        if args.filtered:
            print("FILTER (WHERE v IS NOT NULL) on COUNT(*) and rowid aggregates · SQLite reference uses nullable v")
        suite = "moving sums per format" if args.numeric_text else "counts, sums, minima and maxima"
        print(f"SQLite {sqlite3.sqlite_version} · {ROWS:,} typed {suite} matched per width · {pages} table pages per query")
        print(f"{BINARY} · median of {RUNS} warm runs including process start and output")
        for (key, radius), samples in times.items():
            width = min(ROWS, 2 * radius + 1)
            print(f"{key:8} · {width:6,} rows max · {median(samples):.2f} ms ({min(samples):.2f}–{max(samples):.2f})")


if __name__ == "__main__":
    main()
