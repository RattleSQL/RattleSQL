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
JOINS = ["JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL OUTER JOIN"]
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
            db.execute(f"CREATE INDEX by_{other} ON {table}({other})")
        db.commit()


def statements(offsets):
    conditions = ["ON a.k=b.k", "USING(k)", "NATURAL"]
    conditions.extend([
        "ON a.k IS b.k", "ON b.k IS NOT DISTINCT FROM a.k AND v<w",
        "ON a.k IS DISTINCT FROM b.k", "ON a.k IS b.k OR v=w",
        "ON a.k=b.k AND v<w", "ON v>w AND b.k=a.k", "ON a.k=b.k OR v=w",
        "ON a.k=b.k AND (v<9 OR w=4)", "ON NOT (a.k=b.k OR v>=w)", "ON a.k<>b.k",
    ])
    if offsets:
        conditions.extend(f"ON {a}={b}{op}" for a, b in (("a.k", "b.k"), ("b.k", "a.k"))
                          for op in ("+1", "-1", "+0", "+9223372036854775807"))
    for join, condition, where, fields in product(
        JOINS, conditions,
        ["", "WHERE w IS NULL", "WHERE v>-7", "WHERE w=8", "WHERE w=8 OR v=11"],
        ["*", "b.*,a.*", "v,w,a.k,b.k", "count(*)", "count(b.k)"],
    ):
        outer = join in ("RIGHT JOIN", "FULL OUTER JOIN")
        if outer and condition in ("USING(k)", "NATURAL"):
            continue
        if condition == "NATURAL":
            join, condition = "NATURAL " + join, ""
        # v,w identify a pair even when either input is NULL-extended.
        tail = "" if fields.startswith("count") else " ORDER BY v,w"
        if tail and not outer:
            tail += " LIMIT 8 OFFSET 2"
        yield f"SELECT {fields} FROM a {join} b {condition} {where}{tail}"


def indexed_joins():
    # Fetch k from each table. Exercise empty probes, repeated keys and
    # pagination inside the input, before ON can match or extend a row.
    for join, left, right, where in product(
        JOINS, ["v=1", "v=99", "v IN (1,3,6,3,19,90)", "v IN (4,1,6) ORDER BY v DESC LIMIT 1 OFFSET 1"],
        ["w=90", "w=1", "w IN (1,3,3,6,7,19)"], ["", "WHERE v IS NULL", "WHERE w=1 OR v=3"],
    ):
        yield (f"SELECT v,w,x.k,y.k FROM (SELECT k,v FROM a INDEXED BY by_v WHERE {left}) x "
               f"{join} (SELECT k,w FROM b INDEXED BY by_w WHERE {right}) y ON x.k=y.k {where} ORDER BY v,w")


def window_joins():
    # The pair (v,w) is unique even after padding unmatched inputs.
    # Reuse a key across peers, then break ties for positional lookups.
    for join, condition, where, value in product(
        JOINS,
        ["a.k=b.k", "a.k=b.k AND v<w", "a.k=b.k OR v=w"],
        ["", "WHERE b.k IS NULL", "WHERE w<9 OR v<12"],
        ["lag(a.k) OVER seq,lead(b.k) OVER seq",
         "count(b.k) OVER grp,rank() OVER (ORDER BY a.k)",
         "row_number() OVER seq,sum(w) OVER seq",
         "first_value(b.k) OVER seq,last_value(a.k) OVER seq",
         "count(*) FILTER (WHERE w<9) OVER grp,sum(v<w) OVER seq",
         "nth_value(v,2) OVER seq,typeof(lead(b.k) OVER seq)"],
    ):
        yield (f"SELECT v,w,{value} FROM a {join} b ON {condition} {where} "
               "WINDOW seq AS (PARTITION BY a.k ORDER BY v,w ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING),"
               "grp AS (PARTITION BY b.k) ORDER BY v,w LIMIT 17 OFFSET 1")


def chains():
    # Reuse a table to expose repeated keys in the intermediate result.
    # Each v or w is unique within its own source. Qualify every reference.
    for first, second, on, where, fields in product(
        JOINS, JOINS,
        ["c.k=b.k", "a.k=c.k", "c.k=a.k AND c.v<b.w", "b.w=c.v OR b.w IS NULL"],
        ["", "WHERE b.k IS NULL", "WHERE c.v IS NULL", "WHERE b.w=4 OR c.v=9"],
        ["a.v,b.w,c.v,c.k", "c.*,b.*,a.*", "count(c.k)", "count(*)"],
    ):
        tail = "" if fields.startswith("count") else " ORDER BY a.v,b.w,c.v"
        if tail and first in ("JOIN", "LEFT JOIN") and second in ("JOIN", "LEFT JOIN"):
            tail += " LIMIT 11 OFFSET 1"
        yield (f"SELECT {fields} FROM a {first} b ON a.k=b.k {second} a c ON {on} {where}{tail}")


