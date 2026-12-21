"""Compare window partitions, peers, final ordering and slices on a closed SQLite snapshot."""
from contextlib import closing
from itertools import product
from pathlib import Path
import random
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from corpus import fingerprint
from dialect import compare
from matrix import BINARY


def create(path):
    rng = random.Random(719)
    # INTEGER 1 and REAL 1.0 tie. TEXT '1' and BLOB x'31' are two other partitions.
    keys = [None, 1.0, 1, 0, 'xy', 'abc', '1', b'abc', b'1']
    scores = [None, 0, -2, 5.5, 5, -3]
    names = ['e', 'A', '🌿', None, 'A\x00x']
    with closing(sqlite3.connect(path)) as db:
        db.executescript("PRAGMA page_size=512; CREATE TABLE t(id INTEGER PRIMARY KEY,a,b REAL,c TEXT);"
                         "CREATE INDEX idx ON t(a)")
        db.executemany("INSERT INTO t VALUES(?,?,?,?)",
                       [(n, rng.choice(keys), rng.choice(scores), rng.choice(names)) for n in range(-75, 76)])
        for seed in (776, 5983):
            # No competing index. These tests deliberately check the
            # order SQLite chooses within ties on this physical scan.
            db.execute(f"CREATE TABLE ties{seed}(id INTEGER PRIMARY KEY,a,b,c)")
            db.executemany(f"INSERT INTO ties{seed} VALUES(?,?,?,?)", tied_rows(random.Random(seed)))
        db.execute("CREATE TABLE stream(i INTEGER PRIMARY KEY,k,v,r REAL)")
        samples = [None, 0, 7, -3, 0.125, -0.5, 1e16, -1e16, 2**43 + 1, -2**44]
        db.executemany("INSERT INTO stream VALUES(?,?,?,?)",
                       [(i, rng.randrange(4), rng.choice(samples), rng.choice(samples)) for i in range(99)])
        # Equal numeric keys can have different types. Just outside the
        # exact binary64 integer range two distinct integers can round alike.
        rng = random.Random(433)
        numbers = [-(2**63), -2.0**63, -2**53 - 1, -2.0**53, -1, 0, 0.0, 0.5, 1, 1.0,
                   2**53, 2.0**53, 2**53 + 1, 2**63 - 1, 2.0**63]
        values = numbers + [None, None, b'', b'\xff', 'a\x00b', 'a', 'π', '1', b'1']
        db.execute("CREATE TABLE extremes(i INTEGER PRIMARY KEY,k,v,r REAL)")
        db.executemany("INSERT INTO extremes VALUES(?,?,?,?)",
                       [(i, i % 3, rng.choice(values), rng.choice(numbers)) for i in range(180)])
        db.execute("CREATE TABLE collated(id INTEGER PRIMARY KEY,x,y TEXT)")
        labels = ["A", "a", "A ", "a  ", "a\t", "A\0e", "a\0x", "a\0bc", "", "  ",
                  None, "É", "é", "雪", "🌿", "a\u00a0", "1", "z", "Z", "a\0"]
        mixed = labels + [None, 1, 1.0, -1, b"a", b"A", b"A ", b"\xff"]
        db.executemany("INSERT INTO collated VALUES(?,?,?)",
                       [(i, value, labels[(7*i) % len(labels)]) for i, value in enumerate(mixed * 3)])
        db.execute("CREATE TABLE declared(id INTEGER PRIMARY KEY,x COLLATE NOCASE,y TEXT COLLATE RTRIM)")
        db.execute("INSERT INTO declared SELECT * FROM collated")
        db.commit()


def tied_rows(rng):
    return [(i, rng.randrange(4), rng.randrange(4), rng.randrange(4)) for i in range(20)]


def interleaved(seed, distinct=False):
    rng = random.Random(seed)
    tied_rows(rng)  # Continue the stream after the fixture rows.

    def call(key):
        function = rng.choice(["rank()", "row_number()", "dense_rank()", "ntile(2)",
                               "cume_dist()", "percent_rank()", "sum(id)", "count(*)"])
        frame = rng.choice(["", "", "", " ROWS UNBOUNDED PRECEDING",
                            " GROUPS UNBOUNDED PRECEDING", " RANGE UNBOUNDED PRECEDING"])
        return f"{function} OVER (ORDER BY {key}{frame})"

    for _ in range(1536):
        keys = rng.choice(["aba", "abca", "abcb", "abac", "ab", "abbcaa", "abaac", "aabbc"])
        calls = ",".join(call(k) for k in keys)
        if distinct:
            order = rng.choice(["2", "3", "3 DESC,2", "2 DESC,3"])
        elif seed == 776:
            order = rng.choice(["", "id", call("a"), call("b") + ",id"])
        else:
            order = rng.choice(["2", "3", "2,3", "3,2 DESC", "2,4" if len(keys) > 2 else "3",
                                call("a"), call("a") + "," + call("b")])
        suffix = " ORDER BY " + order if order else ""
        prefix = "SELECT DISTINCT" if distinct else "SELECT"
        yield f"{prefix} id,{calls} FROM ties{seed}{suffix}"


