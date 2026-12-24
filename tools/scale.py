"""A million-row smoke test, independent of machine speed or OS cache state."""
import argparse
import json
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns

from matrix import BINARY

# Permute the 32 keys twice. Half are gaps. A LEFT JOIN must deliver
# all 64 positions even though only 16 distinct table records exist.
REQUEST_IDS = [800001 + i * 17 % 32 for i in range(64)]
REQUESTS = ", ".join(f"({i}, {key})" for i, key in enumerate(REQUEST_IDS))
# Repeat the same requests 64 times in one bound array. Keep the number
# of distinct IDs constant so the larger output need not read more pages.
JSON_IDS = json.dumps(REQUEST_IDS * 64)
JSON_BATCH = ("SELECT w.key,w.value,e.label FROM (SELECT key,value FROM json_each(?)) w "
              "LEFT JOIN events e ON e.id=w.value ORDER BY w.key")
# Total result rows and maximum combined visits for the two scans.
PAIR_SCANS = {"Neighbors": (11, 8), "Two bounds": (11, 8), "Sparse IDs": (3, 8), "Long run": (256, 20)}
EVENT_PAIR = "SELECT a.id,b.id,a.label=b.label AS same FROM events a JOIN events b ON b.id=a.id-2 "
CHANGED = " AND a.label IS DISTINCT FROM b.label ORDER BY a.id"
# Exclude the first 25,000 and last 250,000 events. All rows in
# the middle group fail the count(label) filter but the group survives.
GROUP_SUMMARY = ("SELECT id BETWEEN 50001 AND 1500000 AS middle,count(*),"
                 "count(label) FILTER (WHERE id<=49999),sum(id),avg(id),total(id) "
                 "FROM events GROUP BY 1 ORDER BY 1")
PAIR_SUMMARY = ("SELECT id IN (1,50001,NULL,50003,1) AS picked,id BETWEEN 50001 AND 1500000 AS middle,"
                "count(*),count(label) FILTER (WHERE id<=49999),sum(id) FROM events GROUP BY 2,1 ORDER BY 1,2")
PAIR_BOUNDS = ("SELECT id IN (1,50001,NULL,50003,1) AS picked,id BETWEEN 50001 AND 1500000 AS middle,"
               "min(id),max(id),max(id) FILTER (WHERE id<=50001) AS previous_id,"
               "min(id) FILTER (WHERE id>50001) AS next_id FROM events GROUP BY 2,1")
DISTINCT_PAIRS = ("SELECT DISTINCT id IN (1,50001,NULL,50003,1) AS picked,"
                  "id BETWEEN 50001 AND 1500000 AS middle FROM events ORDER BY 1,2")
CASES = [
    ("Count", "SELECT count(*) FROM events"),
    ("Labelled", "SELECT 'events' AS entity,count(*) AS n FROM events"),
    ("Summary", "SELECT count(label),count(*) FILTER (WHERE id<=1000000),"
                "sum(id),avg(id),total(id),count(*) OVER () FROM events"),
    ("Subquery", "SELECT count(*),sum(id),avg(id),count(*) OVER () FROM (SELECT id FROM events)"),
    ("Point", "SELECT id, label FROM events WHERE id = 800001"),
    ("Distant IDs", "SELECT a.label,b.label,b.id-a.id AS gap FROM events a JOIN events b "
                    "ON a.id<b.id WHERE a.id=1 AND b.id=1999999"),
    ("Neighbors", EVENT_PAIR + "WHERE a.id BETWEEN 800001 AND 800021" + CHANGED),
    ("Two bounds", EVENT_PAIR + "WHERE a.id>=800001 AND a.id<=800021" + CHANGED),
    ("Sparse IDs", EVENT_PAIR + "WHERE a.id IN (1,800001,800005,800009,800005,800010,NULL,1999999) "
                  "AND a.id>1 AND a.id<1999999" + CHANGED),
    ("Long run", "SELECT a.id,b.id FROM events a LEFT JOIN events b ON b.id=a.id-2 "
                 "WHERE a.id BETWEEN 800001 AND 800511 ORDER BY a.id"),
    ("Fraction", "SELECT id FROM events WHERE id BETWEEN 800000.5 AND 800001.5"),
    ("Noninteger", "SELECT id FROM events WHERE id=800001.5"),
    ("Gap", "SELECT id, label FROM events WHERE id = 800002"),
    ("Batch", f"SELECT w.column1,w.column2,e.label FROM (VALUES {REQUESTS}) w "
              "LEFT JOIN events e ON e.id=w.column2 ORDER BY w.column1"),
    ("Three roots", "SELECT a.id,b.label,c.id FROM events a JOIN events b USING(id) "
                    "LEFT JOIN events c ON c.id=b.id WHERE a.id IN (1,800001,800002,800003,1,1999999,NULL) "
                    "ORDER BY a.id DESC"),
    ("Last ten", "SELECT id, label FROM events ORDER BY id DESC LIMIT 10"),
    ("By label", "SELECT id, label FROM events ORDER BY label DESC, id LIMIT 3"),
    ("Range", "SELECT id FROM events WHERE id BETWEEN 888000 AND 889999 ORDER BY id DESC"),
    ("Limit zero", "SELECT * FROM events LIMIT 0"),
]


