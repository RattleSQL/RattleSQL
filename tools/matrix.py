"""Compare scans and rowid lookups with SQLite, using identical data at every page size."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / os.getenv("RATTLESQL_BIN", ".local/rattlesql")
IDS = [-(2**63), *range(-4095 * 3, 4095 * 3, 3), 2**63 - 1]
# Include both ends, both sides of zero, and 8 gaps between keys.
PROBES = IDS[:3] + IDS[-3:] + IDS[4094:4098] + IDS[503::570][:14] + list(range(-10, 12, 3))
SCAN = "SELECT id, name, price FROM sample"
RANGES = [(IDS[0], -12000), (-2331, 2329), (-6, 6), (0, 0), (1, 2),
          (4, -4), (12000, IDS[-1]), (IDS[0], IDS[-1])]
WINDOWS = [f"{SCAN} WHERE id BETWEEN {lo} AND {hi} ORDER BY id {direction} LIMIT 97"
           for lo, hi in RANGES for direction in ("ASC", "DESC")]


def arguments(params):
    return ["null" if p is None else "text:" + p if isinstance(p, str) else str(p) for p in params]


def compare(path, sql, expected):
    result = subprocess.run([BINARY, path, "--stats", sql], capture_output=True,
                            text=True, check=True, timeout=30)
    actual = [json.loads(row) for row in result.stdout.splitlines()]
    if actual != expected:
        raise ValueError(f"{sql}: expected {len(expected)} rows, got {len(actual)}. "
                         f"First difference: {next(((a,b) for a,b in zip(actual, expected) if a != b), 'length')}")
    schema, table = result.stderr.splitlines()
    stats = {k: int(v) for k, v in (s.split("=") for s in table.split())}
    if not schema.startswith("root=1 ") or stats["root"] != 2 or stats["records_decoded"] != len(actual):
        raise ValueError(f"unexpected counters: {result.stderr}")
    return stats["pages_visited"]


def measure(path, size):
    db = sqlite3.connect(path)
    try:
        db.execute(f"PRAGMA page_size={size}")
        db.execute("CREATE TABLE sample(id INTEGER PRIMARY KEY, name TEXT, price REAL, pad BLOB)")
        db.executemany("INSERT INTO sample VALUES(?, ?, ?, zeroblob(80))",
                       ((key, f"star-{i:04d}", i / 4) for i, key in enumerate(IDS)))
        db.commit()
        queries = [SCAN] + [f"{SCAN} WHERE id = {key}" for key in PROBES]
        queries.extend(WINDOWS)
        oracle = [[list(row) for row in db.execute(query)] for query in queries]
    finally:
        db.close()
    visits = [compare(path, query, rows) for query, rows in zip(queries, oracle)]
    scan, *seeks = visits[:1 + len(PROBES)]
    if max(visits[1 + len(PROBES):]) >= scan:
        raise ValueError(f"{size}: bounded query scanned the whole table")
    # No overflow, freelist, indexes or other objects. Only page 1 is the schema.
    if scan != path.stat().st_size // size - 1 or not 1 < min(seeks) <= max(seeks) < scan:
        raise ValueError(f"{size}: unexpected page visits: {scan}, {seeks}")
    print(f"{size:>10,}  {path.stat().st_size:>12,}  {scan:>10,}  {max(seeks):>10,}")


if __name__ == "__main__":
    print(f"SQLite {sqlite3.sqlite_version} • {len(IDS):,} rows + {len(PROBES)} probes + {len(WINDOWS)} ranges per file")
    print("Page bytes    File bytes  Scan pages  Max lookup")
    with tempfile.TemporaryDirectory() as temp:
        for power in range(9, 17):
            measure(Path(temp) / f"{power}.db", 1 << power)
    print(f"Matched {8 * len(IDS):,} scanned rows, {8 * len(PROBES)} lookups and {8 * len(WINDOWS)} ranges.")