def prefix_limit(path):
    """Exercise one match per left key, then one extra match plus a missing key."""
    size = 65536
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, code TEXT, repeated TEXT);
            WITH RECURSIVE n(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM n WHERE i<65535)
            INSERT INTO t SELECT i, printf('a%04x-l',i), printf('A%04X-r',65535-i),
                                 printf('A%04X-r',CASE WHEN i=0 THEN 0 ELSE 65535-i END) FROM n;
            CREATE INDEX normal ON t(lower(substr(code,1,5)));
            CREATE INDEX duplicate ON t(lower(substr(repeated,1,5)));
            CREATE INDEX upper_normal ON t(upper(substr(code,1,5)));
            CREATE INDEX upper_duplicate ON t(upper(substr(repeated,1,5)));
        """)
    before = fingerprint(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        # SQLite can use expression indexes as the reference. Bound the
        # oracle work too in case a planner chooses two nested full scans.
        db.set_progress_handler(lambda: 1, 50_000_000)
        plans = (
            " FROM t a LEFT JOIN t b ON substr(a.name,1,5)=lower(substr(b.{},1,5))",
            " FROM t a LEFT JOIN t b ON upper(substr(a.name,1,5))=upper(substr(b.{},1,5))",
        )
        pages = [check_prefix(db, path, size, join) for join in plans]
        if pages[0] != pages[1]:
            raise ValueError(f"prefix casing changed table visits: {pages}")
    if fingerprint(path) != before:
        raise ValueError("prefix snapshot changed")
    print(f"LOWER and UPPER · {size:,} pairs on {pages[0]:,} table pages matched · {size+1:,} pairs refused")


def check_prefix(db, path, size, join):
    sql = "SELECT a.id,b.id" + join.format("code") + " ORDER BY a.id"
    result = subprocess.run([BINARY, path, "--stats", sql], capture_output=True, text=True,
                            timeout=30, check=True)
    schema, *lines = result.stderr.splitlines()
    scans = [dict(p.split("=") for p in line.split()) for line in lines]
    if not schema.startswith("root=1 ") or len(scans) != 2 or any(
            s["root"] != "2" or int(s["records_decoded"]) != size for s in scans):
        raise ValueError(f"expected one table scan per input: {lines}")
    result.stderr = ""
    expected = db.execute(sql).fetchall()
    if len(expected) != size or compare(result, expected, sql) != "match":
        raise ValueError("prefix join changed at the pair limit")
    # The last left key now misses and the first matches twice.
    extra = "SELECT count(*)" + join.format("repeated")
    if db.execute(extra).fetchone() != (size+1,):
        raise ValueError("expected one extra pair")
    failure = subprocess.run([BINARY, path, extra], capture_output=True, text=True, timeout=30)
    if failure.returncode != 1 or failure.stdout or "JOIN pair limit" not in failure.stderr:
        raise ValueError("expected a pair limit error before the scalar count")
    return sum(int(s["pages_visited"]) for s in scans)


def main():
    rng = random.Random(8832)
    count = 0
    with TemporaryDirectory(prefix="rattlesql-joins-") as temp:
        for n, (left, right) in enumerate(SCHEMAS):
            path = Path(temp) / f"{n}.db"
            create(path, left, right, rng)
            before = fingerprint(path)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                for sql in chain(statements(left == right == "INTEGER PRIMARY KEY"), chains(), window_joins(), indexed_joins()):
                    result = subprocess.run([BINARY, path, sql], text=True, capture_output=True, timeout=10)
                    try:
                        if compare(result, db.execute(sql).fetchall(), sql) != "match":
                            raise ValueError(result.stderr or "different order")
                    except Exception as error:
                        raise ValueError(f"schema {left!r}, {right!r} · {sql}") from error
                    count += 1
            if fingerprint(path) != before:
                raise ValueError("snapshot changed")
        prefix_limit(Path(temp) / "prefix.db")
    print(f"SQLite {sqlite3.sqlite_version} · {count:,} joins matched on {len(SCHEMAS)} schema pairs")


if __name__ == "__main__":
    main()
