"""Count actual read() results for queries on either side of a 4 MiB BLOB."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile

from matrix import BINARY

SIZE = 4 * 1024 * 1024
PAGE = 4096
CASES = {
    "Full": "SELECT * FROM events",
    "Before": "SELECT title FROM events",
    "After": "SELECT tail FROM events",
    "Both": "SELECT tail, title, title FROM events",
}


def fixture(path):
    db = sqlite3.connect(path)
    try:
        db.executescript(f"""
            PRAGMA page_size={PAGE};
            CREATE TABLE events(id INTEGER PRIMARY KEY, title TEXT, payload BLOB, tail TEXT);
            INSERT INTO events VALUES (1, 'Titan', zeroblob({SIZE}), 'Saturn');
        """)
        return {name: [dict(hex=x.hex()) if isinstance(x, bytes) else x
                       for x in db.execute(sql).fetchone()] for name, sql in CASES.items()}
    finally:
        db.close()


def observe(path, name, expected):
    log = path.parent / "reads.log"
    run = subprocess.run(["strace", "-o", log, "-P", path, "-s", "0", "-e", "trace=read",
                          BINARY, path, "--stats", CASES[name]], capture_output=True,
                         check=True, timeout=60)
    if json.loads(run.stdout) != expected:
        raise ValueError(f"{name} differs from SQLite")
    reads = [int(n) for n in re.findall(r"^read\(.*= (\d+)$", log.read_text(), re.M)]
    stats = run.stderr.decode().splitlines()
    pages = int(re.search(r"pages_visited=(\d+)", stats[-1])[1])
    if reads[:3] != [100, PAGE, PAGE] or len(reads) != pages + 2 or set(reads) - {100, PAGE, 4}:
        raise ValueError(f"unexpected {name} read shape: {reads[:8]}, {stats}")
    print(f"{name:10} {pages:>12,} {reads.count(PAGE):>12,} {reads.count(4):>10,} {sum(reads):>15,}")
    return reads


def run_comparison(report_only):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        expected = fixture(path)
        print(f"SQLite {sqlite3.sqlite_version} • {SIZE:,} BLOB bytes • {path.stat().st_size:,} file bytes")
        print("Query       Table pages   Full reads    4-byte     Bytes read")
        reads = {name: observe(path, name, expected[name]) for name in CASES}
        if report_only:
            return
        if sum(reads["Full"]) != path.stat().st_size + 100 or reads["Before"] != [100, PAGE, PAGE]:
            raise ValueError("expected one full scan and one schema + leaf query")
        # Reaching tail needs every link, but only the last page's body.
        narrow = [100, PAGE, PAGE] + [4] * (len(reads["Full"]) - 4) + [PAGE]
        if reads["After"] != narrow or reads["Both"] != narrow:
            raise ValueError("unexpected materialization of a skipped BLOB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-only", action="store_true", help="compare an older binary without enforcing savings")
    run_comparison(parser.parse_args().report_only)
