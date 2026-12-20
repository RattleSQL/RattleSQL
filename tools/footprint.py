"""Measure the native reader's peak RSS on Linux. No timing or universal memory threshold."""
from contextlib import closing
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
import tempfile

from matrix import BINARY
import projection

ROWS = 1_000_000


def deep(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""
            PRAGMA page_size=512;
            CREATE TABLE events(id INTEGER PRIMARY KEY, data BLOB);
            WITH RECURSIVE sequence(i) AS (
                VALUES(1) UNION ALL SELECT i + 1 FROM sequence WHERE i < {ROWS}
            )
            INSERT INTO events SELECT i, zeroblob(80) FROM sequence;
        """)
        depth, pages = db.execute("""
            SELECT max(length(path)-length(replace(path,'/',''))), count(*)
            FROM dbstat WHERE name='events'
        """).fetchone()
        if db.execute("SELECT count(*) FROM events").fetchone()[0] != ROWS:
            raise ValueError("incomplete deep fixture")
        return depth, pages


def measure(monitor, path, label, sql, records, pages=None, answer=None):
    samples = []
    for _ in range(3):
        result = subprocess.run([monitor, BINARY, path, "--stats", sql], check=True, text=True,
                                stdout=subprocess.PIPE if answer else subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=120)
        _, table, usage = result.stderr.splitlines()
        stats = dict(item.split("=") for item in table.split())
        visited = int(stats["pages_visited"])
        if int(stats["records_decoded"]) != records or (pages is not None and visited != pages):
            raise ValueError(f"unexpected traversal: {table}")
        if answer and result.stdout != answer:
            raise ValueError(f"answer mismatch: {label}")
        samples.append(int(usage.removeprefix("peak_kib=")))
    print(f"{label:12} {records:>12,} {visited:>12,} {median(samples):>10,}    {samples}", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        monitor = Path(temp) / "peak"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", Path(__file__).with_name("peak.c"),
                        "-o", monitor], check=True)
        deep_tree = Path(temp) / "deep.db"
        depth, pages = deep(deep_tree)
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • 512-byte pages • {depth} levels")
        print("Query             Decoded  Table pages     KiB p50    Peaks (KiB)")
        measure(monitor, deep_tree, "Point", "SELECT id FROM events WHERE id=999999",
                1, depth, "[999999]\n")
        measure(monitor, deep_tree, "Count", "SELECT count(*) FROM events", 0, pages, f"[{ROWS}]\n")
        measure(monitor, deep_tree, "Scan", "SELECT id FROM events", ROWS, pages)
        large = Path(temp) / "large.db"
        projection.fixture(large)
        print(f"Single row • {projection.SIZE:,} BLOB bytes • {projection.PAGE:,}-byte pages")
        for name in ("Full", "Before", "After"):
            measure(monitor, large, name, projection.CASES[name], 1)