def queries():
    yield from interleaved(776)
    yield from interleaved(5983)
    yield from interleaved(5983, distinct=True)

    for function, partition, key, where, output in product(
        ["row_number()", "count(*)", "count(b)", "sum(id)", "avg(b)", "total(b)", "min(a)", "max(c)"],
        ["", "PARTITION BY a", "PARTITION BY b", "PARTITION BY c"],
        ["", "a", "c DESC", "b DESC NULLS FIRST", "b NULLS LAST,c DESC", "a,b"],
        ["", "WHERE id BETWEEN -43 AND 60", "WHERE a=1", "WHERE a='abc'"],
        ["v,id", "c DESC,v DESC,id", "2,id", "id DESC"],
    ):
        if function == "row_number()":
            if not key:
                continue
            key += ",id"  # Make numbering deterministic. Keep peer ties for aggregates.
        order = f"ORDER BY {key}" if key else ""
        yield (f"SELECT id,{function} OVER ({partition} {order}) AS v,b FROM t {where} "
               f"ORDER BY {output} LIMIT 19 OFFSET 2")

    # Mixed calls share one ordering. Include NULLs, tied ranks, hidden
    # aggregate inputs and a final order that can reverse the window.
    for functions, partition, key, where, output in product(
        [("rank()", "dense_rank()", "count(*)"), ("min(c)", "max(a)", "count(b)"),
         ("avg(b)", "total(b)", "sum(id)"), ("row_number()", "sum(b)", "max(id)")],
        ["", "PARTITION BY a", "PARTITION BY a,c", "PARTITION BY c,b"],
        ["a", "c DESC", "b DESC NULLS FIRST", "b NULLS LAST,c DESC"],
        ["", "WHERE id BETWEEN -43 AND 60", "WHERE a=1", "WHERE a='abc'"],
        ["v2,v0,id", "v1 DESC,id DESC"],
    ):
        if "row_number()" in functions:
            key += ",id"
        spec = f"OVER ({partition} ORDER BY {key})"
        items = ",".join(f"{func} {spec} AS v{i}" for i, func in enumerate(functions))
        yield f"SELECT id,{items} FROM t {where} ORDER BY {output} LIMIT 19 OFFSET 2"
        named = ",".join(f"{func} OVER w AS v{i}" for i, func in enumerate(functions))
        yield (f"SELECT id,{named} FROM t {where} WINDOW w AS ({partition} ORDER BY {key}) "
               f"ORDER BY {output} LIMIT 19 OFFSET 2")

    # The inner page, then the filter, then the window, then the outer
    # page. The four stages see different row counts on this snapshot.
    for inner, where, partition, key in product(
        ["id", "a,id", "c DESC,id", "b DESC NULLS FIRST,id"],
        ["", "WHERE i>=0", "WHERE i BETWEEN -32 AND 32", "WHERE i<50"],
        ["", "PARTITION BY x", "PARTITION BY y", "PARTITION BY x,z"],
        ["i", "x,i DESC", "z DESC,i DESC", "y NULLS LAST,i"],
    ):
        yield (f"WITH clip(i,x,y,z) AS (SELECT id,a,b,c FROM t ORDER BY {inner} LIMIT 70 OFFSET 7) "
               f"SELECT i,row_number() OVER w AS pos,max(y) OVER w AS hi,sum(i) OVER w AS total "
               f"FROM clip {where} WINDOW w AS ({partition} ORDER BY {key}) "
               "ORDER BY pos DESC,i LIMIT 11 OFFSET 2")

    # A hidden window orders individual rows. DISTINCT sees only the
    # projected cells, after accumulation but before pagination.
    for function, partition, key, where in product(
        ["rank()", "count(*)", "sum(id)", "max(a)"],
        ["", "PARTITION BY a", "PARTITION BY b", "PARTITION BY a,c"],
        ["a", "c DESC", "b DESC NULLS FIRST", "b NULLS LAST,c DESC"],
        ["", "WHERE id BETWEEN -43 AND 60", "WHERE a=1", "WHERE a='abc'"],
    ):
        spec = f"WINDOW w AS ({partition} ORDER BY {key})"
        yield (f"SELECT c,id FROM t {where} {spec} ORDER BY {function} OVER w DESC NULLS FIRST,id "
               "LIMIT 19 OFFSET 2")
        yield (f"SELECT DISTINCT c,{function} OVER w AS v FROM t {where} {spec} "
               "ORDER BY v DESC,c LIMIT 19 OFFSET 2")

    # Each aggregate has its own frame. Keep the input to ROWS
    # deterministic, but leave ties in RANGE and GROUPS.
    for function, unit, partition, key, where in product(
        ["count(b)", "sum(id)", "max(a)", "min(c)"],
        ["ROWS", "RANGE", "GROUPS"],
        ["", "PARTITION BY a", "PARTITION BY c", "PARTITION BY c,b"],
        ["a", "b DESC NULLS FIRST", "c DESC", "c,b NULLS LAST"],
        ["", "WHERE id BETWEEN -43 AND 60", "WHERE a=1", "WHERE a='abc'"],
    ):
        if unit == "ROWS":
            key += ",id"
        spec = f"{partition} ORDER BY {key} {unit}"
        yield (f"SELECT id,{function} OVER ({spec} UNBOUNDED PRECEDING) AS v,"
               f"sum(id) OVER ({spec} BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS s,"
               f"count(*) OVER ({spec} BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS n "
               f"FROM t {where} ORDER BY n,v DESC,id LIMIT 19 OFFSET 2")

    # Relative ranks share exact peer boundaries. Add an explicit tie
    # breaker only for buckets, which may split a peer group.
    for partition, key, where in product(
        ["", "PARTITION BY a", "PARTITION BY b", "PARTITION BY a,c"],
        ["a", "c DESC", "b DESC NULLS FIRST", "b NULLS LAST,c DESC"],
        ["", "WHERE id BETWEEN -43 AND 60", "WHERE a=1", "WHERE a='abc'"],
    ):
        spec = f"{partition} ORDER BY {key}"
        yield (f"SELECT id,rank() OVER w,percent_rank() OVER w AS p,cume_dist() OVER w AS d "
               f"FROM t {where} WINDOW w AS ({spec}) ORDER BY p,d DESC,id")
        for buckets in (1, 2, 3, 4, 7, 31, 151, 2**63 - 1):
            yield (f"SELECT id,ntile({buckets}) OVER w AS tile,percent_rank() OVER w,cume_dist() OVER w "
                   f"FROM t {where} WINDOW w AS ({spec},id) ORDER BY tile DESC,id")

    # Different windows share rows and retain their output positions.
    # Reuse the first window after the second and order by a third one.
    for partition, first, second, where, output in product(
        ["", "PARTITION BY a", "PARTITION BY b", "PARTITION BY a,c"],
        ["a", "c DESC", "b DESC NULLS FIRST", "b NULLS LAST,c DESC"],
        ["id", "a,id DESC", "c,id", "b DESC,id"],
        ["", "WHERE id BETWEEN -43 AND 60", "WHERE a=1", "WHERE a='abc'"],
        ["r,p DESC,id", "sum(id) OVER (PARTITION BY c) DESC,id"],
    ):
        yield (f"SELECT id,rank() OVER w AS r,row_number() OVER z AS p,count(*) OVER w AS n,"
               f"max(c) OVER (),ntile(4) OVER z FROM t {where} "
               f"WINDOW w AS ({partition} ORDER BY {first}), z AS (ORDER BY {second}) "
               f"ORDER BY {output} LIMIT 19 OFFSET 2")

    # Offset and default come from the current row. Vary the source
    # storage class and both directions, even when a peer group is split.
    for source, offset, partition, key, where in product(
        ["a", "b", "c", "id"],
        ["1", "0", "2", "-1", "-3", "id", "NULL", "9223372036854775807"],
        ["", "PARTITION BY a", "PARTITION BY b,c"],
        ["id", "a,id DESC", "c DESC,id", "b NULLS LAST,id"],
        ["", "WHERE id BETWEEN -43 AND 60"],
    ):
        yield (f"SELECT id,lag({source},{offset},c) OVER w,lead({source},{offset},a) OVER w "
               f"FROM t {where} WINDOW w AS ({partition} ORDER BY {key} ROWS UNBOUNDED PRECEDING) "
               "ORDER BY id")

    # The default frame includes peers. A unique key makes first and
    # last deterministic for each ROWS frame. Compare mixed storage classes.
    for source, ordinal, partition, key, unit, stop in product(
        ["a", "b", "c", "id"],
        ["1", "2", "' 3e0 '", "9223372036854775807"],
        ["", "PARTITION BY a", "PARTITION BY b,c"],
        ["id", "a,id DESC", "c DESC,id", "b NULLS LAST,id"],
        ["ROWS", "GROUPS", "RANGE"],
        ["CURRENT ROW", "UNBOUNDED FOLLOWING"],
    ):
        yield (f"SELECT id,first_value({source}) OVER w,last_value({source}) OVER w,"
               f"nth_value({source},{ordinal}) OVER w AS chosen FROM t "
               f"WINDOW w AS ({partition} ORDER BY {key} {unit} BETWEEN UNBOUNDED PRECEDING AND {stop}) "
               "ORDER BY chosen,id LIMIT 15 OFFSET 2")

    # Slide both edges in partition order. COUNT(x) drops NULLs, while
    # COUNT(*) includes them and NTH_VALUE counts through them.
    # Compare the storage class of tied extrema as the older one expires.
    for source, bounds, partition, key, where in product(
        ["a", "b", "c", "id"],
        ["CURRENT ROW", "2 PRECEDING", "BETWEEN 4 PRECEDING AND 1 PRECEDING",
         "BETWEEN 1 PRECEDING AND 3 PRECEDING", "BETWEEN 1 PRECEDING AND 2 FOLLOWING",
         "BETWEEN CURRENT ROW AND 3 FOLLOWING", "BETWEEN 1 FOLLOWING AND 2 FOLLOWING",
         "BETWEEN 3 FOLLOWING AND 2 FOLLOWING", "BETWEEN 3 FOLLOWING AND UNBOUNDED FOLLOWING",
         "BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING", "BETWEEN UNBOUNDED PRECEDING AND 1 FOLLOWING",
         "BETWEEN 9223372036854775807 PRECEDING AND 9223372036854775807 FOLLOWING"],
        ["", "PARTITION BY a", "PARTITION BY b,c"],
        ["id", "a,id DESC", "c DESC,id", "b NULLS LAST,id"],
        ["", "WHERE id BETWEEN -43 AND 60"],
    ):
        yield (f"SELECT id,count(*) OVER w,count({source}) OVER w AS n,first_value({source}) OVER w,"
               f"last_value({source}) OVER w,nth_value({source},2) OVER w,"
               f"min({source}) OVER w,max({source}) OVER w FROM t {where} "
               f"WINDOW w AS ({partition} ORDER BY {key} ROWS {bounds}) ORDER BY n DESC,id")


    # Try every legal pair of bound categories. Reversed offsets in
    # the same category are legal and produce an empty frame.
    bounds = [["UNBOUNDED PRECEDING"], ["2 PRECEDING", "1 PRECEDING", "0 PRECEDING"],
              ["CURRENT ROW"], ["0 FOLLOWING", "1 FOLLOWING", "2 FOLLOWING"], ["UNBOUNDED FOLLOWING"]]
    for start, lower in enumerate(bounds[:-1]):
        for upper in bounds[max(1, start):]:
            for lo, hi, key, part in product(
                lower, upper, ["i", "v,i", "r DESC,i", "k,i DESC"], ["", "PARTITION BY k", "PARTITION BY r"],
            ):
                yield (f"SELECT i,min(v) OVER w,max(v) OVER w,min(r) OVER w,max(r) OVER w FROM extremes "
                       f"WINDOW w AS ({part} ORDER BY {key} ROWS BETWEEN {lo} AND {hi}) ORDER BY i")

    # Promotion, cancellation and a NULL leaving the frame all depend on
    # visit order. Verify every result, even a following frame at the end.
    for value, bounds, partition, key, where in product(
        ["i", "k", "v", "r"],
        ["CURRENT ROW", "3 PRECEDING", "BETWEEN 4 PRECEDING AND 1 PRECEDING",
         "BETWEEN 1 PRECEDING AND 2 PRECEDING", "BETWEEN 1 PRECEDING AND 2 FOLLOWING",
         "BETWEEN CURRENT ROW AND 2 FOLLOWING", "BETWEEN 2 FOLLOWING AND 2 FOLLOWING",
         "BETWEEN 2 FOLLOWING AND 4 FOLLOWING", "BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING",
         "BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING"],
        ["", "PARTITION BY k", "PARTITION BY v", "PARTITION BY r,k"],
        ["i", "v,i DESC", "r DESC,i", "k NULLS LAST,i DESC"],
        ["", "WHERE i BETWEEN 19 AND 47"],
    ):
        yield (f"SELECT i,count({value}) OVER w,sum({value}) OVER w AS s,avg({value}) OVER w,"
               f"total({value}) OVER w FROM stream {where} WINDOW w AS ({partition} ORDER BY {key} "
               f"ROWS {bounds}) ORDER BY s DESC,i")

    # Filter groups before windows. Compare hidden and projected
    # aggregates, with a complete group key to break ties for LAG.
    for group, measure, where, threshold in product(
        ["a", "b", "c", "a,b"],
        ["count(*)", "count(b)", "avg(b)", "sum(id)", "min(c)", "max(a)"],
        ["", "WHERE id BETWEEN -43 AND 60", "WHERE a=1", "WHERE id>75"],
        [0, 1, 5],
    ):
        source = f"FROM t {where} GROUP BY {group} HAVING count(*)>{threshold}"
        yield (f"SELECT {group},{measure} AS m,lag({measure},1,-9) OVER (ORDER BY {group}) AS prev,"
               f"rank() OVER (ORDER BY {measure} DESC) AS r,count(*) OVER () AS n {source} "
               f"ORDER BY r,{group} LIMIT 11 OFFSET 1")
        yield (f"SELECT {group},first_value({measure}) OVER w,nth_value(count(*),2) OVER w "
               f"{source} WINDOW w AS (PARTITION BY count(b) ORDER BY {group} ROWS 2 PRECEDING) "
               f"ORDER BY sum(id) DESC,{group}")
        yield (f"SELECT {group} {source} ORDER BY dense_rank() OVER (ORDER BY {measure} DESC),{group}")
        yield (f"SELECT DISTINCT count(*) AS n,sum(count(*)) OVER (PARTITION BY {measure}) AS s "
               f"{source} ORDER BY n,s")

    yield from scalar_windows()
    yield from modified_aggregates()
    yield from predicate_arguments()
    yield from window_arithmetic()
    yield from window_pairs()
    yield from collations()
    yield from inherited()
    yield from frame_offsets()
    yield from neighbor_expressions()
    yield from window_cases()
    yield from frame_expressions()
    yield from window_functions()


