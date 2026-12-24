"""Compare covering seeks and table lookups with a forced RattleSQL table scan of the same file."""
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import tempfile

from matrix import BINARY, arguments

ROWS = 131_072
CASES = [
    ("Hit", "category, id", "= 42"),
    ("Open", "category, id", "> 1021"),
    ("Nulls", "id", "IS NULL"),
    ("Miss", "category, id", "= 2048"),
    ("Range", "category, id", "BETWEEN 17 AND 23"),
    ("Count", "count(*)", "BETWEEN 17 AND 23"),
]


def fixture(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""
            PRAGMA page_size=4096;
            CREATE TABLE events(id INTEGER PRIMARY KEY, category INTEGER, payload BLOB);
            WITH RECURSIVE n(i) AS (
                VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i < {ROWS}
            )
            INSERT INTO events
            SELECT i, CASE WHEN i%29 != 0 THEN (i*37)%1024 END, zeroblob(80) FROM n;
            CREATE INDEX by_category ON events(category);
        """)
        return [(name, f"SELECT {cols} FROM events", f"WHERE category {condition}",
                 sorted(db.execute(f"SELECT {cols} FROM events NOT INDEXED WHERE category {condition}")))
                for name, cols, condition in CASES]


def measure(path, sql, expected, root, ordered=False, table=None, params=()):
    proc = subprocess.run([BINARY, path, "--stats", sql, *arguments(params)], text=True, capture_output=True,
                          check=True, timeout=30)
    actual = [tuple(json.loads(line)) for line in proc.stdout.splitlines()]
    if not ordered:
        actual.sort()
    if actual != expected or any(list(map(type, a)) != list(map(type, e)) for a, e in zip(actual, expected)):
        raise ValueError(f"result mismatch for {sql}")
    schema, *trees = proc.stderr.splitlines()
    stats = [{k: int(v) for k, v in (field.split("=") for field in tree.split())} for tree in trees]
    roots = [root] if table is None else [root, table]
    if not schema.startswith("root=1 ") or [s["root"] for s in stats] != roots:
        raise ValueError(f"unexpected access path for {sql}: {trees}")
    work = [(s["pages_visited"], s["records_decoded"]) for s in stats]
    return work[0] if table is None else work


GROUP_ROWS = 1_000_000
GROUP_PAGES = [
    ("Ascending", "ticket", "SELECT ticket,count(*) AS n FROM events GROUP BY ticket "
                            "ORDER BY ticket LIMIT ? OFFSET ?", [5, GROUP_ROWS - 5]),
    ("Descending", "ticket", "SELECT ticket,count(*) AS n FROM events GROUP BY ticket "
                             "HAVING n>=? ORDER BY ticket DESC LIMIT ? OFFSET ?", [1, 5, GROUP_ROWS - 5]),
    # Exclude 370 tickets at each end, then skip all but the last five.
    ("Ticket slice", "ticket", "SELECT ticket FROM events GROUP BY ticket "
                               "HAVING count(*) FILTER (WHERE id>?) IN (?,?) "
                               "AND min(id) FILTER (WHERE id>?) IS ? ORDER BY ticket DESC LIMIT ? OFFSET ?",
     [370, None, 1, GROUP_ROWS - 370, None, 5, GROUP_ROWS - 745]),
    ("Ticket pairs", "ticket", "SELECT ticket FROM events GROUP BY ticket "
                               "HAVING count(*) FILTER (WHERE id>?)>count(*) FILTER (WHERE id<=?) "
                               "ORDER BY ticket DESC LIMIT ? OFFSET ?", [370, 370, 5, GROUP_ROWS - 375]),
    # Keep IDs 371..999995 and 999998..1000000. The last page spans the gap.
    ("Ticket choices", "ticket", "SELECT ticket FROM events GROUP BY ticket "
                                 "HAVING min(id) FILTER (WHERE id>?)<=? AND count(ticket)>0 "
                                 "OR count(*) FILTER (WHERE id<=?)=0 ORDER BY ticket DESC LIMIT ? OFFSET ?",
     [370, GROUP_ROWS - 5, GROUP_ROWS - 3, 5, GROUP_ROWS - 377]),
    # Move the non-NULL test outside the OR. The last ticket now disappears.
    ("Ticket groups", "ticket", "SELECT ticket FROM events GROUP BY ticket "
                                "HAVING (min(id) FILTER (WHERE id>?)<=? OR count(*) FILTER (WHERE id<=?)=0) "
                                "AND count(ticket)>0 ORDER BY ticket DESC LIMIT ? OFFSET ?",
     [370, GROUP_ROWS - 5, GROUP_ROWS - 3, 5, GROUP_ROWS - 378]),
    # NULL AND TRUE stays unknown under NOT. The first 370 IDs must still be absent.
    ("Ticket NOT", "ticket", "SELECT ticket FROM events GROUP BY ticket "
                             "HAVING NOT (min(id) FILTER (WHERE id>?)>? AND count(*) FILTER (WHERE id<=?)>0) "
                             "ORDER BY ticket DESC LIMIT ? OFFSET ?",
     [370, GROUP_ROWS - 5, GROUP_ROWS - 3, 5, GROUP_ROWS - 377]),
    ("Text codes", "code", "SELECT code FROM events GROUP BY code HAVING code NOT IN (?,?) OR code IS NULL "
                           "ORDER BY code DESC LIMIT ? OFFSET ?", ["T000003", "T000005", 5, GROUP_ROWS - 7]),
    ("Hidden code", "code", "SELECT min(id) FROM events GROUP BY code HAVING code LIKE ? OR code IS NULL "
                            "ORDER BY code DESC LIMIT ? OFFSET ?", ["t00000_", 5, 4]),
    ("Code flags", "events", "SELECT code BETWEEN ? AND ? AS inside,code>? AS later,count(*) FROM events "
                             "GROUP BY 1,2 ORDER BY 1,2 LIMIT ? OFFSET ?", ["T000004", "T999996", "T000004", 5, 0]),
    ("Code range", "code", "SELECT code FROM events GROUP BY code HAVING code NOT BETWEEN ? AND ? "
                           "OR code IS NULL ORDER BY code DESC LIMIT ? OFFSET ?", ["T000004", "T999996", 5, 2]),
    ("Ticket key", "ticket", "SELECT ticket FROM events GROUP BY ticket HAVING ticket>count(*) OR ticket IS NULL "
                             "ORDER BY ticket DESC LIMIT ? OFFSET ?", [5, GROUP_ROWS - 6]),
    ("Hidden ticket", "ticket", "SELECT min(id) FROM events GROUP BY ticket "
                                "HAVING ticket NOT BETWEEN ? AND ? OR ticket IS NULL "
                                "ORDER BY ticket DESC LIMIT ? OFFSET ?", [3, 6, 5, GROUP_ROWS - 9]),
    ("Last events", "category", "SELECT category,count(*) FILTER (WHERE id>?) AS hits FROM events "
                                "GROUP BY category HAVING hits ORDER BY category LIMIT ? OFFSET ?",
     [GROUP_ROWS - 5, 5, 0]),
    ("Missing events", "category", "SELECT category FROM events GROUP BY category "
                                   "HAVING min(id) FILTER (WHERE id>?) IS NOT TRUE "
                                   "AND NOT count(*) FILTER (WHERE id>?) ORDER BY category LIMIT ? OFFSET ?",
     [GROUP_ROWS - 5, GROUP_ROWS - 5, 5, 570]),
    ("Count pairs", "category", "SELECT category,count(*) FILTER (WHERE id<=?) AS early,"
                                "count(*) FILTER (WHERE id>?) AS late FROM events GROUP BY category "
                                "HAVING late>early ORDER BY late DESC,category LIMIT ? OFFSET ?", [499990, 499990, 5, 0]),
    ("Ranked", "batch", "SELECT batch,count(*) AS n FROM events GROUP BY batch "
                        "HAVING n>=? ORDER BY n DESC,batch DESC LIMIT ? OFFSET ?", [10, 5, 2]),
]


def code_extrema(trees):
    root, pages, entries = trees["code"]
    # The NULL is outside the interval. The empty string is its first key.
    source = " FROM events INDEXED BY by_code WHERE code<=?"
    yield ("Code bounds", "SELECT count(*),min(code),max(code)" + source,
           ["T999999"], (root, pages, entries - 1), (999999, "", "T999999"))
    yield ("Code filters", "SELECT id,count(*) FILTER (WHERE id>?),max(code) FILTER (WHERE id>?)" + source,
           [999900, 999900, "T999999"], (root, pages, entries - 1), (999901, 99, "T000099"))
    yield ("Code endpoint", "SELECT id,max(code)" + source,
           ["T999999"], (root, 3, 1), (1, "T999999"))


def distinct_counts(trees):
    """One result even on empty input. A NULL key still has a rowid."""
    yield from code_extrema(trees)
    for key, distinct, missing in (("ticket", GROUP_ROWS - 1, 1), ("category", 1024, GROUP_ROWS // 29)):
        sql = f"SELECT count(DISTINCT {key}),count({key}),count(*) FROM events"
        yield f"Distinct {key}", sql, [], trees[key], (distinct, GROUP_ROWS - missing, GROUP_ROWS)
    yield ("Batch bounds", "SELECT count(*),min(batch),max(batch) FROM events INDEXED BY by_batch "
           "WHERE batch>=?", [1], trees["batch"], (GROUP_ROWS, 1, 99994))
    yield ("Batch winner", "SELECT id,count(batch),max(batch) FROM events INDEXED BY by_batch "
           "WHERE batch BETWEEN ? AND ?", [1, 99994], trees["batch"], (999903, GROUP_ROWS, 99994))
    yield ("Batch filters", "SELECT count(*) FILTER (WHERE id>?),min(batch) FILTER (WHERE id>=?),"
           "max(batch) FILTER (WHERE id<=?),max(batch) FILTER (WHERE id>?) "
           "FROM events INDEXED BY by_batch WHERE batch>=?",
           [999903, 999905, 999900, GROUP_ROWS, 1], trees["batch"], (97, 99991, 99990, None))
    yield ("Later winner", "SELECT id,count(batch) FILTER (WHERE batch=?),max(batch) FILTER (WHERE id>?) "
           "FROM events INDEXED BY by_batch WHERE batch>=?",
           [99994, 999903, 1], trees["batch"], (999907, 25, 99994))
    yield ("Category bounds", "SELECT count(*),min(category),max(category) FROM events INDEXED BY by_category "
           "WHERE category BETWEEN ? AND ?", [256, 383], (trees["category"][0], 328, 120743), (120743, 256, 383))
    yield ("Code totals", "SELECT count(DISTINCT code),sum(code BETWEEN ? AND ?),"
           "sum(code NOT BETWEEN ? AND ?),count(code>?) FROM events",
           ["T000004", "T999996", "T000004", "T999996", "T000004"], trees["code"],
           (999999, 999993, 6, 999999))
    yield ("Distinct range", "SELECT count(DISTINCT category) FILTER (WHERE id<=?),"
           "count(DISTINCT category) FILTER (WHERE id>?),count(*) FROM events WHERE category BETWEEN ? AND ?",
           [370, 370, 256, 383], (trees["category"][0], 328, 120743), (111, 128, 120743))
    yield ("Event share", "SELECT count(DISTINCT category),sum(id>?),avg(id>?),avg(DISTINCT id>?) FROM events",
           [990000] * 3, trees["category"], (1024, 10000, 0.01, 0.5))
    yield ("Range share", "SELECT sum(id>?),avg(id>?),count(DISTINCT id>?) FROM events WHERE category BETWEEN ? AND ?",
           [370, 370, 370, 256, 383], (trees["category"][0], 328, 120743), (120632, 120632/120743, 2))
    yield ("ID range", "SELECT count(DISTINCT category),min(id),max(id) FROM events WHERE category BETWEEN ? AND ?",
           [256, 383], (trees["category"][0], 328, 120743), (128, 256, 999807))
    yield ("Event bounds", "SELECT count(*),min(id),max(id) FROM events WHERE category BETWEEN ? AND ?",
           [256, 383], (trees["category"][0], 328, 120743), (120743, 256, 999807))
    yield ("Filtered IDs", "SELECT count(DISTINCT category),min(id),max(id),min(id) FILTER (WHERE category IS NULL),"
           "max(id) FILTER (WHERE category IS NULL) FROM events", [], trees["category"],
           (1024, 1, GROUP_ROWS, 29, 999978))
    yield ("All IDs", "SELECT count(DISTINCT id),count(DISTINCT category),"
           "count(DISTINCT id) FILTER (WHERE category IS NULL) FROM events",
           [], trees["category"], (GROUP_ROWS, 1024, GROUP_ROWS // 29))
    yield ("Distinct IDs", "SELECT count(DISTINCT category),count(DISTINCT id) FROM events "
           "WHERE category BETWEEN ? AND ?", [256, 383], (trees["category"][0], 328, 120743), (128, 120743))
    yield ("Later IDs", "SELECT count(DISTINCT id) FILTER (WHERE id>?),count(DISTINCT id) FROM events "
           "WHERE category BETWEEN ? AND ?", [370, 256, 383], (trees["category"][0], 328, 120743), (120632, 120743))


CODE_BOUNDS = ["T444440", "T444449"]


def code_pages(trees):
    """Five-row text pages shared by the full suite and make text-seeks."""
    yield ("Code seek", "SELECT code,count(*) FROM events WHERE code BETWEEN ? AND ? "
           "GROUP BY code ORDER BY code DESC LIMIT ? OFFSET ?", [*CODE_BOUNDS, 5, 5],
           (trees["code"][0], 3, 10))
    for label, where, params in (("Code prefix", "code>=? AND code<?", ["T44444", "T44445"]),
                                 ("Code reverse", "code<=? AND code>?", ["T444449", "T444439"])):
        yield (label, f"SELECT code,count(*) FROM events WHERE {where} "
               "GROUP BY code ORDER BY code DESC LIMIT ? OFFSET ?", [*params, 5, 5],
               (trees["code"][0], 3, 10))
    # The first of 100,000 codes in descending order has ID 500001.
    # Reject it before skipping the next four qualifying entries.
    yield ("Code skip", "SELECT code,id FROM events WHERE code>=? AND code<? AND id!=? "
           "ORDER BY code DESC,id DESC LIMIT ? OFFSET ?", ["T4", "T5", 500001, 5, 4],
           (trees["code"][0], 3, 10))
    # The smallest code is empty. Excluding T000010 moves that empty
    # string onto the requested page. NULL must never take its place.
    for op, decoded in (("<", 9), ("<=", 10)):
        yield (f"Code {op}", f"SELECT code,count(*) FROM events WHERE code {op} ? "
               "GROUP BY code ORDER BY code DESC LIMIT ? OFFSET ?", ["T000010", 5, 4],
               (trees["code"][0], 3, decoded))


def group_pages(trees):
    """Five-row results over a whole tree, a code interval or 128 categories."""
    for label, key, sql, params in GROUP_PAGES:
        yield label, sql, params, trees[key]
    yield from code_pages(trees)
    yield ("Group keys", "SELECT category,count(DISTINCT category),count(DISTINCT id),"
           "count(DISTINCT category) FILTER (WHERE id<=?) FROM events "
           "GROUP BY category ORDER BY category LIMIT ? OFFSET ?", [370, 5, 0], trees["category"])
    for order in ("ASC", "DESC"):
        sql = ("SELECT category,count(*) AS n,count(category) FROM events "
               "WHERE category BETWEEN ? AND ? GROUP BY category HAVING n>=? "
               f"ORDER BY category {order} LIMIT ? OFFSET ?")
        yield f"Range {order}", sql, [256, 383, 944, 5, 2], (trees["category"][0], 328, 120743)
    yield ("Rowids", "SELECT category,count(id) AS n,min(id),max(id) FROM events "
           "WHERE category BETWEEN ? AND ? GROUP BY category HAVING n>=? "
           "ORDER BY category DESC LIMIT ? OFFSET ?",
           [256, 383, 944, 5, 2], (trees["category"][0], 328, 120743))
    yield ("Unique IDs", "SELECT category,count(DISTINCT id),count(DISTINCT id) FILTER (WHERE id<=?) "
           "FROM events WHERE category BETWEEN ? AND ? GROUP BY category HAVING count(DISTINCT rowid)>=? "
           "ORDER BY category DESC LIMIT ? OFFSET ?",
           [370, 256, 383, 944, 5, 2], (trees["category"][0], 328, 120743))
    yield ("Count range", "SELECT category,count(DISTINCT id) AS n FROM events "
           "WHERE category BETWEEN ? AND ? GROUP BY category HAVING n BETWEEN ? AND ? "
           "AND n NOT BETWEEN NULL AND ? ORDER BY category DESC LIMIT ? OFFSET ?",
           [256, 383, 943, 944, 943, 5, 2], (trees["category"][0], 328, 120743))
    yield ("Count picks", "SELECT category,count(*) AS n FROM events GROUP BY category "
           "HAVING n IN (?,?,?,?) ORDER BY category LIMIT ? OFFSET ?",
           [None, 34482, 943, 943, 5, 0], trees["category"])
    yield ("Missing IDs", "SELECT category,min(id) FILTER (WHERE id<=?) AS early FROM events "
           "GROUP BY category HAVING early IS ? ORDER BY category LIMIT ? OFFSET ?",
           [370, None, 5, 0], trees["category"])
    yield ("Hidden counts", "SELECT category FROM events GROUP BY category "
           "HAVING count(*) FILTER (WHERE id<=?)>0 AND count(*) FILTER (WHERE id>?)>0 "
           "ORDER BY count(*) FILTER (WHERE id>?) DESC,category LIMIT ? OFFSET ?",
           [370, 370, 370, 5, 0], trees["category"])
    # The cutoff splits the returned page. Two groups have no early IDs.
    yield ("Filtered", "SELECT category,count(*) AS n,count(*) FILTER (WHERE id<=?),"
           "count(id) FILTER (WHERE id>?),max(id) FILTER (WHERE id<=?) FROM events "
           "WHERE category BETWEEN ? AND ? GROUP BY category HAVING n>=? "
           "ORDER BY category DESC LIMIT ? OFFSET ?",
           [370, 370, 370, 256, 383, 944, 5, 2], (trees["category"][0], 328, 120743))
    yield ("Comparisons", "SELECT category,sum(id<=?),count(id<=?),sum(id<=?) FILTER (WHERE id<=?),"
           "avg(id<=?),total(id<=?) FILTER (WHERE id<=?),count(DISTINCT id<=?),avg(DISTINCT id<=?) "
           "FROM events WHERE category BETWEEN ? AND ? GROUP BY category HAVING count(*)>=? "
           "ORDER BY category DESC LIMIT ? OFFSET ?",
           [*([370] * 9), 256, 383, 944, 5, 2], (trees["category"][0], 328, 120743))
    yield ("Where", "SELECT category,count(*) AS n,min(id),max(id) FROM events "
           "WHERE category BETWEEN ? AND ? AND id<=? GROUP BY category ORDER BY category DESC LIMIT ? OFFSET ?",
           [256, 383, 370, 5, 2], (trees["category"][0], 328, 120743))
    # Window order and output order disagree. A five-row page needs all
    # 39 surviving groups, with the running total computed before OFFSET.
    yield ("Window", "SELECT category,count(*) AS n,lag(count(*)) OVER w AS prev,"
           "sum(count(*)) OVER w AS running,count(*) OVER () AS total "
           "FROM events WHERE category BETWEEN ? AND ? GROUP BY category HAVING n>=? "
           "WINDOW w AS (ORDER BY category) ORDER BY category DESC LIMIT ? OFFSET ?",
           [256, 383, 944, 5, 2], (trees["category"][0], 328, 120743))


def group_fixture(path):
    """Duplicate runs, distinct tickets and four large batches at the end of the index."""
    total = GROUP_ROWS
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""
            PRAGMA page_size=4096;
            CREATE TABLE events(id INTEGER PRIMARY KEY, category INTEGER, ticket INTEGER, batch INTEGER, code TEXT);
            WITH RECURSIVE sequence(i) AS (
                VALUES(1) UNION ALL SELECT i+1 FROM sequence WHERE i < {total}
            )
            INSERT INTO events SELECT i, CASE WHEN i%29<>0 THEN i%1024 END,
                                      CASE WHEN i<{total} THEN {total}-i END,
                                      CASE WHEN i<=999900 THEN 1+(i-1)%99990 ELSE 99991+i%4 END,
                                      CASE WHEN i={total} THEN NULL WHEN i={total}-1 THEN ''
                                           ELSE printf('T%06d',{total}-i) END FROM sequence;
            CREATE INDEX by_category ON events(category);
            CREATE INDEX by_ticket ON events(ticket);
            CREATE INDEX by_batch ON events(batch);
            CREATE INDEX by_code ON events(code);
        """)
        trees = {}
        for key in ("ticket", "batch", "category", "code", "events"):
            name = (key if key == "events" else "by_" + key,)
            root, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name=?", name).fetchone()
            # Table interiors contain separators. An index interior holds actual keys.
            pages, entries = db.execute("SELECT count(*),sum(ncell) FILTER (WHERE ? OR pagetype='leaf') "
                                        "FROM dbstat WHERE name=?", (key != "events", *name)).fetchone()
            if entries != total:
                raise ValueError(f"missing {key} entries")
            trees[key] = (root, pages, entries)
        return trees


