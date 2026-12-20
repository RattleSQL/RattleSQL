"""Check public snapshots against SQLite. Only the pinned inputs need network access."""
import argparse
from contextlib import closing, ExitStack
import csv
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from urllib.request import urlopen

from matrix import BINARY, ROOT


def source(path, digest, *, cache_name=None, origin="https://raw.githubusercontent.com/"):
    target = ROOT / ".local" / "corpus" / (cache_name or Path(path).name)
    if target.exists():
        data = target.read_bytes()
    else:
        with urlopen(origin + path, timeout=90) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"unexpected SHA-256 for {target.name}")
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(data)
    return target


def airports(directory):
    data = source("davidmegginson/ourairports-data/d1f7235c9ac8b4356cc8626fd2d70604a241a25a/airports.csv",
                  "d8a9cee539e81664fd926483579c010b4d0f861da198e9b13f66f2938a931f89")
    path = directory / "airports.db"
    types = {"id": "INTEGER PRIMARY KEY", "latitude_deg": "REAL",
             "longitude_deg": "REAL", "elevation_ft": "INTEGER"}
    with data.open(encoding="utf-8-sig", newline="") as csvfile, closing(sqlite3.connect(path)) as db:
        reader = csv.reader(csvfile)
        fields = next(reader)
        db.execute("PRAGMA page_size=4096")
        columns = ", ".join(f'{quote(name)} {types.get(name, "TEXT")}' for name in fields)
        db.execute(f"CREATE TABLE airports ({columns})")
        args = ",".join("?" for _ in fields)
        db.executemany(f"INSERT INTO airports VALUES ({args})", ([v or None for v in r] for r in reader))
        db.execute("CREATE INDEX by_ident ON airports(ident)")
        db.commit()
    return path


def edges(directory):
    path = directory / "edges.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=512")
        db.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, name TEXT, data BLOB, price REAL)")
        db.executemany("INSERT INTO events VALUES (?,?,?,?)", [
            (-(2**63), "雪\n\x00", bytes(range(256)) * 32, 7.0),
            (-1, "Titan", None, -2.5), (0, "", b"", None), (2**63 - 1, None, b"\x00\xff", 1e-25),
        ])
        db.commit()
    return path


def quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def compare(path, args, expected, physical_reals=(), *, binary=BINARY):
    # Drain stdout as it arrives, so a full-file comparison doesn't require
    # keeping two copies of a table in memory. Preserve Unicode line separators.
    count = 0
    with tempfile.TemporaryFile() as err, subprocess.Popen(
        [binary, path, *args], stdout=subprocess.PIPE, stderr=err
    ) as proc:
        try:
            for row, line in zip_longest(expected, proc.stdout):
                count += 1
                if row is None or line is None:
                    raise ValueError(f"{binary} {args} length differs at row {count}")
                actual = json.loads(line)
                values = [dict(hex=v.hex()) if isinstance(v, bytes) else v for v in row]
                # SQLite's SQL layer can hide an integral on-disk REAL.
                for i in physical_reals:
                    if i < len(actual) and type(actual[i]) is int and type(values[i]) is float:
                        actual[i] = float(actual[i])
                if actual != values or list(map(type, actual)) != list(map(type, values)):
                    raise ValueError(f"{binary} {args} row {count}: {str(actual)[:240]} != {str(values)[:240]}")
            if proc.wait(timeout=10):
                raise ValueError(f"{binary} {args} returned {proc.returncode}")
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            err.seek(0)
            diagnostic = err.read(1024)
            if diagnostic:
                raise ValueError(f"{binary} {args}: {diagnostic.decode(errors='replace')}")
    return count


def fingerprint(path):
    return path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).digest()


def compare_native(visit, source, sql, expected, params=()):
    """Compare borrowed native results as the Python consumer receives them."""
    names = tuple(column[0] for column in expected.description)
    seen = []

    def row(actual):
        if seen != [names]:
            raise ValueError(f"{visit.__name__} row before matching header for {sql}: {seen} != {[names]}")
        wanted = next(expected, None)
        if wanted != actual or tuple(map(type, wanted)) != tuple(map(type, actual)):
            raise ValueError(f"{visit.__name__} mismatch: {sql} expected {str(wanted)[:160]}, got {str(actual)[:160]}")

    if not visit(source, sql, row, params, on_columns=seen.append) or next(expected, None) is not None:
        raise ValueError(f"incomplete result from {visit.__name__}: {sql}")
    if seen != [names]:
        raise ValueError(f"{visit.__name__} wrong header for {sql}: {seen} != {[names]}")