def window_functions():
    # Inspect the selected cell before DISTINCT, ordering or slicing. Retain
    # empty frames and tied storage classes, and keep ROWS deterministic.
    for (op, value), call, partition, frame, order in product(
        [("typeof", "a"), ("typeof", "b"), ("length", "c"), ("length", "id"),
         ("upper", "c"), ("lower", "c"), ("round", "b"), ("time", "id"),
         ("quote", "a"), ("quote", "c"), ("hex", "a"), ("hex", "b")],
        ["first_value({})", "last_value({})", "nth_value({},2)", "lag({})", "lead({})"],
        ["", "PARTITION BY a "],
        ["", " ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING", " ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING"],
        ["DISTINCT", "alias", "repeat"],
    ):
        expr = f"{op}({call.format(value)} OVER w)"
        source = f"FROM t WINDOW w AS ({partition}ORDER BY c DESC,id{frame})"
        if order == "DISTINCT":
            yield f"SELECT DISTINCT {expr} AS v {source} ORDER BY v"
        else:
            key = "v" if order == "alias" else expr
            yield f"SELECT id,{expr} AS v {source} ORDER BY {key} DESC,id LIMIT 17 OFFSET 3"

    # Postfix NULL tests take precedence over an implicit result alias.
    for op, call, value, partition in product(
        ["ISNULL", "NOTNULL", "IS NULL", "IS NOT NULL", "NOT NULL"],
        ["lag({})", "lead({})", "nth_value({},2)", "max({})"],
        ["id", "a", "b", "c"],
        ["", "PARTITION BY a "],
    ):
        expr = f"{call.format(value)} OVER w {op}"
        yield (f"SELECT id,{expr} flag FROM t WINDOW w AS ({partition}ORDER BY id "
               "ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) ORDER BY flag DESC,id")