def grouped_counts(path):
    """Count interior entries too, including duplicates in a single large NULL group."""
    total = GROUP_ROWS
    trees = group_fixture(path)
    select = "SELECT category,count(*) AS n,count(category) FROM events {} GROUP BY category "
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        interval = "SELECT code,id FROM events {} WHERE code BETWEEN ? AND ? ORDER BY code"
        answer = list(db.execute(interval.format("NOT INDEXED"), CODE_BOUNDS))
        if len(answer) != 10 or [answer[0][0], answer[-1][0]] != CODE_BOUNDS:
            raise ValueError("code interval must include both endpoints")
        for hint in ("NOT INDEXED", "INDEXED BY by_code", ""):
            tree = trees["events"] if hint == "NOT INDEXED" else (trees["code"][0], 3, 10)
            visits = measure(path, interval.format(hint), answer, tree[0], ordered=True, params=CODE_BOUNDS)
            if visits != tree[1:]:
                raise ValueError(f"unexpected code interval plan: {hint} {visits}")
            print(f"Ten codes {hint or 'automatic'}: {visits[0]:,} pages, {visits[1]:,} entries")
        count = "SELECT count(*) FROM events WHERE code BETWEEN ? AND ?"
        visits = measure(path, count, [(len(answer),)], trees["code"][0], ordered=True, params=CODE_BOUNDS)
        if visits != (3, 0):
            raise ValueError(f"unexpected count visits for ten codes: {visits}")
        print(f"Ten codes count: {visits[0]} pages, {visits[1]} entries decoded")
        for label, sql, params, tree, expected in distinct_counts(trees):
            # The first tied winner in these ascending ranges also has
            # the smallest rowid, so a table scan is an independent oracle.
            scan = sql.replace(" INDEXED BY by_batch", "").replace(" INDEXED BY by_category", "")
            scan = scan.replace(" INDEXED BY by_code", "").replace("FROM events", "FROM events NOT INDEXED")
            answer = list(db.execute(scan, params))
            visits = measure(path, sql, answer, tree[0], ordered=True, params=params)
            if answer != [expected] or visits != tree[1:]:
                raise ValueError(f"unexpected {label} summary: {answer}, {visits}")
            print(f"{label}: {answer[0]} on {visits[0]:,} pages, {visits[1]:,} entries")
        for label, sql, params, tree in group_pages(trees):
            answer = list(db.execute(sql, params))
            visits = measure(path, sql, answer, tree[0], ordered=True, params=params)
            if len(answer) != 5 or visits != tree[1:]:
                raise ValueError(f"unexpected {label} page: {visits}")
            if label == "Code skip":
                if answer != [(f"T{total-i}", i) for i in range(500006, 500011)]:
                    raise ValueError(f"excluded ID changed the page offset: {answer}")
                scan = sql.replace("FROM events", "FROM events NOT INDEXED")
                full = measure(path, scan, answer, trees["events"][0], ordered=True, params=params)
                if full != trees["events"][1:]:
                    raise ValueError(f"unexpected code table scan: {full}")
            if label in ("Code <", "Code <="):
                first = 5 if label == "Code <" else 6
                if answer != [(f"T{i:06d}" if i > 1 else "", 1) for i in range(first, first-5, -1)]:
                    raise ValueError(f"upper endpoint shifted the wrong page: {answer}")
            if label == "Group keys" and answer != [
                    (None, 0, 34482, 0), (0, 1, 943, 0), (1, 1, 943, 1), (2, 1, 943, 1), (3, 1, 943, 1)]:
                raise ValueError(f"distinct key counts lost a NULL or a filtered group: {answer}")
            if label == "Count picks" and answer != [(None, 34482), (0, 943), (1, 943), (2, 943), (3, 943)]:
                raise ValueError(f"NULL list item hid a match or a duplicate repeated one: {answer}")
            if label == "Ticket groups" and answer != [(7,), (6,), (5,), (2,), (1,)]:
                raise ValueError(f"grouped OR did not exclude the NULL ticket before OFFSET: {answer}")
            if label in ("Ticket choices", "Ticket NOT") and answer != [(6,), (5,), (2,), (1,), (None,)]:
                raise ValueError(f"disjoint ticket ranges lost the gap or NULL group: {answer}")
            if label == "Ticket pairs" and answer != [(4,), (3,), (2,), (1,), (None,)]:
                raise ValueError(f"filtered counts lost the NULL ticket after OFFSET: {answer}")
            if label == "Text codes" and answer != [("T000006",), ("T000004",), ("T000002",), ("",), (None,)]:
                raise ValueError(f"the last page must distinguish empty and missing codes: {answer}")
            if label == "Hidden code" and answer != [(999995,), (999996,), (999997,), (999998,), (1000000,)]:
                raise ValueError(f"the hidden LIKE test must exclude the empty code: {answer}")
            if label == "Code flags" and answer != [
                    (None, None, 1), (0, 0, 3), (0, 1, 3), (1, 0, 1), (1, 1, 999992)]:
                raise ValueError(f"text flags lost NULL, the lower endpoint or the six misses: {answer}")
            if label == "Code range" and answer != [("T999997",), ("T000003",), ("T000002",), ("",), (None,)]:
                raise ValueError(f"exclusion lost an endpoint, the empty string or NULL: {answer}")
            if label == "Ticket key" and answer != [(5,), (4,), (3,), (2,), (None,)]:
                raise ValueError(f"the grouped key must exclude ticket 1 and keep NULL: {answer}")
            if label == "Hidden ticket" and answer != [(999992,), (999993,), (999998,), (999999,), (1000000,)]:
                raise ValueError(f"the hidden key must exclude tickets 3 through 6: {answer}")
            if label == "Last events" and answer != [(i, 1) for i in range(572, 577)]:
                raise ValueError(f"a nonzero count must keep each of the last five categories: {answer}")
            if label == "Missing events" and answer != [(569,), (570,), (571,), (577,), (578,)]:
                raise ValueError(f"empty minima and zero counts must agree on missing categories: {answer}")
            if label == "Count pairs" and answer != [(i, 471, 473) for i in (284, 286, 295, 304, 313)]:
                raise ValueError(f"filtered counts lost the late majority or tie order: {answer}")
            if label == "Ticket slice" and answer != [(374,), (373,), (372,), (371,), (370,)]:
                raise ValueError(f"filtered tickets lost a boundary before the deep offset: {answer}")
            if label == "Ranked" and answer != [(99992, 25), (99991, 25), (99990, 10), (99989, 10), (99988, 10)]:
                raise ValueError(f"late winners changed: {answer}")
            if label == "Window" and answer[0] != (373, 944, 944, 34928, 39):
                raise ValueError(f"window did not see the surviving groups: {answer}")
            if label == "Where" and answer != [(i, 1, i, i) for i in range(368, 363, -1)]:
                raise ValueError(f"WHERE counted an empty group toward OFFSET: {answer}")
            if label == "Comparisons" and answer != [
                    (373, 0, 944, None, 0.0, 0.0, 1, 0.0), (371, 0, 944, None, 0.0, 0.0, 1, 0.0),
                    *((i, 1, 944, 1, 1 / 944, 1.0, 2, 0.5) for i in (366, 364, 362))]:
                raise ValueError(f"comparison lost a false or NULL input: {answer}")
            if label == "Filtered" and (answer[:3] != [(373, 944, 0, 944, None), (371, 944, 0, 944, None),
                                                        (366, 944, 1, 943, 366)]
                                        or any(n != early + late for _, n, early, late, _ in answer)):
                raise ValueError(f"filtered counts lost a group or an entry: {answer}")
            print(f"{label} at offset {params[-1]:,}: {answer} on {visits[0]:,} pages, {visits[1]:,} entries")
        root, pages, entries = trees["category"]
        interior, = db.execute("SELECT sum(ncell) FROM dbstat WHERE name='by_category' AND pagetype='internal'").fetchone()
        rows = list(db.execute(select.format("NOT INDEXED") + "ORDER BY category"))
        interval = [row for row in rows if row[0] is not None and 256 <= row[0] <= 383]
        for direction in ("ASC", "DESC"):
            query = select.format("WHERE category BETWEEN 256 AND 383") + f"ORDER BY category {direction}"
            target = interval if direction == "ASC" else interval[::-1]
            work = measure(path, query, target, root, ordered=True)
            if len(target) != 128 or work != (328, sum(n for _, n, _ in interval)):
                raise ValueError(f"incomplete category interval: {work}")
        page = "HAVING count(*)>=944 ORDER BY category DESC LIMIT 5 OFFSET 30"
        expected = list(db.execute(select.format("NOT INDEXED") + page))
    if entries != total or not interior or len(rows) != 1025 or rows[0] != (None, total//29, 0):
        raise ValueError("changed grouped count fixture")
    if sum(n for _, n, _ in rows) != total or len(expected) != 5:
        raise ValueError("incomplete grouped count")
    for hint, suffix, answer in (("", "ORDER BY category", rows), ("INDEXED BY by_category", page, expected)):
        work = measure(path, select.format(hint) + suffix, answer, root, ordered=True)
        if work != (pages, total):
            raise ValueError(f"expected one complete index pass, got {work}")
    table, table_pages, _ = trees["events"]
    for suffix, answer in (("ORDER BY category", rows), (page, expected)):
        work = measure(path, select.format("NOT INDEXED") + suffix, answer, table, ordered=True)
        if work != (table_pages, total):
            raise ValueError(f"expected one complete table pass, got {work}")
    # A million distinct keys still exceed the table grouping budget even with LIMIT.
    tickets = "SELECT ticket,count(*) FROM events NOT INDEXED GROUP BY ticket ORDER BY ticket LIMIT 5"
    scan = subprocess.run([BINARY, path, tickets], capture_output=True, text=True, timeout=30)
    if scan.returncode != 1 or scan.stdout or "sort row or field limit" not in scan.stderr:
        raise ValueError("table scan must enforce the distinct key limit")
    print(f"Grouped {total:,} entries ({interior:,} interior) into {len(rows):,} counts "
          f"on {pages:,} index pages or {table_pages:,} table pages. Each query made one pass.")


def descending_membership(path):
    """Count priorities with jobs. Both sides of the semi-join have a narrow DESC index."""
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE priorities(id INTEGER PRIMARY KEY, rank INTEGER, label TEXT);
            CREATE TABLE jobs(id INTEGER PRIMARY KEY, priority INTEGER, title TEXT);
            WITH RECURSIVE n(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM n WHERE i<4095)
            INSERT INTO priorities SELECT i,CASE WHEN i%13<>0 THEN i%4 END, printf('%080d',i) FROM n;
            WITH RECURSIVE n(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM n WHERE i<65535)
            INSERT INTO jobs SELECT i,CASE WHEN i%8<>0 THEN i%4096 END,printf('%080d',i) FROM n;
        """)
        # SQLite may still use the DESC index for NOT IN with a NOT INDEXED
        # hint. Capture the reference before the index exists.
        member = "SELECT count(*) FROM priorities p {0} WHERE p.id {1}IN (SELECT priority FROM jobs {2})"
        baseline = {neg: db.execute(member.format("", neg, "")).fetchall() for neg in ("", "NOT ")}
        db.executescript("""
            CREATE INDEX ranks ON priorities(rank DESC);
            CREATE INDEX queue ON jobs(priority DESC);
        """)
        roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        pages = dict(db.execute("SELECT name,count(*) FROM dbstat GROUP BY name"))
        query = ("SELECT count(*) FROM priorities p {} WHERE {}EXISTS "
                 "(SELECT 1 FROM jobs j {} WHERE j.priority=p.id)")
        answers = []
        for neg, reference in baseline.items():
            answers.append((neg + "EXISTS", query, neg, db.execute(query.format("", neg, "")).fetchall()))
            indexed = db.execute(member.format("", neg, "")).fetchall()
            if indexed != reference:
                if not neg:
                    raise ValueError(f"unexpected SQLite IN difference: {indexed} vs {reference}")
                print(f"SQLite NOT IN with NULL: DESC {indexed}, unindexed {reference}. Using unindexed reference.")
            answers.append((neg + "IN", member, neg, reference))
        present = member[:-1] + " WHERE priority IS NOT NULL)"
        missing = db.execute(present.format("", "NOT ", "")).fetchall()
        if missing != [(512,)]:
            raise ValueError(f"unexpected missing priorities: {missing}")
        answers.append(("NOT IN excluding NULL", present, "NOT ", missing))
    for label, query, neg, answer in answers:
        for left, right, outer, inner in (
                ("NOT INDEXED", "NOT INDEXED", "priorities", "jobs"),
                ("NOT INDEXED", "INDEXED BY queue", "priorities", "queue"),
                ("INDEXED BY ranks", "NOT INDEXED", "ranks", "jobs"),
                ("INDEXED BY ranks", "INDEXED BY queue", "ranks", "queue"),
                ("", "", "ranks", "queue")):
            sql = query.format(left, neg, right)
            work = measure(path, sql, answer, roots[inner], table=roots[outer])
            if work != [(pages[inner], 65536), (pages[outer], 4096)]:
                raise ValueError(f"expected one pass per input for {sql}, got {work}")
            print(f"{label}: {answer[0][0]:,} priorities, {inner} + {outer}: {sum(p for p, _ in work):,} pages")


def descending_pages(path):
    """Add a competing DESC index only after measuring the original million-row fixture."""
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE INDEX newest ON events(category DESC)")
        roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        summary = "SELECT count(DISTINCT category),count(category),count(*),min(id),max(id) FROM events {}"
        expected = db.execute(summary.format("NOT INDEXED")).fetchall()
        pages, = db.execute("SELECT count(*) FROM dbstat WHERE name='newest'").fetchone()
        cases = []
        for order in ("category DESC,id", "category,id DESC"):
            sql = ("SELECT category,id FROM events {} WHERE category BETWEEN 400 AND 410 "
                   f"ORDER BY {order} LIMIT 20 OFFSET 940")
            cases.append((order, sql, db.execute(sql.format("NOT INDEXED")).fetchall()))
    for order, sql, answer in cases:
        if len(answer) != 20 or answer[0][0] == answer[-1][0]:
            raise ValueError("expected a page crossing a category boundary")
        scan = measure(path, sql.format("NOT INDEXED"), answer, roots["events"], ordered=True)
        auto = measure(path, sql.format(""), answer, roots["newest"], ordered=True)
        forced = measure(path, sql.format("INDEXED BY newest"), answer, roots["newest"], ordered=True)
        if scan[1] != GROUP_ROWS or auto != forced or auto[1] != 960 or auto[0] >= scan[0]:
            raise ValueError(f"unexpected DESC seek work: {scan}, {auto}, {forced}")
        print(f"{order}: scan {scan} vs DESC index {auto} (pages, decoded)")

    work = measure(path, summary.format("INDEXED BY newest"), expected, roots["newest"], ordered=True)
    if work != (pages, GROUP_ROWS):
        raise ValueError(f"expected one DESC pass over {pages} pages, got {work}")
    print(f"DESC summary: {expected[0]} on {pages:,} index pages")


def lookups(path, roots):
    select = "SELECT id, payload FROM events"
    for clause, skipped in (("= 42 ORDER BY id", 0), ("= 2048 ORDER BY id", 0),
                            ("= 42 ORDER BY id DESC LIMIT 5 OFFSET 90", 90),
                            ("IS NULL ORDER BY id DESC LIMIT 5 OFFSET 4000", 4000),
                            ("IS NOT DISTINCT FROM NULL ORDER BY id", 0),
                            ("IN (99,42,99,NULL,17) ORDER BY category,id", 0),
                            ("IN (99,42,17) ORDER BY category DESC,id DESC LIMIT 5 OFFSET 150", 150)):
        where = f"WHERE category {clause}"
        with closing(sqlite3.connect(path)) as db:
            rows = [(i, {"hex": b.hex()}) for i, b in db.execute(f"{select} NOT INDEXED {where}")]
        table, index = roots["events"], roots["by_category"]
        scan = measure(path, f"{select} NOT INDEXED {where}", rows, table, ordered=True)
        auto = measure(path, f"{select} {where}", rows, index, ordered=True, table=table)
        forced = measure(path, f"{select} INDEXED BY by_category {where}", rows, index, ordered=True, table=table)
        (ip, ir), (tp, tr) = auto
        # NULLs are spread over nearly every table leaf. Fetching all
        # payloads can visit more pages than a scan even with fewer decodes.
        all_nulls = clause == "IS NOT DISTINCT FROM NULL ORDER BY id"
        if (auto != forced or (not all_nulls and ip + tp >= scan[0]) or tr != len(rows)
                or ir != len(rows) + skipped or (all_nulls and tr != ROWS // 29)):
            raise ValueError(f"unexpected work for {where}: {scan}, {auto}, {forced}")
        if not rows and tp:
            raise ValueError("miss must not open the table")
        print(f"{clause}: scan {scan}, index {(ip, ir)}, table {(tp, tr)}")


def sorted_lookup(path, roots):
    """Every match can still enter the page. Never skip OFFSET index hits before sorting."""
    table, index = roots["events"], roots["by_category"]
    query = "SELECT id FROM events {} WHERE category=42 ORDER BY payload,id DESC LIMIT 5 OFFSET 90"
    with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
        rows = list(db.execute(query.format("NOT INDEXED")))
        hits = db.execute("SELECT count(*) FROM events WHERE category=42").fetchone()[0]
    scan = measure(path, query.format("NOT INDEXED"), rows, table, ordered=True)
    auto = measure(path, query.format(""), rows, index, ordered=True, table=table)
    forced = measure(path, query.format("INDEXED BY by_category"), rows, index, ordered=True, table=table)
    (ip, ir), (tp, tr) = auto
    if len(rows) != 5 or auto != forced or ip + tp >= scan[0] or ir != hits or tr != hits or scan[1] != ROWS:
        raise ValueError(f"unexpected sorted lookup: {scan}, {auto}, {forced}")
    print(f"Sorted page: scan {scan}, index {(ip, ir)}, table {(tp, tr)}, result {rows}")


def residuals(path, roots):
    """Every index hit needs a table check, even if no row passes."""
    table, index = roots["events"], roots["by_category"]
    with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
        ids = [r[0] for r in db.execute("SELECT id FROM events WHERE category=42 ORDER BY id DESC")]
        # The first pass of the membership test occurs at candidate 3.
        # OFFSET 7 and LIMIT 5 must examine 36 candidates, including rejects.
        keep = ",".join(map(str, ids[2::3]))
        for fields, extra, visits in (
            ("count(*)", "length(payload)<>80", len(ids)),
            ("count(*)", "(length(payload)<>80 OR id<0)", len(ids)),
            ("id", f"(id IN ({keep}) OR category=35) ORDER BY id DESC LIMIT 5 OFFSET 7", 36),
            ("id", f"id IN ({keep}) ORDER BY id DESC LIMIT 5 OFFSET 7", 36),
        ):
            select = f"SELECT {fields} FROM events"
            where = f"WHERE category=42 AND {extra}"
            rows = list(db.execute(f"{select} NOT INDEXED {where}"))
            scan = measure(path, f"{select} NOT INDEXED {where}", rows, table, ordered=True)
            auto = measure(path, f"{select} {where}", rows, index, ordered=True, table=table)
            forced = measure(path, f"{select} INDEXED BY by_category {where}", rows, index, ordered=True, table=table)
            (ip, ir), (tp, tr) = auto
            if auto != forced or ip + tp >= scan[0] or ir != visits or tr != visits:
                raise ValueError(f"unexpected residual work for {where}: {scan}, {auto}, {forced}")
            print(f"Filtered {fields}: scan {scan}, index {(ip, ir)}, table {(tp, tr)}, result {rows}")


def rowid_filters(path, root):
    # Seek the required interval even when either OR branch, or neither,
    # can be true. A root OR and a negated range still need both ends.
    with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
        for predicate, candidates in (
            ("id=88888 AND (id=1 OR category IS NOT NULL)", 1),
            ("id IS 88888 AND (id=1 OR category IS NOT NULL)", 1),
            ("NOT (id IS 88888) AND (id=1 OR category IS NULL)", ROWS),
            ("id=88888 AND (id=1 OR id=2)", 1),
            ("(category IS NULL OR id=88887) AND id BETWEEN 88880.5 AND 88890.5", 10),
            ("id>88880 AND NOT (id=88889 OR category=0) AND id<=88890", 10),
            ("id>88880 AND (id=1 OR id=2) AND id<88880", 0),
            ("(id=1 AND category=0) OR id=131072", ROWS),
            ("NOT (id>1 AND id<131072)", ROWS),
        ):
            sql = f"SELECT id FROM events NOT INDEXED WHERE {predicate} ORDER BY id DESC"
            rows = list(db.execute(sql))
            pages, decoded = measure(path, sql, rows, root, ordered=True)
            if decoded != candidates or (candidates <= 10 and pages > 4):
                raise ValueError(f"unexpected rowid scan for {sql}: {pages}, {decoded}")
            print(f"{predicate}: {pages} pages, {decoded} decoded, {len(rows)} matches")


def typed(row):
    return [(dict, {"hex": x.hex()}) if isinstance(x, bytes) else (type(x), x) for x in row]


def check_orders(folder):
    """An open range or a list can reach TEXT, even on a mixed-type index."""
    values = [None, -2, -1.5, 0, 1, 1.0, "", "A", "a", "Z", "b", "b ", "b!", "b\t",
              "A\0x", "a\0y", "a\0zz", "É", "é", b"a", b"A"]
    cases = 0
    for declared in ("BINARY", "NOCASE", "RTRIM"):
        path = folder / f"orders-{declared}.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript(f"PRAGMA page_size=512; CREATE TABLE t(id INTEGER PRIMARY KEY,k COLLATE {declared});"
                             "CREATE INDEX ix ON t(k COLLATE BINARY);")
            db.executemany("INSERT INTO t VALUES(?,?)", enumerate(values * 9, -90))
            db.commit()
        with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
            predicates = ["", "WHERE k IS NOT NULL", "WHERE k>=0"]
            if declared == "BINARY":
                predicates.append("WHERE k IN ('A','a','Z','b ','b!',NULL)")
            for where in predicates:
                for key in ("k", "2 COLLATE BINARY", "k COLLATE NOCASE", "k COLLATE RTRIM"):
                    for direction in ("ASC", "DESC", "ASC NULLS LAST", "DESC NULLS FIRST"):
                        tie = direction.split()[0]
                        for tail in ("", " LIMIT 1", " LIMIT 17 OFFSET 30", " LIMIT 5 OFFSET 120"):
                            sql = f"SELECT id,k FROM t {where} ORDER BY {key} {direction},id {tie}{tail}"
                            expected = [typed(row) for row in db.execute(sql)]
                            result = subprocess.check_output([BINARY, path, sql], text=True, timeout=10)
                            if [typed(json.loads(r)) for r in result.splitlines()] != expected:
                                raise ValueError(f"{declared} column, BINARY index mismatch for {sql}")
                            cases += 1
    print(f"Matched {cases} orders over mixed storage classes with a BINARY index.")


def check_lists(folder):
    """Compare ordered rows and storage classes across key types and B-tree heights."""
    rng = random.Random(5101)
    ids = [-(2**63), *range(-193, 204), 2**63 - 1]
    values = [None, -(2**63), -1, 0, 1, 2, 42, 2**53, 2**53 + 1, 2**63 - 1, "", "2", "雪", b"2", b"\xff", b""]

    def literal(value):
        if value is None:
            return "NULL"
        if isinstance(value, bytes):
            return "x'" + value.hex() + "'"
        if isinstance(value, str):
            return "'" + value.replace("'", "''") + "'"
        return str(value)

    for size in (512, 4096, 65536):
        path = folder / f"lists-{size}.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript(f"PRAGMA page_size={size}; CREATE TABLE t(id INTEGER PRIMARY KEY,k,v TEXT);"
                             "CREATE INDEX ix ON t(k);")
            db.executemany("INSERT INTO t VALUES(?,?,?)",
                           [(i, rng.choice(values + [1.25, 3.5, 2.0]), f"r{i}") for i in ids])
            db.commit()
        with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
            for i in range(300):
                rowid = i % 4 == 0
                hint = "INDEXED BY ix" if not rowid and i % 2 == 0 else ""
                key = "id" if rowid else "k"
                keys = rng.choices(ids + [None] if rowid else values, k=rng.choice([0, 1, 3, 8, 64]))
                fields = rng.choice(["id,k,v", "count(*)", "k,id", "v"])
                direction = rng.choice(["ASC", "DESC"])
                order = f"id {direction}" if rowid else f"k {direction},id {direction}"
                sql = (f"SELECT {fields} FROM t {hint} WHERE {key} IN ({','.join(map(literal, keys))}) "
                       f"ORDER BY {order} LIMIT {rng.choice([0,1,5,80,9999])} OFFSET {rng.choice([0,0,1,7,90,1000])}")
                expected = [typed(r) for r in db.execute(sql)]
                result = subprocess.check_output([BINARY, path, sql], text=True, timeout=10)
                actual = [typed(json.loads(r)) for r in result.splitlines()]
                if actual != expected:
                    raise ValueError(f"IN mismatch on {size}-byte pages for {sql}")
            equalities = ["=" + literal(v) for v in (1, 2, 42, 2**53 + 1, "2", b"2", b"\xff", b"")]
            for test in equalities + [" IS NULL", " IS 2", " IS '2'", " IS NOT DISTINCT FROM x'32'"]:
                for extra in ("v GLOB 'r-1*'", "id<>0", "v IS NULL", "length(v)>3", "k IN (1,2,NULL)",
                              "(id=2 OR id<0)", "NOT (id>0 OR v IS NULL)", "(v IS NULL OR k=42 OR id=0)",
                              "((id<10 AND id>=0) OR (id<0 AND k IN (1,2,NULL)))", "NOT (v IS NULL AND k=2)"):
                    for fields, order in (("id,k,v", "ORDER BY id DESC LIMIT 7 OFFSET 1"),
                                          ("k,id", "ORDER BY k,id"), ("count(*)", "")):
                        sql = f"SELECT {fields} FROM t {{}} WHERE {extra} AND k{test} {order}"
                        expected = [typed(r) for r in db.execute(sql.format("NOT INDEXED"))]
                        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                            result = subprocess.check_output([BINARY, path, sql.format(hint)], text=True, timeout=10)
                            if [typed(json.loads(r)) for r in result.splitlines()] != expected:
                                raise ValueError(f"residual mismatch on {size}-byte pages for {sql.format(hint)}")
    print("Matched 1,080 conjunctions with automatic, forced index and forced scan plans.")
    print("Matched 900 ordered IN queries on 512, 4096 and 65536 byte pages.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "events.db"
        cases = fixture(path)
        offset = "SELECT id FROM events ORDER BY id LIMIT 20 OFFSET 120000"
        after = "SELECT id FROM events WHERE id > 120000 ORDER BY id LIMIT 20"
        with closing(sqlite3.connect(path)) as db:
            page = db.execute(offset).fetchall()
            if page != db.execute(after).fetchall() or len(page) != 20:
                raise ValueError("pagination fixture changed")
            roots = dict(db.execute("SELECT name, rootpage FROM sqlite_schema"))
        print(f"SQLite {sqlite3.sqlite_version} • {ROWS:,} rows • {path.stat().st_size:,} file bytes")
        print("Operation    Matches   Scan pages  Index pages   Scan decodes  Index decodes")
        for name, select, where, answer in cases:
            scan = measure(path, f"{select} NOT INDEXED {where}", answer, roots["events"])
            seek = measure(path, f"{select} INDEXED BY by_category {where}", answer, roots["by_category"])
            auto = measure(path, f"{select} {where}", answer, roots["by_category"])
            count = name == "Count"
            if scan[1] != ROWS or seek[1] != (0 if count else len(answer)) or seek[0] >= scan[0] or auto != seek:
                raise ValueError(f"{name} unexpected work: {scan}, {seek}, {auto}")
            matches = answer[0][0] if count else len(answer)
            print(f"{name:10} {matches:>9,} {scan[0]:>12,} {seek[0]:>12,} {scan[1]:>14,} {seek[1]:>14,}")
        print("Non-covering lookups (pages, records decoded)")
        lookups(path, roots)
        sorted_lookup(path, roots)
        residuals(path, roots)
        # Repeat on the same disposable rows with only a descending index.
        with closing(sqlite3.connect(path)) as db:
            db.executescript("DROP INDEX by_category; CREATE INDEX by_category ON events(category DESC);")
            roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        print("Descending category index")
        sorted_lookup(path, roots)
        residuals(path, roots)
        rowid_filters(path, roots["events"])
        print("Same 20 rows starting at id 120001")
        skip = measure(path, offset, page, roots["events"], ordered=True)
        keyset = measure(path, after, page, roots["events"], ordered=True)
        if keyset[0] >= skip[0] or keyset[1] != len(page):
            raise ValueError(f"keyset failed to skip earlier leaves: {keyset} vs {skip}")
        for name, (pages, decoded) in (("OFFSET", skip), ("Keyset", keyset)):
            print(f"{name:10} {pages:>6,} table pages {decoded:>9,} records decoded")
        check_lists(Path(temp))
        check_orders(Path(temp))
        grouped_counts(Path(temp) / "groups.db")
        descending_membership(Path(temp) / "jobs.db")
        descending_pages(Path(temp) / "groups.db")
