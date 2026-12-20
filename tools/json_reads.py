"""Measure eight separate JSON paths and a single multi-path call on the same closed snapshot."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from matrix import BINARY

ROWS = 4096
RUNS = 7
# Inspect the same eight readings in request order. The last reading
# differs in half the documents, so all eight tests matter on every row.
POSITIONS = [7, 4, 13, 9, 0, 15, 3, 11]
PATHS = [f"'$.readings[{i}].value'" for i in POSITIONS]
EXPECTED = [i * 101 for i in POSITIONS]
SEPARATE = " AND ".join(f"json_extract(doc,{p})={v}" for p, v in zip(PATHS, EXPECTED))
TOGETHER = f"json_extract(doc,{','.join(PATHS)})='{json.dumps(EXPECTED, separators=(',', ':'))}'"
QUERIES = [f"SELECT id FROM events WHERE {where} ORDER BY id" for where in (SEPARATE, TOGETHER)]


def documents():
    readings = [{"name": f"sensor-{i}", "value": i * 101} for i in range(16)]
    for i in range(ROWS):
        readings[POSITIONS[-1]]["value"] = EXPECTED[-1] + i % 2
        yield i, json.dumps({"event": i, "readings": readings}, separators=(",", ":"))


def measure(path, sql, expected):
    start = perf_counter()
    result = subprocess.run([BINARY, path, "--stats", sql], capture_output=True,
                            text=True, check=True, timeout=60)
    elapsed = perf_counter() - start
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    if rows != expected or any(type(row[0]) is not int for row in rows):
        raise ValueError(f"SQLite mismatch for {sql}")
    _, line = result.stderr.splitlines()
    stats = {k: int(v) for k, v in (s.split("=") for s in line.split())}
    if stats["root"] != 2 or stats["records_decoded"] != ROWS:
        raise ValueError(line)
    return elapsed * 1000, stats["pages_visited"]


def main():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "events.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("PRAGMA page_size=4096; CREATE TABLE events(id INTEGER PRIMARY KEY,doc TEXT)")
            db.executemany("INSERT INTO events VALUES(?,?)", documents())
            db.commit()
            expected = [[i] for i in range(0, ROWS, 2)]
            for sql in QUERIES:
                if [list(row) for row in db.execute(sql)] != expected:
                    raise ValueError("SQLite fixture changed")
        samples = [[], []]
        pages = set()
        for i in range(RUNS + 1):
            for j in ((0, 1) if i % 2 == 0 else (1, 0)):
                ms, visits = measure(path, QUERIES[j], expected)
                pages.add(visits)
                if i:
                    samples[j].append(ms)
        if len(pages) != 1:
            raise ValueError(f"page visits changed across queries: {pages}")
        print(f"SQLite {sqlite3.sqlite_version} · {ROWS} documents · {len(expected)} matching IDs · "
              f"{pages.pop()} data pages each")
        print(f"{BINARY} · median of {RUNS} warm runs, including process start and output")
        for label, times in zip(("8 calls", "1 call "), samples):
            print(f"{label}   {median(times):.2f} ms  ({min(times):.2f}–{max(times):.2f})")


if __name__ == "__main__":
    main()
