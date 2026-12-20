"""Check both join directions and merged names on small, closed SQLite snapshots."""
from contextlib import closing
from itertools import chain, product
from pathlib import Path
import random
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from corpus import fingerprint
from dialect import compare
from matrix import BINARY

SCHEMAS = [("TEXT", "TEXT"), ("BLOB", "BLOB"), ("INTEGER", "INTEGER"),
           ("TEXT", "VARCHAR(30)"), ("", "BLOB"),
           ("INTEGER PRIMARY KEY", "INTEGER"), ("INTEGER", "INTEGER PRIMARY KEY"),
           ("INTEGER PRIMARY KEY", "INTEGER PRIMARY KEY")]
VALUES = [None, 1, -1, 0, -10, 1.1, "", "a", "A", "a\0b", "☽", "7",
          2**63-1, 2**53+1, float(2**53), b"ab", b"\0", b"\xff", None]


def create(path, left, right, rng):
    with closing(sqlite3.connect(path)) as db:
        for table, decl, other in [("a", left, "v"), ("b", right, "w")]:
            db.execute(f"CREATE TABLE {table}(k {decl}, {other} INTEGER)")
            if "PRIMARY" in decl:
                values = range(-10, 10)
            else:
                pool = [None, 1, -2, -1, 9, 11] if "PRIMARY" in left + right else VALUES
                values = [rng.choice(pool) for _ in range(20)]
            db.executemany(f"INSERT INTO {table} VALUES(?,?)", zip(values, range(len(values))))
        db.commit()


def statements(offsets):
    conditions = ["ON a.k=b.k", "USING(k)", "NATURAL"]
    conditions.extend([
        "ON a.k=b.k AND v<w", "ON v>w AND b.k=a.k", "ON a.k=b.k OR v=w",
        "ON a.k=b.k AND (v<9 OR w=4)", "ON NOT (a.k=b.k OR v>=w)", "ON a.k<>b.k",
    ])
    if offsets:
        conditions.extend(f"ON {a}={b}{op}" for a, b in (("a.k", "b.k"), ("b.k", "a.k"))
                          for op in ("+1", "-1", "+0", "+9223372036854775807"))
    for join, condition, where, fields in product(
        ["JOIN", "LEFT JOIN"], conditions,
        ["", "WHERE w IS NULL", "WHERE v>-7", "WHERE w=8", "WHERE w=8 OR v=11"],
        ["*", "b.*,a.*", "v,w,a.k,b.k", "count(*)", "count(b.k)"],
    ):
        if condition == "NATURAL":
            join, condition = "NATURAL " + join, ""
        # v,w uniquely identify each pair, including a missing right side.
        tail = "" if fields.startswith("count") else " ORDER BY v,w LIMIT 8 OFFSET 2"
        yield f"SELECT {fields} FROM a {join} b {condition} {where}{tail}"


def chains():
    # Reuse a table to expose repeated keys in the intermediate result.
    # Each v or w is unique within its own source. Qualify every reference.
    for first, second, on, where, fields in product(
        ["JOIN", "LEFT JOIN"], ["JOIN", "LEFT JOIN"],
        ["c.k=b.k", "a.k=c.k", "c.k=a.k AND c.v<b.w", "b.w=c.v OR b.w IS NULL"],
        ["", "WHERE b.k IS NULL", "WHERE c.v IS NULL", "WHERE b.w=4 OR c.v=9"],
        ["a.v,b.w,c.v,c.k", "c.*,b.*,a.*", "count(c.k)", "count(*)"],
    ):
        tail = "" if fields.startswith("count") else " ORDER BY a.v,b.w,c.v LIMIT 11 OFFSET 1"
        yield (f"SELECT {fields} FROM a {first} b ON a.k=b.k {second} a c ON {on} {where}{tail}")


def main():
    rng = random.Random(8832)
    count = 0
    with TemporaryDirectory(prefix="rattlesql-joins-") as temp:
        for n, (left, right) in enumerate(SCHEMAS):
            path = Path(temp) / f"{n}.db"
            create(path, left, right, rng)
            before = fingerprint(path)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                for sql in chain(statements(left == right == "INTEGER PRIMARY KEY"), chains()):
                    result = subprocess.run([BINARY, path, sql], text=True, capture_output=True, timeout=10)
                    try:
                        if compare(result, db.execute(sql).fetchall(), sql) != "match":
                            raise ValueError(result.stderr or "different order")
                    except Exception as error:
                        raise ValueError(f"schema {left!r}, {right!r} · {sql}") from error
                    count += 1
            if fingerprint(path) != before:
                raise ValueError("snapshot changed")
    print(f"SQLite {sqlite3.sqlite_version} · {count:,} joins matched on {len(SCHEMAS)} schema pairs")


if __name__ == "__main__":
    main()
