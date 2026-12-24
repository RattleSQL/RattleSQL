"""Measure the native reader's peak RSS on Linux. No timing or universal memory threshold."""
import argparse
import json
from contextlib import closing
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
import tempfile

from matrix import BINARY, arguments
import projection
import scale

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


def measure(monitor, path, label, sql, records, pages=None, answer=None, trees=None, *, binary=BINARY, params=()):
    samples = []
    for _ in range(3):
        result = subprocess.run([monitor, binary, path, "--stats", sql, *arguments(params)], check=True, text=True,
                                stdout=subprocess.PIPE if answer else subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=120)
        _, *data, usage = result.stderr.splitlines()
        stats = [dict(item.split("=") for item in line.split()) for line in data]
        reads = [(int(s["root"]), int(s["pages_visited"]), int(s["records_decoded"])) for s in stats]
        visited = sum(p for _, p, _ in reads)
        if trees is not None and reads != trees:
            raise ValueError(f"expected one pass per input: {reads} != {trees}")
        if trees is None and len(reads) != 1:
            raise ValueError(f"expected one input: {reads}")
        if sum(n for _, _, n in reads) != records or (pages is not None and visited != pages):
            raise ValueError(f"unexpected traversal: {reads}")
        if answer and result.stdout != answer:
            raise ValueError(f"answer mismatch: {label}")
        samples.append(int(usage.removeprefix("peak_kib=")))
    print(f"{label:12} {records:>12,} {visited:>12,} {median(samples):>10,}    {samples}", flush=True)


def membership(monitor, path):
    # At the inner row limit. Some groups have a NULL member, others are
    # absent. The reference index keeps SQLite's correlated probes bounded.
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE items(id INTEGER PRIMARY KEY, g INTEGER, k INTEGER);
            CREATE TABLE picks(id INTEGER PRIMARY KEY, g INTEGER, k INTEGER);
            WITH RECURSIVE n(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM n WHERE x<65535)
            INSERT INTO items SELECT x, x%4096, CASE WHEN x%31!=0 THEN x/4096 END FROM n;
            INSERT INTO picks SELECT id, CASE WHEN g%8!=0 THEN g END,
                CASE WHEN id%13!=0 THEN (id/4096)%8 END FROM items;
            CREATE INDEX by_group ON picks(g,k);
        """)
    before = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        trees = [db.execute("SELECT rootpage, (SELECT count(*) FROM dbstat WHERE name=?), 65536 "
                            "FROM sqlite_schema WHERE name=?", (name, name)).fetchone()
                 for name in ("picks", "items")]
        print(f"SQLite {sqlite3.sqlite_version} • 65,536 rows per input • 4,096-byte pages")
        print("Query             Decoded  Table pages     KiB p50    Peaks (KiB)")
        for op in ("EXISTS", "IN", "NOT IN"):
            test = "EXISTS" if op == "EXISTS" else "a.k " + op
            sql = f"SELECT count(*) FROM items a WHERE {test} (SELECT b.k FROM picks b WHERE b.g=a.g)"
            count, = db.execute(sql).fetchone()
            measure(monitor, path, op, sql, 131072, answer=f"[{count}]\n", trees=trees)
            print(f"  {count:,} qualifying items")
    if before != path.read_bytes():
        raise ValueError("membership fixture changed")


def title_membership(monitor, path):
    # 65,536 distinct labels on each side. Even IDs differ only in case.
    # For odd IDs the last character differs too. Reverse the comparison
    # to ask the same question with a case-sensitive left column.
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE catalog(title TEXT COLLATE NOCASE);
            CREATE TABLE imports(title TEXT);
            WITH RECURSIVE n(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM n WHERE x<65535)
            INSERT INTO imports SELECT printf('song-%05d',x) FROM n;
            INSERT INTO catalog SELECT printf('SONG-%05d',rowid-1) ||
                CASE WHEN rowid%2=0 THEN '!' ELSE '' END FROM imports;
        """)
    before = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        tables = {name: db.execute("SELECT rootpage, (SELECT count(*) FROM dbstat WHERE name=?), 65536 "
                                   "FROM sqlite_schema WHERE name=?", (name, name)).fetchone()
                  for name in ("catalog", "imports")}
        print("65,536 distinct titles per input • 4,096-byte pages")
        print("Query             Decoded  Table pages     KiB p50    Peaks (KiB)")
        for label, left, right, expected in (("NOCASE", "catalog", "imports", 32768),
                                             ("BINARY", "imports", "catalog", 0)):
            sql = f"SELECT count(*) FROM {left} WHERE title IN (SELECT title FROM {right})"
            count, = db.execute(sql).fetchone()
            if count != expected:
                raise ValueError(f"unexpected {label} title count: {count}")
            measure(monitor, path, label, sql, 131072, answer=f"[{count}]\n", trees=[tables[right], tables[left]])
            print(f"  {count:,} matching titles")
    if before != path.read_bytes():
        raise ValueError("title fixture changed")