def scalar_windows():
    # Vary the input and the post-aggregation test independently. Empty input
    # produces one group. An excluded group leaves no window row at all.
    for table, measure, where, having, frame in product(
        ["t", "(SELECT id,a,b,c FROM t ORDER BY id LIMIT 60) q"],
        ["count(*)", "sum(id)", "min(c)", "avg(b)", "count(DISTINCT a)", "max(id)"],
        ["", "WHERE id<0", "WHERE id=1", "WHERE id>75"],
        ["", "HAVING count(*)=0", "HAVING count(*)>=40"],
        ["ROWS CURRENT ROW", "ROWS BETWEEN 1 PRECEDING AND 1 PRECEDING"],
    ):
        yield (f"SELECT row_number() OVER (),{measure} AS m,first_value({measure}) OVER w,"
               f"count(*) OVER w,lag(count(*),0,-1) OVER w FROM {table} {where} {having} "
               f"WINDOW w AS (PARTITION BY count(b) ORDER BY max(id) {frame}) ORDER BY m")


def modified_aggregates():
    # A neighboring window needs the original aggregate even when a visible
    # result on the same column has its own FILTER or arithmetic.
    for table, guard, raw, having, direction, edit in product(
        ["t", "(SELECT id,b,c FROM t ORDER BY id LIMIT 80) q"],
        ["id<0", "b>0", "b IS NULL", "id>75"],
        ["count(*)", "sum(id)", "count(b)", "sum(b)"],
        ["", "HAVING m>0", "HAVING count(*)>12"],
        ["ASC", "DESC"],
        ["", "+count(*)"],
    ):
        yield (f"SELECT c,rank() OVER (ORDER BY {raw} DESC,c),{raw} FILTER (WHERE {guard}){edit} AS m,"
               f"lag({raw}) OVER w,sum({raw}) OVER w FROM {table} GROUP BY c {having} "
               f"WINDOW w AS (ORDER BY c {direction}) ORDER BY m,c")


