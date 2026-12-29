"""Compare typed parameters across the Python cursor and callback paths."""
from contextlib import closing
from itertools import product
from pathlib import Path
import random
import sqlite3
import tempfile
import unittest

from fixture import parameter_cases, DATA_ERRORS, REJECTED
import rattlesql


def typed(rows):
    return [tuple((type(x), x.hex() if isinstance(x, float) else x) for x in row) for row in rows]


class TypedParameters(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "params.db"
        self.cases = parameter_cases(self.path)
        self.image = self.path.read_bytes()

    def test_recursive_page_composition(self):
        rng = random.Random(77)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(1000):
                op = rng.choice(["<", "<=", ">", ">="])
                sql = ("WITH RECURSIVE seq(x) AS (VALUES(?) UNION ALL SELECT x+? FROM seq "
                       f"WHERE x{op}? LIMIT ? OFFSET ?) "
                       "SELECT x FROM seq WHERE x>=? ORDER BY x DESC LIMIT ? OFFSET ?")
                params = [rng.randrange(-30, 30), rng.randrange(-4, 5), rng.randrange(-30, 30),
                          rng.randrange(20), rng.randrange(-5, 12), rng.randrange(-30, 30),
                          rng.randrange(15), rng.randrange(9)]
                with self.subTest(op=op, params=params):
                    self.assertEqual(typed(rattlesql.query_image(self.image, sql, params)),
                                     typed(db.execute(sql, params)))

    def test_recursive_fifo_pages(self):
        rng = random.Random(317)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(1000):
                seeds = [rng.randrange(-12, 13) for _ in range(rng.randrange(2, 10))]
                op = rng.choice(["<", "<=", ">", ">="])
                anchor = ",".join("(?)" for _ in seeds)
                sql = (f"WITH seq(x) AS (VALUES{anchor} UNION ALL SELECT x+? FROM seq "
                       f"WHERE x{op}? LIMIT ? OFFSET ?) SELECT x FROM seq")
                params = seeds + [rng.randrange(-4, 5), rng.randrange(-8, 9), rng.randrange(30), rng.randrange(20)]
                self.assertEqual(typed(rattlesql.query_image(self.image, sql, params)),
                                 typed(db.execute(sql, params)), (sql, params))

    def test_priority_summaries(self):
        rng = random.Random(901)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(500):
                seeds = [rng.randrange(-10, 11) for _ in range(rng.randrange(2, 9))]
                anchor = ",".join("(?)" for _ in seeds)
                direction = rng.choice(["ASC", "DESC"])
                op = rng.choice(["<", "<=", ">", ">="])
                prefix = (f"WITH seq(x) AS (VALUES{anchor} UNION ALL SELECT x+? FROM seq "
                          f"WHERE x{op}? ORDER BY 1 {direction} LIMIT ? OFFSET ?) ")
                params = seeds + [rng.randrange(-3, 4), rng.randrange(-8, 9), rng.randrange(24), rng.randrange(12)]
                for query in ("SELECT x FROM seq",
                              "SELECT count(*),min(x),max(x),sum(x) FROM seq WHERE x>=-3"):
                    sql = prefix + query
                    self.assertEqual(typed(rattlesql.query_image(self.image, sql, params)),
                                     typed(db.execute(sql, params)), (sql, params))

    def test_recursive_cycle_pages(self):
        rng = random.Random(418)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(500):
                seeds = [rng.randrange(-9, 10) for _ in range(rng.randrange(1, 7))]
                anchor = ",".join("(?)" for _ in seeds)
                order = rng.choice(["", " ORDER BY 1", " ORDER BY 1 DESC"])
                union = rng.choice(["UNION", "UNION ALL"])
                prefix = (f"WITH seq(x) AS (VALUES{anchor} {union} SELECT (x+?)%? FROM seq "
                          f"WHERE x<?{order} LIMIT ? OFFSET ?) ")
                divisor = rng.choice([-1, 1]) * rng.randrange(1, 20)
                params = seeds + [rng.randrange(-5, 6), divisor, rng.randrange(-3, 12),
                                  rng.randrange(25), rng.randrange(15)]
                for query in ("SELECT x FROM seq", "SELECT count(*),min(x),max(x),sum(x) FROM seq"):
                    sql = prefix + query
                    self.assertEqual(typed(rattlesql.query_image(self.image, sql, params)),
                                     typed(db.execute(sql, params)), (sql, params))

    def test_recursive_branch_pages(self):
        rng = random.Random(613)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(500):
                union = rng.choice(["UNION", "UNION ALL"])
                order = rng.choice(["", " ORDER BY 1", " ORDER BY 1 DESC"])
                params = [rng.randrange(-4, 5), rng.randrange(-4, 5)]
                prefix = "WITH seq(x) AS (VALUES(?),(?)"
                for _ in range(rng.randrange(2, 6)):
                    op = rng.choice(["<", "<=", ">", ">="])
                    prefix += f" {union} SELECT (x+?)%? FROM seq WHERE x{op}?"
                    params.extend([rng.randrange(-4, 5), rng.randrange(1, 12), rng.randrange(-4, 5)])
                prefix += order + " LIMIT ? OFFSET ?) "
                params.extend([rng.randrange(25), rng.randrange(12)])
                for query in ("SELECT x FROM seq", "SELECT count(*),min(x),max(x),sum(x) FROM seq"):
                    sql = prefix + query
                    self.assertEqual(typed(rattlesql.query_image(self.image, sql, params)),
                                     typed(db.execute(sql, params)), (sql, params))

    def test_recursive_graph_pages(self):
        rng = random.Random(510)
        path = self.path.with_name("network.db")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE links(id INTEGER PRIMARY KEY, dst INTEGER, note TEXT, src INTEGER)")
            db.executemany("INSERT INTO links(src,dst) VALUES(?,?)",
                           [(rng.randrange(-25, 25), rng.randrange(-25, 25)) for _ in range(180)])
            db.commit()
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(500):
                src, dst = rng.choice([("src", "dst"), ("dst", "src")])
                order = rng.choice(["ASC", "DESC"])
                prefix = (f"WITH q(n) AS (VALUES(?),(?) UNION SELECT e.{dst} FROM links e JOIN q "
                          f"ON e.{src}=q.n ORDER BY 1 {order} LIMIT ? OFFSET ?) ")
                params = [rng.randrange(-30, 30), rng.randrange(-30, 30), rng.randrange(50), rng.randrange(12)]
                paths = (f"WITH q(n) AS (VALUES(?),(?) UNION ALL SELECT e.{dst} FROM q t INNER JOIN links e "
                         f"ON t.n=e.{src} ORDER BY 1 {order} LIMIT ? OFFSET ?) ")
                for walk in (prefix, paths):
                    for query in ("SELECT n FROM q", "SELECT count(*),min(n),max(n),sum(n) FROM q WHERE n>0"):
                        sql = walk + query
                        self.assertEqual(typed(rattlesql.query_image(image, sql, params)),
                                         typed(db.execute(sql, params)), (sql, params))

    def test_recursive_depth_pages(self):
        rng = random.Random(512)
        path = self.path.with_name("levels.db")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE links(src INTEGER, dst INTEGER)")
            db.executemany("INSERT INTO links VALUES(?,?)",
                           [(rng.randrange(-8, 9), rng.randrange(-8, 9)) for _ in range(52)])
            db.commit()
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(500):
                order, tie = rng.choices(["ASC", "DESC"], k=2)
                sql = ("WITH q(n,d) AS (VALUES(?,0) UNION ALL SELECT dst,d+1 FROM links JOIN q "
                       f"ON links.src=q.n WHERE q.d<? ORDER BY 2 {order},1 {tie} LIMIT ? OFFSET ?) "
                       "SELECT n,d FROM q")
                params = [rng.randrange(-8, 9), rng.randrange(-1, 9), rng.randrange(30), rng.randrange(20)]
                roots = sql.replace("VALUES(?,0)", "VALUES(?,0),(?,0)")
                args = [rng.randrange(-8, 9), *params]
                for mode in ("", f"ORDER BY 2 {order}", f"ORDER BY 1 {order}",
                             f"ORDER BY 1 {order},2 {tie}"):
                    walk = roots.replace(f"ORDER BY 2 {order},1 {tie}", mode)
                    for query in (walk, walk.replace("UNION ALL", "UNION")):
                        self.assertEqual(typed(rattlesql.query_image(image, query, args)),
                                         typed(db.execute(query, args)), (query, args))
                for guard in ("q.d<=?", "?>d", "?>=q.d"):
                    query = sql.replace("q.d<?", guard)
                    self.assertEqual(typed(rattlesql.query_image(image, query, params)),
                                     typed(db.execute(query, params)), (query, params))
                self.assertEqual(typed(rattlesql.query_image(image, sql, params)),
                                 typed(db.execute(sql, params)), (sql, params))

    def test_materialized_pages(self):
        rng = random.Random(515)
        image = self.path.read_bytes()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(250):
                params = [rng.randrange(50), rng.randrange(10), rng.randrange(35), rng.randrange(12),
                          rng.randrange(5), rng.randrange(10), rng.randrange(5)]
                for first, second in product(("MATERIALIZED", "NOT MATERIALIZED"), repeat=2):
                    sql = (f"WITH q AS {first} (SELECT id,state FROM regions ORDER BY id DESC LIMIT ? OFFSET ?), "
                           f"p AS {second} (SELECT id,state FROM q WHERE id>? ORDER BY id LIMIT ? OFFSET ?) "
                           "SELECT state,id FROM p ORDER BY id DESC LIMIT ? OFFSET ?")
                    self.assertEqual(typed(rattlesql.query_image(image, sql, params)),
                                     typed(db.execute(sql, params)), (sql, params))

    def test_shared_cte_pages(self):
        rng = random.Random(514)
        image = self.path.read_bytes()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(500):
                join = rng.choice(["JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"])
                key = rng.choice(["a.state=b.state", "a.state IS b.state", "a.city=b.state"])
                guard = rng.choice(["", " WHERE a.id>?", " WHERE b.id<?"])
                sql = ("WITH page AS (SELECT id,state,city FROM regions ORDER BY id DESC LIMIT ? OFFSET ?) "
                       f"SELECT a.id,b.city FROM page a {join} page b ON {key} AND b.id>?{guard} "
                       "ORDER BY a.id,b.id LIMIT ? OFFSET ?")
                params = [rng.randrange(50), rng.randrange(10), rng.randrange(30)]
                if guard:
                    params.append(rng.randrange(50))
                params.extend([rng.randrange(30), rng.randrange(10)])
                for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED "):
                    query = sql.replace(" AS (", f" AS {hint}(", 1)
                    self.assertEqual(typed(rattlesql.query_image(image, query, params)),
                                     typed(db.execute(query, params)), (query, params))

    def test_recursive_chain_pages(self):
        rng = random.Random(516)
        pages = random.Random(517)
        image = self.path.read_bytes()
        hints = ("", "MATERIALIZED", "NOT MATERIALIZED")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(1000):
                mode = rng.choice(("UNION", "UNION ALL"))
                prefix = (f"WITH RECURSIVE q(n,d) AS {rng.choice(hints)} (VALUES(?,0) {mode} "
                       "SELECT child,d+1 FROM edge JOIN q ON edge.parent=q.n WHERE q.d<? "
                       "ORDER BY 2,1 LIMIT ? OFFSET ?), "
                       f"levels(depth,people) AS {rng.choice(hints)} (SELECT d,count(*) FROM q "
                       "WHERE d>=? GROUP BY d ORDER BY d DESC LIMIT ? OFFSET ?) ")
                sql = prefix + "SELECT depth,people FROM levels ORDER BY depth LIMIT ? OFFSET ?"
                args = [rng.randrange(1, 7), rng.randrange(10), rng.randrange(60), rng.randrange(4),
                        rng.randrange(3), rng.randrange(1, 10), rng.randrange(3), rng.randrange(7), rng.randrange(3)]
                self.assertEqual(typed(rattlesql.query_image(image, sql, args)),
                                 typed(db.execute(sql, args)), (sql, args))

                third = (prefix + f", large(level,size) AS {pages.choice(hints)} "
                         "(SELECT depth,people FROM levels WHERE people>=? ORDER BY people DESC,depth LIMIT ? OFFSET ?) "
                         "SELECT level,size FROM large ORDER BY level LIMIT ? OFFSET ?")
                bound = args[:7] + [pages.randrange(4), pages.randrange(8), pages.randrange(3)] + args[7:]
                self.assertEqual(typed(rattlesql.query_image(image, third, bound)),
                                 typed(db.execute(third, bound)), (third, bound))

    def test_recursive_join_pages(self):
        rng = random.Random(513)
        path = self.path.with_name("teams.db")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE staff(id INTEGER PRIMARY KEY, manager INTEGER, name TEXT)")
            db.executemany("INSERT INTO staff VALUES(?,?,?)",
                           [(i, rng.randrange(-20, 20), f"person {i}") for i in range(-20, 20)])
            db.commit()
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for _ in range(500):
                left, right = rng.sample(["team t", "staff s"], 2)
                join = rng.choice(["JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"])
                prefix = ("WITH team(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT id,d+1 FROM staff "
                          "JOIN team ON staff.manager=team.n WHERE team.d<? ORDER BY 2,1 LIMIT ? OFFSET ?) ")
                sql = (prefix + f"SELECT s.name,t.n,t.d FROM {left} {join} {right} ON s.id=t.n "
                       "ORDER BY t.d,t.n,s.id LIMIT ? OFFSET ?")
                params = [rng.randrange(-25, 25), rng.randrange(-25, 25), rng.randrange(8),
                          rng.randrange(30), rng.randrange(4), rng.randrange(15), rng.randrange(5)]
                for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED "):
                    query = sql.replace(" AS (", f" AS {hint}(", 1)
                    self.assertEqual(typed(rattlesql.query_image(image, query, params)),
                                     typed(db.execute(query, params)), (query, params))

                # Reuse the exact same page, with independent filters on its two aliases.
                pair = (prefix + f"SELECT a.n,b.d FROM team a {join} team b ON a.n=b.n AND b.d=? "
                        "WHERE a.d=? ORDER BY a.n,b.d LIMIT ? OFFSET ?")
                args = params[:5] + [rng.randrange(3), rng.randrange(3)] + params[5:]
                self.assertEqual(typed(rattlesql.query_image(image, pair, args)),
                                 typed(db.execute(pair, args)), (pair, args))

    def test_recursive_hierarchy_pages(self):
        rng = random.Random(511)
        path = self.path.with_name("hierarchy.db")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE nodes(parent INTEGER, label TEXT, id INTEGER PRIMARY KEY)")
            db.executemany("INSERT INTO nodes(id,parent) VALUES(?,?)",
                           [(i, None if i % 13 == 0 else rng.randrange(-100, 100)) for i in range(-100, 100)])
            db.commit()
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for start in range(-100, 100):
                for src, dst in (("parent", "id"), ("id", "parent")):
                    guard = "WHERE e.parent IS NOT NULL " if dst == "parent" else ""
                    order = rng.choice(["ASC", "DESC"])
                    sql = (f"WITH q(n) AS (VALUES(?) UNION SELECT e.{dst} FROM nodes e JOIN q ON e.{src}=q.n "
                           f"{guard}ORDER BY 1 {order} LIMIT ? OFFSET ?) SELECT n FROM q")
                    params = [start, rng.randrange(1, 20), rng.randrange(4)]
                    self.assertEqual(typed(rattlesql.query_image(image, sql, params)),
                                     typed(db.execute(sql, params)), (sql, params))

    def test_recursive_step_order(self):
        # The queue contains at most one item. DESC must not reverse the output.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for op, seed, sign, amount in product(("<", "<=", ">", ">="), range(-2, 3), "+-", range(-2, 3)):
                step = f's."value" {sign} {amount}'
                for order in ("s.value " + sign + f" {amount}", "result", "1"):
                    sql = (f"WITH seq(value) AS (VALUES(?) UNION ALL SELECT {step} AS result "
                           f"FROM seq AS s WHERE s.value{op}? ORDER BY {order} DESC LIMIT ? OFFSET ?) "
                           "SELECT value FROM seq")
                    params = [seed, 0, 5, 1]
                    self.assertEqual(typed(rattlesql.query_image(self.image, sql, params)),
                                     typed(db.execute(sql, params)), (sql, params))

    def test_recursive_stop_and_retry(self):
        series = "WITH RECURSIVE seq(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM seq WHERE n<?) "
        for read, visit, source in [(rattlesql.query, rattlesql.visit, self.path),
                                   (rattlesql.query_image, rattlesql.visit_image, self.image)]:
            ticks = []

            def stop(row):
                ticks.append(row)
                return len(ticks) < 3

            self.assertFalse(visit(source, series + "SELECT n FROM seq", stop, [1, 1000000]))
            self.assertEqual(ticks, [(1,), (2,), (3,)])
            ticks.clear()
            page = "WITH seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq LIMIT 4 OFFSET ?) "
            self.assertFalse(visit(source, page + "SELECT n FROM seq", stop, [999996]))
            self.assertEqual(ticks, [(999997,), (999998,), (999999,)])
            ticks.clear()
            fifo = "WITH seq(n) AS (VALUES(1),(10) UNION ALL SELECT n+1 FROM seq WHERE n<3) SELECT n FROM seq"
            self.assertFalse(visit(source, fifo, stop))
            self.assertEqual(ticks, [(1,), (10,), (2,)])
            self.assertEqual(read(source, fifo), [(1,), (10,), (2,), (3,)])
            ticks.clear()
            cycle = "WITH q(n) AS (VALUES(1) UNION SELECT (n+1)%4 FROM q) SELECT n FROM q"
            self.assertFalse(visit(source, cycle, stop))
            self.assertEqual(ticks, [(1,), (2,), (3,)])
            self.assertEqual(read(source, cycle), [(1,), (2,), (3,), (0,)])
            ticks.clear()
            branch = ("WITH q(n) AS (VALUES(0) UNION ALL SELECT n+1 FROM q "
                      "UNION ALL SELECT n+10 FROM q LIMIT 5) SELECT n FROM q")
            self.assertFalse(visit(source, branch, stop))
            self.assertEqual(ticks, [(0,), (1,), (10,)])
            self.assertEqual(read(source, branch), [(0,), (1,), (10,), (2,), (11,)])
            ticks.clear()
            graph = ("WITH path(node) AS (VALUES(1) UNION SELECT child FROM edge JOIN path "
                     "ON edge.parent=path.node) SELECT node FROM path")
            self.assertFalse(visit(source, graph, stop))
            self.assertEqual(ticks, [(1,), (2,), (3,)])
            self.assertEqual(read(source, graph), [(1,), (2,), (3,), (4,), (5,)])
            self.assertEqual(read(source, series + "SELECT count(*) FROM seq", [1, 1000000]), [(1000000,)])

    def test_sqlite_results(self):
        for connect, visit, source in [(rattlesql.connect, rattlesql.visit, self.path),
                                       (rattlesql.connect_image, rattlesql.visit_image, self.image)]:
            with closing(connect(source)) as db:
                cursor = db.cursor()
                for sql, params, names, expected in self.cases:
                    with self.subTest(sql=sql, param=repr(params[:1])[:40], connect=connect.__name__):
                        cursor.execute(sql, params)
                        self.assertEqual([d[0] for d in cursor.description], names)
                        buffered = cursor.fetchall()
                        self.assertEqual(buffered, expected)
                        types = [tuple(map(type, row)) for row in expected]
                        self.assertEqual([tuple(map(type, row)) for row in buffered], types)
                        rows = []
                        self.assertTrue(visit(source, sql, rows.append, params))
                        self.assertEqual(rows, expected)
                        self.assertEqual([tuple(map(type, row)) for row in rows], types)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_membership_pages(self):
        # Keep case, trailing spaces, embedded zeros and numeric precision
        # independent of the source order and the storage class of the tag.
        path = self.path.with_name("sets.db")
        rng = random.Random(5011)
        keys = [None, 1, 1.5, 2**53, 2**53+1, float(2**53), -2**63, 2**63-1, "", "x", "X",
                "a\0b", "A\0C", "AB\0e", "abc ", "ABC", "雪", "ß", "SS", "Å", "å", b"", b"\0", b"x", b"X"]
        with closing(sqlite3.connect(path)) as db:
            for table in ("a", "b"):
                db.execute(f"CREATE TABLE {table}(id INTEGER PRIMARY KEY, v TEXT, n TEXT COLLATE NOCASE, "
                           "r TEXT COLLATE RTRIM, x BLOB, u)")
                db.execute(f"CREATE INDEX i{table} ON {table}(n)")
                values = keys + [rng.choice(keys) for _ in range(75)]
                rng.shuffle(values)
                db.executemany(f"INSERT INTO {table} VALUES(?,?,?,?,?,?)",
                               [(i, v, v, v, v, v) for i, v in enumerate(values)])
            db.commit()
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(image)) as db:
            for _ in range(4096):
                cols = rng.choice(("vnr", "xu"))
                left, right = rng.choice(cols), rng.choice(cols)
                op = rng.choice(("IN", "NOT IN"))
                sql = (f"SELECT ? AS origin,id,{left} FROM a WHERE {left} {op} "
                       f"(SELECT {right} FROM b WHERE id BETWEEN ? AND ?) ORDER BY id LIMIT ? OFFSET ?")
                args = [rng.choice(("a", "b", b"\0", None)), rng.randrange(106), rng.randrange(106),
                        rng.randrange(106), rng.randrange(12)]
                self.compare_page(ref, db, sql, args)
        self.assertEqual(path.read_bytes(), image)

    def compare_page(self, ref, db, sql, args):
        expected = ref.execute(sql, args)
        actual = db.execute(sql, args)
        self.assertEqual([d[0] for d in actual.description], [d[0] for d in expected.description], sql)
        rows, reference = actual.fetchall(), expected.fetchall()
        self.assertEqual(rows, reference, (sql, args))
        self.assertEqual([tuple(map(type, r)) for r in rows],
                         [tuple(map(type, r)) for r in reference], (sql, args))

    def test_ordered_count_pages(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for order, cutoff, offset in product(("raw", "raw DESC", "raw DESC NULLS FIRST",
                                                   "freq DESC,raw", "raw COLLATE NOCASE,raw", "freq DESC",
                                                   "freq,raw DESC", "raw DESC NULLS LAST"),
                                                  (0, 1, 2, 300), (0, 1, 5, 12, 2**63-1)):
                base = " FROM sample INDEXED BY bytes GROUP BY raw HAVING freq>=? ORDER BY "
                sql = "SELECT raw,count(*) AS freq,count(raw)" + base + order + " LIMIT ? OFFSET ?"
                self.compare_page(ref, db, sql, (cutoff, 3, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_ordered_count_intervals(self):
        # Repeated values and misses must not move the group page. Include
        # keys that need overflow reads and distinct types with equal bytes.
        predicates = [
            ("raw IN (?,?,?,?,?,?)", (7, "7", b"7", 7, None, "absent")),
            ("raw IN (?,?,?)", ("雪"*1500, b"\0\xff"*3000, "a\0b")),
            ("raw IN (?,?)", (None, None)),
            ("raw=?", ("雪"*1500,)),
            ("raw>?", (6,)),
            ("raw IS ?", (None,)),
        ]
        bounds = (None, -2**63, -1, 0, 1, 2, 3, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for order, cutoff, offset in product(("k", "k DESC", "freq DESC,k", "k COLLATE BINARY DESC"),
                                                  (0, 2), (0, 1, 8)):
                suffix = f" GROUP BY k HAVING freq>=? ORDER BY {order} LIMIT ? OFFSET ?"
                for lo, hi in product(bounds, repeat=2):
                    sql = ("SELECT y AS k,count(*) AS freq,count(y) FROM pairs INDEXED BY pair_key "
                           "WHERE y BETWEEN ? AND ?" + suffix)
                    self.compare_page(ref, db, sql, (lo, hi, cutoff, 3, offset))
                for condition, params in predicates:
                    sql = ("SELECT raw AS k,count(*) AS freq,count(raw) FROM sample INDEXED BY bytes "
                           "WHERE " + condition + suffix)
                    self.compare_page(ref, db, sql, (*params, cutoff, 3, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_ordered_filter_pages(self):
        # Three independent predicates see the same (key, rowid) entry.
        # The unfiltered count controls HAVING even if both filtered counts are zero.
        guards = ("y>?", "id<=?", "id>y AND id>?", "id+y>?", "y IS ? OR id=1",
                  "y BETWEEN -1 AND ?", "NOT (id<=? OR y IS NULL)", "id IN (?,2,NULL)")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for guard, value, order, offset in product(guards, (None, -2**63, -1, 0, 1, 4, 7, 2**63-1),
                                                       ("y", "y DESC", "n DESC,y", "last DESC,y"), (0, 1, 4)):
                sql = (f"SELECT y,count(*) FILTER (WHERE {guard}) AS n,"
                       "count(y) FILTER (WHERE id>?) AS later,max(id) FILTER (WHERE y IS ?) AS last "
                       "FROM pairs INDEXED BY pair_key GROUP BY y HAVING count(*)>=? "
                       f"ORDER BY {order} LIMIT ? OFFSET ?")
                self.compare_page(ref, db, sql, (value, 4, value, 1, 3, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_distinct_key_pages(self):
        bounds = (None, -2**63, -1, 1, 4, 2**63-1)
        orders = ("y", "y DESC", "early DESC,y", "count(DISTINCT y) DESC,y")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, cutoff, edge, order, skip in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                           bounds, (None, -2**63, -1, 0, 1, 2, 2**63-1), orders, (0, 1, 4)):
                for guard in ("", "WHERE y IN (1,2,2,NULL,4) AND id>0"):
                    sql = ("SELECT y,count(DISTINCT y) FILTER (WHERE id<=?) AS early,"
                           "count(DISTINCT y) FILTER (WHERE id>?) AS late,count(DISTINCT id) "
                           f"FROM pairs {hint} {guard} GROUP BY y HAVING count(DISTINCT y)>=? "
                           f"ORDER BY {order} LIMIT 3 OFFSET ?")
                    self.compare_page(ref, db, sql, (cutoff, cutoff, edge, skip))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_distinct_summary_pages(self):
        bounds = (None, -2**63, -1, 0, 1, 2, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, lo, hi, cutoff, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                       bounds, bounds, (None, 0, 4, 6), (0, 1)):
                for guard in ("y BETWEEN ? AND ?", "y IN (?,?,2,NULL)"):
                    sql = ("SELECT count(DISTINCT y) FILTER (WHERE id>?) AS later,count(DISTINCT y),"
                           "count(DISTINCT y) FILTER (WHERE id<=?),count(y),count(id),count(*) "
                           f"FROM pairs {hint} WHERE {guard} AND id>=? HAVING count(DISTINCT y)>=? LIMIT 1 OFFSET ?")
                    self.compare_page(ref, db, sql, (cutoff, cutoff, lo, hi, 1, 0, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_mixed_summary_pages(self):
        # Two flag aggregates with unrelated FILTERs must not share their
        # DISTINCT bits. Their flags can span many runs and disjoint seeks.
        bounds = (None, -2**63, -1, 1, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, cutoff, edge, lo, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                         bounds, bounds, bounds, (0, 1)):
                for guard in ("y BETWEEN ? AND ?", "y IN (?,2,NULL,?)"):
                    sql = ("SELECT avg(DISTINCT id>?) FILTER (WHERE id<?),count(DISTINCT y) FILTER (WHERE id>?),"
                           "avg(DISTINCT id>?) FILTER (WHERE id>=?),sum(id>?),avg(id>?),count(DISTINCT id>?),"
                           "count(DISTINCT y),total(DISTINCT y<id),count(*) "
                           f"FROM pairs {hint} WHERE {guard} AND id>0 HAVING count(DISTINCT y)>=0 LIMIT 1 OFFSET ?")
                    self.compare_page(ref, db, sql, (cutoff, edge, edge, cutoff, edge, cutoff, cutoff, cutoff,
                                                     lo, 4, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_distinct_rowid_pages(self):
        bounds = (None, -2**63, -1, 1, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, cutoff, lo, hi, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                       bounds, bounds, bounds, (0, 1)):
                for guard in ("y BETWEEN ? AND ?", "y IN (?,2,NULL,?)"):
                    source = f" FROM pairs {hint} WHERE {guard} AND id>?"
                    counts = ("count(DISTINCT id) FILTER (WHERE id<=?) AS early,"
                              "count(DISTINCT rowid) FILTER (WHERE id>?) AS late")
                    params = (cutoff, cutoff, lo, hi, -1, offset)
                    self.compare_page(ref, db, "SELECT count(DISTINCT y)," + counts + source +
                                      " HAVING count(DISTINCT oid)>=0 LIMIT 1 OFFSET ?", params)
                    self.compare_page(ref, db, "SELECT y," + counts + source +
                                      " GROUP BY y ORDER BY count(DISTINCT oid) DESC,y LIMIT 1 OFFSET ?", params)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_forced_range_extrema(self):
        edges = (None, -2**63, -1, 0, 2, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for lo, hi, offset in product(edges, edges, (0, 1)):
                for fields in ("count(*),min(y),max(y)", "id,max(y)", "min(y),id,count(id)",
                               "count(y),max(y) FILTER (WHERE id<2)",
                               "id,count(*) FILTER (WHERE id<0),min(y) FILTER (WHERE id>1)",
                               "min(y) FILTER (WHERE id<1),max(y) FILTER (WHERE y>=0),count(id) FILTER (WHERE NULL)"):
                    sql = f"SELECT {fields} FROM pairs INDEXED BY pair_key WHERE y BETWEEN ? AND ? LIMIT 1 OFFSET ?"
                    self.compare_page(ref, db, sql, (lo, hi, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_summary_rowid_pages(self):
        # Each FILTER may have no qualifying id, even with a nonzero count.
        bounds = (None, -2**63, -1, 1, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, cutoff, edge, lo, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                         bounds, bounds, bounds, (0, 1)):
                for guard in ("y BETWEEN ? AND ?", "y IN (?,2,NULL,?)"):
                    sql = ("SELECT count(DISTINCT y),max(id) FILTER (WHERE id<=?) AS previous_id,"
                           "min(id) FILTER (WHERE id>?) AS next_id,min(rowid),max(oid) "
                           f"FROM pairs {hint} WHERE {guard} AND id>? HAVING count(*)>=0 LIMIT 1 OFFSET ?")
                    self.compare_page(ref, db, sql, (cutoff, cutoff, lo, 4, edge, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_comparison_interval_pages(self):
        bounds = (None, -2**63, -1, 1, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, value, lo, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"), bounds, bounds, (0, 1)):
                for guard in ("y BETWEEN ? AND ?", "y IN (?,NULL,?,2)", "y=? AND id<=?"):
                    sql = ("SELECT sum(id>?),avg(id>?),count(DISTINCT id>?),avg(DISTINCT id>?) FILTER (WHERE y>=?),"
                           "count(*),count(y),total(y<id) "
                           f"FROM pairs {hint} WHERE {guard} HAVING count(id>?)>=0 LIMIT 1 OFFSET ?")
                    self.compare_page(ref, db, sql, (value, value, value, value, lo, lo, 2, value, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_comparison_aggregate_pages(self):
        # The same flag appears in a filtered and an unfiltered aggregate.
        # Vary the cutoff in the hidden ordering expression independently.
        bounds = (None, -2**63, 1, 4, 7, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, value, limit, order, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                            bounds, bounds, ("y DESC", "n DESC,y",
                                                                             "sum(id>?) DESC,y"), (0, 1, 4)):
                sql = ("SELECT y,sum(id>?) FILTER (WHERE id<=?) AS n,count(id>?),sum(y=id),count(y>?),"
                       "avg(id>?) FILTER (WHERE id>=?),total(id>?) FILTER (WHERE id<?) "
                       f"FROM pairs {hint} GROUP BY y HAVING count(id>?)>=? ORDER BY {order} LIMIT ? OFFSET ?")
                args = [value, limit, value, limit, value, limit, value, limit, value, 0]
                if "?" in order:
                    args.append(limit)
                self.compare_page(ref, db, sql, [*args, 2, offset])
                # Each aggregate must see its own first false and first true
                # after FILTER. Keep the unfiltered HAVING count as a control.
                sql = ("SELECT y,sum(DISTINCT id>?) FILTER (WHERE id<=?) AS n,count(DISTINCT id>?),"
                       "sum(DISTINCT y=id),count(DISTINCT y>?),avg(DISTINCT id>?) FILTER (WHERE id>=?),"
                       "total(DISTINCT id>?) FILTER (WHERE id<?) "
                       f"FROM pairs {hint} GROUP BY y HAVING count(id>?)>=? ORDER BY {order} LIMIT ? OFFSET ?")
                self.compare_page(ref, db, sql, [*args, 2, offset])
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_ordered_where_pages(self):
        guards = [("y BETWEEN ? AND ? AND (id<? OR id>?)", (-1, 4)),
                  ("y IN (?,?,?,?) AND id BETWEEN ? AND ?", (2, None, 1, 2))]
        bounds = (None, -2**63, 1, 4, 7, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for (guard, keys), lo, hi, order, offset in product(guards, bounds, bounds,
                                                                ("y", "y DESC", "n DESC,y"), (0, 1, 3)):
                sql = ("SELECT y,count(*) AS n,count(id) FILTER (WHERE id>?),min(id),max(id) "
                       f"FROM pairs INDEXED BY pair_key WHERE {guard} GROUP BY y "
                       f"HAVING n>=? ORDER BY {order} LIMIT ? OFFSET ?")
                self.compare_page(ref, db, sql, (4, *keys, lo, hi, 1, 2, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_indexed_window_types(self):
        # Numeric ties can change type when the innermost sort reverses.
        # Vary the window order independently of the final presentation.
        path = self.path.with_name("window.db")
        keys = [None, 2**53, 2**53+1, float(2**53), -1, -1.0, 1, 1.0, 2, 2.0, 3.5,
                b"", b"a", "a", "A", "b", "b ", "b\0a"]
        with closing(sqlite3.connect(path)) as writer:
            writer.executescript("PRAGMA page_size=512; CREATE TABLE t(id INTEGER PRIMARY KEY,k); "
                                 "CREATE INDEX ix ON t(k)")
            rows = keys + random.Random(75).choices(keys, k=500)
            writer.executemany("INSERT INTO t VALUES(?,?)", enumerate(rows, -400))
            writer.commit()
        predicates = (("", ()), ("WHERE k BETWEEN ? AND ?", (-1, 2)), ("WHERE k>=?", (1,)),
                      ("WHERE k IN (?,?,?,?,?,?)", (1, 2, 3, 4, None, 1)), ("WHERE k=?", (1,)),
                      ("WHERE k IS ?", (1,)), ("WHERE k IS NOT NULL", ()), ("WHERE k IN (?)", (1,)),
                      ("WHERE k BETWEEN ? AND ?", (1, 1)))
        windows = ("k", "k DESC", "k DESC NULLS FIRST", "k COLLATE BINARY DESC", "count(*) DESC",
                   "k COLLATE NOCASE DESC", "k DESC,count(*)", "count(*) DESC,k", "k ASC NULLS LAST")
        orders = ("k", "k DESC", "n DESC,k", "2 DESC", "k COLLATE NOCASE,k", "n DESC,k DESC")
        calls = ("lag(k) OVER w", "sum(count(*)) OVER w,lag(k) OVER (ORDER BY k DESC)",
                 "count(*) OVER (),rank() OVER w", "lag(k) OVER (ORDER BY k),lead(k) OVER w",
                 "lag(min(id)) OVER w", "max(id),lag(min(id)) OVER w", "min(id),lag(max(id)) OVER w",
                 "count(id),min(id),max(id),lead(k) OVER w")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(path.read_bytes())) as db:
            for (where, params), key, order, expr in product(predicates, windows, orders, calls):
                sql = (f"SELECT k,count(*) AS n,{expr} FROM t INDEXED BY ix {where} GROUP BY k "
                       f"HAVING count(*)>=? WINDOW w AS (ORDER BY {key}) ORDER BY {order} LIMIT ?")
                self.compare_page(ref, db, sql, (*params, 1, 12))

    def test_ranked_group_types(self):
        # Equal numeric keys may have different storage classes. A heap must
        # preserve both the group's first representation and its place in a tie.
        keys = (None, -2**63, -1.0, -1, 0, 0.0, 2**53, 2**53+1, float(2**53), 2**63-1, float(2**63),
                -2.5, 2, 2.0, 23, 3, 3.0, "A", "a", "B", "B ", "b", "z", "a\0A", "a\0B", "abc", "ABC",
                b"", b"a", b"A", b"zz")
        orders = ("k", "k DESC", "k DESC NULLS FIRST", "k ASC NULLS LAST", "1 DESC", "n DESC",
                  "n DESC,k DESC", "n DESC,k ASC NULLS LAST", "n,k COLLATE RTRIM", "k COLLATE NOCASE DESC",
                  "k COLLATE BINARY DESC", "k COLLATE BINARY", "n DESC,k COLLATE NOCASE",
                  "n DESC,k DESC NULLS FIRST", "n DESC,k DESC,n", "count(k),k DESC")
        rng = random.Random(314159)
        for affinity in ("", "INTEGER", "REAL", "BLOB", "TEXT"):
            path = self.path.with_name(f"ranked-{affinity}.db")
            with closing(sqlite3.connect(path)) as writer:
                writer.executescript(f"PRAGMA page_size=512; CREATE TABLE t(id INTEGER PRIMARY KEY,k {affinity});")
                writer.executemany("INSERT INTO t VALUES(?,?)", enumerate(rng.choices(keys, k=350), -160))
                writer.execute("CREATE INDEX ix ON t(k)")
                writer.commit()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                    closing(rattlesql.connect_image(path.read_bytes())) as db:
                for order, limit, offset in product(orders, (1, 5, 30), (0, 3, 9, 15)):
                    sql = ("SELECT k,count(*) AS n,count(k) FROM t INDEXED BY ix GROUP BY k "
                           f"HAVING count(*)>=? ORDER BY {order} LIMIT ? OFFSET ?")
                    self.compare_page(ref, db, sql, (6, limit, offset))

    def test_identity_flag_pages(self):
        # Both expressions use the same input column. They may share a
        # computed slot only if their operators and typed operands agree.
        ops = ("IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM")
        mixed = (None, "", b"", "7", b"7", 7, 0, "a\0b", b"a\0b")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for op, left, right in product(ops, mixed, mixed):
                flags = f"raw {op} ? AS x,raw IS ? AS y"
                for sql in (f"SELECT id,{flags} FROM sample ORDER BY y,x DESC,id LIMIT 7 OFFSET 1",
                            f"SELECT DISTINCT {flags} FROM sample ORDER BY x,y",
                            f"SELECT {flags},count(*) FROM sample GROUP BY x,y ORDER BY y,x",
                            f"SELECT id FROM sample ORDER BY raw {op} ?,raw IS ? DESC,id LIMIT 8"):
                    self.compare_page(ref, db, sql, (left, right))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_numeric_flag_pages(self):
        # Keep the thresholds independent, including adjacent integers
        # that would coincide if promoted to double before comparison.
        ops = ("=", "==", "!=", "<>", "<", "<=", ">", ">=")
        values = (None, -2**63, -1, 0, 1, 2, 2**53, 2**53+1, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for op, left, right in product(ops, values, values):
                flags = f"x {op} ? AS a,x {op} ? AS b"
                for sql in (f"SELECT id,{flags} FROM cutoffs ORDER BY b DESC,a,id LIMIT 4 OFFSET 1",
                            f"SELECT DISTINCT {flags} FROM cutoffs ORDER BY a,b",
                            f"SELECT {flags},count(*) FROM cutoffs GROUP BY a,b ORDER BY b,a",
                            f"SELECT id FROM cutoffs ORDER BY r {op} ?,x {op} ? DESC,id LIMIT 5"):
                    self.compare_page(ref, db, sql, (left, right))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_list_flag_pages(self):
        mixed = (None, "", b"", "1", b"1", 1, "a\0b", b"a\0b", 2**53+1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for op, left, right in product(("IN", "NOT IN"), mixed, mixed):
                test = f"raw {op} (?,?)"
                for sql in (f"SELECT id,{test} AS f FROM sample ORDER BY f DESC,id LIMIT 6 OFFSET 1",
                            f"SELECT DISTINCT {test} FROM sample ORDER BY 1",
                            f"SELECT {test} AS f,count(*) FROM sample GROUP BY f ORDER BY 1",
                            f"SELECT id FROM sample ORDER BY {test},id LIMIT 4",
                            f"SELECT {test} AS f,count(*) FROM (SELECT raw FROM sample) q GROUP BY f ORDER BY 1"):
                    self.compare_page(ref, db, sql, (left, right))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_text_flag_pages(self):
        ends = (None, "", "0", "A", "a", "a\0b", "a\0c", "a ", "é", "雪🪐", "甲"*800)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for lo, hi, negate, order in product(ends, ends, ("", "NOT "), ("ASC", "DESC")):
                flag = f"state {negate}BETWEEN ? AND ?"
                for sql in (f"SELECT id,{flag} AS f FROM regions ORDER BY f {order},id LIMIT 7 OFFSET 3",
                            f"SELECT DISTINCT {flag} FROM regions ORDER BY 1 {order}",
                            f"SELECT {flag} AS f,count(*) FROM regions GROUP BY f ORDER BY f {order}",
                            f"SELECT id FROM regions ORDER BY {flag} {order},id LIMIT 6",
                            f"SELECT {flag} AS f,count(*) FROM (SELECT state FROM regions) q GROUP BY 1 ORDER BY 1 {order}",
                            f"SELECT id,{flag} FROM (SELECT state,id FROM regions) q ORDER BY id {order} LIMIT 9"):
                    self.compare_page(ref, db, sql, (lo, hi))
                self.compare_page(ref, db, f"SELECT {flag} AS f,state>? AS later,count(*) FROM regions "
                                  f"GROUP BY 2,1 ORDER BY f {order},later", (lo, hi, lo))
                self.compare_page(ref, db, f"SELECT {flag} AS f,{flag} AS g,count(*) FROM regions "
                                  f"GROUP BY 1,2 ORDER BY 1,2 {order}", (lo, hi, hi, lo))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_range_flag_pages(self):
        values = (None, -2**63, -1, 0, 1, 2, 2**53, 2**53+1, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for op, lo, hi in product(("BETWEEN", "NOT BETWEEN"), values, values):
                test = f"{op} ? AND ?"
                for sql in (f"SELECT id,x {test} AS f FROM cutoffs ORDER BY f DESC,id LIMIT 5 OFFSET 1",
                            f"SELECT DISTINCT r {test} FROM cutoffs ORDER BY 1",
                            f"SELECT x {test} AS f,count(*) FROM cutoffs GROUP BY f ORDER BY 1",
                            f"SELECT id FROM cutoffs ORDER BY r {test},id LIMIT 4",
                            f"SELECT r {test} AS f,count(*) FROM (SELECT r FROM cutoffs) q GROUP BY 1 ORDER BY 1"):
                    self.compare_page(ref, db, sql, (lo, hi))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_distinct_flag_pages(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            sql = "SELECT DISTINCT raw IN (?,?),raw IS ? FROM sample"
            clauses = (" NOT INDEXED", " ORDER BY 1,2", " ORDER BY 2 DESC,1")
            for a, b in product((None, 1, "1", b"1", "a\0b", b"a\0b"), (None, "", b"", 1)):
                args = (a, b, a)
                # SQLite can scan the bytes index and encounter the same
                # tuples in a different order. Fix the scan or sort for pages.
                self.assertCountEqual(typed(db.execute(sql, args)), typed(ref.execute(sql, args)), args)
                for clause, limit, offset in product(clauses, (0, 1, 4), (0, 1, 9)):
                    self.compare_page(ref, db, sql + clause + " LIMIT ? OFFSET ?", (*args, limit, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_flag_pair_pages(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for source, pick, bound, cutoff, offset in product(
                    ("cutoffs", "(SELECT r,id,x FROM cutoffs) q"), (None, 0, 1, 2**53+1),
                    (None, -1, 1, 2**53), (None, 1, 2**53+1), (0, 1, 2)):
                sql = (f"SELECT x IN (?,?) AS a,r>? AS b,count(*),sum(id) FILTER (WHERE x>?) AS s "
                       f"FROM {source} GROUP BY b,a ORDER BY s DESC,a,b LIMIT 3 OFFSET ?")
                self.compare_page(ref, db, sql, (pick, bound, cutoff, pick, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_rowid_pages(self):
        # HAVING on an alias sees the filtered endpoint. Referring to
        # max(id) directly must still inspect the entire group.
        bounds = (None, -2**63, -1, 1, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for cutoff, second, bound, offset in product(bounds, bounds, (-2**63, 1, 5, 2**63-1), (0, 1, 2)):
                for field in ("hi", "max(id)", "lo"):
                    sql = ("SELECT y>? AS a,x IN (?,NULL) AS b,min(id) FILTER (WHERE id>?) AS lo,"
                           "max(id) FILTER (WHERE id<=?) AS hi FROM pairs GROUP BY b,a "
                           f"HAVING {field}>=? ORDER BY hi DESC,a,b LIMIT 3 OFFSET ?")
                    self.compare_page(ref, db, sql, (second, cutoff, cutoff, cutoff, bound, offset))
                for hint in ("", "INDEXED BY pair_key", "NOT INDEXED"):
                    sql = (f"SELECT y,min(id) FILTER (WHERE id>?) AS next_id FROM pairs {hint} "
                           "WHERE y IN (?,?,2,NULL) GROUP BY y HAVING next_id>=? AND max(id)>0 "
                           "ORDER BY y DESC LIMIT 1 OFFSET ?")
                    self.compare_page(ref, db, sql, (cutoff, second, second, bound, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_text_key_pages(self):
        # Keep empty strings, embedded NULs and a key that spills off its
        # index page. Compare the hidden key with a visible alias before OVER.
        tests = ("{}=?", "{}<>?", "{} IS ?", "{} IS NOT DISTINCT FROM ?", "{} IN (?,NULL,'A')",
                 "{} NOT IN ('',?)", "NOT ({}=? OR count(*)<4)", "{} LIKE ?", "{} NOT GLOB ?", "{} IS NOT ?")
        values = (None, "", "00", "A", "a ", "a\0b", "a\0c", "é", "雪_", "甲"*800)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, test, value, order, offset in product(("", "INDEXED BY region_key", "NOT INDEXED"),
                                                            tests, values, ("ASC", "DESC"), (0, 2, 9)):
                source = f" FROM regions {hint} GROUP BY state HAVING "
                tail = f" ORDER BY state {order} LIMIT ? OFFSET ?"
                args = (value, 3, offset)
                self.compare_page(ref, db, "SELECT min(id)" + source + test.format("state") + tail, args)
                self.compare_page(ref, db, "SELECT state AS s,count(*) OVER () AS kept" + source +
                                  test.format("s") + tail, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_text_range_pages(self):
        # Both an open range and a reversed one can have a known miss.
        # Preserve UNKNOWN through NOT before ORDER BY and pagination.
        ends = (None, "", "A", "a", "a\0b", "é", "雪🪐", "甲"*800)
        tests = ("state BETWEEN ? AND ?", "state NOT BETWEEN ? AND ?", "NOT (state BETWEEN ? AND ?)",
                 "state>=? AND state<=?", "state<? OR state>?", "NOT (state>? AND state<?) OR state IS NULL")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for lo, hi, test, order, offset in product(ends, ends, tests, ("ASC", "DESC"), (0, 4)):
                params = (lo, hi, 4, offset)
                tail = f" ORDER BY state {order} LIMIT ? OFFSET ?"
                self.compare_page(ref, db, "SELECT state,count(*) FROM regions WHERE " + test +
                                  " GROUP BY state" + tail, params)
                for hint in ("INDEXED BY region_key", "NOT INDEXED"):
                    sql = f"SELECT min(id) FROM regions {hint} GROUP BY state HAVING " + test + tail
                    self.compare_page(ref, db, sql, params)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_text_seek_pages(self):
        # BINARY uses all bytes even when an endpoint contains a zero.
        ends = ("", "A", "a", "a\0", "a\0b", "a\0c", "é", "甲"*800, "雪🪐")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for lo, hi, order, offset in product(ends, ends, ("ASC", "DESC"), (0, 3)):
                for hint in ("INDEXED BY region_key", "NOT INDEXED"):
                    source = f" FROM regions {hint} WHERE state BETWEEN ? AND ?"
                    page = f" ORDER BY state {order},id {order} LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, "SELECT state,id" + source + page, (lo, hi, 5, offset))
                    group = f" AND id>? GROUP BY state ORDER BY state {order} LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, "SELECT state,count(*),min(id)" + source + group,
                                      (lo, hi, 2, 5, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_text_upper_pages(self):
        ends = ("", "\0", "a", "a\0", "a\0b", "a\0c", "a\0d", "é", "甲"*799, "甲"*800, "雪🪐")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for end, op, order, offset in product(ends, ("<", "<="), ("ASC", "DESC"), (0, 2, 15)):
                for hint in ("INDEXED BY region_key", "NOT INDEXED"):
                    source = f" FROM regions {hint} WHERE state{op}?"
                    page = f" ORDER BY state {order},id {order} LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, "SELECT state,id" + source + page, (end, 5, offset))
                    group = f" AND id>? GROUP BY state ORDER BY state {order} LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, "SELECT state,count(*),max(id)" + source + group,
                                      (end, 2, 5, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_paired_text_pages(self):
        ends = (("", "a"), ("a", "a"), ("z", "A"), ("a\0", "a\0c"), ("a\0b", "a\0c"),
                ("é", "雪🪐"), ("甲"*799, "甲"*800), ("甲"*800, "甲"*800))
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for (lo, hi), left, right, order in product(ends, (">", ">="), ("<", "<="), ("ASC", "DESC")):
                for hint in ("INDEXED BY region_key", "NOT INDEXED"):
                    base = f" FROM regions {hint} WHERE "
                    page = f" ORDER BY state {order},id {order} LIMIT ? OFFSET ?"
                    group = f" AND id>? GROUP BY state ORDER BY state {order} LIMIT ? OFFSET ?"
                    for where, params in ((f"state{left}? AND state{right}?", (lo, hi)),
                                          (f"state{right}? AND state{left}?", (hi, lo))):
                        self.compare_page(ref, db, "SELECT state,id" + base + where + page, (*params, 5, 3))
                        filtered = base + where + " AND (id<? OR id>?)"
                        self.compare_page(ref, db, "SELECT state,id" + filtered + page, (*params, 7, 19, 4, 2))
                        self.compare_page(ref, db, "SELECT count(*)" + filtered, (*params, 7, 19))
                        self.compare_page(ref, db, "SELECT state,count(*),max(id)" + base + where + group,
                                          (*params, 2, 5, 0))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_text_range_extrema(self):
        ends = ("", "a", "a\0", "a\0c", "CA", "é", "e\u0301", "雪🪐", "甲" * 800)
        source = " FROM regions INDEXED BY region_key WHERE state BETWEEN ? AND ?"
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for lo in ends:
                for hi in ends:
                    for cols in ("id,min(state)", "id,max(state)", "count(state),min(state),max(state)",
                                 "id,max(state) FILTER (WHERE id>2) AS winner,count(*) FILTER (WHERE id<=2) AS n"):
                        self.compare_page(ref, db, "SELECT " + cols + source, (lo, hi))
            for args in ((None, "CA"), ("", None)):
                with self.assertRaises(rattlesql.OperationalError):
                    db.execute("SELECT min(state),max(state)" + source, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_text_range_rowid_pages(self):
        # The two sort terms determine a total order. A rowid IN list
        # does not control visitation order, even if it contains NULLs.
        rng = random.Random(22216)
        ends = ("", "a", "A", "a\0", "a\0c", "a\0d", "CA", "雪🪐", "é", "甲"*800, "e\u0301")
        ids = (None, -1, 0, 1, 4, 8, 12, 33, 40, 123, 2, 2**63-1, -(2**63))
        residuals = ("id IN (?,?,?)", "(id=? OR id=?)", "id!=?", "id<?", "id>=?", "id IS NOT ?",
                     "NOT (id=? AND id>?)", "(id>? OR id<?)", "(id<? OR (id>? AND id<>?))",
                     "id NOT IN (?,?,?)", "id BETWEEN ? AND ?", "id NOT BETWEEN ? AND ?")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1200):
                lo, hi = sorted(rng.choices(ends, k=2))
                if rng.randrange(5) == 1:
                    lo, hi = hi, lo
                terms = [("state" + rng.choice((">", ">=")) + "?", [lo]),
                         ("state" + rng.choice(("<", "<=")) + "?", [hi])]
                if rng.randrange(2):
                    terms.reverse()
                test = rng.choice(residuals)
                terms.insert(rng.choice((0, 2)), (test, rng.choices(ids, k=test.count("?"))))
                where = " AND ".join(expr for expr, _ in terms)
                args = [value for _, params in terms for value in params]
                columns, tail = "count(*)", ""
                if rng.randrange(3):
                    order = rng.choice(("ASC", "DESC"))
                    columns = "state,id"
                    tail = f" ORDER BY state {order},id {order} LIMIT ? OFFSET ?"
                    args.extend([rng.choice((0, 1, 5, 12, 64)), rng.randrange(10)])
                for hint in ("", " INDEXED BY region_key", " NOT INDEXED"):
                    sql = f"SELECT {columns} FROM regions{hint} WHERE {where}{tail}"
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_text_range_logic(self):
        # Exercise both Boolean evaluators on the same keys. A NULL result
        # from a range can still be decided by the surrounding AND or OR.
        rng = random.Random(472913)
        atoms = ("state>?", "state<=?", "state BETWEEN ? AND ?", "state NOT BETWEEN ? AND ?", "state IS ?",
                 "state<>?", "state IN (?,?,NULL)", "state IS NULL", "state IS NOT ?", "state NOT GLOB ?")
        ends = (None, "", "a", "雪🪐", "0", "A", "a\0b", "a\0c", "a ", "[a-z]*", "é", "É", "e\u0301", "甲"*800)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(900):
                a, b, c = rng.choice(atoms[:4]), rng.choice(atoms), rng.choice(atoms)
                test = rng.choice((f"NOT ({a} OR {b}) AND {c}", f"({a} AND NOT {b}) OR {c}", f"{a} OR NOT ({b} AND {c})"))
                order = rng.choice(("ASC", "DESC"))
                args = [rng.choice(ends) for _ in range(test.count("?"))] + [rng.randrange(1, 9), rng.randrange(7)]
                for clause in ("WHERE " + test + " GROUP BY state", "INDEXED BY region_key GROUP BY state HAVING " + test,
                               "NOT INDEXED GROUP BY state HAVING " + test):
                    sql = f"SELECT state,count(*) FROM regions {clause} ORDER BY state {order} LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_text_key_bindings(self):
        # A BLOB can have exactly the same bytes as a state code.
        # Attribute the rejection to the offending item, even at position 64.
        items = ",".join(["?"]*63)
        query = "SELECT state FROM regions GROUP BY state HAVING state "
        for test, args, code in (("=x'4341'", [], "RSQL_SQL"), ("=?", [b"CA"], "RSQL_BIND"),
                                 (">?", [b""], "RSQL_BIND"), ("<=1", [], "RSQL_SQL"),
                                 ("BETWEEN ? AND ?", ["", b"A"], "RSQL_BIND"),
                                 ("BETWEEN ? AND 1", ["A"], "RSQL_SQL"),
                                 ("NOT BETWEEN x'41' AND ?", ["A"], "RSQL_SQL"),
                                 ("IS ?", [b"CA"], "RSQL_BIND"), ("<>?", [b"CA"], "RSQL_BIND"),
                                 (f"IN ({items},x'4341')", ["CA"]*63, "RSQL_SQL"),
                                 (f"IN ({items},?)", ["CA"]*63+[b"CA"], "RSQL_BIND")):
            with self.assertRaises(rattlesql.OperationalError) as error:
                rattlesql.visit_image(self.image, query + test + " LIMIT 0", self.fail, args, on_columns=self.fail)
            self.assertEqual(error.exception.code, code)

    def test_having_group_key_pages(self):
        # Use the key through an alias, then omit it from the output entirely.
        # An empty FILTER leaves a NULL minimum on either side of a comparison.
        tests = ("{} IS ?", "{} IN (?,NULL)", "{}>=?", "{} NOT BETWEEN ? AND 2", "{}<count(*)-?",
                 "NOT ({}=? OR count(*)>1)", "{} IS min(id) FILTER (WHERE id>?)",
                 "min(id) FILTER (WHERE id>?)>{}")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, test, bound, cutoff, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"), tests,
                    (None, -2**63, -1, 0, 1, 2, 2**63-1), (None, -2**63, 1, 4, 2**63-1), (0, 1, 5)):
                source = f" FROM pairs {hint} GROUP BY y HAVING "
                tail = " OR count(*) FILTER (WHERE id>?)=1 ORDER BY y LIMIT ? OFFSET ?"
                args = [bound, cutoff, 2, offset]
                self.compare_page(ref, db, "SELECT count(*)" + source + test.format("y") + tail, args)
                self.compare_page(ref, db, "SELECT y AS k,count(*) OVER () AS kept" + source +
                                  test.format("k") + tail, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_numeric_truth(self):
        # An empty filtered count is zero. An empty MIN is NULL. Compare
        # IS TRUE with an ordinary equality, a bound integer and a bare test.
        tests = ("{}", "NOT {}", "{} IS TRUE", "{} IS NOT TRUE", "{} IS FALSE", "{} IS NOT FALSE",
                 "{} = TRUE", "{} IS ?", "{} IS DISTINCT FROM FALSE", "NOT ({} OR count(*)=1)")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, measure, test, cutoff, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                              ("count(*)", "min(id)"), tests,
                                                              (None, -2**63, 1, 4, 2**63-1), (0, 1, 5)):
                value = measure + " FILTER (WHERE id>?)"
                args = [cutoff] + ([1] if "?" in test else []) + [2, offset]
                tail = " ORDER BY y LIMIT ? OFFSET ?"
                sql = f"SELECT y FROM pairs {hint} GROUP BY y HAVING " + test.format(value)
                self.compare_page(ref, db, sql + tail, args)
                sql = (f"SELECT y,count(*) OVER () AS kept,{value} AS hits FROM pairs {hint} GROUP BY y HAVING "
                       + test.format("hits"))
                self.compare_page(ref, db, sql + tail, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_nested_truth(self):
        # Mix bare tests, NULL results and integer comparisons up to the
        # eight-term limit. Vary the shape and invert individual subtrees.
        rng = random.Random(1515)
        values = ("hits", "count(*)", "min(id)", "max(id)", "count(*) FILTER (WHERE id>3)", "count(*)-1")
        tests = ("", " IS TRUE", " IS NOT FALSE", " IS NOT TRUE", " IS FALSE", " = TRUE", " IS DISTINCT FROM FALSE",
                 " >= count(*)", " IN (NULL,TRUE)", " BETWEEN FALSE AND TRUE", " > 0", " <= NULL", " IS NULL")

        def expression(size):
            prefix = rng.choice(("", "NOT ", "NOT NOT ", ""))
            if size == 1:
                return prefix + rng.choice(values) + rng.choice(tests)
            left = rng.randrange(1, size)
            return prefix + "(" + expression(left) + rng.choice((" AND ", " OR ")) + expression(size-left) + ")"

        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(8192):
                hint = rng.choice(("", "INDEXED BY pair_key", "NOT INDEXED"))
                sql = (f"SELECT y,count(*) FILTER (WHERE id>?) AS hits FROM pairs {hint} "
                       f"GROUP BY y HAVING {expression(rng.randrange(1, 9))} ORDER BY y")
                self.compare_page(ref, db, sql, (rng.choice((None, -2, 0, 3, 7)),))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_truth_tables(self):
        # Eight operator sequences and all 81 TRUE/FALSE/NULL assignments.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            n, = ref.execute("SELECT count(*) FROM pairs").fetchone()
            # Default precedence plus the five binary groupings, each with and without outer NOT.
            shapes = ("n=? {} n=? {} n=? {} n=?", "((n=? {} n=?) {} n=?) {} n=?",
                      "(n=? {} (n=? {} n=?)) {} n=?", "(n=? {} n=?) {} (n=? {} n=?)",
                      "n=? {} ((n=? {} n=?) {} n=?)", "n=? {} (n=? {} (n=? {} n=?))")
            for shape, ops, invert in product(shapes, product(("AND", "OR"), repeat=3), (False, True)):
                expr = shape.format(*ops)
                sql = "SELECT count(*) AS n FROM pairs HAVING " + (f"NOT ({expr})" if invert else expr)
                for args in product((n, n+1, None), repeat=4):
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_alternative_pages(self):
        edges = (None, -2**63, 1, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, first, second, boundary, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                                edges, edges, edges, (0, 1, 5)):
                source = f" FROM pairs {hint} GROUP BY y HAVING "
                tail = " ORDER BY y LIMIT ? OFFSET ?"
                sql = ("SELECT y,count(*) OVER () AS kept,count(*) AS n" + source +
                       "max(id) FILTER (WHERE id<=?)>=? OR min(id) FILTER (WHERE id>?) BETWEEN ? AND ? "
                       "AND n>=?" + tail)
                self.compare_page(ref, db, sql, (first, 2, second, boundary, 6, 2, 2, offset))
                sql = ("SELECT y" + source + "count(*) IN (?,NULL) AND min(id)>? "
                       "OR count(*) FILTER (WHERE id>?)>count(*) FILTER (WHERE id<=?) "
                       "OR count(y)=?" + tail)
                self.compare_page(ref, db, sql, (first, second, boundary, boundary, 0, 2, offset))
                sql = ("SELECT y,count(*) OVER () AS kept,count(*) AS n" + source +
                       "(max(id) FILTER (WHERE id<=?)>=? OR min(id) FILTER (WHERE id>?) BETWEEN ? AND ?) "
                       "AND n>=?" + tail)
                self.compare_page(ref, db, sql, (first, 2, second, boundary, 6, 2, 2, offset))
                sql = ("SELECT y" + source + "NOT (count(*) IN (?,NULL) AND (min(id)>? "
                       "OR count(*) FILTER (WHERE id>?)>count(*) FILTER (WHERE id<=?))) "
                       "OR NOT count(y)=?" + tail)
                self.compare_page(ref, db, sql, (first, second, boundary, boundary, 0, 2, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_pair_pages(self):
        ops = ("=", "==", "!=", "<>", ">", "<", ">=", "<=", "IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM")
        edges = (None, -2**63, 1, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, op, first, second, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                          ops, edges, edges, (0, 1, 5)):
                tail = " ORDER BY y LIMIT ? OFFSET ?"
                args = (first, second, 2, offset)
                sql = ("SELECT y,count(*) OVER () AS kept,count(*) FILTER (WHERE id<=?) AS done "
                       f"FROM pairs {hint} GROUP BY y HAVING done {op} count(*) FILTER (WHERE id>?)")
                self.compare_page(ref, db, sql + tail, args)
                sql = (f"SELECT y FROM pairs {hint} GROUP BY y HAVING min(id) FILTER (WHERE id>?) "
                       f"{op} max(id) FILTER (WHERE id<=?)")
                self.compare_page(ref, db, sql + tail, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def mixed_keys(self):
        # Numerically equal keys can have different storage classes. A
        # matching Python value alone would miss a change from 1 to 1.0.
        rng = random.Random(424)
        keys = [None, 0, 0.0, 1, 1.0, -1, -1.0, 1.5, 2, 42.5, "z", "0", "É", b"abc", b""]
        path = self.path.with_name("mixed-keys.db")
        with closing(sqlite3.connect(path)) as db:
            db.executescript("PRAGMA page_size=512; CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); "
                             "CREATE INDEX ix ON t(k)")
            db.executemany("INSERT INTO t VALUES(?,?,?)",
                           [(i, rng.choice(keys), rng.choice([1, -1, None, 0, 2, 3, 7])) for i in range(-120, 121)])
            db.commit()
        return path

    def test_having_mixed_keys(self):
        # A predicate may keep the right group but change which row supplies its key.
        path = self.mixed_keys()
        image = path.read_bytes()
        rng = random.Random(701)
        terms = ("n>?", "count(k)=?", "n IS ?", "n IS NOT DISTINCT FROM ?", "count(*) BETWEEN ? AND ?",
                 "n NOT BETWEEN ? AND ?", "n NOT IN (?,NULL,?)", "count(DISTINCT k) IN (?,?)",
                 "count(*) FILTER (WHERE id<=?)>count(*) FILTER (WHERE id>?)",
                 "min(id) FILTER (WHERE id>?) IS max(id) FILTER (WHERE id<=?)",
                 "min(id) IS NOT max(id)", "n*?>count(k)+?")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(image)) as db:
            for i in range(1000):
                window = "count(*) OVER () AS kept," if i % 2 else ""
                first, *rest = rng.sample(terms, rng.randint(1, 8))
                predicate = first + "".join(rng.choice((" AND ", " OR ")) + term for term in rest)
                args = [rng.choice((None, -42, -1, 0, 1, 3, 5, 7, 10, 16, 21, 122)) for _ in range(predicate.count("?"))]
                args.extend((rng.randint(1, 15), rng.choice((0, 2, 3, 6))))
                for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                    sql = (f"SELECT k,{window}count(*) AS n FROM t {hint} GROUP BY k "
                           f"HAVING {predicate} ORDER BY k LIMIT ? OFFSET ?")
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(path.read_bytes(), image)

    def test_hidden_extremum_pages(self):
        path = self.mixed_keys()
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(image)) as db:
            # SQLite 3.46 folds "min(id) NOT IN ()" before choosing a representative key.
            # Use another always-true predicate on those builds. IDs here stop at 120.
            probe = "EXPLAIN SELECT count(*) FROM t HAVING min(id) NOT IN ()"
            keeps_min = any(row[1] == "AggStep" and row[5] == "min(1)" for row in ref.execute(probe))
            for hint, target, order, cutoff, op, offset in product(
                    ("", "INDEXED BY ix", "NOT INDEXED"), ("count(*)", "count(DISTINCT k)", "sum(v)", "min(id)"),
                    ("count(*)", "count(DISTINCT k)", "max(id)"), (None, -111, 0, 107),
                    ("IS NULL", "IS NOT 0", "IN (1,2,3,4)", "IS DISTINCT FROM 1", "NOT IN ()", "BETWEEN -5 AND 13"),
                    (0, 1, 14)):
                if not keeps_min and target == "min(id)" and op == "NOT IN ()":
                    op = "IS NOT 122"
                sql = (f"SELECT k,count(*) AS n FROM t {hint} GROUP BY k HAVING {target} FILTER (WHERE id>?) {op} "
                       f"ORDER BY {order} FILTER (WHERE id<=?) DESC,k LIMIT 10 OFFSET ?")
                args = (cutoff, 0 if cutoff is None else cutoff - 1, offset)
                if hint == "INDEXED BY ix" and target == "sum(v)":
                    # The forced index lacks v. Keep these refusals out of the comparison total.
                    with self.assertRaisesRegex(rattlesql.OperationalError, "index cannot supply"):
                        db.execute(sql, args)
                else:
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(path.read_bytes(), image)

    def test_hidden_filter_pages(self):
        # Bind different cutoffs in SELECT, WHERE, HAVING and ORDER BY.
        # The window counts the groups that survive both hidden measures.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, col, projection in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                  ("*", "DISTINCT id", "DISTINCT y"),
                                                  ("", ",count(*) OVER () AS survivors")):
                sql = (f"SELECT y,count({col}) FILTER (WHERE id<=?) AS done{projection} FROM pairs {hint} "
                       "WHERE y BETWEEN ? AND ? GROUP BY y "
                       f"HAVING count({col}) FILTER (WHERE id>?) BETWEEN ? AND ? "
                       "AND min(id) FILTER (WHERE id>?) IS NOT ? "
                       f"ORDER BY count({col}) FILTER (WHERE id>?) DESC,y LIMIT ? OFFSET ?")
                for first, second, value, offset in product((None, -2**63, 2, 4, 2**63-1),
                                                             (None, 1, 3, 6), (None, 1, 4), (0, 1)):
                    self.compare_page(ref, db, sql, (first, -1, 2, first, 0, 2, second, value, second, 2, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_identity_pages(self):
        # Rebind one SQL statement between a concrete value and NULL.
        # Equality and IS give different pages for the missing minima.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, op, arg in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                         ("=", "!=", "IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM"),
                                         ("first_id", "max(rowid)", "n", "count(*) / 2")):
                sql = ("SELECT y,count(*) AS n,min(id) FILTER (WHERE id>?) AS first_id "
                       f"FROM pairs {hint} GROUP BY y HAVING {arg} {op} ? "
                       "AND count(*) IS NOT ? ORDER BY n DESC,y LIMIT ? OFFSET ?")
                for cutoff, value, offset in product((None, -2**63, 1, 4, 2**63-1),
                                                      (1, None, 0, -2**63, 2, 2**63-1), (0, 1)):
                    self.compare_page(ref, db, sql, (cutoff, value, 0, 2, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_list_pages(self):
        # Put a possible NULL before a later match. Bind the FILTER and
        # the page on opposite sides of the list, including an empty list.
        picks = ((), (None,), (0,), (1, 1, 2), (None, 1, 2, 3), (3, 1, None),
                 (-2**63, -1, 0, 1, 2**63-1), (*range(100, 163), 1))
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, cutoff, items, negation, offset in product(
                    ("", "INDEXED BY pair_key", "NOT INDEXED"), (None, -2**63, 1, 4, 2**63-1),
                    picks, ("", "NOT "), (0, 1, 2)):
                holders = ",".join("?" for _ in items)
                for arg in ("n", "first_id", "count(DISTINCT y)", "count(*) / 2"):
                    sql = ("SELECT y,count(DISTINCT id) AS n,min(id) FILTER (WHERE id>?) AS first_id "
                           f"FROM pairs {hint} GROUP BY y HAVING {arg} {negation}IN ({holders}) "
                           "AND count(*)>=? ORDER BY n DESC,y LIMIT ? OFFSET ?")
                    self.compare_page(ref, db, sql, (cutoff, *items, 1, 2, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_range_pages(self):
        bounds = (None, -2**63, -1, 0, 1, 2, 4, 2**63-1)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, lo, hi, negation, offset in product(("", "INDEXED BY pair_key", "NOT INDEXED"),
                                                          bounds, bounds, ("", "NOT "), (0, 1, 2)):
                for arg in ("n", "first_id", "count(DISTINCT y)", "count(*) / 2"):
                    sql = ("SELECT y,count(DISTINCT id) AS n,min(id) FILTER (WHERE id>?) AS first_id "
                           f"FROM pairs {hint} GROUP BY y HAVING {arg} {negation}BETWEEN ? AND ? "
                           "AND count(*)>=? ORDER BY y DESC LIMIT 2 OFFSET ?")
                    self.compare_page(ref, db, sql, (3, lo, hi, 1, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_having_null_pages(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint, cutoff, test, direction, offset in product(
                    ("", "INDEXED BY pair_key", "NOT INDEXED"), (None, -2**63, 1, 3, 5, 2**63-1),
                    ("IS NULL", "IS NOT NULL", "ISNULL", "NOTNULL", "NOT NULL"), ("ASC", "DESC"), (0, 1, 2)):
                sql = (f"SELECT y,min(id) FILTER (WHERE id>?) AS next_id FROM pairs {hint} "
                       f"GROUP BY y HAVING next_id {test} AND count(*)>0 ORDER BY y {direction} LIMIT 2 OFFSET ?")
                self.compare_page(ref, db, sql, (cutoff, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_grouped_flag_pages(self):
        # A filter can exclude all rows from a measure without removing the group.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for source, lo, hi, stop, offset in product(
                    ("cutoffs", "(SELECT id,x,r FROM cutoffs) q"),
                    (None, -1, 0, 2**53), (None, -1, 1, 2**53+1), (None, 0, 3, 10), (0, 1, 2)):
                for op in ("BETWEEN", "NOT BETWEEN"):
                    sql = (f"SELECT x {op} ? AND ? AS f,count(x),sum(id) FILTER (WHERE id<?) AS n,"
                           f"avg(id),total(id) FILTER (WHERE x IS NULL) FROM {source} "
                           "GROUP BY f HAVING count(*)>=1 ORDER BY n DESC,f LIMIT 2 OFFSET ?")
                    self.compare_page(ref, db, sql, (lo, hi, stop, offset))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_column_flag_pages(self):
        # Exercise hidden sort keys and both operands of each projected
        # comparison after an index lookup, including repeated NULLs.
        ops = ("=", "==", "<>", "!=", "<", "<=", ">", ">=", "IS", "IS NOT",
               "IS DISTINCT FROM", "IS NOT DISTINCT FROM")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for op, rhs, hint, key in product(ops, ("x", "r", "id", "y"),
                                               ("", "INDEXED BY pair_key", "NOT INDEXED"), (None, 2)):
                fields = f"y {op} {rhs} AS a, {rhs} {op} y AS b"
                base = f"FROM pairs {hint} WHERE y IS ?"
                self.compare_page(ref, db, f"SELECT id,{fields} {base} ORDER BY id LIMIT ?", (key, 8))
                self.compare_page(ref, db, f"SELECT id,{fields} {base} ORDER BY a DESC,b,id LIMIT ?", (key, 3))
            for op, lhs, rhs in product(ops, ("raw", "b"), ("b", "raw")):
                sql = (f"SELECT a.{lhs} {op} b.{rhs} AS flag,count(*) FROM sample a "
                       "LEFT JOIN sample b ON b.id=a.n WHERE a.id>=? GROUP BY 1 ORDER BY flag")
                self.compare_page(ref, db, sql, (1,))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_column_identity_pages(self):
        # Sorting an IS join must find the entire NULL run. Residual ON
        # tests control padding and WHERE must see the padded fields.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for mode, op, (x, y), start in product(
                    ("INNER", "LEFT", "RIGHT", "FULL"), ("=", "IS", "IS NOT DISTINCT FROM"),
                    (("x", "y"), ("r", "x"), ("id", "y"), ("x", "id"), ("y", "y")), (0, 3)):
                sql = (f"SELECT a.id,b.id,a.{x},b.{y} FROM pairs a {mode} JOIN pairs b "
                       f"ON b.{y} {op} a.{x} AND a.id>? WHERE a.y IS DISTINCT FROM b.x OR b.r IS ? "
                       "ORDER BY a.id,b.id LIMIT ? OFFSET ?")
                self.compare_page(ref, db, sql, (start, None, 6, start))
            for op, (a, b) in product(("IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM"),
                                     (("raw", "raw"), ("b", "raw"), ("s", "s"))):
                sql = (f"SELECT l.id,r.id,l.{a},r.{b} FROM sample l JOIN sample r ON l.{a} {op} r.{b} "
                       "WHERE l.id<? ORDER BY l.id,r.id LIMIT ? OFFSET ?")
                self.compare_page(ref, db, sql, (20, 60, 1))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_identity_pages(self):
        # Check NULLs on both sides, integer/REAL boundaries, mixed binary
        # keys and declared text collations under nested AND, OR and NOT.
        ops = ("IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM")
        numeric = (None, -2**63, 2**63-1, 2**53+1, -1, -2, 0, 1, 4, 2, 3, 7)
        mixed = (None, "A\0c", "a\0b ", "7 ", "7", "", b"", b"\0\xff", b"a\0b")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for col, op, val in product(("x", "y", "r", "id"), ops, numeric):
                for expr in (f"{col} {op} ?", f"NOT ({col} {op} ?)", f"({col} {op} ? OR y IS NULL) AND x IS NOT 1"):
                    for hint in ("", "NOT INDEXED"):
                        sql = f"SELECT id,x,y,r FROM pairs {hint} WHERE {expr} ORDER BY id LIMIT ? OFFSET ?"
                        self.compare_page(ref, db, sql, (val, 5, 0))
            for col, op, val in product(("raw", "s", "trimmed", "insensitive"), ops, mixed):
                for expr in (f"{col} {op} ?", f"NOT ({col} {op} ?)"):
                    sql = f"SELECT id,raw FROM sample WHERE {expr} ORDER BY id DESC LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, sql, (val, 18, 0))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_null_key_pages(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for key, op, rest, order, offset in product(
                (None, -1, 0, 1, 2, 3), ("IS", "IS NOT DISTINCT FROM"),
                ("", " AND (x IS NULL OR x>=?)", " AND NOT (x IS ? OR r IS NULL)"),
                ("id", "id DESC", "r,id DESC", "y,id"), (0, 1, 3)
            ):
                args = [key] + ([1] if rest else []) + [2, offset]
                for hint in ("", "NOT INDEXED", "INDEXED BY pair_key"):
                    sql = (f"SELECT id,x,y,r FROM pairs {hint} WHERE y {op} ?{rest} "
                           f"ORDER BY {order} LIMIT ? OFFSET ?")
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_index_filter_pages(self):
        # NULL in an OR arm can leave the result unknown. Only the outer
        # equality can be consumed by the secondary index.
        rng = random.Random(547)
        tests = ("(id=? OR x>?)", "NOT (x=? OR id<?)", "((x<? AND y=1) OR (x IS NULL AND id>?))",
                 "(y=? OR id>=?)", "(id=? OR x IS NULL OR x>?)", "(NOT (id=?) OR y=?)")
        values = [None, -2**63, 2**63-1, -1, 0, 1, 2, 4, 7]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for i in range(2048):
                expr = rng.choice(tests)
                key = rng.choice([-1, 0, 1, 2, 2, 3])
                args = rng.choices(values, k=2)
                pred = f"{expr} AND y=?" if i % 2 else f"y=? AND {expr}"
                args.insert(2 if i % 2 else 0, key)
                args.extend([rng.randrange(1, 5), rng.choice([0, 0, 1, 2])])
                order = rng.choice(("id", "id DESC", "x,id", "r DESC,id"))
                for hint in ("", "NOT INDEXED", "INDEXED BY pair_key"):
                    sql = f"SELECT id,x,y,r FROM pairs {hint} WHERE {pred} ORDER BY {order} LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_intersected_join_pages(self):
        values = (None, -2**63, 0, 1, 2, 4, 5, 7, 8, 2**63-1)
        rng = random.Random(731)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for i in range(2048):
                mode = rng.choice(("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"))
                join = rng.choice(("b.id=a.id-?", "b.id=a.id+?", "a.id=b.id+?", "a.y=b.x AND a.id>=?"))
                predicates = ["a.id>=?", "a.id<?", "b.id BETWEEN ? AND ?",
                              "a.id IN (?,?,?,NULL)", "b.id IN (?,?,?)",
                              "(a.x>? OR b.id IS NULL)", "NOT (b.id>? OR a.id=?)", "a.y=?"]
                if i % 2:
                    where = " AND ".join(rng.sample(predicates, rng.randint(2, 6)))
                    bounds = rng.choices(values, k=where.count("?"))
                else:
                    # Include overlapping bounds regularly. Unconstrained
                    # random endpoints mostly produce empty pages.
                    where = "a.id>=? AND a.id<=? AND a.id IN (?,?,?,?,NULL) AND (b.id>? OR b.id IS NULL)"
                    bounds = [rng.choice(values[1:5]), rng.choice(values[6:]), *rng.sample(range(1, 8), 4),
                              rng.randint(-1, 3)]
                sql = (f"SELECT a.id,b.id,a.y IS b.x FROM pairs a {mode} pairs b ON {join} "
                       f"WHERE {where} ORDER BY a.id,b.id LIMIT ? OFFSET ?")
                args = [rng.randint(-3, 3), *bounds, 4, i % 3]
                self.compare_page(ref, db, sql, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_offset_pages(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for mode, expr, amount, lo, hi in product(
                    ("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"),
                    ("b.id=a.id-?", "a.id=b.id+?", "b.id-?=a.id", "a.id+?=b.id"),
                    (-7, -1, 0, 1, 2, 2**63-1), (-1, 2, 6), (3, 7)):
                sql = (f"SELECT a.id,b.id,a.y IS b.y FROM pairs a {mode} pairs b ON {expr} "
                       "WHERE a.id BETWEEN ? AND ? AND (a.r IS DISTINCT FROM b.x OR b.y IS NULL) "
                       "ORDER BY a.id,b.id LIMIT ? OFFSET ?")
                self.compare_page(ref, db, sql, (amount, lo, hi, 4, 1))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_join_prefix_pages(self):
        # Vary the smaller side. A prefix can repeat a primary key or
        # contain NULLs supplied by a prior outer join. Order every tie
        # before pagination so a change in the probe order cannot hide it.
        rng = random.Random(71853)
        keys = [None, None, -9, 1, 1, 2, 3, 4, 99]
        with closing(sqlite3.connect(self.path.with_name("orders.db"))) as db:
            db.executescript("""
                CREATE TABLE picks(id INTEGER PRIMARY KEY, purchase INTEGER);
                CREATE TABLE orders(id INTEGER PRIMARY KEY, owner INTEGER);
                CREATE TABLE links(id INTEGER PRIMARY KEY, purchase INTEGER, item INTEGER);
                CREATE TABLE items(id INTEGER PRIMARY KEY, name TEXT);
                INSERT INTO items VALUES(1,'x'),(2,'y'),(3,NULL);
                INSERT INTO orders VALUES(-9,NULL),(1,7),(2,9),(3,7),(4,11);
            """)
            for sample in range(24):
                db.executescript("DELETE FROM picks; DELETE FROM links;")
                n = rng.choice([0, 1, 2, 3, 4, 5, 7, 11, 17])
                m = rng.choice([0, 1, 2, 4, 6, 12, 18, 20])
                db.executemany("INSERT INTO picks VALUES(?,?)", [(i, rng.choice(keys)) for i in range(n)])
                db.executemany("INSERT INTO links VALUES(?,?,?)",
                               [(i, rng.choice(keys), rng.choice([1, 2, 3, 4, None])) for i in range(m)])
                db.commit()
                image = self.path.with_name("orders.db").read_bytes()
                for first, op, guard, last in product(("INNER", "LEFT", "FULL"), ("IS", "="),
                        ("", " AND o.owner=7", " AND l.item>1"), ("INNER", "LEFT")):
                    sql = ("SELECT a.id AS p,o.id AS ord,l.id AS link,i.name AS name "
                           f"FROM (SELECT id,purchase FROM picks) a {first} JOIN orders o ON o.id=a.purchase "
                           f"INNER JOIN links l ON o.id {op} l.purchase{guard} "
                           f"{last} JOIN items i ON i.id=l.item ORDER BY p,ord,link,name LIMIT ? OFFSET ?")
                    with self.subTest(sample=sample, sql=sql):
                        expected = db.execute(sql, (17, 1))
                        rows, columns = [], []
                        rattlesql.visit_image(image, sql, rows.append, (17, 1), on_columns=columns.append)
                        self.assertEqual(columns, [tuple(c[0] for c in expected.description)])
                        self.assertEqual(typed(rows), typed(expected))

    def test_join_filter_pages(self):
        # Both rowid directions, repeated keys and an ON condition that
        # rejects a real match before WHERE sees the NULL extension.
        rng = random.Random(326)
        values = [None, -2**63, 2**63-1, 0, -1, 1, 2, 3, 4, 5, 6, 7, 8]
        links = ("a.y=b.id", "a.id=b.y", "a.y=b.y", "a.id=b.id AND a.y<>2")
        filters = ("a.id=? AND b.id=?", "a.y=? AND b.y=?", "a.id=? AND a.y%?=0",
                   "a.y=? AND b.id=? AND a.id>1", "b.id=? AND (b.y=? OR a.id>2)",
                   "NOT (b.id=? AND a.y=?)", "a.id=? OR b.id=?", "a.id=? AND b.y IS NULL AND a.id>?",
                   "a.id=? AND (a.y=? OR b.id>2)", "((a.id=? AND b.y>0) OR b.id IS NULL) AND a.y=?",
                   "NOT (b.id=? OR a.y=2) AND a.id=?", "a.id=? AND NOT (b.id=? AND a.y IS NOT NULL)")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for mode, link, condition in product(("INNER", "LEFT", "FULL", "RIGHT"), links, filters):
                sql = (f"SELECT a.id,b.id FROM pairs a {mode} JOIN pairs b ON {link} "
                       f"WHERE {condition} ORDER BY a.id,b.id LIMIT ? OFFSET ?")
                for _ in range(32):
                    args = [rng.choice(values), rng.choice(values), rng.randrange(1, 10),
                            rng.choice((0, 0, 0, 0, 1, 2))]
                    self.compare_page(ref, db, sql, args)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_membership_scan_order(self):
        # Without a specified order compare the entire multiset. Check
        # pagination against this reader's own order, including duplicates.
        sql = ("SELECT ? AS src,id,s FROM sample WHERE s IN (SELECT label FROM names WHERE id>?) "
               "UNION ALL SELECT ?,id,label FROM names WHERE label IN (SELECT s FROM sample WHERE id>?)")
        args = ["sample", 0, "names", 1]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref:
            expected = ref.execute(sql, args).fetchall()
        for read, source in ((rattlesql.query, self.path), (rattlesql.query_image, self.image)):
            rows = read(source, sql, args)
            self.assertCountEqual([tuple((type(v), v) for v in row) for row in rows],
                                  [tuple((type(v), v) for v in row) for row in expected])
            self.assertEqual(read(source, sql + " LIMIT ? OFFSET ?", [*args, 5, 1]), rows[1:6])

    def test_union_pages(self):
        # Page across every pair of scans, misses, summaries and projections.
        # OFFSET consumes result rows, including an empty input's COUNT.
        arms = [
            ("SELECT ? AS tag,?", ["tag", b""]),
            ("SELECT ?,id FROM names WHERE id<?", [b"", 0]),
            ("SELECT ? AS source,label FROM names WHERE id<?", [None, 4]),
            ("SELECT ?,raw FROM sample WHERE raw=?", [-2**63, "a\0b"]),
            ("SELECT ?,count(*) AS n FROM names WHERE id>=?", ["none", 90]),
            ("SELECT ? AS tag,sum(n) AS n FROM sample WHERE id=?", ["absent", -1]),
            ("SELECT ?,row_number() OVER (ORDER BY id) FROM names WHERE id<=?", [b"\0", 2]),
            ("SELECT ?,id FROM (SELECT id FROM names ORDER BY id DESC LIMIT ?) q", ["雪", 2]),
        ]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for (left, a), (right, b), take, skip in product(arms, arms, (0, 1, 2, 8), (0, 1, 3, 8)):
                sql = f"{left} UNION ALL {right} LIMIT ? OFFSET ?"
                args = a + b + [take, skip]
                self.compare_page(ref, db, sql, args)
                for keys in ("2 DESC NULLS FIRST,1", "1 COLLATE NOCASE NULLS LAST,2 DESC"):
                    sql = f"{left} UNION ALL {right} ORDER BY {keys} LIMIT ? OFFSET ?"
                    self.compare_page(ref, db, sql, args)

    def test_union_storage_order(self):
        # A literal leaves the result collation open. An empty SELECT
        # can supply it. The last two keys distinguish ties in every arm.
        path = self.path.with_name("mixed.db")
        values = [1, 1.0, 2, 2**63-1, -2**63, 2**53+1, 2**53, 0, -90, 999, 1.5, 0.5]
        labels = ["A", "a", "B", "B ", "b", "a ", "C", "z", "Z", None, "α", "A\0b"]
        with closing(sqlite3.connect(path)) as setup:
            setup.execute("CREATE TABLE t(id INTEGER PRIMARY KEY,a TEXT,b TEXT COLLATE NOCASE,"
                          "c TEXT COLLATE RTRIM,n,r REAL)")
            setup.executemany("INSERT INTO t VALUES(?,?,?,?,?,?)", [
                (i, s, s, s, n, float(n)) for i, (s, n) in enumerate(zip(labels, values))
            ])
            setup.commit()
        rng = random.Random(10)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(path.read_bytes())) as db:
            for _ in range(5000):
                arms = []
                for i in range(rng.randint(2, 5)):
                    key = rng.choice(["a", "b", "c", "n", "r", "id", "rowid", "lower(b)", "NULL",
                                      "'z'", "1.0", "count(*)"])
                    tie = "2" if key == "count(*)" else "id"
                    where = rng.choice([" WHERE 0", " WHERE id>=2", ""])
                    arms.append(f"SELECT {key} AS k,{tie} AS x,{i} AS y FROM t{where}")
                order = rng.choice(["k", "1", "k", "k COLLATE NOCASE", "1 COLLATE BINARY", "1 COLLATE RTRIM"])
                direction = rng.choice([" DESC", " ASC NULLS LAST", " DESC NULLS FIRST", ""])
                page = rng.choice(["", " LIMIT 3", " LIMIT 7 OFFSET 4"])
                sql = " UNION ALL ".join(arms) + f" ORDER BY {order}{direction},x,y{page}"
                self.compare_page(ref, db, sql, [])

    def test_set_pages(self):
        # The second column makes each input unique. Repeated keys
        # across SELECTs can still have different storage classes.
        rng = random.Random(937)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(4000):
                sql, args = "", []
                count = rng.randint(2, 8)
                keys = (["raw", "s", "b", "n", "insensitive", "trimmed"] if count <= 3 else
                        rng.choice([["raw", "s", "b", "n"], ["insensitive"], ["trimmed"]]))
                for i in range(count):
                    if i:
                        sql += rng.choice([" UNION ", " INTERSECT ", " EXCEPT "])
                    key = rng.choice(keys + ["1.0", "1", "NULL", "?"])
                    if key == "?":
                        args.append(rng.choice([None, "A", b"A", "a\\0b", 7, 2**53+1]))
                    sql += f"SELECT {key} AS k,id FROM sample WHERE id<?"
                    args.append(rng.choice([0, 5, 9, 18]))
                order = rng.choice(["", " ORDER BY id", " ORDER BY k DESC NULLS FIRST,id",
                                    " ORDER BY k COLLATE BINARY,id", " ORDER BY 2 DESC,1"])
                self.compare_page(ref, db, sql + order + " LIMIT ? OFFSET ?",
                                  args + [rng.choice([1, 9, 100]), rng.choice([0, 3])])

    def test_mixed_pages(self):
        # Vary the last duplicate-removing step and cross the boundary
        # into a trailing UNION ALL with both LIMIT and OFFSET.
        rng = random.Random(974)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for case in range(4000):
                ops = [rng.choice(["UNION", "EXCEPT", "INTERSECT"]), "UNION ALL"]
                # Keep the original 3,000 cases and exercise every new width.
                extra = rng.randrange(6) if case < 3000 else 6 + case % 8
                ops.extend(rng.choices(["UNION", "EXCEPT", "INTERSECT", "UNION ALL"], k=extra))
                rng.shuffle(ops)
                sql, args = "", []
                for op in [""] + ops:
                    if op:
                        sql += " " + op + " "
                    key = rng.choice(["s", "raw", "b", "n", "NULL", "7", "id"])
                    sql += f"SELECT {key} AS k,id FROM sample WHERE id" + rng.choice(["<?", ">=?"])
                    args.append(rng.choice([0, 2, 5, 15, 18]))
                order = rng.choice(["", " ORDER BY k,id", " ORDER BY 1 DESC NULLS FIRST,2 DESC",
                                    " ORDER BY 2,1 COLLATE NOCASE"])
                self.compare_page(ref, db, sql + order + " LIMIT ? OFFSET ?",
                                  args + [rng.choice([1, 9, 100]), rng.choice([0, 2, 11, 37])])

    def test_compound_pages(self):
        # Keep the sort keys inside the subquery, including when an
        # outer projection drops one of them. Bind both LIMIT spellings.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            pages = [(0, 0), (1, 0), (7, 2), (16, 1), (21, 15), (50, 41)]
            for op, mixed in product(["UNION", "UNION ALL", "INTERSECT", "EXCEPT"], [False, True]):
                inner = (f"SELECT s AS k,id FROM sample WHERE id<? {op} "
                         "SELECT s,id FROM sample WHERE id>=?")
                if mixed:
                    inner += " UNION ALL SELECT b,id FROM sample"
                inner += " ORDER BY id,k LIMIT ? OFFSET ?"
                for cols in ["q.id,q.k", "q.k AS val", "q.*", "count(*) AS total"]:
                    sql = f"SELECT {cols} FROM ({inner}) q LIMIT ?,?"
                    for (take, skip), (n, start) in product(pages, repeat=2):
                        self.compare_page(ref, db, sql, [12, 4, take, skip, start, n])

    def test_numeric_predicate_pages(self):
        rng = random.Random(6613)
        values = [0, None, 1, -1, 2, 7, -4, 2**63-1, -2**63]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for i in range(4096):
                op = rng.choice(["+", "-", "*", "/", "%", "&", "|", "<<", ">>"])
                a, b = rng.sample(["x", "y", "id", "r", "rowid"], 2)
                expr = rng.choice([f"{a}{op}{b}", f"{a}{op}?", f"?{op}{b}"])
                args = rng.choices(values, k=expr.count("?"))
                if i % 2:
                    stmt = (f"SELECT count(*) FILTER (WHERE {expr}),count(*) FILTER (WHERE NOT {expr}),"
                            f"count(*) FILTER (WHERE ({expr}) IS NULL) FROM pairs WHERE id>=?")
                    self.compare_page(ref, db, stmt, args * 3 + [rng.randrange(9)])
                else:
                    pred = rng.choice([f"({expr})>?", f"({expr}<? OR x IS NULL)", f"NOT ({expr}=?)"])
                    stmt = (f"SELECT id FROM pairs WHERE {pred} AND id>=? "
                            "ORDER BY id LIMIT ? OFFSET ?")
                    self.compare_page(ref, db, stmt, args + [rng.choice(values), rng.randrange(6), 4, rng.randrange(4)])

    def test_numeric_key_pages(self):
        rng = random.Random(4401)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1536):
                op = rng.choice(["+", "-", "*", "/", "%", "&", "|", "<<", ">>"])
                col = rng.choice(["id", "x", "y", "r"])
                right, left = f"{col}{op}?", f"?{op}{col}"
                key = rng.choice(["a", "2", "b", right, left])
                sql = (f"SELECT id,{right} AS a,{left} AS b FROM pairs WHERE id>=? "
                       f"ORDER BY {key} DESC NULLS LAST,b,id LIMIT ? OFFSET ?")
                args = rng.choices([None, 0, -1, 2, -7, 2**63-1, -2**63], k=2)
                args.append(rng.randrange(5))
                if "?" in key:
                    args.append(rng.choice([args[0], args[1], 11]))
                self.compare_page(ref, db, sql, args + [rng.randrange(9), rng.randrange(5)])

    def test_date_modifier_errors(self):
        for modifier, args, code in (
            ("'1 month'", [], "RSQL_SQL"), ("?", ["1 month"], "RSQL_BIND"),
            ("?,'weekday 7'", ["1 day"], "RSQL_SQL"), ("'1 day',?", ["weekday 7"], "RSQL_BIND"),
            ("'1 month',?", ["weekday 1"], "RSQL_SQL"),
        ):
            for sql in (f"SELECT date(stamp,{modifier}) FROM dates WHERE id<0",
                        f"SELECT id FROM dates WHERE date(stamp,{modifier}) IS NULL"):
                with self.subTest(sql=sql), self.assertRaises(rattlesql.OperationalError) as err:
                    rattlesql.visit_image(self.image, sql, self.fail, args, on_columns=self.fail)
                self.assertEqual(err.exception.code, code)

    def test_derived_date_filters(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for test, args in ((" IS NULL", []), ("=date(?)", ["2024-03-01T00:30+01:00"]),
                                   (" LIKE ?", ["2024-01-%"]), (" NOT IN (?,NULL)", ["2024-01-01"]),
                                   (" BETWEEN ? AND ?", ["2024-01-01", "2024-02-29"])):
                    sql = (f"WITH q AS {hint} (SELECT id,stamp FROM dates ORDER BY id LIMIT ? OFFSET ?) "
                           f"SELECT id,date(stamp) AS day FROM q WHERE date(q.stamp){test} ORDER BY id LIMIT ?")
                    for offset in (0, 1, 4, 7):
                        self.compare_page(ref, db, sql, [7, offset] + args + [5])

                sql = (f"WITH q AS {hint} (SELECT id,stamp FROM dates ORDER BY id LIMIT ? OFFSET ?) "
                       "SELECT id,date(stamp,?) AS due FROM q WHERE date(q.stamp,?) BETWEEN ? AND ? ORDER BY id LIMIT ?")
                for shift in ("+1 DAY", "-1 days", "0 days", None):
                    for offset in (0, 1, 4, 7):
                        self.compare_page(ref, db, sql, [7, offset, "+14 days", shift, "2024-01-01", "2024-02-29", 5])

    def test_derived_time_filters(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for test, args in (("", []), (" IS NULL", []), ("=time(?)", ["01:30:45+03:00"]),
                                   (" LIKE ?", ["%:30:45"]), (" IN (?,NULL)", ["12:00:00"]),
                                   (" BETWEEN ? AND ?", ["00:00:00", "02:30:45"]), (">=?", [None])):
                    for prefix in ("", "NOT "):
                        sql = (f"WITH q AS {hint} (SELECT id,stamp FROM clocks ORDER BY id LIMIT ? OFFSET ?) "
                               f"SELECT id,stamp FROM q WHERE {prefix}(time(q.stamp){test} OR id=?) "
                               "ORDER BY id LIMIT ? OFFSET ?")
                        for offset in (0, 1, 4, 9):
                            self.compare_page(ref, db, sql, [9, offset] + args + [3, 5, offset % 2])

    def test_storage_filters(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for table, col in (("sample", "raw"), ("pairs", "r")):
                for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                    for label in ("null", "integer", "real", "text", "blob", "TEXT", None):
                        for test in ("=?", " IS NOT ?", " IN (?,NULL)", " LIKE ?", ">=?"):
                            sql = (f"WITH q AS {hint} (SELECT id,{col} FROM {table} ORDER BY id LIMIT ?) "
                                   f"SELECT id,{col} FROM q WHERE typeof(q.{col}){test} ORDER BY id LIMIT ? OFFSET ?")
                            self.compare_page(ref, db, sql, [18, label, 10, 0])

    def test_derived_lengths(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for col in ("id", "q.raw", "s", "q.b"):
                    for fn in ("length", "octet_length"):
                        for test, args in ((" IS NULL", []), ("=?", [0]), (" IN (?,NULL)", [1]),
                                           (" BETWEEN ? AND ?", [2, 5]), (">?", [1024]), (" IS NOT ?", [None])):
                            sql = (f"WITH q AS {hint} (SELECT id,raw,s,b FROM sample ORDER BY id LIMIT ?) "
                                   f"SELECT id,raw FROM q WHERE NOT ({fn}({col}){test} OR id=?) "
                                   "ORDER BY id LIMIT ? OFFSET ?")
                            self.compare_page(ref, db, sql, [18] + args + [3, 12, 1])

    def test_derived_pattern_calls(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for op, wild in (("like", "%"), ("glob", "*")):
                    for pattern, args in (("q.city", []), ("?", [None]), ("?", ["a" + wild]),
                                          ("concat(?,city,?)", [wild, None])):
                        for test, values in (("", []), (" IS NULL", []), ("=?", [0]), (" IN (?,NULL)", [1]),
                                             (" BETWEEN ? AND ?", [0, 1]), (" IS NOT ?", [None])):
                            sql = (f"WITH q AS {hint} (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
                                   f"SELECT id,state,city FROM q WHERE {op}({pattern},state){test} OR id=? "
                                   "ORDER BY id LIMIT ? OFFSET ?")
                            self.compare_page(ref, db, sql, [48] + args + values + [3, 12, 1])

    def test_derived_concat_patterns(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for lhs, rhs in (("q.city", "state"), ("state", "q.city")):
                    for op in ("LIKE", "NOT LIKE", "GLOB", "NOT GLOB"):
                        sql = (f"WITH q AS {hint} (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
                               f"SELECT id,state,city FROM q WHERE NOT ({lhs} {op} concat(?,{rhs},?) OR id=?) "
                               "ORDER BY id LIMIT ? OFFSET ?")
                        for a, b in ((None, None), ("%", "%"), ("*", "*"), ("?", None), ("雪", "_"), ("a\0", "*")):
                            self.compare_page(ref, db, sql, [48, a, b, 3, 12, 1])

    def test_derived_patterns(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for lhs, rhs in (("q.city", "state"), ("state", "q.city")):
                    for op in ("LIKE", "NOT LIKE", "GLOB", "NOT GLOB"):
                        for prefix in ("", "NOT "):
                            sql = (f"WITH q AS {hint} (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
                                   f"SELECT id,state,city FROM q WHERE {prefix}({lhs} {op} {rhs} OR id=?) "
                                   "ORDER BY id LIMIT ? OFFSET ?")
                            for size in (0, 7, 48):
                                self.compare_page(ref, db, sql, [size, 3, 12, size % 3])

    def test_derived_in_columns(self):
        columns = ("x", "y", "r", "id")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for lhs in columns:
                    for rhs in columns:
                        for prefix, op in (("", ""), ("NOT ", ""), ("", "NOT "), ("NOT ", "NOT ")):
                            for items in (f"q.{rhs},?", f"?,{rhs},NULL", f"NULL,{rhs}", f"{rhs},{rhs}",
                                          f"{rhs},q.y,x", f"?,{rhs},?", f"{rhs}", f"r,NULL,{rhs},0"):
                                sql = (f"WITH q AS {hint} (SELECT id,x,y,r FROM pairs ORDER BY id LIMIT ?) "
                                       f"SELECT id,x,y,r FROM q WHERE {prefix}({lhs} {op}IN ({items})) "
                                       "ORDER BY id LIMIT ?")
                                self.compare_page(ref, db, sql, [7] + [1, None][:items.count("?")] + [7])

    def test_derived_text_ranges(self):
        bounds = ("q.state", "city", "?")
        values = [None, "", "a", "a\0b", "a\0c", "é", "雪🪐", "甲"*800]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for value in ("state", "q.city"):
                    for lo in bounds:
                        for hi in bounds:
                            for prefix, op in (("", ""), ("NOT ", ""), ("", "NOT "), ("NOT ", "NOT ")):
                                sql = (f"WITH q AS {hint} (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
                                       f"SELECT id,state,city FROM q WHERE {prefix}({value} {op}BETWEEN {lo} AND {hi}) "
                                       "AND id>=? ORDER BY id LIMIT ? OFFSET ?")
                                for i, bound in enumerate(values):
                                    args = [48] + ([bound] if lo == "?" else []) + ([values[-1-i]] if hi == "?" else [])
                                    self.compare_page(ref, db, sql, args + [i, 12, i % 3])

    def test_derived_column_ranges(self):
        columns = ("id", "x", "q.y", "r")
        bounds = (*columns, "?")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for value in columns:
                    for lo in bounds:
                        for hi in bounds:
                            for prefix, op in (("", ""), ("NOT ", ""), ("", "NOT "), ("NOT ", "NOT ")):
                                sql = (f"WITH q AS {hint} (SELECT id,x,y,r FROM pairs ORDER BY id LIMIT ?) "
                                       f"SELECT id,x,y,r FROM q WHERE {prefix}({value} {op}BETWEEN {lo} AND {hi}) "
                                       "AND id>=? ORDER BY ?-id LIMIT ?")
                                args = [7] + ([-1] if lo == "?" else []) + ([3] if hi == "?" else [])
                                self.compare_page(ref, db, sql, args + [1, 0, 7])

    def test_derived_column_comparisons(self):
        rng = random.Random(812)
        operators = ["=", "==", "!=", "<>", "<", "<=", ">", ">=", "IS", "IS NOT",
                     "IS DISTINCT FROM", "IS NOT DISTINCT FROM"]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                for op in operators:
                    for left in ("id", "x", "y", "r"):
                        for right in ("id", "x", "y", "r"):
                            for negate in ("", "NOT "):
                                sql = (f"WITH q AS {hint} (SELECT id,x,y,r FROM pairs ORDER BY id LIMIT ?) "
                                       f"SELECT id,{left} AS a,{right} AS b FROM q "
                                       f"WHERE {negate}(q.{left} {op} q.{right} OR x=?) "
                                       "ORDER BY ?-id LIMIT ? OFFSET ?")
                                args = [rng.randrange(3, 8), rng.randrange(-1, 4), 1, 7, rng.randrange(2)]
                                self.compare_page(ref, db, sql, args)

    def test_derived_groups(self):
        self.compare_derived_groups(False)

    def test_derived_not(self):
        self.compare_derived_groups(True)

    def compare_derived_groups(self, negate):
        rng = random.Random(7133 if negate else 7123)
        terms = ["q.x IS NULL", "y IS NOT NULL", "id BETWEEN ? AND ?", "x NOT BETWEEN ? AND ?",
                 "r>?", "y IN (?,?)", "(x%?)=?", "(?-y)<?", "id>=?", "r/y IS NULL"]

        def expression(depth):
            prefix = rng.choice(["", "NOT ", "NOT NOT "]) if negate else ""
            if not depth or rng.randrange(4) == 0:
                return prefix + rng.choice(terms)
            left = expression(depth - 1)
            right = expression(depth - 1)
            return f"{prefix}({left}{rng.choice([' AND ', ' OR '])}{right})"

        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1536):
                hint = rng.choice(["", "MATERIALIZED", "NOT MATERIALIZED"])
                where = f"({expression(3)} OR {expression(3)}) AND {expression(3)} OR {expression(2)}"
                if negate:
                    where = f"NOT ({where})"
                sql = (f"WITH q AS {hint} (SELECT id,x,y,r FROM pairs ORDER BY id LIMIT ?) "
                       f"SELECT id,x,y,r FROM q WHERE {where} ORDER BY ?-id LIMIT ? OFFSET ?")
                args = [rng.randrange(2, 8)] + [rng.randrange(-2, 6) for _ in range(where.count("?"))]
                self.compare_page(ref, db, sql, args + [1, rng.randrange(1, 8), rng.randrange(3)])

    def test_derived_conditions(self):
        rng = random.Random(711)
        terms = ["q.x IS NULL", "y IS NOT NULL", "id BETWEEN ? AND ?", "x NOT BETWEEN ? AND ?",
                 "r>?", "y IN (?,?)", "x%?=?", "?-y<?", "id>=?", "r/y IS NULL"]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1536):
                hint = rng.choice(["", "MATERIALIZED", "NOT MATERIALIZED"])
                where = rng.choice(terms)
                for _ in range(rng.randrange(1, 7)):
                    where += rng.choice([" AND ", " OR "]) + rng.choice(terms)
                sql = (f"WITH q AS {hint} (SELECT id,x,y,r FROM pairs ORDER BY id LIMIT ?) "
                       f"SELECT id,x,y,r FROM q WHERE {where} ORDER BY ?-id LIMIT ? OFFSET ?")
                args = [rng.randrange(2, 8)] + [rng.randrange(-2, 6) for _ in range(where.count("?"))]
                self.compare_page(ref, db, sql, args + [1, rng.randrange(1, 8), rng.randrange(3)])

    def test_derived_arithmetic_filter(self):
        rng = random.Random(712)
        values = [None, 0, 1, -1, 3, -7, 64, -64, -(2**63), 2**63 - 1]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1200):
                op = rng.choice(["+", "-", "*", "/", "%", "&", "|", "<<", ">>"])
                col = rng.choice(["x", "y", "r"])
                hint = rng.choice(["", "MATERIALIZED", "NOT MATERIALIZED"])
                expr = rng.choice([f"q.n {op} ?", f"(? {op} n)", f"q.n {op} q.y"])
                predicate = rng.choice(["", " IS NULL", ">=?", "<?", " BETWEEN ? AND ?"])
                sql = (f"WITH q AS {hint} (SELECT id,{col} AS n,y FROM pairs ORDER BY id LIMIT ?) "
                       f"SELECT id,n FROM q WHERE {expr}{predicate} ORDER BY ?-n,id LIMIT ? OFFSET ?")
                args = [rng.randrange(2, 8)] + [rng.choice(values) for _ in range((expr + predicate).count("?"))]
                self.compare_page(ref, db, sql, args + [3, rng.randrange(1, 8), rng.randrange(3)])

    def test_derived_arithmetic_order(self):
        rng = random.Random(619)
        values = [None, 0, 1, -1, 3, -7, 64, -64, -(2**63), 2**63 - 1]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1000):
                op = rng.choice(["+", "-", "*", "/", "%", "&", "|", "<<", ">>"])
                col = rng.choice(["x", "y", "r"])
                hint = rng.choice(["", "MATERIALIZED", "NOT MATERIALIZED"])
                keys = [f"q.n {op} ? DESC NULLS FIRST", f"(? {op} n) NULLS LAST", f"q.n {op} q.id"]
                rng.shuffle(keys)
                sql = (f"WITH q AS {hint} (SELECT id,{col} AS n FROM pairs ORDER BY id LIMIT ?) "
                       f"SELECT id,n {op} ? AS a FROM q WHERE id>? ORDER BY {','.join(keys)},id LIMIT ? OFFSET ?")
                args = [rng.randrange(2, 10), rng.choice(values), -10, rng.choice(values),
                        rng.choice(values), rng.randrange(1, 8), rng.randrange(3)]
                self.compare_page(ref, db, sql, args)

    def test_derived_arithmetic_pages(self):
        rng = random.Random(518)
        values = [None, 0, 1, -1, 3, -7, 64, -64, -(2**63), 2**63 - 1]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1000):
                op = rng.choice(["+", "-", "*", "/", "%", "&", "|", "<<", ">>"])
                col = rng.choice(["x", "y", "r"])
                hint = rng.choice(["", "MATERIALIZED", "NOT MATERIALIZED"])
                sql = (f"WITH q AS {hint} (SELECT id,{col} AS n FROM pairs ORDER BY id LIMIT ? OFFSET ?) "
                       f"SELECT q.n {op} ? AS a,(? {op} q.n) AS b,id FROM q ORDER BY a,b,id LIMIT ? OFFSET ?")
                args = [rng.randrange(1, 9), rng.randrange(3), rng.choice(values), rng.choice(values),
                        rng.randrange(8), rng.randrange(3)]
                self.compare_page(ref, db, sql, args)

    def test_arithmetic_pages(self):
        # A right-hand qualifier picks a key on a later arm. Distinguish
        # both inputs and the operator from other projected calculations.
        rng = random.Random(1703)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(2048):
                terms, keys = [], []
                for tag in ("a", "b"):
                    exprs = []
                    for op in rng.sample(["+", "-", "*", "/", "%", "&", "|", "<<", ">>"], 2):
                        lhs, rhs = rng.sample(["id", "x", "y", "r"], 2)
                        exprs += [f"{tag}.{lhs}{op}{tag}.{rhs}", f"{tag}.{rhs}{op}{tag}.{lhs}"]
                    keys.extend(exprs)
                    fields = ",".join(f"{expr} AS k{i}" for i, expr in enumerate(exprs))
                    terms.append(f"SELECT {fields},id FROM pairs {tag} WHERE id<?")
                sql = rng.choice([" UNION ", " EXCEPT ", " INTERSECT ", " UNION ALL "]).join(terms)
                sql += " ORDER BY " + rng.choice(keys) + " DESC NULLS LAST,id,1,2,3,4 LIMIT ? OFFSET ?"
                self.compare_page(ref, db, sql, [rng.randrange(9), rng.randrange(9), 5, rng.randrange(5)])

    def test_compound_keys(self):
        # Try each key against the first input, then against a different
        # projected position on the second. Compare every type and header.
        rng = random.Random(361)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for _ in range(1500):
                selects, keys = [], []
                for tag, table, column in (("x", "names", "label"), ("y", "names", "label")):
                    outputs = [f"{tag}.id", f"{tag}.{column}"]
                    for fn in rng.sample(["upper", "lower", "length", "typeof"], 2):
                        outputs.append(f"{fn}({tag}.{column})")
                    rng.shuffle(outputs)
                    keys.extend(outputs)
                    fields = ", ".join(f"{expr} AS c{i}" for i, expr in enumerate(outputs))
                    selects.append(f"SELECT {fields} FROM {table} {tag} WHERE id<?")
                sql = rng.choice([" UNION ", " UNION ALL ", " EXCEPT "]).join(selects)
                sql += " ORDER BY " + rng.choice(keys) + " DESC NULLS FIRST,1,2,3,4 LIMIT ? OFFSET ?"
                self.compare_page(ref, db, sql, [rng.randrange(11), rng.randrange(11), 9, rng.randrange(3)])

    def test_labelled_count_pages(self):
        # LIMIT and OFFSET apply once to the result, even on an empty
        # input or an index miss. Vary the label's storage class.
        labels = (b"\x00", "雪\0", None, 2**63-1)
        scans = [("", []), (" WHERE id>?", [99]), (" WHERE id<?", [4]), (" WHERE id=?", [1]),
                 (" WHERE s=?", ["a\0b"]), (" INDEXED BY words WHERE s=?", ["missing"]),
                 (" NOT INDEXED WHERE s=?", ["a\0b"]), (" WHERE id IN (?,?,?)", [1, 2, 2])]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref, \
                closing(rattlesql.connect_image(self.image)) as db:
            for tag, (scan, args), take, skip in product(labels, scans, range(4), range(4)):
                sql = "SELECT ? AS k,count(*) AS n,? - count(*) AS delta FROM sample" + scan
                sql += " ORDER BY n,k LIMIT ? OFFSET ?"
                self.compare_page(ref, db, sql, [tag, 12, *args, take, skip])

    def test_labelled_count_budget(self):
        payload = bytes(1 << 20)
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            for n in (16, 17):
                sql = "SELECT count(*)," + ",".join(["?"] * n) + " FROM sample WHERE id<0"
                if n == 16:
                    rows = []
                    self.assertTrue(visit(source, sql, rows.append, [payload] * n))
                    self.assertEqual(rows, [(0,) + (payload,) * n])
                else:
                    with self.assertRaisesRegex(rattlesql.OperationalError, "group payload limit"):
                        visit(source, sql, self.fail, [payload] * n)

    def test_numbered_union(self):
        # Each arm takes a local slice. Check slot identity and labels even
        # when the first arm leaves a gap that the second one fills.
        values = [None, "雪", b"\0", 2**63-1, "", -2**63]
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for markers in product(("?", "?1", "?2", "?03"), repeat=4):
                sql = "SELECT %s,%s UNION ALL SELECT %s,%s" % markers
                high = 0
                for marker in markers:
                    high = high + 1 if marker == "?" else max(high, int(marker[1:]))
                args = values[:high]
                oracle = db.execute(sql, args)
                names = [d[0] for d in oracle.description]
                rows = typed(oracle.fetchall())
                for connect, source in ((rattlesql.connect, self.path), (rattlesql.connect_image, self.image)):
                    with self.subTest(sql=sql, api=connect.__name__), closing(connect(source)) as reader:
                        cursor = reader.cursor()
                        cursor.execute(sql, args)
                        self.assertEqual([d[0] for d in cursor.description], names)
                        self.assertEqual(typed(cursor.fetchall()), rows)

    def test_numbered_limits(self):
        payload = bytes(1 << 20)
        args = [None] * 32765 + [42]
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            rows = []
            self.assertTrue(visit(source, "SELECT ?32766", rows.append, args))
            self.assertEqual(rows, [(42,)])
            for sql in ("SELECT ?32766,?", "SELECT " + ",".join(["?1"] * 32767)):
                with self.assertRaisesRegex(rattlesql.OperationalError, "parameter limit"):
                    visit(source, sql, self.fail, args)
            for n in (16, 17):
                sql = "SELECT " + ",".join(["?1"] * n) + " WHERE 0"
                if n == 16:
                    self.assertTrue(visit(source, sql, self.fail, [payload]))
                else:
                    with self.assertRaisesRegex(rattlesql.OperationalError, "numbered parameter byte limit"):
                        visit(source, sql, self.fail, [payload])

    def test_frame_parameter_budget(self):
        # A constant BLOB is a bound operand. Each returned copy still
        # consumes the same space as a value read from a selected row.
        payload = bytes(1024 * 1024)
        sql = "SELECT first_value(?) OVER (ORDER BY id) FROM sample LIMIT ?"
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            sizes = []
            self.assertTrue(visit(source, sql, lambda row: sizes.append(len(row[0])), [payload, 16]))
            self.assertEqual(sizes, [len(payload)] * 16)
            with self.assertRaisesRegex(rattlesql.OperationalError, "payload limit"):
                visit(source, sql, self.fail, [payload, 17])

    def test_aggregate_pairs(self):
        # Use small exact inputs so a mismatch in a computed REAL is visible.
        # Include one all-NULL group and empty windows at both ends.
        path = self.path.with_name("pairs.db")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,n INTEGER)")
            db.executemany("INSERT INTO t VALUES (?,?,?)",
                           [(i, i%11, None if i%4 == 0 or i%11 == 0 else i%9-4) for i in range(47)])
            db.commit()
        image = path.read_bytes()
        rng = random.Random(5829)

        def operand():
            return rng.choice(["", "-", "+"]) + rng.choice([
                "min(n)", "max(n)", "sum(n)", "avg(n)", "total(n)", "count(DISTINCT n)", "count(n)", "count(*)"])

        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for _ in range(5000):
                window = f"(SELECT n,g FROM t ORDER BY id LIMIT {rng.randrange(51)} OFFSET {rng.randrange(8)})"
                source = rng.choice(["t", window])
                left = operand()
                op = rng.choice(["<", "<=", ">", ">=", "=", "<>", "!=", "==", "+", "-", "*", "%", "/"])
                expression = f"{left} {op} {operand()} AS v"
                if rng.randrange(2):
                    sql = f"SELECT g,{expression} FROM {source} WHERE g>=? GROUP BY g ORDER BY v,g"
                else:
                    sql = f"SELECT {expression} FROM {source} WHERE g>=?"
                params = [rng.randrange(13)]
                expected = db.execute(sql, params).fetchall()
                rows = rattlesql.query_image(image, sql, params)
                self.assertEqual(rows, expected, (sql, params))
                for row, reference in zip(rows, expected):
                    self.assertEqual(tuple(map(type, row)), tuple(map(type, reference)), (sql, params))
        self.assertEqual(path.read_bytes(), image)

    def test_filtered_pairs(self):
        # Preserve the order of the two bound predicates. The window reads
        # unfiltered counts even if both operands are filtered counts.
        kinds = ("count(*)", "count(n)", "sum(n)", "avg(n)", "total(n)",
                 "count(DISTINCT n)", "sum(DISTINCT n)", "avg(DISTINCT n)")
        sources = ("t", "(SELECT n,i,g FROM t ORDER BY i LIMIT 91 OFFSET 3) q")
        matches = refused = 0
        for index, layout in enumerate(("", " WITHOUT ROWID")):
            path = self.path.with_name(f"arithmetic{index}.db")
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE t(g INTEGER,n INTEGER,i INTEGER PRIMARY KEY)" + layout)
                db.executemany("INSERT INTO t VALUES(?,?,?)",
                               [(i%11, i%9-4 if i%5 and i%11 else None, i) for i in range(-55, 56)])
                db.commit()
            image = path.read_bytes()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                for left, right, op, source, grouped in product(kinds, kinds, ("-", "+", "/", "<"), sources, (0, 1)):
                    expression = f"-{left} FILTER (WHERE i<?) {op} {right} FILTER (WHERE i>=?) AS result"
                    if grouped:
                        sql = (f"SELECT g,lag(count(*)) OVER (ORDER BY g),{expression} FROM {source} "
                               "WHERE i>=? GROUP BY g ORDER BY result,g")
                    else:
                        sql = f"SELECT count(*) OVER (),{expression},sum(count(*)) OVER () FROM {source} WHERE i>=?"
                    params = [13, 30, -47]
                    if layout and source == "t":
                        # Direct windows still need a rowid. Check that refusal
                        # separately, then exercise the same arithmetic alone.
                        with self.assertRaisesRegex(rattlesql.OperationalError, "rowid table"):
                            rattlesql.visit_image(image, sql, self.fail, params, on_columns=self.fail)
                        refused += 1
                        sql = (f"SELECT g,{expression} FROM t WHERE i>=? GROUP BY g ORDER BY result,g" if grouped
                               else f"SELECT {expression} FROM t WHERE i>=?")
                    expected = db.execute(sql, params).fetchall()
                    rows = rattlesql.query_image(image, sql, params)
                    self.assertEqual(rows, expected, (layout, sql))
                    for row, reference in zip(rows, expected):
                        self.assertEqual(tuple(map(type, row)), tuple(map(type, reference)), (layout, sql))
                    matches += 1
            self.assertEqual(path.read_bytes(), image)
        self.assertEqual((matches, refused), (2048, 512))

    def test_filtered_remainders(self):
        # The hidden divisor and its FILTER must survive projection, even
        # when the same aggregate is used twice with different conditions.
        operands = ("min(a)", "max(b)", "count(*)", "count(DISTINCT a)",
                    "sum(a)", "total(b)", "avg(a)", "avg(DISTINCT b)")
        sources = ("t", "(SELECT a,b,i,g FROM t ORDER BY i LIMIT 95) q")
        left_filters = ("", " FILTER (WHERE mod(i,?))")
        right_filters = ("", " FILTER (WHERE mod(a,b) IS NOT NULL)")
        rng = random.Random(415)
        values = (None, 0, 1, -1, 4, 7.5, 0.125, -0.375)
        data = [(rng.choice(values), rng.choice(values), i % 11, i) for i in range(-50, 76)]
        matches = refused = 0
        for j, layout in enumerate(("", " WITHOUT ROWID")):
            path = self.path.with_name(f"remainders{j}.db")
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA page_size=512")
                db.execute("CREATE TABLE t(a REAL,b REAL,g INTEGER,i INTEGER PRIMARY KEY)" + layout)
                db.executemany("INSERT INTO t VALUES (?,?,?,?)", data)
                db.commit()
            image = path.read_bytes()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                for x, y, a, b, source in product(operands, operands, left_filters, right_filters, sources):
                    sql = f"SELECT g,mod({x}{a},{y}{b}) AS r,count(*) FROM {source} GROUP BY g ORDER BY r,g"
                    params = [3] if a else []
                    expected = typed(db.execute(sql, params))
                    if a and b and x == y and x in ("min(a)", "max(b)"):
                        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated filtered extremum") as error:
                            rattlesql.visit_image(image, sql, self.fail, params, on_columns=self.fail)
                        self.assertEqual(error.exception.code, "RSQL_SQL")
                        refused += 1
                    else:
                        self.assertEqual(typed(rattlesql.query_image(image, sql, params)), expected, (layout, sql))
                        matches += 1
            self.assertEqual(path.read_bytes(), image)
        self.assertEqual((matches, refused), (1016, 8))

    def test_json_sources_and_edits(self):
        # Build raw text so escaped names and duplicate keys survive.
        rng = random.Random(49128)
        labels = ['"a"', '"b"', '"雪"', '"z.z"', '"a1"', '""', r'"\u0061"', r'"x\u0000k"', '"_"']
        atoms = ['true', 'false', 'null', '0', '9.5', '-7', '"雪"', r'"\\\"x\ny"', r'"\u0062"', '""']
        paths = ["$.a", "$.a[#-1]", "$.a.b", "$.x", "$.x[#].a", "$[0]", "$[1]", "$[#]",
                 "$[#-1]", "$[#-2]", '$."z.z"', '$.""', "$"]

        def document(depth=0):
            if depth == 5 or rng.random() >= .60:
                return rng.choice(atoms)
            if rng.random() < .45:
                return "[" + ", ".join(document(depth+1) for _ in range(rng.randrange(5))) + "]"
            fields = [rng.choice(labels) + ": " + document(depth+1) for _ in range(rng.randrange(5))]
            return "{" + ", ".join(fields) + "}"

        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for _ in range(2000):
                target, first, second = document(), document(), document()
                p, q = rng.choices(paths, k=2)
                cases = [
                    ("SELECT * FROM json_each(?)", [target]),
                    ("SELECT * FROM json_each(?,?)", [target, q]),
                    ("SELECT * FROM json_tree(?)", [target]),
                    ("SELECT * FROM json_tree(?,?)", [target, p]),
                    ("SELECT json_patch(?,?)", [target, first]),
                    ("SELECT json_remove(?,?,?)", [target, p, q]),
                ]
                for op in ("json_insert", "json_set", "json_replace"):
                    cases.append((f"SELECT {op}(?,?,json(?),?,json(?))", [target, p, first, q, second]))
                for sql, params in cases:
                    expected = db.execute(sql, params).fetchall()
                    rows = rattlesql.query_image(self.image, sql, params)
                    self.assertEqual(rows, expected, (sql, params))
                    for row, reference in zip(rows, expected):
                        self.assertEqual(tuple(map(type, row)), tuple(map(type, reference)), (sql, params))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_json_each_parameter_errors(self):
        for args, params, code in [
            ("x'5b5d'", [], "RSQL_SQL"), ("?", [b"[]"], "RSQL_BIND"),
            ("'[]','$[-1]'", [], "RSQL_SQL"), ("'[]',?", ["$[-1]"], "RSQL_BIND"),
            ("?,'$[-1]'", ["[]"], "RSQL_SQL"), ("?,?", ["[]", 0], "RSQL_BIND"),
        ]:
            for table in ("json_each", "json_tree"):
                with self.subTest(table=table, args=args), self.assertRaises(rattlesql.OperationalError) as err:
                    rattlesql.query_image(self.image, f"SELECT key FROM {table}({args})", params)
                self.assertEqual(err.exception.code, code)

    def test_data_errors_after_columns(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            for sql, params, name in DATA_ERRORS:
                with self.subTest(sql=sql, visit=visit):
                    columns = []
                    with self.assertRaises(rattlesql.OperationalError) as failed:
                        visit(source, sql, self.fail, params, on_columns=columns.append)
                    self.assertEqual(failed.exception.code, "RSQL_READ")
                    self.assertEqual(columns, [(name,)])

    def test_blob_buffers(self):
        # Turso's test_buffer_protocol_parameter_binds_as_blob, exercised on a closed snapshot.
        sql = "SELECT ?2,?1,?3,?4,?5,?2"
        for source, connect, visit in [(self.path, rattlesql.connect, rattlesql.visit),
                                       (self.image, rattlesql.connect_image, rattlesql.visit_image)]:
            data = bytearray(b"a\0\xffz")
            values = [data, memoryview(data)[1:-1], memoryview(data).cast("H"), memoryview(b""), "end"]
            with closing(sqlite3.connect(":memory:")) as db:
                expected = db.execute(sql, values).fetchall()
            with closing(connect(source)) as reader:
                cursor = reader.execute(sql, values)
                data[:] = b"1234"
                self.assertEqual(typed(cursor.fetchall()), typed(expected))
            data[:] = b"a\0\xffz"
            seen = []
            self.assertTrue(visit(source, sql, seen.append, values))
            self.assertEqual(typed(seen), typed(expected))
            with self.assertRaises(TypeError):
                visit(source, "SELECT ?", self.fail, [memoryview(data)[::2]], on_columns=self.fail)

    def test_rejections_before_callbacks(self):
        for sql, params in REJECTED:
            with self.subTest(sql=sql), self.assertRaises(rattlesql.OperationalError):
                rattlesql.visit(self.path, sql, self.fail, params, on_columns=self.fail)
        sql = "SELECT id FROM sample WHERE raw=?"
        for params in ([1.5], [True], memoryview(b"x"), bytearray(b"x"), b"x", "x"):
            with self.assertRaises(TypeError):
                rattlesql.query_image(self.image, sql, params)
        with self.assertRaises(UnicodeEncodeError):
            rattlesql.query(self.path, sql, ["\ud800"])
        with self.assertRaises(rattlesql.ProgrammingError), closing(rattlesql.connect(self.path)) as db:
            db.execute(sql, [1.5])