def fixture(path):
    db = sqlite3.connect(path)
    try:
        db.executescript("""
            PRAGMA page_size = 4096;
            CREATE TABLE events(id INTEGER PRIMARY KEY, label TEXT, payload BLOB);
            WITH RECURSIVE series(x) AS (
                VALUES(0)
                UNION ALL SELECT x + 1 FROM series WHERE x < 999999
            )
            INSERT INTO events SELECT 2*x + 1, printf('evt-%06d',x), zeroblob(80) FROM series;
        """)
        return [[list(row) for row in db.execute(sql)] for _, sql in CASES]
    finally:
        db.close()


def measure(path, case, expected, *args):
    name, sql = case
    run = subprocess.run([BINARY, path, "--stats", sql, *args], text=True, capture_output=True,
                         timeout=120, check=True)
    actual = [json.loads(row) for row in run.stdout.splitlines()]
    if actual != expected or any(list(map(type, a)) != list(map(type, b)) for a, b in zip(actual, expected)):
        raise ValueError(f"SQLite mismatch: {sql}")
    _, *lines = run.stderr.splitlines()
    roots = [{k: int(v) for k, v in (s.split("=") for s in line.split())} for line in lines]
    scans = 2 if name in PAIR_SCANS else {"Three roots": 3, "Distant IDs": 2}.get(name, 1)
    if len(roots) != scans or any(r["root"] != 2 for r in roots):
        raise ValueError(f"unexpected tree visits: {lines}")
    pages = sum(r["pages_visited"] for r in roots)
    decoded = sum(r["records_decoded"] for r in roots)
    if name == "Three roots":
        if len(expected) != 4 or any(r["records_decoded"] != 4 or r["pages_visited"] > 10 for r in roots):
            raise ValueError(f"expected four lookups in each tree: {lines}")
    elif name == "Distant IDs":
        if len(expected) != 1 or any(r["records_decoded"] != 1 or r["pages_visited"] != 3 for r in roots):
            raise ValueError(f"expected one lookup at each end of the table: {lines}")
    elif name in PAIR_SCANS:
        size, budget = PAIR_SCANS[name]
        if len(expected) != size or pages > budget or any(r["records_decoded"] != size for r in roots):
            raise ValueError(f"expected {size} records from each side: {lines}")
    elif name == "Noninteger":
        if expected or pages or decoded:
            raise ValueError(f"fractional equality must skip the tree: {lines}")
    elif name in ("Count", "Labelled"):
        row = [1_000_000] if name == "Count" else ["events", 1_000_000]
        if decoded != 0 or expected != [row] or pages + 1 != path.stat().st_size // 4096:
            raise ValueError(f"bad full scan: {lines}")
    elif name in ("Summary", "Subquery"):
        if len(expected) != 1 or decoded != 1_000_000 or pages + 1 != path.stat().st_size // 4096:
            raise ValueError(f"expected one pass over the summary input: {lines}")
    elif name == "By label":
        if len(expected) != 3 or decoded != 1_000_000 or pages + 1 != path.stat().st_size // 4096:
            raise ValueError(f"expected a full scan for the three largest labels: {lines}")
    elif name in ("Batch", "JSON batch"):
        size = 64 if name == "Batch" else 4096
        if (len(expected), sum(row[2] is None for row in expected)) != (size, size//2):
            raise ValueError("expected half the requests to miss")
        if decoded != 16 or not 0 < pages <= 6:
            raise ValueError(f"expected one shared path for nearby keys: {lines}")
    elif decoded != len(expected) or pages > (100 if name == "Range" else 8):
        raise ValueError(f"unexpected work: {name}, {lines}")
    print(f"{name:12} {len(expected):>9,} {pages:>12,} {decoded:>14,}", flush=True)
    return pages


def compare_counts(path, baseline):
    """Time the same labelled count on two executables, checking every run."""
    from contextlib import closing
    from corpus import fingerprint

    sql = dict(CASES)["Labelled"]
    before = fingerprint(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        row, = db.execute(sql)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
    expected = json.dumps(row, separators=(",", ":")) + "\n"
    builds = [("before", baseline, row[1]), ("after", BINARY, 0)]
    samples = {name: [] for name, _, _ in builds}
    for i in range(9):
        for name, binary, records in builds:
            start = perf_counter_ns()
            run = subprocess.run([binary, path, "--stats", sql], text=True, capture_output=True,
                                 timeout=120, check=True)
            elapsed = (perf_counter_ns() - start) / 1e6
            _, scan = run.stderr.splitlines()
            if run.stdout != expected or scan != f"root=2 pages_visited={pages} records_decoded={records}":
                raise ValueError(f"unexpected count or scan on {name}: {run}")
            if i:
                samples[name].append(elapsed)
        builds.reverse()
    if before != fingerprint(path):
        raise ValueError("count fixture changed")
    print(f"SQLite {sqlite3.sqlite_version} · {pages:,} data pages · {sql}")
    for name, times in samples.items():
        print(f"{name}: {median(times):.2f} ms median · {min(times):.2f}–{max(times):.2f} ms · {len(times)} runs")


INTEGER_COUNTS = ("SELECT bucket,count(*),count(bucket),count(label),count(payload),"
                  "count(label) FILTER (WHERE rowid<=250000),count(label) FILTER (WHERE rowid>250000),"
                  "count(DISTINCT bucket),count(DISTINCT bucket) FILTER (WHERE label IS NOT NULL) "
                  "FROM events GROUP BY bucket ORDER BY bucket")


PAIR_COUNTS = ("SELECT channel,bucket,count(*),count(channel),count(DISTINCT bucket),"
               "count(label) FILTER (WHERE payload IS NULL) FROM events "
               "GROUP BY bucket,channel ORDER BY channel,bucket")


def integer_fixture(path):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE events(bucket INTEGER,label TEXT,payload BLOB,channel INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO events SELECT nullif(i%8,0)-4, CASE WHEN i%16<4 THEN '' END,
                CASE WHEN i%32>=8 THEN X'' END, nullif((i/8)%4,0)-2 FROM s;
        """)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        rows = db.execute(INTEGER_COUNTS).fetchall()
        expected = [(None, 125000, 0, 62500, 93750, 15625, 46875, 0, 0)]
        expected.extend((k, 125000, 125000, 62500 if k < 0 else 0, 93750,
                         15625 if k < 0 else 0, 46875 if k < 0 else 0, 1, int(k < 0)) for k in range(-3, 4))
        if rows != expected:
            raise ValueError(f"unexpected integer buckets: {rows}")
        pairs = db.execute(PAIR_COUNTS).fetchall()
        expected_pairs = [(channel, bucket, 31250, 31250 if channel is not None else 0,
                           int(bucket is not None), 31250 if channel is None and (bucket is None or bucket < 0) else 0)
                          for channel in (None, -1, 0, 1) for bucket in (None, *range(-3, 4))]
        if pairs != expected_pairs:
            raise ValueError(f"unexpected integer pairs: {pairs}")
        return pages, rows, pairs


LABEL_COUNTS = ("SELECT label,count(*),count(label),count(DISTINCT label) FILTER (WHERE rowid>999995) "
                "FROM events GROUP BY label ORDER BY label")


MIXED_COUNTS = ("SELECT channel,label,count(*),count(label),count(channel),"
                "count(DISTINCT label) FILTER (WHERE channel IS NULL) "
                "FROM events GROUP BY label,channel ORDER BY channel,label")


DUAL_COUNTS = ("SELECT label,source,count(*),count(DISTINCT label) FILTER (WHERE rowid<=40),"
               "count(source) FILTER (WHERE label IS NULL) "
               "FROM events GROUP BY source,label ORDER BY label,source")


def label_fixture(path):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE events(label TEXT,channel INTEGER,source TEXT);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO events SELECT CASE i%10 WHEN 0 THEN NULL WHEN 1 THEN '' WHEN 2 THEN 'A'
                WHEN 3 THEN 'a' WHEN 4 THEN 'a'||char(0)||'b' WHEN 5 THEN 'a'||char(0)||'c'
                WHEN 6 THEN '雪' WHEN 7 THEN X'61' WHEN 8 THEN X'' ELSE X'FF00' END,nullif((i/10)%4,0)-2,
                CASE (i/10)%4 WHEN 0 THEN '' WHEN 1 THEN 'a' WHEN 2 THEN X'' ELSE X'61' END FROM s;
        """)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        rows = db.execute(LABEL_COUNTS).fetchall()
        labels = [None, "", "A", "a", "a\0b", "a\0c", "雪", b"", b"a", bytes.fromhex("ff00")]
        expected = [(key, 100000, 0 if key is None else 100000, int(i >= 6)) for i, key in enumerate(labels)]
        if rows != expected:
            raise ValueError(f"unexpected label counts: {rows}")
        pairs = db.execute(MIXED_COUNTS).fetchall()
        expected = [(c, k, 25000, 25000 if k is not None else 0, 25000 if c is not None else 0,
                     int(c is None and k is not None)) for c in (None, -1, 0, 1) for k in labels]
        if pairs != expected:
            raise ValueError(f"unexpected label pairs: {pairs}")
        dual = db.execute(DUAL_COUNTS).fetchall()
        expected = [(k, source, 25000, int(k is not None), 25000 if k is None else 0)
                    for k in labels for source in ("", "a", b"", b"a")]
        if dual != expected:
            raise ValueError(f"unexpected source pairs: {dual}")
        return pages, rows, pairs, dual


REAL_COUNTS = ("SELECT reading,count(*),count(*) FILTER (WHERE rowid<=8),"
               "count(DISTINCT reading) FILTER (WHERE rowid>999998) "
               "FROM events GROUP BY reading ORDER BY reading")


def real_fixture(path):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE events(reading);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO events SELECT CASE i%8 WHEN 1 THEN 1.0 WHEN 2 THEN 1 WHEN 3 THEN 2 WHEN 4 THEN 2.0
                WHEN 5 THEN 1.5 WHEN 6 THEN -0.5 WHEN 7 THEN 9007199254740992.0 ELSE 9007199254740993 END FROM s;
        """)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        rows = db.execute(REAL_COUNTS).fetchall()
        expected = [(-0.5, 125000, 1, 0), (1.0, 250000, 2, 0), (1.5, 125000, 1, 0), (2, 250000, 2, 0),
                    (float(2**53), 125000, 1, 1), (2**53+1, 125000, 1, 1)]
        if rows != expected or any(type(a[0]) != type(b[0]) for a, b in zip(rows, expected)):
            raise ValueError(f"unexpected numeric ties: {rows}")
        return pages, rows


REGIONAL_TRACKS = ("SELECT artist,region,count(*),count(track),count(DISTINCT track),"
                   "count(DISTINCT track) FILTER (WHERE rowid>999996) "
                   "FROM plays GROUP BY artist,region ORDER BY artist,region")


def regional_fixture(path):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE plays(artist TEXT COLLATE NOCASE,region TEXT COLLATE RTRIM,track);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO plays SELECT CASE i%8 WHEN 2 THEN 'ECHO' WHEN 7 THEN 'Solo' WHEN 0 THEN 'Solo'
                ELSE 'Echo' END,
                CASE i%8 WHEN 2 THEN 'UK ' WHEN 4 THEN 'US' WHEN 5 THEN 'US' WHEN 6 THEN 'US'
                WHEN 0 THEN NULL ELSE 'UK' END,
                CASE i%8 WHEN 1 THEN 'Blue' WHEN 2 THEN 'Blue' WHEN 3 THEN 'Grey' WHEN 4 THEN 'Blue'
                WHEN 5 THEN 1 WHEN 6 THEN 1.0 WHEN 7 THEN 'Blue' END FROM s;
        """)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='plays'").fetchone()
        rows = db.execute(REGIONAL_TRACKS).fetchall()
        expected = [("Echo", "UK", 375000, 375000, 2, 0), ("Echo", "US", 375000, 375000, 2, 1),
                    ("Solo", None, 125000, 0, 0, 0), ("Solo", "UK", 125000, 125000, 1, 1)]
        if rows != expected:
            raise ValueError(f"unexpected regional tracks: {rows}")
        return pages, rows


SPARSE_TRACKS = ("SELECT artist,count(*),count(track),"
                 "count(DISTINCT track) FILTER (WHERE rowid>999996),"
                 "count(DISTINCT track) FILTER (WHERE rowid<=2) "
                 "FROM plays GROUP BY artist ORDER BY artist")


def sparse_fixture(path):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE plays(artist TEXT,track INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO plays SELECT CASE WHEN i<=2 THEN 'First' WHEN i>=500001 THEN 'Last'
                ELSE 'Middle' END,i FROM s;
        """)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='plays'").fetchone()
        rows = db.execute(SPARSE_TRACKS).fetchall()
        if rows != [("First", 2, 2, 0, 2), ("Last", 500000, 500000, 4, 0), ("Middle", 499998, 499998, 0, 0)]:
            raise ValueError(f"unexpected filtered tracks: {rows}")
        return pages, rows


ARTIST_TRACKS = ("SELECT artist,count(*),count(track),count(DISTINCT track),"
                 "count(DISTINCT track) FILTER (WHERE rowid<=2),"
                 "count(DISTINCT track) FILTER (WHERE rowid>999996) "
                 "FROM plays GROUP BY artist ORDER BY artist")


def track_fixture(path):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE plays(artist TEXT COLLATE NOCASE,track COLLATE RTRIM);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO plays SELECT CASE i%8 WHEN 1 THEN 'Echo' WHEN 2 THEN 'ECHO'
                WHEN 3 THEN 'Echo' WHEN 4 THEN 'Solo' ELSE 'Band' END,
                CASE i%8 WHEN 1 THEN 'Blue' WHEN 2 THEN 'Blue ' WHEN 3 THEN 'Grey'
                WHEN 5 THEN 1.0 WHEN 6 THEN 1 WHEN 7 THEN X'31' WHEN 0 THEN '1' END FROM s;
        """)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='plays'").fetchone()
        rows = db.execute(ARTIST_TRACKS).fetchall()
        expected = [("Band", 500000, 500000, 3, 0, 3), ("Echo", 375000, 375000, 2, 1, 0),
                    ("Solo", 125000, 0, 0, 0, 0)]
        if rows != expected:
            raise ValueError(f"unexpected tracks per artist: {rows}")
        return pages, rows


PLAY_TOTALS = ("SELECT count(*),count(DISTINCT artist),count(DISTINCT region),"
               "count(DISTINCT artist) FILTER (WHERE rowid<=2),"
               "count(DISTINCT region) FILTER (WHERE rowid>999998) FROM events")


def play_totals(db, explicit):
    rows = db.execute(PLAY_TOTALS).fetchall()
    expected = [(1000000, 4, 3, 2, 1)] if explicit else [(1000000, 3, 2, 1, 1)]
    if rows != expected:
        raise ValueError(f"unexpected play totals: {rows}")
    return rows


COLLATED_COUNTS = ("SELECT artist,region,count(*),count(DISTINCT artist),count(DISTINCT region),"
                   "count(DISTINCT artist) FILTER (WHERE rowid<=1) "
                   "FROM events GROUP BY artist,region ORDER BY artist,region")


EXPLICIT_COUNTS = ("SELECT artist,region,count(*),count(DISTINCT artist),count(DISTINCT region),"
                   "count(DISTINCT artist) FILTER (WHERE rowid<=1) FROM events "
                   "GROUP BY artist COLLATE NOCASE,region COLLATE RTRIM ORDER BY artist,region")


def explicit_fixture(path):
    return collated_fixture(path, explicit=True)


def collated_fixture(path, *, explicit=False):
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        if explicit:
            db.execute("CREATE TABLE events(artist TEXT,region TEXT)")
        else:
            db.execute("CREATE TABLE events(artist TEXT COLLATE NOCASE,region TEXT COLLATE RTRIM)")
        db.executescript("""
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO events SELECT CASE i%4 WHEN 1 THEN 'Echo' WHEN 2 THEN 'ECHO'
                WHEN 3 THEN 'Écho' ELSE 'écho' END,
                CASE (i-1)%8 WHEN 0 THEN 'UK ' WHEN 1 THEN 'UK'
                WHEN 2 THEN 'UK' WHEN 3 THEN 'UK ' ELSE 'US' END FROM s;
        """)
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
        if explicit:
            rows = db.execute(EXPLICIT_COUNTS).fetchall()
            expected = [("Echo", "UK ", 250000, 2, 2, 1), ("Echo", "US", 250000, 2, 1, 0),
                        ("Écho", "UK", 125000, 1, 1, 0), ("Écho", "US", 125000, 1, 1, 0),
                        ("écho", "UK ", 125000, 1, 1, 0), ("écho", "US", 125000, 1, 1, 0)]
            if rows != expected:
                raise ValueError(f"unexpected explicit counts: {rows}")
            return pages, rows
        rows = db.execute(COLLATED_COUNTS).fetchall()
        expected = [("Echo", "UK ", 250000, 1, 1, 1), ("Echo", "US", 250000, 1, 1, 0),
                    ("Écho", "UK", 125000, 1, 1, 0), ("Écho", "US", 125000, 1, 1, 0),
                    ("écho", "UK ", 125000, 1, 1, 0), ("écho", "US", 125000, 1, 1, 0)]
        if rows != expected:
            raise ValueError(f"unexpected collated counts: {rows}")
        return pages, rows


def check_summaries(app, env):
    """Compare full passes and two distant lookups through the checked CLI and SDK."""
    from contextlib import closing
    from catalogue import measure as compare_clients
    from corpus import fingerprint
    from node_corpus import consumer

    node = consumer(app, env)
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        fixture(path)
        before = fingerprint(path)
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='events'").fetchone()
            for name in ("Summary", "Subquery", "Labelled"):
                sql = dict(CASES)[name]
                decoded = 0 if name == "Labelled" else 1_000_000
                answer, work = compare_clients(app, env, node, db, path, image, sql, [])
                if not answer or work != {"rows": 1, "pages": pages, "decoded": decoded}:
                    raise ValueError(f"expected one scan for {name}: {work}")
                print(f"{name} · SQLite {sqlite3.sqlite_version}, CLI, Python and Node · {work} · {answer['rows'][0]}")
            # Keep the first group larger so reversing the flag is visible.
            # The second case adds one row beyond the sort buffer limit.
            grouped = "SELECT id<=? AS early,count(*) FROM events WHERE id<=? GROUP BY 1 ORDER BY 1"
            for size, visits in ((65_536, 1645), (65_537, 1645), (1_000_000, pages)):
                params = [49999, 2*size - 1]
                answer, work = compare_clients(app, env, node, db, path, image, grouped, params)
                if (not answer or answer["rows"] != [[0, size - 25000], [1, 25000]]
                        or work != {"rows": 2, "pages": visits, "decoded": size}):
                    raise ValueError(f"unexpected groups for {size} rows: {answer}, {work}")
                print(f"Grouped flags · CLI, Python and Node · {work} · {answer['rows']}")
            unique = ("SELECT id<=? AS early,count(DISTINCT id),count(DISTINCT id) FILTER (WHERE id<=?) "
                      "FROM events GROUP BY early ORDER BY early")
            answer, work = compare_clients(app, env, node, db, path, image, unique, [49999, 49999])
            if (not answer or answer["rows"] != [[0, 975000, 0], [1, 25000, 25000]]
                    or work != {"rows": 2, "pages": pages, "decoded": 1_000_000}):
                raise ValueError(f"unexpected distinct rowids: {answer}, {work}")
            print(f"Distinct rowids · CLI, Python and Node · {work} · {answer['rows']}")
            picked = "SELECT id IN (?,?,?,?) AS picked,count(*) FROM events GROUP BY 1 ORDER BY 1"
            answer, work = compare_clients(app, env, node, db, path, image, picked, [1, None, 1, 1999999])
            if (not answer or answer["rows"] != [[None, 999998], [1, 2]]
                    or work != {"rows": 2, "pages": pages, "decoded": 1_000_000}):
                raise ValueError(f"unexpected membership groups: {answer}, {work}")
            print(f"Membership · CLI, Python and Node · {work} · {answer['rows']}")
            answer, work = compare_clients(app, env, node, db, path, image, GROUP_SUMMARY, [])
            if (not answer or [row[:3] for row in answer["rows"]] != [[0, 275000, 25000], [1, 725000, 0]]
                    or work != {"rows": 2, "pages": pages, "decoded": 1_000_000}):
                raise ValueError(f"unexpected grouped measures: {answer}, {work}")
            print(f"Grouped measures · CLI, Python and Node · {work} · {answer['rows']}")
            answer, work = compare_clients(app, env, node, db, path, image, PAIR_SUMMARY, [])
            if (not answer or [row[:4] for row in answer["rows"]] != [
                    [None, 0, 274999, 24999], [None, 1, 724998, 0], [1, 0, 1, 1], [1, 1, 2, 0]]
                    or work != {"rows": 4, "pages": pages, "decoded": 1_000_000}):
                raise ValueError(f"unexpected flag pairs: {answer}, {work}")
            print(f"Flag pairs · CLI, Python and Node · {work} · {answer['rows']}")
            keys = [row[:2] for row in answer["rows"]]
            endpoints = [[None, 0, 3, 1999999, 49999, 1500001], [None, 1, 50005, 1499999, None, 50005],
                         [1, 0, 1, 1, 1, None], [1, 1, 50001, 50003, 50001, 50003]]
            for having, expected in (("", endpoints), (" HAVING next_id>50001", [*endpoints[:2], endpoints[3]]),
                                     (" HAVING next_id IS NULL", [endpoints[2]])):
                sql = PAIR_BOUNDS + having + " ORDER BY 1,2"
                answer, work = compare_clients(app, env, node, db, path, image, sql, [])
                if (not answer or answer["rows"] != expected
                        or work != {"rows": len(expected), "pages": pages, "decoded": 1_000_000}):
                    raise ValueError(f"unexpected flag bounds: {answer}, {work}")
                print(f"Flag bounds{having} · CLI, Python and Node · {work} · {answer['rows']}")
            answer, work = compare_clients(app, env, node, db, path, image, DISTINCT_PAIRS, [])
            if (not answer or answer["rows"] != keys
                    or work != {"rows": 4, "pages": pages, "decoded": 1_000_000}):
                raise ValueError(f"unexpected distinct flag pairs: {answer}, {work}")
            print(f"Distinct flags · CLI, Python and Node · {work} · {answer['rows']}")
            filtered = "SELECT count(*) FILTER (WHERE id>?),count(*) FILTER (WHERE id<=?) FROM events"
            answer, work = compare_clients(app, env, node, db, path, image, filtered, [49999, 49999])
            if (not answer or answer["rows"] != [[975000, 25000]]
                    or work != {"rows": 1, "pages": pages, "decoded": 1_000_000}):
                raise ValueError(f"unexpected filtered counts: {answer}, {work}")
            print(f"Filtered counts · SQLite {sqlite3.sqlite_version}, CLI, Python and Node · {work} · {answer['rows']}")
            comparisons = ("SELECT sum(id>?),count(id>?),sum(id>?),count(id>?),avg(id>?),total(id>?),"
                           "sum(id>?) FILTER (WHERE id<=?),count(DISTINCT id>?),avg(DISTINCT id>?),"
                           "sum(DISTINCT id>?) FILTER (WHERE id<=?),total(DISTINCT id>?) FROM events")
            answer, work = compare_clients(app, env, node, db, path, image, comparisons,
                                           [49999, 49999, None, None, *([49999] * 8), None])
            if (not answer or answer["rows"] != [[975000, 1000000, None, 0, 0.975, 975000.0, 0, 2, 0.5, 0, 0.0]]
                    or work != {"rows": 1, "pages": pages, "decoded": 1_000_000}):
                raise ValueError(f"unexpected comparison counts: {answer}, {work}")
            print(f"Comparison counts · CLI, Python and Node · {work} · {answer['rows']}")
            sql = dict(CASES)["Distant IDs"]
            roots = []
            answer, work = compare_clients(app, env, node, db, path, image, sql, [], roots)
            if not answer or len(answer["rows"]) != 1 or roots != [(2, 3, 1), (2, 3, 1)]:
                raise ValueError(f"expected two independent lookups: {roots}")
            print(f"Distant IDs · SQLite {sqlite3.sqlite_version}, CLI, Python and Node · {work} · {answer['rows'][0]}")
            for name, (size, budget) in PAIR_SCANS.items():
                roots = []
                answer, work = compare_clients(app, env, node, db, path, image, dict(CASES)[name], [], roots)
                if (not answer or len(answer["rows"]) != size or [r[2] for r in roots] != [size, size]
                        or work["pages"] > budget):
                    raise ValueError(f"unexpected {name} reads: {roots}")
                print(f"{name} · SQLite {sqlite3.sqlite_version}, CLI, Python and Node · {work}")
        if before != fingerprint(path):
            raise ValueError("summary fixture changed")

        path = Path(temp) / "buckets.db"
        pages, expected, pairs = integer_fixture(path)
        before = fingerprint(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            image = path.read_bytes()
            for label, sql, rows in (("buckets", INTEGER_COUNTS, expected), ("pairs", PAIR_COUNTS, pairs)):
                answer, work = compare_clients(app, env, node, db, path, image, sql, [])
                if (not answer or answer["rows"] != list(map(list, rows))
                        or work != {"rows": len(rows), "pages": pages, "decoded": 1_000_000}):
                    raise ValueError(f"unexpected integer {label}: {answer}, {work}")
                print(f"Integer {label} · CLI, Python and Node · {work}")
        if before != fingerprint(path):
            raise ValueError("integer fixture changed")

        for name, fixture_fn, sql in (("Numeric ties", real_fixture, REAL_COUNTS),
                                      ("Collated", collated_fixture, COLLATED_COUNTS),
                                      ("Explicit", explicit_fixture, EXPLICIT_COUNTS),
                                      ("Regional", regional_fixture, REGIONAL_TRACKS),
                                      ("Sparse", sparse_fixture, SPARSE_TRACKS),
                                      ("Tracks", track_fixture, ARTIST_TRACKS)):
            path = Path(temp) / f"{name}.db"
            pages, rows = fixture_fn(path)
            before = fingerprint(path)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                queries = [(name, sql, rows)]
                if sql in (COLLATED_COUNTS, EXPLICIT_COUNTS):
                    queries.append((name + " totals", PLAY_TOTALS, play_totals(db, sql == EXPLICIT_COUNTS)))
                image = path.read_bytes()
                for label, query, expected in queries:
                    answer, work = compare_clients(app, env, node, db, path, image, query, [])
                    if (not answer or answer["rows"] != list(map(list, expected))
                            or work != {"rows": len(expected), "pages": pages, "decoded": 1_000_000}):
                        raise ValueError(f"unexpected {label}: {answer}, {work}")
                    print(f"{label} · CLI, Python and Node · {work}")
            if before != fingerprint(path):
                raise ValueError(f"{name} fixture changed")

        path = Path(temp) / "labels.db"
        pages, rows, pairs, dual = label_fixture(path)
        before = fingerprint(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for name, sql, expected in (("Binary labels", LABEL_COUNTS, rows), ("Channels", MIXED_COUNTS, pairs),
                                        ("Sources", DUAL_COUNTS, dual)):
                answer, work = compare_clients(app, env, node, db, path, path.read_bytes(), sql, [])
                if (not answer or answer["rows"] != list(map(list, expected))
                        or work != {"rows": len(expected), "pages": pages, "decoded": 1_000_000}):
                    raise ValueError(f"unexpected {name}: {answer}, {work}")
                print(f"{name} · CLI, Python and Node · {work}")
        if before != fingerprint(path):
            raise ValueError("label fixture changed")

    check_index_pages(app, env, node)


def check_index_pages(app, env, node, *, text_only=False):
    from contextlib import closing
    from catalogue import measure as compare_clients
    from indexes import code_extrema, code_pages, distinct_counts, group_fixture, group_pages
    from corpus import fingerprint

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "groups.db"
        trees = group_fixture(path)
        pages = code_pages(trees) if text_only else group_pages(trees)
        counts = code_extrema(trees) if text_only else distinct_counts(trees)
        before = fingerprint(path)
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for label, sql, params, tree, expected in counts:
                roots = []
                answer, work = compare_clients(app, env, node, db, path, image, sql, params, roots)
                if not answer or answer["rows"] != [list(expected)] or roots != [tree]:
                    raise ValueError(f"unexpected {label} summary: {answer}, {roots}")
                print(f"{label} · CLI, Python and Node · {work} · {answer['rows']}")
            for label, sql, params, tree in pages:
                roots = []
                answer, work = compare_clients(app, env, node, db, path, image, sql, params, roots)
                if not answer or len(answer["rows"]) != 5 or roots != [tree]:
                    raise ValueError(f"unexpected {label} page: {answer}, {roots}")
                print(f"{label} page · CLI, Python and Node · {work} · {answer['rows']}", flush=True)
        if before != fingerprint(path):
            raise ValueError("group index fixture changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count-baseline", type=Path, help="compare a labelled count with a build that decodes every row")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        answers = fixture(path)
        if args.count_baseline:
            compare_counts(path, args.count_baseline)
            raise SystemExit
        print(f"SQLite {sqlite3.sqlite_version} • 1,000,000 rows • {path.stat().st_size:,} bytes")
        print("Operation      Results  Table pages   Rows decoded")
        for case, rows in zip(CASES, answers):
            pages = measure(path, case, rows)
            if case[0] == "Batch":
                db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
                try:
                    expected = [list(row) for row in db.execute(JSON_BATCH, (JSON_IDS,))]
                finally:
                    db.close()
                if measure(path, ("JSON batch", JSON_BATCH), expected, "text:" + JSON_IDS) != pages:
                    raise ValueError("repeating the same 32 probes changed the page count")