def window_cases():
    # An absent neighbor uses its own default. A target row whose CASE
    # returns NULL must keep NULL. Vary frame bounds independently.
    for call, guard, arms, partition, order, frame in product(
        ["lag({},1,7)", "lead({},2,8)", "first_value({})", "last_value({})", "nth_value({},2)"],
        ["b>0", "a IS NULL", "id<0 OR b=0", "c='A'"],
        ["a", "b ELSE -id", "id*2 ELSE b+1", "NULL ELSE c"],
        ["", "PARTITION BY a "], ["id", "b DESC,id"],
        ["", "ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING", "ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING"],
    ):
        expr = call.format(f"CASE WHEN {guard} THEN {arms} END")
        yield f"SELECT id,{expr} OVER w FROM t WINDOW w AS ({partition}ORDER BY {order} {frame}) ORDER BY id"


def neighbor_expressions():
    # A target can lie outside the ROWS frame. Offset and fallback use
    # the current row. A NULL at an existing target overrides the fallback.
    for source, partition, order, offset, (value, fallback) in product(
        ["t", "(SELECT id,a,b,c FROM t ORDER BY id DESC LIMIT 80) q"],
        ["", "PARTITION BY a", "PARTITION BY c", "PARTITION BY a,c"],
        ["id", "b DESC NULLS FIRST,id DESC"],
        ["id-1", "id%4", "2-id", "id/7", "b-b", "2*id", "id/0", "1+1"],
        [("b*2", "id+10"), ("id+b", "b-id"), ("5-b", "2*b"), ("a", "b/2"),
         ("c", "id%5"), ("b/2", "x'face'"), ("NULL", "id-1")],
    ):
        yield (f"SELECT id,lag({value},{offset},{fallback}) OVER w AS prev,"
               f"lead({value},{offset},{fallback}) OVER w AS next FROM {source} "
               f"WINDOW w AS ({partition} ORDER BY {order} ROWS CURRENT ROW) ORDER BY prev,next,id")


