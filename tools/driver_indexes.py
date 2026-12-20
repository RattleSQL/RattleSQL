"""Count Linux file reads for equality parameters through the Python driver."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

PAGE = 4096
ROWS = 131072
KEYS = {"label": "moon-0042", "code": bytes([0, 255, 0, 42])}


def fixture(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""PRAGMA page_size={PAGE};
            CREATE TABLE t(id INTEGER PRIMARY KEY, label TEXT, code BLOB, padding BLOB);""")
        db.executemany("INSERT INTO t VALUES(?,?,?,zeroblob(80))",
                       ((i, f"moon-{i % 1024:04}", bytes([0, 255]) + (i % 1024).to_bytes(2, "big"))
                        for i in range(ROWS)))
        db.executescript("CREATE INDEX by_label ON t(label); CREATE INDEX by_code ON t(code);")
        roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        expected = {key: db.execute(f"SELECT id FROM t WHERE {key}=? ORDER BY id", [value]).fetchall()
                    for key, value in KEYS.items()}
    return roots, expected


def probe(path, key, sql):
    import rattlesql

    if key != "count":
        print(json.dumps(rattlesql.query(path, sql, [KEYS[key]])))
        return

    visits, rows = [], []

    def stop(n):
        visits.append(n)
        return n < 8

    done = rattlesql.visit(path, sql, rows.append, every=2, on_progress=stop)
    if done or rows or visits != [2, 4, 6, 8]:
        raise ValueError("expected cancellation before the aggregate result")
    print(json.dumps(rows))


def trace(path, key, hint, expected, root):
    log = path.parent / "reads.log"
    sql = ("SELECT count(*) FROM t NOT INDEXED" if key == "count"
           else f"SELECT id FROM t {hint} WHERE {key}=? ORDER BY id")
    run = subprocess.run(["strace", "-s", "0", "-P", path, "-o", log, "-e", "trace=read,lseek",
                          sys.executable, __file__, path, key, sql], capture_output=True, timeout=90, check=True)
    if [tuple(row) for row in json.loads(run.stdout)] != expected:
        raise ValueError(f"query differs from SQLite: {sql}")
    data = log.read_text()
    reads = [int(n) for n in re.findall(r"^read\(.*= (\d+)$", data, re.M)]
    pages = [int(n) // PAGE + 1 for n in re.findall(r"^lseek\(.*= (\d+)$", data, re.M)]
    if reads != [100] + [PAGE] * len(pages) or pages[:2] != [1, root] or len(set(pages)) != len(pages):
        raise ValueError(f"unexpected file trace: {data[:400]}")
    print(f"{key:<8} {hint or 'Automatic':<23} {len(expected):>5,} {len(pages):>9,} {sum(reads):>13,}")
    return pages


def measure():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "test.db"
        roots, expected = fixture(path)
        print(f"SQLite {sqlite3.sqlite_version} · {ROWS:,} rows · {PAGE:,}-byte pages · {path.stat().st_size:,} bytes")
        print("Count includes one schema page and a separate 100-byte header read.")
        print("Column   Plan                     Rows     Pages    Bytes read")
        for key in KEYS:
            index = "by_" + key
            rows = expected[key]
            scan = trace(path, key, "NOT INDEXED", rows, roots["t"])
            seek = trace(path, key, "INDEXED BY " + index, rows, roots[index])
            auto = trace(path, key, "", rows, roots[index])
            if auto != seek or len(seek) >= len(scan) or len(rows) != ROWS // 1024:
                raise ValueError("expected a smaller, identical page path for both index plans")
        stopped = trace(path, "count", "Stop after 8 visits", [], roots["t"])
        if len(stopped) != 9:
            raise ValueError("expected only schema and eight data pages")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        measure()
    else:
        probe(*sys.argv[1:])