def check(label, path, bindings=None, compare_consumer=None, release=None):
    before = fingerprint(path)
    with ExitStack() as stack:
        consumers, cursors = [], []
        if bindings:
            image = path.read_bytes()
            consumers = [(bindings.visit, path), (bindings.visit_image, image)]
            for connect, source in ((bindings.connect, path), (bindings.connect_image, image)):
                connection = stack.enter_context(closing(connect(source)))
                cursors.append(connection.cursor())
        db = stack.enter_context(closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)))
        schema = list(db.execute("SELECT rowid,* FROM sqlite_schema ORDER BY rowid"))
        tables = [name for _, kind, name, *_ in schema if kind == "table"]
        readers = (BINARY, release) if release else (BINARY,)
        for binary in readers:
            compare(path, ["--schema"], schema, binary=binary)
            compare(path, ["--tables"], ((name, root) for _, kind, name, _, root, _ in schema if kind == "table"),
                    binary=binary)
        index_count = index_rows = 0
        for _, kind, idx, owner, *_ in schema:
            if kind != "index":
                continue
            index = quote(idx)
            columns, order = [], []
            for _, cid, name, desc, coll, _ in db.execute(f"PRAGMA index_xinfo({index})"):
                if cid < -1 or coll.upper() != "BINARY":
                    raise ValueError(f"extend the physical oracle for {idx}")
                col = "rowid" if cid == -1 else quote(name)
                columns.append(col)
                order.append(col + (" DESC" if desc else " ASC"))
            sql = (f"SELECT {', '.join(columns)} FROM {quote(owner)} INDEXED BY {index} "
                   f"ORDER BY {', '.join(order)}")
            index_rows += compare(path, ["--index", idx], db.execute(sql))
            index_count += 1
        queries = rows = 0
        for name in tables:
            table = quote(name)
            info = list(db.execute(f"PRAGMA table_info({table})"))
            columns = [quote(col[1]) for col in info]
            pk = [i for i, col in enumerate(info) if col[5]]
            # These fixtures have no inline DESC key. Other spellings are tested separately.
            alias = pk[0] if len(pk) == 1 and info[pk[0]][2].upper() == "INTEGER" else None
            key = columns[alias] if alias is not None else "rowid"
            reals = [1+i for i, col in enumerate(info) if col[2].upper() == "REAL"]
            raw = ", ".join("NULL" if i == alias else col for i, col in enumerate(columns))
            physical = f"SELECT rowid, {raw} FROM {table} ORDER BY rowid"
            for binary in readers:
                compare(path, ["--scan", name], db.execute(physical), reals, binary=binary)
            ids = [r[0] for r in db.execute(f"SELECT rowid FROM {table} ORDER BY rowid")]
            rows += len(ids)
            lo, mid, hi = [ids[i] for i in (len(ids)//4, len(ids)//2, 3*len(ids)//4)]
            present = set(ids)
            miss = next(k for k in range(1, len(ids) + 2) if k not in present)
            projected = f"SELECT {columns[1]}, {key} FROM {table}"
            for sql in (
                f"SELECT * FROM {table} ORDER BY rowid",
                f"SELECT count(*) FROM {table}",
                f"{projected} ORDER BY {key} DESC LIMIT 11",
                f"{projected} WHERE {key}={mid}",
                f"SELECT * FROM {table} WHERE rowid={miss}",
                f"{projected} WHERE rowid BETWEEN {lo} AND {hi} ORDER BY rowid ASC LIMIT 17",
                f"SELECT count(*) FROM {table} WHERE {key} BETWEEN {lo} AND {hi}",
            ):
                for binary in readers:
                    compare(path, [sql], db.execute(sql), binary=binary)
                for visit, snapshot in consumers:
                    compare_native(visit, snapshot, sql, db.execute(sql))
                for cursor in cursors:
                    expected = db.execute(sql)
                    cursor.execute(sql)
                    if cursor.description != expected.description:
                        raise ValueError(f"cursor description differs: {sql}")
                    for actual, wanted in zip_longest(cursor, expected):
                        if actual != wanted or tuple(map(type, actual)) != tuple(map(type, wanted)):
                            raise ValueError(f"cursor row differs: {sql}")
                if compare_consumer is not None:
                    compare_consumer(path, sql, db)
                queries += 1
    if fingerprint(path) != before:
        raise ValueError(f"{label}: file changed")
    print(f"{label:12} {len(tables):>4} tables {rows:>8,} rows {queries:>4} queries "
          f"+ schema + {len(tables)} raw scans + {index_count} indexes ({index_rows:,} entries) • unchanged", flush=True)


def run(bindings=None, compare_consumer=None, release=None):
    print(f"SQLite {sqlite3.sqlite_version} • {BINARY.name} • typed JSON comparison", flush=True)
    options = dict(bindings=bindings, compare_consumer=compare_consumer, release=release)
    with tempfile.TemporaryDirectory() as tmp:
        check("Edges", edges(Path(tmp)), **options)
        chinook = source("lerocha/chinook-database/7f67772503d71ba90f19283c38e93923addb43fa/"
                         "ChinookDatabase/DataSources/Chinook_Sqlite.sqlite",
                         "7651ba378ac2fcd0dfc3c66fb101f7a7eed3ba39a612ec642b96e20702061f15")
        check("Chinook", chinook, **options)
        check("OurAirports", airports(Path(tmp)), **options)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindings", action="store_true", help="also compare the in-process Python consumer")
    bindings = None
    if parser.parse_args().bindings:
        import rattlesql as bindings
        print("Also checking streaming and buffered results on paths and images through Python and the C ABI")
    run(bindings)