def frame_expressions():
    # The value may need two hidden fields from the chosen row.
    # The ordinal always comes from the current row, even on a moving frame.
    for source, partition, order, bounds, value, n in product(
        ["t", "(SELECT id,a,b,c FROM t ORDER BY id DESC LIMIT 80) q"],
        ["", "PARTITION BY a", "PARTITION BY c"],
        ["id", "b DESC NULLS FIRST,id DESC"],
        ["ROWS 3 PRECEDING", "ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING",
         "ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING", "RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"],
        ["b+id", "id-b", "b*2", "2/b", "id%7", "9223372036854775807+id", "NULL", "x'00ff'"],
        ["2", "id"],
    ):
        yield (f"SELECT id,first_value({value}) OVER w,last_value({value}) OVER w,"
               f"nth_value({value},{n}) OVER w AS choice FROM {source} WHERE id>0 "
               f"WINDOW w AS ({partition} ORDER BY {order} {bounds}) ORDER BY choice,id")


def frame_offsets():
    # Keep the reference widths small. Older SQLite builds can visit
    # every offset for a frame with two FOLLOWING bounds.
    for width, frame, keys in product(
        ["(1+1)", "1+2*2", "3/2", "(4.0/2)", "5-5", "2e0", "'  +02 '", "'0'", "1<<2"],
        ["{n} PRECEDING", "BETWEEN {n} PRECEDING AND 1 PRECEDING",
         "BETWEEN {n} PRECEDING AND {n} FOLLOWING", "BETWEEN CURRENT ROW AND {n} FOLLOWING",
         "BETWEEN 1 FOLLOWING AND {n} FOLLOWING", "BETWEEN {n} FOLLOWING AND UNBOUNDED FOLLOWING"],
        ["ORDER BY id", "ORDER BY id DESC", "PARTITION BY a ORDER BY id", "PARTITION BY c ORDER BY b,id"],
    ):
        yield (f"SELECT id,first_value(id) OVER w,last_value(id) OVER w,sum(id) OVER w,count(b) OVER w "
               f"FROM t WINDOW w AS ({keys} ROWS {frame.format(n=width)}) ORDER BY id")


def inherited():
    # Keep the same cells as collations(). Only the schema differs.
    modes = ["", " COLLATE BINARY", " COLLATE NOCASE", " COLLATE RTRIM"]
    for source, (part, key), partition, order, direction in product(
        ["declared", "(SELECT id,x,y FROM declared ORDER BY id DESC LIMIT 73) q"],
        [("x", "y"), ("y", "x"), ("x", "x"), ("y", "y")], modes, modes,
        ["ASC", "DESC NULLS FIRST"],
    ):
        yield (f"SELECT id,rank() OVER w,last_value(id) OVER w,count(*) OVER w,lag(x) OVER w "
               f"FROM {source} WINDOW w AS (PARTITION BY {part}{partition} ORDER BY {key}{order} "
               f"{direction}) ORDER BY id")
    for first, last, key, order in product(modes, modes, ["x", "y"], ["id", "v,id", "3,2 DESC,id"]):
        yield (f"SELECT id,row_number() OVER (ORDER BY {key}{first}) AS v,row_number() OVER (ORDER BY id DESC),"
               f"row_number() OVER (ORDER BY {key}{last}) FROM declared ORDER BY {order}")


