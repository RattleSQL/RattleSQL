"""Count Linux file reads for equality and range parameters through the Python driver."""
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
RANGES = {
    "range": ("BETWEEN ? AND ?", ["moon-0042", "moon-0044"], 3),
    "prefix": (">= ? AND label < ?", ["moon-004", "moon-005"], 10),
    "strict": ("< ?", ["moon-0002"], 2),
    "through": ("<= ?", ["moon-0002"], 3),
}


def range_sql(key, hint):
    return f"SELECT label,id FROM t {hint} WHERE label {RANGES[key][0]} ORDER BY label,id"


def fixture(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""PRAGMA page_size={PAGE};
            CREATE TABLE t(id INTEGER PRIMARY KEY, label TEXT, code BLOB, padding BLOB);""")
        db.executemany("INSERT INTO t VALUES(?,?,?,zeroblob(80))",
                       ((i, f"moon-{i % 1024:04}", bytes([0, 255]) + (i % 1024).to_bytes(2, "big"))
                        for i in range(ROWS)))
        db.executescript("CREATE INDEX by_label ON t(label); CREATE INDEX by_code ON t(code);")
        roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        expected = {(key, more): db.execute(f"SELECT id{more} FROM t WHERE {key}=? ORDER BY id", [value]).fetchall()
                    for key, value in KEYS.items() for more in ("", ", padding")}
        for key, (_, args, _) in RANGES.items():
            expected[key, ""] = db.execute(range_sql(key, "NOT INDEXED"), args).fetchall()
    return roots, expected


def probe(path, key, sql):
    import rattlesql

    if key != "count":
        args = RANGES[key][1] if key in RANGES else [KEYS[key]]
        print(json.dumps(rattlesql.query(path, sql, args), default=lambda b: {"hex": b.hex()}))
        return

    visits, rows = [], []

    def stop(n):
        visits.append(n)
        return n < 8

    done = rattlesql.visit(path, sql, rows.append, every=2, on_progress=stop)
    if done or rows or visits != [2, 4, 6, 8]:
        raise ValueError("expected cancellation before the aggregate result")
    print(json.dumps(rows))


def trace(path, key, hint, expected, root, more=""):
    log = path.parent / "reads.log"
    if key == "count":
        sql = "SELECT count(*) FROM t NOT INDEXED"
    elif key in RANGES:
        sql = range_sql(key, hint)
    else:
        sql = f"SELECT id{more} FROM t {hint} WHERE {key}=? ORDER BY id"
    run = subprocess.run(["strace", "-s", "0", "-P", path, "-o", log, "-e", "trace=read,lseek",
                          sys.executable, __file__, path, key, sql], capture_output=True, timeout=90, check=True)
    actual = json.loads(run.stdout)
    id_column = 1 if key in RANGES else 0
    if (actual != json.loads(json.dumps(expected, default=lambda b: {"hex": b.hex()}))
            or any(type(row[id_column]) is not int for row in actual)):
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
        for more in ("", ", padding"):
            print("Fetch id" + more)
            for key in KEYS:
                index = "by_" + key
                rows = expected[key, more]
                scan = trace(path, key, "NOT INDEXED", rows, roots["t"], more)
                seek = trace(path, key, "INDEXED BY " + index, rows, roots[index], more)
                auto = trace(path, key, "", rows, roots[index], more)
                if auto != seek or len(seek) >= len(scan) or len(rows) != ROWS // 1024:
                    raise ValueError("expected a smaller, identical page path for both index plans")
                if (roots["t"] in seek) != bool(more):
                    raise ValueError("only the padding projection should visit the table")
        print("Fetch label and id by range")
        for key, (_, _, labels) in RANGES.items():
            rows = expected[key, ""]
            scan = trace(path, key, "NOT INDEXED", rows, roots["t"])
            seek = trace(path, key, "INDEXED BY by_label", rows, roots["by_label"])
            auto = trace(path, key, "", rows, roots["by_label"])
            if auto != seek or len(seek) >= len(scan) or roots["t"] in seek or len(rows) != labels * ROWS // 1024:
                raise ValueError(f"expected a covering seek for {labels} labels")
        stopped = trace(path, "count", "Stop after 8 visits", [], roots["t"])
        if len(stopped) != 9:
            raise ValueError("expected only schema and eight data pages")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        measure()
    else:
        probe(*sys.argv[1:])
