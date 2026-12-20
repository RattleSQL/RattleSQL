"""Compare end-to-end synchronous row delivery after warming the same SQLite fixture."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import statistics
import subprocess
import tempfile
import time
import sys

import rattlesql

SQL = "SELECT id, name, price FROM sample"
CASES = [
    ("Point", SQL + " WHERE id=?", [4096], False, 50),
    ("Early stop", SQL + " ORDER BY id", [], True, 50),
    ("Full scan", SQL + " ORDER BY id", [], False, 1),
]


def python_times(path, sql, params, stop, expected, iterations):
    rows = []

    def check(row):
        rows.append(row)
        return not stop

    if rattlesql.visit(path, sql, check, params) != (not stop) or rows != expected:
        raise ValueError("Python query mismatch")
    if not all(tuple(map(type, row)) == (int, str, float) for row in rows):
        raise ValueError("Python type mismatch")

    def receive(row):
        nonlocal count
        count += 1
        return not stop

    times = []
    for _ in range(7):
        count = 0
        start = time.perf_counter_ns()
        for _ in range(iterations):
            rattlesql.visit(path, sql, receive, params)
        times.append((time.perf_counter_ns() - start) / iterations / 1000)
        if count != len(expected) * iterations:
            raise ValueError("wrong row count")
    return times


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp)
        (app / "package.json").write_text('{"private":true}')
        version = json.loads((root / "bindings/node/package.json").read_text())["version"]
        archive = root / f".local/node/rattlesql-{version}.tgz"
        subprocess.run(["npm", "install", "--offline", "--ignore-scripts", "--no-fund", "--no-audit",
                        "--silent", archive], cwd=app, check=True, timeout=60)
        shutil.copyfile(root / "bindings/node/bench.js", app / "bench.js")
        path = app / "sample.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("PRAGMA page_size=4096; CREATE TABLE sample(id INTEGER PRIMARY KEY,name TEXT,price REAL);")
            db.executemany("INSERT INTO sample VALUES (?,?,?)", ((i, f"雪{i}", i / 4) for i in range(8192)))
            db.commit()
            cases = []
            for _, sql, params, stop, iterations in CASES:
                cursor = db.execute(sql, params)
                expected = cursor.fetchmany(1) if stop else cursor.fetchall()
                cases.append(dict(sql=sql, params=params, stop=stop, expected=expected, iterations=iterations))
        (app / "cases.json").write_text(json.dumps(cases))
        python = [python_times(str(path), **case) for case in cases]
        node = json.loads(subprocess.check_output(["node", "bench.js"], cwd=app, timeout=120))
        print(f"SQLite {sqlite3.sqlite_version} · CPython {sys.version.split()[0]} · Node {node['version']}")
        print("Median µs per statement · 7 samples · 8,192 rows · warmed file")
        print("Operation      Rows  Repeats  Python visit    Node visit   Node collect    Node query")
        for i, case in enumerate(cases):
            times = node["results"][i]
            individual = f"{statistics.median(times['individual']):,.1f}" if times["individual"] else "—"
            buffered = f"{statistics.median(times['query']):,.1f}" if times["query"] else "—"
            print(f"{CASES[i][0]:12} {len(case['expected']):>6} {case['iterations']:8}"
                  f"{statistics.median(python[i]):14,.1f}{statistics.median(times['visit']):14,.1f}{individual:>15}{buffered:>14}")


if __name__ == "__main__":
    main()