def collations():
    # NOCASE stops at a shared NUL and breaks a tie by byte length.
    # RTRIM removes trailing ASCII spaces only. Neither affects BLOBs.
    modes = ["", " COLLATE BINARY", " COLLATE NOCASE", " COLLATE RTRIM"]
    for source, (part, key), partition, order, direction, frame in product(
        ["collated", "(SELECT id,x,y FROM collated ORDER BY id DESC LIMIT 73) q"],
        [("x", "y"), ("y", "x"), ("x", "x")], modes, modes,
        ["ASC", "DESC", "ASC NULLS LAST", "DESC NULLS FIRST"],
        ["", "ROWS 2 PRECEDING", "GROUPS UNBOUNDED PRECEDING"],
    ):
        yield (f"SELECT id,rank() OVER w,dense_rank() OVER w,count(*) OVER w,sum(id) OVER w,"
               f"lag(x) OVER w,lead(y) OVER w FROM {source} WINDOW w AS (PARTITION BY {part}{partition} "
               f"ORDER BY {key}{order} {direction} {frame}) ORDER BY id")
    # An intervening collation can change the traversal within peers.
    for a, b, c, order in product(modes, modes, modes, ["id", "v,id", "3,2 DESC,id"]):
        yield (f"SELECT id,row_number() OVER (ORDER BY x{a}) AS v,lag(id) OVER (ORDER BY x{b}),"
               f"rank() OVER (ORDER BY x{c}) FROM collated ORDER BY {order}")


def window_pairs():
    # Independent passes must address the same source row. The hidden
    # right result counts toward the field limit but has no SQL ordinal.
    for source, op, (left, right), other, order in product(
        ["t", "(SELECT id,a,b,c FROM t ORDER BY id LIMIT 80) q"],
        ["+", "-", "*", "/", "%", "&", "|", "<<", ">>"],
        [("lag(id,1,0)", "lead(id,1,0)"), ("lead(b)", "lag(id*2,id%3,5)"),
         ("max(id)", "min(b)"), ("sum(b>0)", "count(b) FILTER (WHERE id>0)"),
         ("first_value(id)", "last_value(b)"), ("row_number()", "rank()")],
        ["ORDER BY id", "PARTITION BY c ORDER BY id DESC ROWS 3 PRECEDING",
         "ORDER BY b,id ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING"],
        ["id", "v DESC,id"],
    ):
        yield (f"SELECT id,({left} OVER w) {op} ({right} OVER ({other})) AS v,row_number() OVER w "
               f"FROM {source} WINDOW w AS (ORDER BY id) ORDER BY {order}")
    for seed, left, right, order in product(
        [776, 5983], ["row_number() OVER (ORDER BY a)", "lag(id) OVER (ORDER BY a)"],
        ["row_number() OVER (ORDER BY a)", "lead(id) OVER (ORDER BY b)", "sum(id) OVER (ORDER BY c)"],
        ["id", "v,id", "2 DESC,3,id", "3,v,id", "{expr},id", "{left},id", "{right},id"],
    ):
        expr = f"{left} - {right}"
        yield (f"SELECT id,{expr} AS v,row_number() OVER (ORDER BY b) FROM ties{seed} "
               f"ORDER BY {order.format(expr=expr, left=left, right=right)}")


def window_arithmetic():
    # Arithmetic must use the REAL affinity of b even when stored as an
    # integer. In the first column it may be absent from all other inputs.
    for source, op, call, frame, order in product(
        ["t", "(SELECT id,b,c FROM t ORDER BY id LIMIT 80) q"],
        ["+", "-", "*", "/", "%", "&", "|", "<<", ">>"],
        ["max(id)", "count(*)", "sum(id<0)", "row_number()", "lag(id)"],
        ["ORDER BY id", "PARTITION BY c ORDER BY id DESC ROWS 3 PRECEDING",
         "ORDER BY id ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING"],
        ["id", "v DESC,id"],
    ):
        yield (f"SELECT id,(b {op} {call} OVER w) AS v,{call} OVER w {op} b FROM {source} "
               f"WINDOW w AS ({frame}) ORDER BY {order}")
    # Include aliases and repeated window calls among tied sort keys.
    for seed, op, other, order in product(
        [776, 5983], ["+", "-", "%", "*"], ["b", "2"],
        ["v,id", "2 DESC,3,id", "row_number() OVER (ORDER BY a),id", "{expr},id"],
    ):
        expr = f"row_number() OVER (ORDER BY a) {op} {other}"
        yield (f"SELECT id,{expr} AS v,row_number() OVER (ORDER BY b) FROM ties{seed} "
               f"ORDER BY {order.format(expr=expr)}")