def summaries(monitor, path, baseline):
    scale.fixture(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        queries = dict(scale.CASES)
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • 4,096-byte pages")
        print("Summary           Decoded  Table pages     KiB p50    Peaks (KiB)")
        for name, sql, records in (
            ("First 65,536", queries["Summary"] + " WHERE id<=131071", 65_536),
            ("Labelled", queries["Labelled"], 0),
            ("Summary", queries["Summary"], ROWS),
            ("Subquery", queries["Subquery"], ROWS),
        ):
            row, = db.execute(sql).fetchall()
            answer = json.dumps(row, separators=(",", ":")) + "\n"
            if baseline and records == 65_536:
                measure(monitor, path, "Baseline", sql, records, answer=answer, binary=baseline)
            measure(monitor, path, name, sql, records, pages if records != 65_536 else None, answer)


def index_groups(monitor, path):
    from indexes import distinct_counts, group_fixture, group_pages

    trees = group_fixture(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        counts = "SELECT category,count(*) AS n,count(category) FROM events GROUP BY category ORDER BY category"
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • 4,096-byte pages")
        print("Groups            Decoded  Input pages     KiB p50    Peaks (KiB)")
        for label, sql, params, tree, expected in distinct_counts(trees):
            if list(db.execute(sql, params)) != [expected]:
                raise ValueError(f"unexpected distinct counts for {label}")
            answer = json.dumps(expected, separators=(",", ":")) + "\n"
            measure(monitor, path, label, sql, tree[2], answer=answer, params=params, trees=[tree])
        for label, sql, params, tree in [("All counts", counts, [], trees["category"]), *group_pages(trees)]:
            rows = list(db.execute(sql, params))
            if len(rows) != (5 if params else 1025):
                raise ValueError(f"unexpected group count for {label}")
            answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
            measure(monitor, path, label, sql, tree[2], answer=answer, params=params, trees=[tree])


def grouped_counts(monitor, path, baseline):
    regional = path.with_name("regional.db")
    pages, rows = scale.regional_fixture(regional)
    answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    measure(monitor, regional, "Regional", scale.REGIONAL_TRACKS, ROWS, pages, answer)
    sparse = path.with_name("sparse.db")
    pages, rows = scale.sparse_fixture(sparse)
    answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    measure(monitor, sparse, "Sparse", scale.SPARSE_TRACKS, ROWS, pages, answer)
    tracks = path.with_name("tracks.db")
    pages, rows = scale.track_fixture(tracks)
    answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    measure(monitor, tracks, "Tracks", scale.ARTIST_TRACKS, ROWS, pages, answer)
    plays = path.with_name("plays.db")
    pages, rows = scale.collated_fixture(plays)
    answer = "".join(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n" for row in rows)
    measure(monitor, plays, "Collated", scale.COLLATED_COUNTS, ROWS, pages, answer)
    explicit = path.with_name("explicit.db")
    pages, rows = scale.explicit_fixture(explicit)
    answer = "".join(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n" for row in rows)
    measure(monitor, explicit, "Explicit", scale.EXPLICIT_COUNTS, ROWS, pages, answer)
    for name, source in (("Declared", plays), ("Binary", explicit)):
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            totals = scale.play_totals(db, source == explicit)
            visits, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        answer = json.dumps(totals[0], separators=(",", ":")) + "\n"
        measure(monitor, source, name, scale.PLAY_TOTALS, ROWS, visits, answer)
    readings = path.with_name("readings.db")
    pages, rows = scale.real_fixture(readings)
    answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    measure(monitor, readings, "Readings", scale.REAL_COUNTS, ROWS, pages, answer)
    labels = path.with_name("labels.db")
    pages, rows, pairs, dual = scale.label_fixture(labels)
    for name, sql, expected in (("Labels", scale.LABEL_COUNTS, rows), ("Channels", scale.MIXED_COUNTS, pairs),
                                ("Sources", scale.DUAL_COUNTS, dual)):
        answer = "".join(json.dumps(row, separators=(",", ":"), ensure_ascii=False,
                                    default=lambda b: {"hex": b.hex()}) + "\n" for row in expected)
        measure(monitor, labels, name, sql, ROWS, pages, answer)
    buckets = path.with_name("buckets.db")
    pages, rows, pairs = scale.integer_fixture(buckets)
    answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    measure(monitor, buckets, "Integer", scale.INTEGER_COUNTS, ROWS, pages, answer)
    answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in pairs)
    measure(monitor, buckets, "Pairs", scale.PAIR_COUNTS, ROWS, pages, answer)
    scale.fixture(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • 4,096-byte pages")
        print("Grouped flags     Decoded  Table pages     KiB p50    Peaks (KiB)")
        for size in (65_536, 65_537, ROWS):
            sql = f"SELECT id<=49999 AS early,count(*) FROM events WHERE id<={2*size-1} GROUP BY 1 ORDER BY 1"
            rows = db.execute(sql).fetchall()
            if rows != [(0, size - 25000), (1, 25000)]:
                raise ValueError(f"unexpected groups: {rows}")
            answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
            visits = pages if size == ROWS else 1645
            if baseline and size == 65_536:
                measure(monitor, path, "Baseline", sql, size, visits, answer, binary=baseline)
            measure(monitor, path, "Grouped", sql, size, visits, answer)
        # Use comparisons understood by the pre-streaming CLI on both sides.
        for size, visits in ((65_536, 1645), (65_537, 1645), (ROWS, pages)):
            sql = ("SELECT DISTINCT id<=49999 AS early,id>99999 AS late FROM events "
                   f"WHERE id<={2*size-1} ORDER BY 1,2")
            rows = db.execute(sql).fetchall()
            if rows != [(0, 0), (0, 1), (1, 0)]:
                raise ValueError(f"unexpected distinct flags: {rows}")
            answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
            if baseline and size == 65_536:
                measure(monitor, path, "Baseline", sql, size, visits, answer, binary=baseline)
            measure(monitor, path, "Distinct", sql, size, visits, answer)
        for name, sql in (("Measures", scale.GROUP_SUMMARY), ("Flag pairs", scale.PAIR_SUMMARY),
                          ("ID bounds", scale.PAIR_BOUNDS + " ORDER BY 1,2"), ("IN pairs", scale.DISTINCT_PAIRS)):
            rows = db.execute(sql).fetchall()
            answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
            measure(monitor, path, name, sql, ROWS, pages, answer)


def compound_counts(monitor, path, width):
    # The same SELECTs in every run. An inner LIMIT can stop
    # before opening the next tree. An outer LIMIT pages the count.
    scale.fixture(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        root, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='events'").fetchone()
        if db.execute("SELECT count(*) FROM events").fetchone() != (ROWS,):
            raise ValueError("incomplete count fixture")
        arms = " UNION ALL ".join(["SELECT id FROM events"] * width)
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • 4,096-byte pages • {width} SELECTs")
        print("Page              Decoded  Table pages     KiB p50    Peaks (KiB)")
        for label, inner, outer, scans, count in (
            ("Empty", " LIMIT 0", "", 0, 0),
            ("First", f" LIMIT {ROWS}", "", 1, ROWS),
            ("Second", f" LIMIT {ROWS} OFFSET {ROWS}", "", 2, ROWS),
            ("Outer", "", " LIMIT 1", width, width * ROWS),
        ):
            sql = f"SELECT count(*) FROM ({arms}{inner}){outer}"
            if db.execute(sql).fetchall() != [(count,)]:
                raise ValueError(f"unexpected SQLite count for {label}")
            measure(monitor, path, label, sql, scans * ROWS, answer=f"[{count}]\n",
                    trees=[(root, pages, ROWS)] * scans)


def sort_limits(monitor, path):
    # All three scans see the same values and return three rows. With
    # descending labels every later row displaces a heap entry once full.
    scale.fixture(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        if db.execute("SELECT count(*) FROM events").fetchone() != (ROWS,):
            raise ValueError("incomplete sort fixture")
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • 4,096-byte pages")
        print("Candidates        Decoded  Table pages     KiB p50    Peaks (KiB)")
        for n in (3, 4096, 65536):
            sql = f"SELECT id, label FROM events ORDER BY label DESC, id LIMIT 3 OFFSET {n-3}"
            answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in db.execute(sql))
            if len(answer.splitlines()) != 3:
                raise ValueError("missing labels")
            measure(monitor, path, f"{n:,}", sql, ROWS, pages, answer)

        # The second input beats the first on every tied label. Both
        # scans must finish even when the result is only three rows.
        root, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='events'").fetchone()
        print("Ordered UNION ALL • two scans of the same table")
        print("Candidates        Decoded  Table pages     KiB p50    Peaks (KiB)")
        for n in (3, 4096, 65536):
            sql = ("SELECT 'B' AS kind, id, label FROM events UNION ALL SELECT 'A', id, label FROM events "
                   f"ORDER BY label DESC, kind, id LIMIT 3 OFFSET {n-3}")
            rows = db.execute(sql).fetchall()
            expected = []
            for pos in range(n-3, n):
                i = ROWS - 1 - pos//2
                expected.append(("AB"[pos % 2], 2*i + 1, f"evt-{i:06d}"))
            if rows != expected:
                raise ValueError(f"unexpected page from SQLite: {rows}")
            answer = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
            measure(monitor, path, f"{n:,}", sql, 2 * ROWS, answer=answer, trees=[(root, pages, ROWS)] * 2)

        print("Distinct label prefixes • two scans of the same table")
        print("Operation         Decoded  Table pages     KiB p50    Peaks (KiB)")
        for op, expected in (("UNION", ["999", "998", "997"]), ("INTERSECT", ["499", "498", "497"]),
                             ("EXCEPT", ["999", "998", "997"])):
            sql = (f"SELECT substr(label,1,7) AS prefix FROM events {op} "
                   "SELECT substr(label,1,7) FROM events WHERE label LIKE 'evt-4%' "
                   "ORDER BY prefix DESC LIMIT 3")
            rows = db.execute(sql).fetchall()
            if rows != [("evt-" + s,) for s in expected]:
                raise ValueError(f"unexpected prefixes from SQLite: {rows}")
            answer = "".join(json.dumps(row) + "\n" for row in rows)
            measure(monitor, path, op, sql, 2 * ROWS, answer=answer, trees=[(root, pages, ROWS)] * 2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--membership", action="store_true", help="measure correlated and text subqueries on main")
    mode.add_argument("--compound", nargs="?", type=int, choices=(8, 16), const=8,
                      help="compare inner and outer LIMIT on 8 or 16 SELECTs")
    mode.add_argument("--sort", action="store_true", help="measure sorted pages and distinct set operations")
    mode.add_argument("--summary", action="store_true", help="compare scalar summaries on a table and subquery")
    mode.add_argument("--groups", action="store_true", help="measure groups by integer keys and comparisons")
    mode.add_argument("--index-groups", action="store_true", help="measure counts and deep pages by indexed key")
    parser.add_argument("--baseline", type=Path, help="also run the 65,536-row prefix on an earlier executable")
    args = parser.parse_args()
    if args.baseline and not (args.summary or args.groups):
        parser.error("--baseline requires --summary or --groups")
    with tempfile.TemporaryDirectory() as temp:
        monitor = Path(temp) / "peak"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", Path(__file__).with_name("peak.c"),
                        "-o", monitor], check=True)
        if args.index_groups:
            index_groups(monitor, Path(temp) / "groups.db")
            raise SystemExit(0)
        if args.groups:
            grouped_counts(monitor, Path(temp) / "events.db", args.baseline)
            raise SystemExit(0)
        if args.summary:
            summaries(monitor, Path(temp) / "events.db", args.baseline)
            raise SystemExit(0)
        if args.compound:
            compound_counts(monitor, Path(temp) / "events.db", args.compound)
            raise SystemExit(0)
        if args.sort:
            sort_limits(monitor, Path(temp) / "events.db")
            raise SystemExit(0)
        if args.membership:
            membership(monitor, Path(temp) / "membership.db")
            title_membership(monitor, Path(temp) / "titles.db")
            raise SystemExit(0)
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