def predicate_arguments():
    # A false predicate contributes zero to SUM and one to COUNT. A NULL
    # contributes to neither. Exercise both edges of the frame independently.
    for source, test, partition, frame, guard in product(
        ["t", "(SELECT id,a,b,c FROM t ORDER BY id LIMIT 80) q"],
        ["b BETWEEN -2 AND 5", "b NOT BETWEEN 0 AND 5.5", "b BETWEEN 5 AND -1",
         "b NOT BETWEEN NULL AND 0", "b BETWEEN -2 AND NULL", "b IS NULL",
         "a IN (0,1,NULL)", "c LIKE 'a%'", "b>=id", "b>0 OR (id<0 AND c IS NOT NULL)"],
        ["", "PARTITION BY c", "PARTITION BY a"],
        ["", "ORDER BY b", "ORDER BY b DESC GROUPS UNBOUNDED PRECEDING",
         "ORDER BY id ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING",
         "ORDER BY id DESC ROWS BETWEEN 2 PRECEDING AND 2 FOLLOWING",
         "ORDER BY id ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING"],
        ["", " FILTER (WHERE id<>0 AND b<5)"],
    ):
        yield (f"SELECT id,sum({test}){guard} OVER w,count({test}){guard} OVER w,"
               f"avg({test}){guard} OVER w,total({test}){guard} OVER w,"
               f"min({test}) OVER w,max({test}) OVER w FROM {source} "
               f"WINDOW w AS ({partition} {frame}) ORDER BY id")


def filtered():
    # Keep the same frame for all four aggregates. Each guard can
    # independently accept, skip or return NULL at either boundary.
    for part, order, where, guard in product(
        ["", "PARTITION BY a", "PARTITION BY c,b"],
        ["", "ORDER BY b", "ORDER BY a DESC GROUPS UNBOUNDED PRECEDING",
         "ORDER BY id ROWS UNBOUNDED PRECEDING", "ORDER BY id DESC ROWS 3 PRECEDING",
         "ORDER BY a,id ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING",
         "ORDER BY b,id ROWS BETWEEN 1 PRECEDING AND 3 FOLLOWING",
         "ORDER BY id ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING",
         "ORDER BY id ROWS BETWEEN 2 FOLLOWING AND UNBOUNDED FOLLOWING",
         "ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND 2 PRECEDING"],
        ["", "WHERE id BETWEEN -33 AND 45", "WHERE a=1"],
        ["id<>0", "b>=0", "c LIKE 'a%'", "a IS NULL OR id IN (-5,7,NULL)", "0"],
    ):
        # A reverse index scan visits tied 1 and 1.0 in the opposite
        # order. Pin that scan when testing which value MIN retains.
        scan = "NOT INDEXED" if order.startswith("ORDER BY a DESC") else ""
        common = (f"SELECT id,count(*) FILTER (WHERE {guard}) OVER w,"
                  f"sum(id) FILTER (WHERE b<5 AND id>0) OVER w,")
        tail = f" FROM t {scan} {where} WINDOW w AS ({part} {order}) ORDER BY id"
        sql = (f"min(a) FILTER (WHERE c IS NOT NULL) OVER w,"
               f"max(c) FILTER (WHERE NOT ({guard})) OVER w")
        case = (f"min(CASE WHEN c IS NOT NULL THEN a END) OVER w,"
                f"max(CASE WHEN NOT ({guard}) THEN c END) OVER w")
        yield common + sql + tail, common + case + tail


def main():
    with TemporaryDirectory(prefix="rattlesql-windows-") as temp:
        path = Path(temp) / "windows.db"
        create(path)
        before = fingerprint(path)
        count = 0
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for sql in queries():
                result = subprocess.run([BINARY, path, sql], text=True, capture_output=True, timeout=10)
                if compare(result, db.execute(sql).fetchall(), sql) != "match":
                    raise ValueError(f"{sql} · {result.stderr or 'different order'}")
                count += 1
            # SQLite 3.45.1 and 3.46.1 ignore FILTER on moving extrema.
            # CASE feeds NULL to MIN/MAX for the same excluded inputs.
            probe = ("WITH q(v) AS (VALUES(1)) SELECT max(v) FILTER (WHERE 0) "
                     "OVER (ORDER BY v ROWS 1 PRECEDING) FROM q")
            if db.execute(probe).fetchone() != (None,):
                print(f"SQLite {sqlite3.sqlite_version} · checking filtered extrema against CASE")
                native = False
            else:
                native = True
            for sql, case in filtered():
                result = subprocess.run([BINARY, path, sql], text=True, capture_output=True, timeout=10)
                reference = db.execute(case).fetchall()
                if native and compare(result, db.execute(sql).fetchall(), sql) != "match":
                    raise ValueError(f"{sql} · {result.stderr or 'different order'}")
                if compare(result, reference, sql) != "match":
                    raise ValueError(f"{case} · {result.stderr or 'different order'}")
                count += 1
        if fingerprint(path) != before:
            raise ValueError("snapshot changed")
    print(f"SQLite {sqlite3.sqlite_version} · {count:,} window queries matched")


if __name__ == "__main__":
    main()
