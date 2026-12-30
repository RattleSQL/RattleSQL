from contextlib import closing
import itertools
import json
import random
import sqlite3
import subprocess

from support import BINARY, DatabaseCase


class QueryTests(DatabaseCase):
    def compare(self, *statements):
        db = sqlite3.connect(self.file)
        try:
            for sql in statements:
                with self.subTest(sql=sql):
                    expected = [[{"hex": x.hex()} if isinstance(x, bytes) else x for x in r]
                                for r in db.execute(sql)]
                    actual = [json.loads(r) for r in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    for row, ref in zip(actual, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, ref)))
        finally:
            db.close()

    def test_keyword_references(self):
        for word in ("NULL", "CURRENT_TIME", "CURRENT_DATE", "CURRENT_TIMESTAMP", "CAST", "RAISE",
                     "SELECT", "\ufeffNULL"):
            with self.subTest(word=word):
                self.create(f'CREATE TABLE t("{word}" INTEGER PRIMARY KEY, x INTEGER);'
                            'INSERT INTO t VALUES(1,2),(2,1),(3,3)')
                order = "SELECT x FROM t ORDER BY CASE WHEN {}=2 THEN 1 ELSE 0 END, x"
                self.compare(f'SELECT "{word}" FROM t ORDER BY x', f'SELECT x FROM t WHERE [{word}]=2',
                             order.format(f'`{word}`'))
                self.cli(order.format(word), error=True)
                if word == "NULL":
                    self.compare("SELECT NULL FROM t", "SELECT x FROM t WHERE NULL=2")
                else:
                    self.cli(f"SELECT {word} FROM t", error=True)
                    self.cli(f"SELECT x FROM t WHERE {word}=2", error=True)
                    self.cli(f'SELECT x FROM (SELECT "{word}", x FROM t) WHERE {word}=2', error=True)
                if word in ("CURRENT_TIME", "CURRENT_DATE", "CURRENT_TIMESTAMP", "CAST", "RAISE"):
                    self.compare(f"SELECT t.{word} FROM t ORDER BY x", order.format(f"t.{word}"))

    def test_stored_byte_order_mark(self):
        mark = "\ufeff"
        query = f'SELECT "{mark}p" FROM t'
        self.create(f'CREATE TABLE t({mark}p INTEGER, "{mark}p" INTEGER); INSERT INTO t VALUES(4,5)')
        with closing(sqlite3.connect(self.file)) as db:
            self.assertEqual(db.execute(query).fetchall(), [(5,)])
        self.cli(query, error=True)
        self.cli("PRAGMA table_info(t)", error=True)
        # Inside quotes or an identifier the same character is data.
        self.create(f'CREATE TABLE t(p{mark}q INTEGER, "{mark}p" INTEGER); INSERT INTO t VALUES(4,5)')
        self.compare(query, f'SELECT p{mark}q FROM t')

    def test_recursive_series(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Turso recursive-cte.sqltest: optional keyword and large linear count.
        self.compare(
            "WITH RECURSIVE seq(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM seq WHERE x<10) SELECT x FROM seq",
            "WITH seq(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM seq WHERE x<5) SELECT x FROM seq",
            "WITH seq(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM seq WHERE x<10000) "
            "SELECT count(*),min(x),max(x),sum(x) FROM seq",
            "WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<1000000) SELECT count(*) FROM q",
            "WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<1000000) "
            "SELECT n FROM q LIMIT 3 OFFSET 999997",
            "WITH RECURSIVE q(n) AS (VALUES(-9223372036854775808) UNION ALL "
            "SELECT n+9223372036854775807 FROM q WHERE n<0) SELECT n FROM q",
            "WITH RECURSIVE q(n) AS (VALUES(-1) UNION ALL SELECT n- -9223372036854775808 FROM q WHERE n<0) "
            "SELECT * FROM q")

    def test_recursive_guards(self):
        self.create("CREATE TABLE t(id INTEGER)")
        for seed in (-7, 0, 7):
            for stop in (-6, 0, 6):
                for op in ("<", "<=", ">", ">="):
                    for step in (1, 2, 5):
                        sign = "+" if op.startswith("<") else "-"
                        prefix = (f"WITH RECURSIVE q(n) AS (VALUES({seed}) UNION ALL "
                                  f"SELECT n{sign}{step} FROM q WHERE n{op}{stop}) ")
                        self.compare(prefix + "SELECT n FROM q ORDER BY n",
                                     prefix + "SELECT q.n AS k FROM q WHERE n>=0 ORDER BY k DESC LIMIT 3 OFFSET 1")

    def test_derived_arithmetic_filter(self):
        self.create("""CREATE TABLE numbers(id INTEGER PRIMARY KEY,n INTEGER,r REAL);
            INSERT INTO numbers VALUES(1,NULL,NULL),(2,0,0),(3,-3,2),(4,5,-1.5),
            (5,9223372036854775807,0.5),(6,-9223372036854775808,-2);""")
        for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
            prefix = f"WITH q AS {hint} (SELECT id,n,r FROM numbers ORDER BY id LIMIT 5) "
            self.compare(prefix + "SELECT id FROM q WHERE q.n%2 ORDER BY id",
                         prefix + "SELECT count(*) FROM q WHERE 10/n IS NULL",
                         prefix + "SELECT id AS n FROM q WHERE (n-r) BETWEEN -5 AND 8 ORDER BY id",
                         prefix + "SELECT id FROM q WHERE r/2<1 ORDER BY 3-n LIMIT 2 OFFSET 1",
                         prefix + ", p AS (SELECT n FROM q WHERE n*2>0) SELECT n FROM p ORDER BY n")
        for expr in ("other.n/2", "n+other.r", "n+missing", "n*2+3", "n+'2'", "n*"):
            self.cli(f"SELECT id FROM (SELECT id,n,r FROM numbers) q WHERE {expr}>0", error=True)
        self.cli("WITH q(n) AS (VALUES('3')) SELECT n FROM q WHERE n*2>0", error=True)

    def test_derived_pattern_calls(self):
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,x TEXT,p TEXT,like TEXT,glob TEXT COLLATE NOCASE)"
        self.create(schema, rows=[(1,"Hat","h%","H*","a"), (2,"雪🪐","雪_",None,""),
                                  (3,None,"a","a",""), (4,"a",None,"?",""), (5,"a\0b","a\0c","*","a")])
        q = "SELECT id FROM (SELECT id,x,p,like,glob FROM t ORDER BY id LIMIT 5) q WHERE "
        for call in ("like(p,q.x)", "glob(q.like,x)", "like('H%',x)", "glob(NULL,p)",
                     "like(concat('%',q.p,'%'),x)", "glob(concat(like,'*'),p)"):
            for expr in (call, f"NOT {call}", f"{call} IS NULL", f"{call}=0", f"{call} IN (1,NULL)",
                         f"NOT ({call} BETWEEN 0 AND 1 OR id=1)", f"{call} IS NOT TRUE"):
                self.compare(q + expr + " ORDER BY id")
        self.compare(q + "like IS NULL OR glob IS NULL ORDER BY id")
        for bad in ("like(x)", "like(p,x,'!!')", "glob(p,1)", "like(p,bad.x)", "like(id,x)",
                    "glob(glob,x)", "like('a',id)", "like(p,glob)", "glob(concat(p,x),x)"):
            self.cli(q + bad, error=True)
        self.create(schema, rows=[(1,b"x","%",None,None)])
        self.cli(q + "like(p,x) IS NULL", error=True)

    def test_derived_concat_patterns(self):
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,x TEXT,p TEXT,concat TEXT)"
        self.create(schema, 512, [(1,"Hat","a","H*"), (2,"雪🪐","雪","雪*"), (3,"abc",None,None),
                                  (4,None,"",""), (5,"a\0b","A","a"), (6,"b","[ab]","*")])
        q = "SELECT id FROM (SELECT id,x,p,concat FROM t ORDER BY id LIMIT 6) q WHERE "
        for op, wild in (("LIKE","%"), ("GLOB","*")):
            for pattern in ("concat", "concat(p)", f"concat(NULL,'{wild}',q.p,'{wild}')",
                            f"concat(p,'{wild}')", "concat(" + "NULL,"*63 + "p)"):
                self.compare(q + f"x {op} {pattern} ORDER BY id",
                             q + f"NOT (x NOT {op} {pattern} OR id=1) ORDER BY id")
        for args in ("p,x", "NULL,'x'", "id", "bad.p", "p,1", "NULL,"*64 + "p"):
            self.cli(q + f"x LIKE concat({args})", error=True)
        self.create(schema, rows=[(1,"abc","雪"*16666,None)])
        self.compare(q + "x LIKE concat('%',p,'%')")
        self.cli(q + "x LIKE concat('%',p,'%%')", error=True)
        self.create(schema, rows=[(1,"abc",b"x",None)])
        self.cli(q + "x GLOB concat(p,'*')", error=True)

    def test_derived_patterns(self):
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,x TEXT,p TEXT,c TEXT COLLATE NOCASE)"
        self.create(schema, 512, [(1,"Hat","h%","a"), (2,"雪🪐","雪_",None), (3,"é","É",""),
                                  (4,"a\0b","a\0c",""), (5,None,"%",""), (6,"abc",None,""),
                                  (7,"abc","[ab]?*",""), (8,"","",None), (9,"a","a"+"%"*49999,None)])
        q = "SELECT id FROM (SELECT id,x,p,c FROM t ORDER BY id LIMIT 9) q WHERE "
        for op in ("LIKE", "GLOB", "NOT LIKE", "NOT GLOB"):
            for expr in (f"x {op} q.p", f"NOT (q.x {op} p OR id=1)", f"p {op} x", f"x {op} 'a%'"):
                self.compare(q + expr + " ORDER BY id")
        for expr in ("x LIKE c", "c GLOB p", "x LIKE bad.p", "id LIKE p", "x NOT LIKE id", "x LIKE p ESCAPE q.c"):
            self.cli(q + expr, error=True)
        for x, pattern, reason in (("a","雪"*16667,"50000"), ("a",b"a","stored text"),
                                   (b"a","%","stored text"), ("a"*6000,"%"+"a"*2000+"b","work limit")):
            self.create(schema, rows=[(1,x,pattern,None)])
            self.assertIn(reason, self.cli(q + "x LIKE p", error=True))

    def test_derived_in_columns(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,r REAL,a TEXT,b TEXT,c TEXT COLLATE NOCASE)",
                    rows=[(1,None,None,None,None,None),(2,1,None,"a\0b","a\0c","a"),
                          (3,2,2,"é","é","É"),(4,9007199254740993,9007199254740992,"a","A","a"),
                          (5,0,1.5,"z",None,"z"),(6,-2**63,-2**63,"","",None)])
        q = "SELECT id FROM (SELECT id,x,r,a,b,c FROM t ORDER BY id LIMIT 6) q WHERE "
        for expr in ("x IN (NULL,q.r,1)", "x NOT IN (r,1,NULL)", "NOT (x IN (q.r,0) OR r IS NULL)",
                     "r IN (x,x,1+2)", "x IN (NULL,0,x)", "a IN (b,'A')", "a NOT IN (NULL,b)",
                     "x IN ()", "x NOT IN ()", "x IN (" + "0,"*63 + "r)"):
            self.compare(q + expr + " ORDER BY id")
        for bad in ("a,0", "bad.x", "r,missing", "r,", "x+1", "x,"*64 + "1", "r,-9223372036854775808.0"):
            self.cli(q + "id IN (" + bad + ")", error=True)
        self.cli(q + "a IN (c)", error=True)
        self.cli(q + "id IN (r)", error=True)

    def test_derived_text_bounds(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,x TEXT,lo TEXT,hi TEXT,c TEXT COLLATE NOCASE)",
                    512, [(1, "a\0b", "a\0a", "a\0c", "A"), (2, "é", "é", "雪", "x"),
                          (3, "z", None, "a", ""), (4, None, "A", "Z", ""), (5, "a", "b", None, ""),
                          (6, "a", "z", "a", ""), (7, "甲"*800, "", "甲"*800, "")])
        q = "SELECT id FROM (SELECT id,x,lo,hi,c FROM t ORDER BY id LIMIT 7) q WHERE "
        for expr in ("x BETWEEN lo AND q.hi", "x NOT BETWEEN lo AND hi", "NOT (x BETWEEN hi AND lo)",
                     "x BETWEEN lo AND 'z'", "x NOT BETWEEN NULL AND hi", "x BETWEEN '' AND hi AND id>1"):
            self.compare(q + expr + " ORDER BY id")
        for bad in ("lo AND id", "c AND hi", "lo AND c", "lo AND x'41'", "lo AND bad.hi"):
            self.cli(q + "x BETWEEN " + bad, error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,x TEXT,lo TEXT,hi TEXT,c TEXT);"
                    "INSERT INTO t VALUES(1,x'42','A','Z','c');")
        self.compare(q + "x BETWEEN lo AND hi")
        for expr in ("x NOT BETWEEN lo AND hi", "lo BETWEEN x AND hi", "hi BETWEEN lo AND x"):
            self.assertIn("stored text", self.cli(q + expr, error=True))

    def test_derived_between_columns(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,lo REAL,hi INTEGER,label TEXT);
            INSERT INTO t VALUES(1,3,NULL,2,'3'),(2,3,NULL,4,'3'),(3,3,4,NULL,'3'),(4,3,2,NULL,'3'),
                (5,NULL,0,1,NULL),(6,0,2,-2,'0'),(7,1,1,1,'1'),(8,0,-0.5,1,'0'),
                (9,9007199254740993,9007199254740992,9007199254740992,'x'),
                (10,-9223372036854775808,-9223372036854775808,9223372036854775807,'y');""")
        q = "SELECT id FROM (SELECT id,x,lo,hi,label FROM t ORDER BY id LIMIT 10) q WHERE "
        for expr in ("x BETWEEN lo AND q.hi", "x NOT BETWEEN q.lo AND hi", "NOT (x BETWEEN lo AND hi)",
                     "NOT x NOT BETWEEN lo AND hi", "x BETWEEN hi AND lo OR id=1",
                     "x NOT BETWEEN NULL AND hi", "x NOT BETWEEN lo AND NULL",
                     "x BETWEEN lo AND 2 AND hi IS NOT NULL", "x BETWEEN -0.5 AND hi"):
            self.compare(q + expr + " ORDER BY id")
        for bad in ("lo AND label", "bad.lo AND hi", "lo AND missing", "lo AND hi+1", "lo OR hi"):
            self.cli(q + "x BETWEEN " + bad, error=True)

    def test_derived_column_comparisons(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,r REAL,a TEXT,b TEXT,c TEXT COLLATE NOCASE);
            INSERT INTO t VALUES(1,NULL,NULL,'z','Z','Z'),(2,0,NULL,NULL,'a','a'),(3,NULL,1,'x','x','x'),
                (4,9007199254740993,9007199254740992,'é','z','a'),(5,-9223372036854775808,-1,'a','a','b'),
                (6,9223372036854775807,9223372036854775808,'a',NULL,NULL),(7,1,1,NULL,NULL,NULL);""")
        prefix = "WITH q AS (SELECT id,x,r,a,b,c FROM t ORDER BY id LIMIT 7) SELECT id FROM q WHERE "
        for op in ("=", "==", "!=", "<>", "<", "<=", ">", ">=", "IS", "IS NOT",
                   "IS DISTINCT FROM", "IS NOT DISTINCT FROM"):
            self.compare(prefix + f"q.x {op} r ORDER BY id",
                         prefix + f"NOT (r {op} q.x OR x IS NULL) ORDER BY id",
                         prefix + f"a {op} q.b ORDER BY id")
        for expr in ("x=a", "a=c", "x=bad.r", "x=missing", "r=id+1", "x=main.q.x"):
            self.cli(prefix + expr, error=True)
        self.cli("SELECT x FROM (SELECT x,r+1 AS y FROM t) q WHERE x=y", error=True)

    def test_derived_not(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,y INTEGER,s TEXT);
            INSERT INTO t VALUES(1,NULL,1,NULL),(2,1,NULL,'yes'),(3,0,0,'no'),
            (4,NULL,0,'yes'),(5,0,NULL,'no'),(6,1,0,NULL),(7,0,1,'yes'),(8,1,1,'no'),(9,NULL,NULL,NULL);""")
        prefix = "SELECT id FROM (SELECT id,x,y,s FROM t ORDER BY id LIMIT 9) q WHERE "
        for expr in ("NOT (x=1 AND y=1)", "NOT (x=1 OR y=1)", "NOT NOT (x=1 OR y=1)",
                     "NOT (NOT x=1 OR y=1 AND NOT (x IS NULL OR y IS NULL))",
                     "NOT (x IN (1,NULL))", "NOT (x BETWEEN NULL AND 0)", "NOT x IS 1",
                     "NOT (s LIKE 'y%' OR s='no')", "NOT (x/y=1)", "NOT (x%2) OR NOT y IS NULL",
                     "NOT " * 16 + "x=1"):
            self.compare(prefix + expr + " ORDER BY id")
        for expr in ("NOT", "NOT ()", "NOT " * 17 + "x=1"):
            self.cli(prefix + expr, error=True)

    def test_derived_groups(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,n INTEGER);
            INSERT INTO t VALUES(1,NULL),(2,0),(3,2),(4,-1),(5,2),(6,1);""")
        prefix = "SELECT id FROM (SELECT id,n FROM t ORDER BY id LIMIT 5) q WHERE "
        for expr in ("(n IS NULL OR n=2) AND id>2", "n=0 OR (id=4 AND (n<0 OR n IS NULL))",
                     "(n=2 OR id=1) AND (id BETWEEN 1 AND 3 OR id=4)",
                     "((n+1)>0 AND (n%2=0 OR n IS NULL)) OR (3-n)>2",
                     "(" * 16 + "id=2" + ")" * 16, "(" + " OR ".join(["id=1"] * 64) + ")"):
            self.compare(prefix + expr + " ORDER BY id")
        for expr in ("()", "(id=1", "id=1)", "(id=1 OR)", "NOT (id=1 OR)",
                     "(" * 17 + "id=2" + ")" * 17, "(n=2) AND (" + " OR ".join(["id=1"] * 64) + ")"):
            self.cli(prefix + expr, error=True)

    def test_derived_conditions(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,n INTEGER);
            INSERT INTO t VALUES(1,NULL),(2,0),(3,2),(4,-1),(5,2),(6,1);""")
        for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
            q = f"WITH q AS {hint} (SELECT id,n FROM t ORDER BY id LIMIT 5) "
            self.compare(q + "SELECT id FROM q WHERE n IS NULL OR n=2 AND id<4 ORDER BY id",
                         q + "SELECT id FROM q WHERE n=0 AND id>3 OR n IS NULL OR id=5 ORDER BY id",
                         q + "SELECT count(*) FROM q WHERE n BETWEEN -1 AND 1 AND id NOT BETWEEN 2 AND 3",
                         q + "SELECT n,count(*) FROM q WHERE n%2=0 AND id>2 OR id=1 GROUP BY n ORDER BY n",
                         q + "SELECT id FROM q WHERE n IS NOT NULL AND n>0 ORDER BY id LIMIT 1 OFFSET 1")
        prefix = "SELECT id FROM (SELECT id,n FROM t ORDER BY id LIMIT 5) q WHERE "
        self.compare(prefix + " AND ".join(["id>0"] * 64) + " ORDER BY id")
        for bad in ("id>0 AND", "id>0 OR missing=1", "n BETWEEN 1 AND", " OR ".join(["id>0"] * 65)):
            self.cli(prefix + bad, error=True)

    def test_derived_filter_numeric_ties(self):
        self.create("CREATE TABLE t(x); INSERT INTO t VALUES(1),(1.0);")
        for body in ("SELECT DISTINCT x FROM t", "SELECT x FROM t GROUP BY x"):
            tail = " SELECT x FROM q WHERE x/2>0"
            self.cli(f"WITH q AS ({body})" + tail, error=True)
            self.cli(f"WITH q AS ({body}) SELECT x FROM q WHERE x>0 AND x/2>0", error=True)
            self.compare(f"WITH q AS MATERIALIZED ({body})" + tail,
                         f"WITH q AS ({body} LIMIT 2)" + tail,
                         f"WITH q AS ({body} LIMIT -1)" + tail)

    def test_derived_arithmetic(self):
        self.create("""CREATE TABLE numbers(id INTEGER PRIMARY KEY,n INTEGER,r REAL);
            INSERT INTO numbers VALUES(1,NULL,NULL),(2,0,0),(3,-3,2),(4,5,-1.5),
            (5,9223372036854775807,0.5),(6,-9223372036854775808,-2);""")
        for op in ("+", "-", "*", "/", "%", "&", "|", "<<", ">>"):
            for value in ("0", "-1", "3", "2.5", "NULL"):
                self.compare(f"SELECT q.n {op} {value},({value} {op} q.n),r {op} {value},{value} {op} r "
                             "FROM (SELECT id,n,r FROM numbers) q ORDER BY q.id")
        for hint in ("", "MATERIALIZED", "NOT MATERIALIZED"):
            prefix = f"WITH q AS {hint} (SELECT id,n,r FROM numbers ORDER BY id DESC LIMIT 5) "
            self.compare(prefix + "SELECT n*2 AS n,q.n FROM q ORDER BY n,q.id",
                         prefix + "SELECT DISTINCT n%3 AS rem FROM q ORDER BY rem",
                         prefix + ", p(x) AS (SELECT n*2 FROM q) SELECT x,typeof(x) FROM p ORDER BY x",
                         prefix + "SELECT 10-n AS v FROM q WHERE id>1 ORDER BY v LIMIT 2 OFFSET 1")
            self.compare(prefix + "SELECT id FROM q ORDER BY q.n/3 DESC NULLS LAST,id",
                         prefix + "SELECT id AS n FROM q ORDER BY 10-n,n",
                         prefix + "SELECT n*2 FROM q ORDER BY n*2,q.id",
                         prefix + "SELECT DISTINCT id FROM q ORDER BY (r-q.n) NULLS FIRST,id",
                         prefix + "SELECT id FROM q ORDER BY 1 DESC")
        for key in ("missing*2", "bogus.n/3", "n+wrong.id", "n*2+3", "n+'3'", "n*"):
            self.cli(f"SELECT id FROM (SELECT id,n FROM numbers) q ORDER BY {key}", error=True)
        self.cli("WITH q(n) AS (VALUES('3')) SELECT n FROM q ORDER BY n*2", error=True)
        for expr in ("n*2+3", "2*n*3", "n AS v+1", "missing*2", "numbers.n*2", "n+'3'", "n*"):
            self.cli(f"SELECT {expr} FROM (SELECT n FROM numbers) q", error=True)
        self.cli("WITH q(n) AS (VALUES('3')) SELECT n*2 FROM q", error=True)

    def test_recursive_chain(self):
        self.create("""CREATE TABLE edge(parent INTEGER,child INTEGER);
            INSERT INTO edge VALUES(1,2),(1,3),(2,4),(3,4),(4,1),(1,2);""")
        for keyword in ("WITH", "WITH RECURSIVE"):
            for mode in ("UNION", "UNION ALL"):
                for first in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                    for second in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                        walk = (f"{keyword} path(n,d) AS {first} (VALUES(1,0) {mode} "
                                "SELECT e.child,p.d+1 FROM path p JOIN edge e ON p.n=e.parent "
                                "WHERE p.d<5 ORDER BY 2,1 LIMIT 40 OFFSET 1), ")
                        levels = (walk + f"levels(depth,people) AS {second} (SELECT d,count(*) FROM path "
                                  "GROUP BY d ORDER BY d DESC LIMIT 4 OFFSET 1) ")
                        self.compare(levels + "SELECT depth,people FROM levels ORDER BY depth LIMIT 2 OFFSET 1",
                                     levels + "SELECT count(*) FROM levels WHERE people>1",
                                     walk + f"ids AS {second} (SELECT DISTINCT n FROM path) SELECT n FROM ids ORDER BY n")
                        for third in ("", "MATERIALIZED", "NOT MATERIALIZED"):
                            page = (levels + f", large(level,size) AS {third} (SELECT depth,people FROM levels "
                                    "WHERE people>=2 ORDER BY people DESC,depth LIMIT 3) ")
                            self.compare(page + "SELECT level,size FROM large ORDER BY level LIMIT 2 OFFSET 1",
                                         page + "SELECT count(*) FROM large")
        # WITH RECURSIVE is a list modifier. Independent definitions can
        # have different kinds and only the requested result is executed.
        self.compare("WITH RECURSIVE x AS (SELECT parent FROM edge), "
                     "y(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM y WHERE n<4) SELECT n FROM y",
                     "WITH RECURSIVE x AS (SELECT parent FROM edge), y AS (SELECT parent FROM x) "
                     "SELECT count(*) FROM y")
        prefix = "WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<4), "
        for bad in ("q AS (SELECT n FROM q) SELECT * FROM q",
                    "p AS (SELECT n FROM q UNION ALL SELECT n+1 FROM p WHERE n<7) SELECT * FROM p",
                    "p AS (SELECT q.n FROM q x) SELECT * FROM p",
                    "p AS (SELECT n FROM q) SELECT * FROM q",
                    "p AS (SELECT n FROM q), r AS (SELECT n FROM p) SELECT * FROM p",
                    "p AS (SELECT n FROM q), r AS (SELECT n FROM q) SELECT * FROM r",
                    "p AS (SELECT n FROM q), Q AS (SELECT n FROM p) SELECT * FROM q",
                    "p AS (SELECT n FROM q), r AS (SELECT n FROM p), s AS (SELECT n FROM r) SELECT * FROM s"):
            self.cli(prefix + bad, error=True)

    def test_recursive_chain_limits(self):
        self.create("CREATE TABLE t(id INTEGER)")
        sql = ("WITH q(n) AS {} (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<65537), "
               "page AS {} (SELECT n FROM q LIMIT 2) SELECT n FROM page LIMIT 1")
        self.compare(sql.format("NOT MATERIALIZED", "MATERIALIZED"),
                     sql.format("MATERIALIZED", "").replace("65537", "65536"))
        self.cli(sql.format("MATERIALIZED", "NOT MATERIALIZED"), error=True)
        self.cli(sql.format("", "MATERIALIZED").replace(" LIMIT 2", ""), error=True)
        self.compare("WITH q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<1000000), "
                     "summary(total) AS MATERIALIZED (SELECT count(*) FROM q) SELECT total FROM summary")

        chain = ("WITH q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<65537), "
                 "p AS {} (SELECT n FROM q), r AS {} (SELECT n FROM p {}) SELECT n FROM r LIMIT 1")
        self.compare(chain.format("", "MATERIALIZED", "LIMIT 2"), chain.format("", "", ""))
        self.cli(chain.format("MATERIALIZED", "", "LIMIT 2"), error=True)
        self.cli(chain.format("", "MATERIALIZED", ""), error=True)

    def test_recursive_select_seeds(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Turso recursive-cte-order-alias-from-anchor and -from-recursive-term.
        for keyword in ("WITH", "WITH RECURSIVE"):
            for seed in (-7, 0, 9):
                for order in ("", "ORDER BY anchor_name DESC", "ORDER BY recursive_name", "ORDER BY 1 ASC"):
                    prefix = (f"{keyword} seq(x) AS (SELECT {seed} AS anchor_name UNION ALL "
                              f"SELECT x+2 AS recursive_name FROM seq WHERE x<8 {order}) ")
                    self.compare(prefix + "SELECT * FROM seq",
                                 prefix + "SELECT x FROM seq WHERE x>=0 ORDER BY x DESC LIMIT 2")
        self.compare("WITH seq AS (SELECT 5 AS n UNION ALL SELECT n-1 FROM seq WHERE n>0) SELECT n FROM seq",
                     "WITH seq(x) AS (SELECT 1 AS x UNION ALL SELECT x+1 FROM seq ORDER BY x LIMIT 6) "
                     "SELECT x FROM seq",
                     "WITH seq(x) AS (SELECT -9223372036854775808 UNION ALL SELECT x+1 FROM seq LIMIT 2) "
                     "SELECT x FROM seq")
        for seed in ("SELECT 1,2", "SELECT 1.5", "SELECT id FROM t", "SELECT 1 UNION ALL SELECT 2,3"):
            self.cli(f"WITH seq(x) AS ({seed} UNION ALL SELECT x+1 FROM seq WHERE x<4) SELECT * FROM seq",
                     error=True)
        for tail in ("ORDER BY x", "ORDER BY 2", "ORDER BY missing", "ORDER BY a, b", ""):
            outer = "SELECT a FROM seq" if not tail else "SELECT * FROM seq"
            self.cli("WITH seq(x) AS (SELECT 1 AS a UNION ALL SELECT x+1 AS b FROM seq "
                     f"WHERE x<4 {tail}) {outer}", error=True)

    def test_recursive_qualifiers(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Turso recursive-cte-order-qualified-expression and aliased-self-reference.
        for source, owner in (("seq", "SEQ"), ("seq AS s", "s"), ('seq "my seq"', '[my seq]')):
            for term in ("n", owner + ".N"):
                for guard in ("n", owner + ".n"):
                    for order in ("", "ORDER BY n+1", f"ORDER BY {owner}.n + 1 DESC"):
                        prefix = (f"WITH seq(n) AS (SELECT 1 UNION ALL SELECT {term}+1 FROM {source} "
                                  f"WHERE {guard}<5 {order}) ")
                        self.compare(prefix + "SELECT n FROM seq",
                                     prefix + "SELECT n FROM seq ORDER BY n DESC LIMIT 2")
        self.compare("WITH seq AS (SELECT 5 AS n UNION ALL SELECT s.n-2 FROM seq AS s "
                     "WHERE s.n>0 ORDER BY s.n-2) SELECT n FROM seq")
        for term, guard, key in (("seq.n", "s.n", "1"), ("s.n", "seq.n", "1"),
                                 ("other.n", "n", "1"), ("s.id", "n", "1"),
                                 ("n", "s.id", "1"), ("n", "n", "seq.n+1"),
                                 ("n", "n", "s.n"), ("n", "n", "s.n+2"),
                                 ("n", "n", "s.n- -1"), ("n", "n", "s.id+1")):
            self.cli(f"WITH seq(n) AS (SELECT 1 UNION ALL SELECT {term}+1 FROM seq AS s "
                     f"WHERE {guard}<5 ORDER BY {key}) SELECT * FROM seq", error=True)

    def test_recursive_multiple_seeds(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Turso multiple-anchor-rows and multiple-anchor-arms. Each round
        # visits the surviving seeds in order, keeping duplicates.
        for seeds in ((1, 10), (1, 1, 3), (5, -2, 0, 7)):
            for anchor in ("VALUES" + ",".join(f"({n})" for n in seeds),
                           " UNION ALL ".join(f"SELECT {n}" for n in seeds)):
                for term in ("x+1 FROM seq WHERE x<3", "x-2 FROM seq WHERE x>=0", "x+0 FROM seq LIMIT 8"):
                    for page in ("", " LIMIT 0", " LIMIT 5 OFFSET 2", " LIMIT 1 OFFSET 9"):
                        if "LIMIT" in term and page:
                            continue
                        prefix = f"WITH seq(x) AS ({anchor} UNION ALL SELECT {term}{page}) "
                        self.compare(prefix + "SELECT x FROM seq",
                                     prefix + "SELECT x FROM seq WHERE x>0 ORDER BY x DESC LIMIT 3",
                                     prefix + "SELECT count(*),sum(x) FROM seq")

    def test_recursive_summary(self):
        self.create("CREATE TABLE t(id INTEGER)")
        summary = "SELECT count(*),min(x),max(x),sum(x) FROM seq"
        for seeds, step, stop in (("(0)", 1, 999999), ("(0),(1)", 2, 999998)):
            prefix = f"WITH seq(x) AS (VALUES{seeds} UNION ALL SELECT x+{step} FROM seq WHERE x<{stop}) "
            self.compare(prefix + summary, prefix + summary + " WHERE x<0")

        ordered = "WITH seq(x) AS (VALUES(0),(1) UNION ALL SELECT x+2 FROM seq WHERE x<99998 ORDER BY 1 DESC) "
        self.compare(ordered + "SELECT min(x) FILTER (WHERE x>7),max(x) FILTER (WHERE x<20),sum(x) FROM seq")
        overflow = ("WITH seq(x) AS (VALUES(1),(9223372036854775807) UNION ALL SELECT x+1 FROM seq LIMIT 2) "
                    + summary)
        self.cli(overflow, error=True)

    def test_recursive_priority(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Turso recursive-cte-order-is-priority-queue-not-final-sort.
        self.compare("WITH seq(x) AS (SELECT 5 AS x UNION ALL SELECT 1 UNION ALL SELECT x+1 FROM seq "
                     "WHERE x<7 ORDER BY x DESC) SELECT x FROM seq")
        for seeds in ("(1),(5)", "(3),(1),(3)", "(-2),(5),(0)"):
            for step, guard in (("+1", "x<7"), ("-2", "x>=0"), ("+0", "x<5")):
                for direction in ("ASC", "DESC"):
                    for page in ("LIMIT 0", "LIMIT 2", "LIMIT 6 OFFSET 3", "LIMIT 12"):
                        prefix = (f"WITH seq(x) AS (VALUES{seeds} UNION ALL SELECT x{step} FROM seq "
                                  f"WHERE {guard} ORDER BY 1 {direction} {page}) ")
                        self.compare(prefix + "SELECT x FROM seq", prefix + "SELECT x FROM seq ORDER BY x LIMIT 3",
                                     prefix + "SELECT count(*),min(x),max(x),sum(x) FROM seq")
        edge = "WITH seq(x) AS (VALUES(0),(9223372036854775807) UNION ALL SELECT x+1 FROM seq ORDER BY 1 "
        self.compare(edge + "ASC LIMIT 3) SELECT * FROM seq", edge + "DESC LIMIT 1) SELECT * FROM seq")
        self.cli(edge + "DESC LIMIT 2) SELECT x FROM seq LIMIT 1", error=True)

    def test_recursive_fifo_limits(self):
        self.create("CREATE TABLE t(id INTEGER)")
        prefix = "WITH seq(x) AS (VALUES(0),(1) UNION ALL SELECT x+2 FROM seq "
        self.compare(prefix + "WHERE x<999998) SELECT count(*) FROM seq",
                     prefix + "LIMIT 3 OFFSET 999997) SELECT x FROM seq")
        for tail in ("WHERE x<999999", "LIMIT 1 OFFSET 1000000", "ORDER BY 2 LIMIT 5", ""):
            self.cli(prefix + tail + ") SELECT x FROM seq LIMIT 1", error=True)
        for values in (True, False):
            def multi(count):
                anchor = ("VALUES" + ",".join(["(1)"] * count) if values else
                          " UNION ALL ".join(["SELECT 1"] * count))
                return f"WITH seq(x) AS ({anchor} UNION ALL SELECT x+1 FROM seq WHERE x<2) SELECT count(*) FROM seq"
            self.compare(multi(64))
            self.cli(multi(65), error=True)
        edge = prefix.replace("(1)", "(9223372036854775807)")
        self.compare(edge + "LIMIT 3) SELECT x FROM seq")
        self.cli(edge + "LIMIT 4) SELECT x FROM seq LIMIT 1", error=True)

    def test_recursive_pages(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Pinned Turso recursive-cte-limit and recursive-cte-limit-offset.
        for page in ("LIMIT 5", "LIMIT 5 OFFSET 5", "LIMIT 5,3", "LIMIT 0", "LIMIT 2 OFFSET -1"):
            prefix = f"WITH seq(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM seq {page}) "
            self.compare(prefix + "SELECT x FROM seq", prefix + "SELECT count(*) FROM seq")
        for step, guard in (("+3", "WHERE x<9"), ("-2", "WHERE x>=-7"), ("+0", ""),
                            ("+1", "WHERE x>0"), ("-1", "WHERE x<0")):
            for skip in (0, 1, 3, 6, 10):
                for take in (0, 1, 2, 7):
                    prefix = (f"WITH RECURSIVE seq(x) AS (VALUES(1) UNION ALL SELECT x{step} FROM seq "
                              f"{guard} LIMIT {take} OFFSET {skip}) ")
                    self.compare(prefix + "SELECT * FROM seq",
                                 prefix + "SELECT x FROM seq WHERE x>=0 ORDER BY x DESC LIMIT 2 OFFSET 1",
                                 prefix + "SELECT count(*) FROM seq")

    def test_recursive_page_limits(self):
        self.create("CREATE TABLE t(id INTEGER)")
        prefix = "WITH RECURSIVE seq(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM seq "
        self.compare(prefix + "LIMIT 1 OFFSET 999999) SELECT x FROM seq",
                     prefix + "WHERE x<5 LIMIT 3 OFFSET 1000001) SELECT x FROM seq",
                     prefix + "LIMIT 0 OFFSET 9223372036854775807) SELECT count(*) FROM seq")
        edge = prefix.replace("VALUES(1)", "VALUES(9223372036854775807)")
        self.compare(edge + "LIMIT 1) SELECT x FROM seq", edge + "LIMIT 0) SELECT x FROM seq")
        for page in ("LIMIT 1000001", "LIMIT 1 OFFSET 1000000", "LIMIT 3 OFFSET 9223372036854775807",
                     "LIMIT -1", "LIMIT NULL", "OFFSET 3", "ORDER BY x LIMIT 3"):
            self.cli(prefix + page + ") SELECT x FROM seq LIMIT 1", error=True)
        self.cli(edge + "LIMIT 1 OFFSET 1) SELECT x FROM seq", error=True)

    def test_recursive_cycles(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Turso recursive-cte-union-stops-cycle, plus collisions at enqueue,
        # negative dividends, queue order and pages that skip a full cycle.
        for seeds in ("(1)", "(3),(1),(3)", "(-8),(2),(0)"):
            for step in ("(x+1)%10", "(x-2)%-7", "x+0", "(x+3)%6"):
                for order in ("", " ORDER BY 1", " ORDER BY 1 DESC"):
                    for page in ("", " LIMIT 0", " LIMIT 5 OFFSET 2", " LIMIT 3 OFFSET 20"):
                        cte = f"WITH seq(x) AS (VALUES{seeds} UNION SELECT {step} FROM seq{order}{page}) "
                        self.compare(cte + "SELECT x FROM seq", cte + "SELECT count(*),min(x),max(x),sum(x) FROM seq")
        self.compare("WITH q AS (SELECT 1 AS n UNION SELECT (n+1)%10 FROM q) SELECT * FROM q",
                     "WITH q(n) AS (VALUES(1) UNION SELECT n+1 FROM q WHERE n<3) SELECT * FROM q",
                     "WITH q(n) AS (VALUES(1) UNION ALL SELECT (n+1)%3 FROM q LIMIT 10) SELECT * FROM q",
                     "WITH q(n) AS (SELECT 1 UNION ALL SELECT 1 UNION SELECT n+1 FROM q WHERE n<4) SELECT * FROM q")

    def test_recursive_cycle_limits(self):
        self.create("CREATE TABLE t(id INTEGER)")
        sql = "WITH seq(x) AS (VALUES(0) UNION SELECT (x+1)%{} FROM seq{}) SELECT count(*) FROM seq"
        self.compare(sql.format(65536, ""), sql.format(65537, " LIMIT 65536"),
                     sql.replace("UNION", "UNION ALL").format(2, " LIMIT 1000000"))
        for modulus, page in ((65537, ""), (65537, " LIMIT 1 OFFSET 65536"), (0, "")):
            self.cli(sql.format(modulus, page), error=True)
        edge = sql.replace("VALUES(0)", "VALUES(9223372036854775807)")
        self.compare(edge.format(2, " LIMIT 1"))
        self.cli(edge.format(2, ""), error=True)

    def test_recursive_branches(self):
        self.create("CREATE TABLE t(id INTEGER)")
        # Turso recursive-cte-multiple-recursive-arms.
        self.compare("WITH seq(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM seq WHERE x<2 "
                     "UNION ALL SELECT x+10 FROM seq WHERE x<20) SELECT x FROM seq LIMIT 12")
        for union in ("UNION", "UNION ALL"):
            for order in ("", " ORDER BY 1", " ORDER BY previous DESC", " ORDER BY b.x-1"):
                for page in ("LIMIT 0", "LIMIT 4", "LIMIT 9 OFFSET 2", "LIMIT 3 OFFSET 8"):
                    prefix = (f"WITH RECURSIVE seq(x) AS (VALUES(0),(2) {union} "
                              f"SELECT a.x+1 FROM seq AS a WHERE a.x<4 {union} "
                              f"SELECT b.x-1 AS previous FROM seq AS b WHERE b.x>0{order} {page}) ")
                    self.compare(prefix + "SELECT x FROM seq", prefix + "SELECT x FROM seq ORDER BY x DESC",
                                 prefix + "SELECT count(*),min(x),max(x),sum(x) FROM seq")
        self.compare("WITH q(n) AS (SELECT 1 UNION SELECT (n+1)%10 FROM q UNION SELECT (n+3)%10 FROM q) "
                     "SELECT n FROM q")

    def test_recursive_branch_limits(self):
        self.create("CREATE TABLE t(id INTEGER)")
        prefix = "WITH q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q UNION ALL SELECT n+2 FROM q "
        self.compare(prefix + "LIMIT 65536) SELECT count(*) FROM q")
        self.cli(prefix + "LIMIT 65537) SELECT n FROM q LIMIT 1", error=True)
        def branches(count):
            arms = "".join(f" UNION ALL SELECT n+{k} FROM q WHERE n<1" for k in range(1, count + 1))
            return f"WITH q(n) AS (VALUES(0){arms}) SELECT * FROM q"

        self.compare(branches(16))
        self.cli(branches(17), error=True)
        edge = prefix.replace("VALUES(1)", "VALUES(9223372036854775806)")
        self.compare(edge + "LIMIT 1) SELECT n FROM q")
        self.cli(edge + "LIMIT 2) SELECT n FROM q", error=True)
        for term in ("UNION SELECT n+2 FROM q", "UNION ALL SELECT bad.n+1 FROM q",
                     "UNION ALL SELECT n+2 FROM t", "UNION ALL SELECT n+2 FROM q WHERE n!=1"):
            self.cli(f"WITH q(n) AS (VALUES(0) UNION ALL SELECT n+1 FROM q {term} LIMIT 2) SELECT n FROM q",
                     error=True)

    def test_recursive_graph(self):
        # Turso recursive-cte-graph-union-deduplicates-diamonds plus
        # parallel edges, a self-loop and an unreachable component.
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            INSERT INTO edge VALUES (1,2),(1,3),(2,4),(3,4),(4,5),(5,1),(2,4),(3,3),(-1,0);""")
        query = ("WITH path(node) AS (VALUES(1) UNION SELECT child FROM edge JOIN path "
                 "ON edge.parent=path.node) SELECT node FROM path")
        self.compare(query)
        run = subprocess.run([BINARY, self.file, "--stats", query], capture_output=True,
                             check=True, text=True, timeout=10)
        scans = [dict(pair.split("=") for pair in line.split()) for line in run.stderr.splitlines()[1:]]
        self.assertEqual([(scan["root"], scan["records_decoded"]) for scan in scans], [("2", "9")])
        for page in ("LIMIT 0", "LIMIT 2 OFFSET 2", "LIMIT 1,3", "LIMIT 1 OFFSET 9"):
            self.compare("WITH path(node) AS (VALUES(1) UNION SELECT child FROM edge JOIN path "
                         f"ON edge.parent=path.node ORDER BY 1 DESC {page}) SELECT node FROM path")
        for start in (1, 4, -1, 99):
            for src, dst in (("parent", "child"), ("child", "parent")):
                for order in ("", " ORDER BY 1", " ORDER BY 1 DESC"):
                    prefix = (f"WITH RECURSIVE path(node) AS (VALUES({start}) UNION SELECT e.{dst} "
                              f"FROM edge AS e JOIN path p ON p.node=e.{src}{order}) ")
                    self.compare(prefix + "SELECT node FROM path",
                                 prefix + "SELECT node FROM path WHERE node>0 ORDER BY node DESC LIMIT 3",
                                 prefix + "SELECT count(*),min(node),max(node),sum(node) FROM path")

    def test_recursive_graph_paths(self):
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            CREATE INDEX by_parent ON edge(parent);
            INSERT INTO edge VALUES(1,2),(1,3),(2,4),(3,4),(4,5),(4,5);""")
        for join in ("path AS p JOIN edge e", "edge e INNER JOIN path p",
                     "path p INNER JOIN edge AS e", "edge e JOIN path AS p"):
            for on in ("e.parent=p.n", "p.n=e.parent"):
                for op in ("UNION", "UNION ALL"):
                    for order in ("ORDER BY 1", "ORDER BY 1 DESC LIMIT 5 OFFSET 2", ""):
                        query = (f"WITH path(n) AS (VALUES(1),(1) {op} SELECT e.child FROM "
                                 f"{join} ON {on} {order}) ")
                        self.compare(query + "SELECT n FROM path", query + "SELECT count(*),sum(n) FROM path")
        for join in ("path p JOIN path e", "path p LEFT JOIN edge e", "path p JOIN edge p",
                     "path p JOIN edge e ON path.n=e.parent JOIN edge x"):
            self.cli(f"WITH path(n) AS (VALUES(1) UNION SELECT e.child FROM {join} "
                     "ON p.n=e.parent) SELECT n FROM path", error=True)

    def test_recursive_graph_visit_budget(self):
        self.create("CREATE TABLE edge(a INTEGER,b INTEGER); INSERT INTO edge VALUES(1,1);")
        prefix = "WITH p(n) AS (VALUES(1) UNION ALL SELECT b FROM p JOIN edge ON p.n=edge.a "
        self.compare(prefix + "LIMIT 1 OFFSET 65535) SELECT n FROM p",
                     prefix + "LIMIT 65536) SELECT count(*) FROM p")
        for page in ("", "LIMIT 65537", "LIMIT 1 OFFSET 65536"):
            self.cli(prefix + page + ") SELECT n FROM p LIMIT 1", error=True)
        # Two parallel edges double the path count at each step, even without cycles.
        self.create("""CREATE TABLE edge(a INTEGER,b INTEGER);
            WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<16)
            INSERT INTO edge SELECT n,n+1 FROM q UNION ALL SELECT n,n+1 FROM q;""")
        self.cli(prefix + ") SELECT count(*) FROM p", error=True)
        self.compare(prefix.replace("UNION ALL", "UNION") + ") SELECT count(*) FROM p")

    def test_recursive_graph_depth_ties(self):
        # Parent 2 queues 90 before parent 3 queues 10. Sorting ties by ID
        # changes both the page and which grandchild gets expanded first.
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            INSERT INTO edge VALUES(1,2),(1,3),(2,90),(3,10),(90,4),(10,7);""")
        walk = ("WITH path(n,d) AS (VALUES{} UNION ALL SELECT child,d+1 FROM edge JOIN path "
                "ON edge.parent=path.n {} {}) SELECT n,d FROM path")
        for roots in ("(1,0)", "(3,0),(2,0)", "(2,0),(2,0),(1,0)"):
            for order in ("", "ORDER BY 2", "ORDER BY 2 ASC", "ORDER BY 2 DESC",
                          "ORDER BY 2,1", "ORDER BY 2 DESC,1 DESC"):
                for page in ("", "LIMIT 2 OFFSET 3", "LIMIT 1 OFFSET 6", "LIMIT 0"):
                    self.compare(walk.format(roots, order, page))
        self.compare(walk.format(",".join(["(2,0)"] * 64), "", ""))
        for bad in (",".join(["(2,0)"] * 65), "(2,0),(3,1)", "(2,0),(3)", "(2,0),(3,NULL)"):
            self.cli(walk.format(bad, "", ""), error=True)
        for bad in ("ORDER BY 2,", "ORDER BY 2,2", "ORDER BY 1,1", "ORDER BY 1,3", "ORDER BY 1,", "ORDER BY 2 ASC DESC"):
            self.cli(walk.format("(1,0)", bad, ""), error=True)
        self.create("CREATE TABLE edge(parent INTEGER,child INTEGER); INSERT INTO edge VALUES(1,1);")
        for order in ("", "ORDER BY 2 DESC"):
            self.compare(walk.format("(1,0)", order, "LIMIT 1 OFFSET 65535"))
            self.cli(walk.format("(1,0)", order, "LIMIT 1 OFFSET 65536"), error=True)

    def test_recursive_graph_node_priority(self):
        # Roots 1 and 3 reach 9 at depths 2 then 1. FIFO must differ from
        # a shallowest-first tie break. Negated edges exercise descending IDs.
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            INSERT INTO edge VALUES(1,2),(2,9),(3,9),(9,1),(-1,-2),(-2,-9),(-3,-9),(-9,-1),
                (1,-9223372036854775808),(-1,9223372036854775807);""")
        walk = ("WITH path(n,d) AS (VALUES{} UNION ALL SELECT child,d+1 FROM edge JOIN path "
                "ON edge.parent=path.n WHERE path.d<5 ORDER BY 1 {} {} {}) ")
        for roots, direction in (("(1,0),(3,0)", "ASC"), ("(-1,0),(-3,0)", "DESC"),
                                 ("(1,0),(9,0)", "ASC"), ("(-1,0),(-9,0)", "DESC")):
            for tie in ("", ",2", ",2 DESC"):
                for page in ("", "LIMIT 1 OFFSET 4", "LIMIT 6 OFFSET 2", "LIMIT 0"):
                    prefix = walk.format(roots, direction, tie, page)
                    self.compare(prefix + "SELECT n,d FROM path", prefix + "SELECT count(*),sum(d) FROM path")
        self.create("CREATE TABLE edge(parent INTEGER,child INTEGER); INSERT INTO edge VALUES(1,1);")
        loop = walk.replace("WHERE path.d<5 ", "").format("(1,0)", "", ",2 DESC", "LIMIT 1 OFFSET 65535")
        self.compare(loop + "SELECT * FROM path")
        self.cli(loop.replace("65535", "65536") + "SELECT * FROM path LIMIT 1", error=True)

    def test_recursive_graph_depth(self):
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            INSERT INTO edge VALUES (1,2),(1,3),(2,4),(2,5),(3,6),(5,7),
                (3,4),(4,1),(1,-9223372036854775808),(1,9223372036854775807);""")
        walk = ("WITH path(node,depth) AS (VALUES(1,0) UNION ALL SELECT e.child,p.depth+1 "
                "FROM path p JOIN edge e ON e.parent=p.node WHERE p.depth<4 ORDER BY 2 {},1 {} {}) ")
        for level in ("ASC", "DESC"):
            for tie in ("ASC", "DESC"):
                for page in ("", "LIMIT 0", "LIMIT 6 OFFSET 3", "LIMIT 2 OFFSET 30"):
                    prefix = walk.format(level, tie, page)
                    self.compare(prefix + "SELECT node,depth FROM path",
                                 prefix + "SELECT depth,node FROM path WHERE depth>1 ORDER BY depth,node",
                                 prefix + "SELECT count(*),sum(depth) FROM path")
        query = walk.format("", "", "") + "SELECT * FROM path"
        for old, new in (("p.depth+1", "e.depth+1"), ("p.depth+1", "p.depth+2"),
                         ("p.depth<4", "e.parent<4"), ("UNION ALL", "UNION DISTINCT"),
                         ("node,depth", "node,node"), ("ORDER BY 2", "ORDER BY 3")):
            self.cli(query.replace(old, new), error=True)
        self.create("CREATE TABLE edge(parent INTEGER,child INTEGER,depth INTEGER); "
                    "INSERT INTO edge VALUES(1,1,9);")
        self.cli(query.replace("p.depth+1", "depth+1"), error=True)
        self.compare(query.replace("<4", "<0"), query.replace("<4", "<65535").replace(
            "SELECT * FROM path", "SELECT count(*),max(depth) FROM path"))
        self.cli(query.replace("<4", "<65536") + " LIMIT 1", error=True)

    def test_recursive_graph_depth_bounds(self):
        self.create("""CREATE TABLE folders(id INTEGER PRIMARY KEY,parent INTEGER);
            INSERT INTO folders VALUES(5,3),(3,1),(1,NULL);""")
        walk = ("WITH q(n,d) AS (VALUES(5,0) UNION ALL SELECT f.parent,t.d+1 FROM folders f "
                "JOIN q t ON f.id=t.n WHERE {} ORDER BY 2,1) SELECT n,d FROM q")
        guard = "f.parent IS NOT NULL"
        for limit in (-2**63, -1, 0, 1, 2, 2**63-1):
            for test in (f"t.d<{limit}", f"d<={limit}", f"{limit}>d", f"{limit}>=t.d"):
                for where in (f"{test} AND {guard}", f"{guard} AND {test}"):
                    self.compare(walk.format(where))
        for bad in ("q.d<=2", "2>=f.d", "t.n<=2", "d<2 AND d<3", "t.d>=2", "2<=d",
                    "t.d<=9223372036854775808", "t.d<=1 OR t.d<2", "0>=d AND"):
            self.cli(walk.format(guard + " AND " + bad), error=True)
        self.create("""CREATE TABLE folders(id INTEGER PRIMARY KEY,parent INTEGER,d INTEGER);
            INSERT INTO folders VALUES(5,3,9),(3,1,0),(1,NULL,2);""")
        self.compare(walk.format(guard + " AND 0>=t.d"))
        for bad in ("d<=2", "2>=d"):
            self.cli(walk.format(guard + " AND " + bad), error=True)

    def test_recursive_graph_join(self):
        self.create("""CREATE TABLE staff(id INTEGER PRIMARY KEY, manager INTEGER, name TEXT);
            INSERT INTO staff VALUES(1,NULL,'boss'),(2,1,'Ada'),(3,1,'Bo'),(4,2,'Jo'),(5,4,NULL);""")
        walk = ("WITH RECURSIVE team(n,d) AS (VALUES(1,0),(2,0),(99,0) UNION ALL "
                "SELECT s.id,t.d+1 FROM team t JOIN staff s ON t.n=s.manager WHERE t.d<=1 "
                "ORDER BY 2,1 LIMIT 8 OFFSET 1) ")
        for prefix in (walk, walk.replace("RECURSIVE ", "").replace("UNION ALL", "UNION")):
            for left, right in (("team t", "staff s"), ("staff s", "team t")):
                for mode in ("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"):
                    tail = f" FROM {left} {mode} {right} ON t.n=s.id"
                    self.compare(prefix + "SELECT t.n,t.d,s.name,s.id" + tail + " ORDER BY t.d,t.n,s.id",
                                 prefix + "SELECT count(*)" + tail,
                                 prefix + "SELECT s.name,t.d" + tail + " WHERE t.d>=1 ORDER BY t.d,t.n LIMIT 3")
        self.compare(walk + "SELECT s.name,t.d FROM staff s JOIN team t ON s.id=t.n ORDER BY t.d,s.id",
                     walk + "SELECT s.id,count(*) FROM team t JOIN staff s ON s.id=t.n GROUP BY s.id ORDER BY s.id")
        for prefix in (walk, walk.replace("UNION ALL", "UNION")):
            for mode in ("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"):
                source = f" FROM team t {mode} TEAM x ON t.n=x.n"
                self.compare(prefix + "SELECT t.n,t.d,x.d" + source + " ORDER BY t.n,t.d,x.d",
                             prefix + "SELECT count(*)" + source,
                             prefix + "SELECT t.n,x.d" + source + " WHERE t.d=1 ORDER BY t.n,x.d",
                             prefix + "SELECT t.n,x.n" + source + " AND x.d=1 ORDER BY t.n,x.n")
        for bad in ("SELECT t.rowid FROM team t JOIN staff s ON s.id=t.n",
                    "SELECT t.n FROM team t JOIN team x ON t.n<x.n",
                    "SELECT t.n FROM team t CROSS JOIN team x",
                    "SELECT t.n FROM team t JOIN team t ON t.n=t.n",
                    "SELECT n FROM team t JOIN team x ON t.n=x.n",
                    "SELECT t.n FROM team t JOIN staff s ON s.id=team.n"):
            self.cli(walk + bad, error=True)

    def test_recursive_join_budget(self):
        self.create("CREATE TABLE labels(id INTEGER PRIMARY KEY, label TEXT); INSERT INTO labels VALUES(1,'one');")
        query = ("WITH seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<65536) "
                 "SELECT count(*) FROM seq LEFT JOIN labels ON seq.n=labels.id")
        self.compare(query)
        self.cli(query.replace("65536", "65537"), error=True)
        self.cli(query.replace("count(*)", "seq.n").replace("65536", "65537") + " LIMIT 1", error=True)

        pairs = ("WITH q(n) AS (VALUES(0) UNION ALL SELECT (n+1)%1 FROM q LIMIT 256) "
                 "SELECT count(*) FROM q a JOIN q b ON a.n=b.n")
        self.compare(pairs, pairs.replace("256", "0"))
        self.cli(pairs.replace("256", "257"), error=True)
        self.cli(pairs.replace("256", "65537").replace("count(*)", "a.n") + " LIMIT 1", error=True)

    def test_recursive_graph_pairs(self):
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            INSERT INTO edge VALUES(1,2),(1,3),(2,4),(3,4),(4,5),(5,1),(1,2);""")
        # Same pair via both arms, same node at different depths, repeated
        # roots and a back edge. A skipped pair must stay in the seen set.
        walk = ("WITH path(n,d) AS (VALUES(1,0),(1,0),(4,0) UNION SELECT child,d+1 "
                "FROM edge JOIN path ON edge.parent=path.n WHERE path.d<6 {} {}) ")
        for order in ("", "ORDER BY 2,1", "ORDER BY 2 DESC,1", "ORDER BY 1 DESC,2"):
            for page in ("", "LIMIT 0", "LIMIT 6 OFFSET 1", "LIMIT 4 OFFSET 8"):
                prefix = walk.format(order, page)
                self.compare(prefix + "SELECT * FROM path", prefix + "SELECT count(*),sum(d) FROM path",
                             prefix + "SELECT n,min(d) FROM path GROUP BY n ORDER BY n")

    def test_recursive_graph_pair_limits(self):
        walk = ("WITH p(n,d) AS (VALUES(1,0) UNION SELECT b,d+1 FROM p JOIN edge "
                "ON edge.a=p.n WHERE p.d<{}) ")
        # The last duplicate at full capacity must be harmless.
        self.create("CREATE TABLE edge(a INTEGER,b INTEGER); INSERT INTO edge VALUES(1,1),(1,1);")
        self.compare(walk.format(65535) + "SELECT count(*),max(d) FROM p")
        self.cli(walk.format(65536) + "SELECT n FROM p LIMIT 1", error=True)
        # Only 1,025 distinct pairs, but 1,024 copies of the loop per expansion.
        self.create("""CREATE TABLE edge(a INTEGER,b INTEGER);
            WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<1024)
            INSERT INTO edge SELECT 1,1 FROM q;""")
        self.compare(walk.format(1024) + "SELECT count(*),max(d) FROM p")
        self.cli(walk.format(1025) + "SELECT n FROM p LIMIT 1", error=True)

    def test_recursive_graph_payload(self):
        self.create("""CREATE TABLE routes(id INTEGER PRIMARY KEY, dest INTEGER,
            label TEXT COLLATE NOCASE, origin INTEGER, payload BLOB);
            INSERT INTO routes VALUES(7,2,'first',1,zeroblob(1000000)),
                                     (8,3,NULL,2,zeroblob(1000000)),(9,1,'loop',3,NULL);""")
        query = ("WITH q(n) AS (VALUES(1) UNION SELECT r.dest FROM routes r JOIN q "
                 "ON r.origin=q.n) SELECT n FROM q ORDER BY n")
        self.compare(query, query.replace("r.dest", "r.origin").replace("r.origin=q", "r.dest=q"))
        for statement, pages in [(query, 1), ("SELECT payload FROM routes", 489)]:
            run = subprocess.run([BINARY, self.file, "--stats", statement], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, check=True, text=True, timeout=10)
            self.assertEqual(run.stderr.splitlines()[1:], [f"root=2 pages_visited={pages} records_decoded=3"])
        for bad in ("r.label", "r.payload", "r.rowid", "r.origin", "r.missing"):
            self.cli(query.replace("r.dest", bad), error=True)
        self.create("""CREATE TABLE routes(label TEXT, origin INTEGER);
            INSERT INTO routes VALUES('old',1);
            ALTER TABLE routes ADD COLUMN dest INTEGER DEFAULT 2;
            INSERT INTO routes VALUES('new',2,3);""")
        self.compare(query)
        self.create("""CREATE TABLE routes(label TEXT, origin INTEGER, dest INTEGER DEFAULT 2);
            INSERT INTO routes VALUES('old',1,2),('new',2,NULL);""")
        self.cli(query, error=True)

    def test_recursive_graph_hierarchy(self):
        down = ("WITH tree(n) AS (VALUES({}) UNION SELECT f.id FROM folders f JOIN tree t "
                "ON f.parent=t.n ORDER BY 1) SELECT n FROM tree")
        up = ("WITH tree(n) AS (VALUES({}) UNION SELECT f.parent FROM folders f JOIN tree t "
              "ON t.n=f.id WHERE f.parent IS NOT NULL ORDER BY 1) SELECT n FROM tree")
        # Inline DESC stores id in the record. Table-level DESC still aliases the rowid.
        for key in ("id INTEGER PRIMARY KEY", "id INTEGER PRIMARY KEY DESC",
                    "id INTEGER, PRIMARY KEY(id DESC)"):
            self.create(f"""CREATE TABLE folders(name TEXT, parent INTEGER, {key});
                INSERT INTO folders VALUES ('root',NULL,-9),('child',-9,0),('sibling',-9,-1),
                    ('leaf',0,9223372036854775807),('cycle',6,5),('cycle',5,6),('self',8,8);""")
            for start in (-9, -1, 0, 9223372036854775807, 5, 8, 42):
                self.compare(down.format(start), up.format(start))
            self.cli(up.format(0).replace(" WHERE f.parent IS NOT NULL", ""), error=True)
            for bad in ("f.id IS NOT NULL", "t.parent IS NOT NULL", "f.parent IS NULL", "f.parent>0"):
                self.cli(up.format(0).replace("f.parent IS NOT NULL", bad), error=True)
        self.create("""CREATE TABLE folders(id INTEGER PRIMARY KEY, parent INTEGER);
            INSERT INTO folders VALUES(1,NULL),(2,1),(3,'bad');""")
        self.cli(up.format(2), error=True)
        self.cli(down.format(1), error=True)

    def test_recursive_graph_limits(self):
        sql = ("WITH path(node) AS (VALUES(1) UNION SELECT child FROM edge JOIN path "
               "ON edge.parent=path.node) SELECT node FROM path")
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<65536)
            INSERT INTO edge SELECT x,x+1 FROM n;""")
        self.cli(sql, error=True)
        page = sql.replace("path.node)", "path.node LIMIT 1 OFFSET 65535)")
        self.compare(page)
        self.create("""CREATE TABLE edge(parent INTEGER, child INTEGER);
            WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<65537)
            INSERT INTO edge SELECT 1,2 FROM n;""")
        self.cli(sql + " LIMIT 1", error=True)
        for columns in ("parent TEXT PRIMARY KEY, child INTEGER", "parent INTEGER, child TEXT",
                        "parent INTEGER COLLATE NOCASE, child INTEGER"):
            self.create(f"CREATE TABLE edge({columns});")
            self.cli(sql, error=True)
        self.create("CREATE TABLE edge(parent INTEGER, child INTEGER); INSERT INTO edge VALUES(1,2),(3,4);")
        for bad in ("other.child", "node", "abs(child)"):
            self.cli(sql.replace("SELECT child", "SELECT " + bad), error=True)
        for bad in ("path.parent=path.node", "edge.parent>path.node", "edge.parent=path.id"):
            self.cli(sql.replace("edge.parent=path.node", bad), error=True)
        self.compare(sql.replace(" UNION ", " UNION ALL "))
        for value in ("NULL", "1.25", "'oops'", "X'FF'"):
            self.create("CREATE TABLE edge(parent INTEGER, child INTEGER); "
                        f"INSERT INTO edge VALUES(1,2),(2,3),(3,{value});")
            self.cli(sql + " LIMIT 1", error=True)

    def test_recursive_rejections(self):
        self.create("CREATE TABLE t(id INTEGER)")
        for seed, step, guard in ((0, "+0", "<1"), (0, "-1", "<1"), (0, "+1", ">-1"),
                                  (1, "+1", "<1000001"), (2**63-1, "+1", "<=9223372036854775807"),
                                  (-2**63, "-1", ">=-9223372036854775808"), (0, "+1", "!=3")):
            self.cli(f"WITH RECURSIVE q(n) AS (VALUES({seed}) UNION ALL SELECT n{step} FROM q WHERE n{guard}) "
                     "SELECT n FROM q LIMIT 1", error=True)
        for term in ("UNION SELECT n+1 FROM q WHERE n!=3", "UNION ALL SELECT n+1 FROM q",
                     "UNION ALL SELECT n+1 FROM t WHERE n<3", "UNION ALL SELECT n*2 FROM q WHERE n<3",
                     "UNION ALL SELECT n+1 FROM q WHERE other<3"):
            self.cli(f"WITH RECURSIVE q(n) AS (VALUES(1) {term}) SELECT * FROM q", error=True)

    def test_stored_views(self):
        # Turso views.sqltest, view-basic-filtering, plus an explicit column list.
        self.create("""CREATE TABLE products(id INTEGER, name TEXT, price INTEGER, category TEXT);
            INSERT INTO products VALUES (1,'Laptop',1200,'Electronics'),(2,'Mouse',25,'Electronics'),
                (3,'Desk',350,'Furniture'),(4,'Chair',150,'Furniture'),(5,'Monitor',400,'Electronics'),
                (6,'Keyboard',75,'Electronics');
            CREATE VIEW expensive_electronics AS SELECT id,name,price FROM products
                WHERE category='Electronics' AND price>100;
            CREATE VIEW "Top items"(key,title) AS SELECT id,name FROM products ORDER BY price DESC LIMIT 3;
            CREATE VIEW literal AS SELECT name AS title FROM products WHERE category='?';
            CREATE VIEW catalogue AS SELECT * FROM products;""")
        before = self.file.read_bytes()
        self.compare("SELECT * FROM expensive_electronics ORDER BY price",
                     "SELECT name FROM EXPENSIVE_ELECTRONICS ORDER BY name",
                     "SELECT main_alias.* FROM main.catalogue AS main_alias ORDER BY id",
                     "SELECT price,count(*) FROM catalogue GROUP BY price ORDER BY price",
                     "SELECT v.name FROM expensive_electronics AS v WHERE v.price>500",
                     "SELECT count(*) FROM expensive_electronics WHERE price<50",
                     'SELECT title FROM "Top items" WHERE key>1 ORDER BY title',
                     "SELECT * FROM literal", "SELECT * FROM catalogue ORDER BY id LIMIT 2 OFFSET 3")
        self.assertEqual(self.file.read_bytes(), before)

    def test_view_matrix(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT,n INTEGER);
            INSERT INTO t VALUES(1,'Z',2),(4,'é',3),(2,NULL,0),(5,'a',-1),(7,'ab',88);
            CREATE VIEW plain AS SELECT * FROM t;
            CREATE VIEW filt AS SELECT id,s,n FROM t WHERE n>0;
            CREATE VIEW renamed(id,s,n) AS SELECT rowid,s,n FROM t ORDER BY id DESC LIMIT 3;
            CREATE VIEW caps AS SELECT ID,S,N FROM t;""")
        for view in ("plain", "filt", "renamed", "caps"):
            for columns in ("*", "id,s", "s AS label,n", "n,id"):
                for where in ("", " WHERE id>1", " WHERE n>=2", " WHERE s IS NULL", " WHERE s IS NOT NULL"):
                    self.compare(*(f"SELECT {columns} FROM {view}{where} ORDER BY {order}" for order in
                                   ("id", "n DESC,id LIMIT 3", "s,id LIMIT 2 OFFSET 1")))

    def test_table_metadata(self):
        # Turso #7647 table-info-composite-primary-key: pk is a position.
        self.create("""CREATE TABLE t(a, b, c, d, PRIMARY KEY(c, a, d));
            CREATE TABLE w(a text, b integer, c blob, PRIMARY KEY(c, a)) WITHOUT ROWID;
            CREATE TABLE generated(id integer primary key, twice int AS (id*2),
                name text DEFAULT ('it''s'), size integer GENERATED ALWAYS AS (length(name)) STORED NOT NULL,
                weight numeric(10, 2), flag INTEGER DEFAULT ((-2)), raw blob DEFAULT x'00af');
            CREATE TABLE "it's here"(id integer primary key desc, "two words" double precision,
                a text default null, b integer default + 2);
            CREATE VIEW v AS SELECT * FROM t;""")
        names = ["t", "[W]", "generated", "'it''s here'", "absent", "sqlite_schema"]
        if sqlite3.sqlite_version_info >= (3, 37):
            with closing(sqlite3.connect(self.file)) as db:
                db.executescript("""CREATE TABLE strict_key(a text, b integer, PRIMARY KEY(b,a)) STRICT;
                    CREATE TABLE strict_alias(a integer primary key, b text) STRICT;""")
            names.extend(["strict_key", "strict_alias"])
        self.compare(*(f"PrAgMa main.{kind}({name});" for kind in ("table_info", "table_xinfo") for name in names))
        saved = self.file.read_bytes()
        for sql in ("PRAGMA table_info(v)", "PRAGMA temp.table_info(t)", "PRAGMA table_info(?)",
                    "PRAGMA table_info(t); DELETE FROM t", "PRAGMA table_info(t) UNION SELECT 1",
                    "PRAGMA table_xinfo(t, t)", "PRAGMA writable_schema=ON", "SELECT * FROM generated"):
            self.cli(sql, error=True)
        self.assertEqual(self.file.read_bytes(), saved)

    def test_view_boundaries(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, n INTEGER);
            INSERT INTO t VALUES(1,2);
            CREATE VIEW v AS SELECT n FROM t WHERE id=01;
            CREATE VIEW nested AS SELECT * FROM v;
            CREATE VIEW cycle AS SELECT * FROM cycle;
            CREATE VIEW a AS SELECT * FROM b;
            CREATE VIEW b AS SELECT * FROM a;
            CREATE VIEW bad(x,y) AS SELECT n FROM t;
            CREATE VIEW joined AS SELECT t.n FROM t JOIN t AS u ON t.id=u.id;""")
        for name in ("nested", "cycle", "a", "bad", "joined"):
            self.cli("SELECT * FROM " + name, error=True)
        for sql in ("SELECT rowid FROM v", "SELECT id FROM v", "SELECT v.n FROM v AS other"):
            self.cli(sql, error=True)
        self.cli("--scan", "v", error=True)
        # SQLite disallows placeholders in a view. Change only the disposable schema text.
        data = self.file.read_bytes()
        self.assertEqual(data.count(b"WHERE id=01"), 1)
        for marker in (b"? ", b"?1"):
            self.file.write_bytes(data.replace(b"WHERE id=01", b"WHERE id=" + marker))
            self.cli("SELECT * FROM v", error=True)
            self.cli("SELECT * FROM v WHERE n=?1", "2", error=True)

    def test_projection_literals(self):
        self.create("""CREATE TABLE t1 (id TEXT PRIMARY KEY, val TEXT);
                       CREATE TABLE t2 (id TEXT PRIMARY KEY, val TEXT);
                       INSERT INTO t1 VALUES ('1','apple'),('2','banana');
                       INSERT INTO t2 VALUES ('3','xenon'),('4','yam');
                       CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,s TEXT);
                       CREATE INDEX ix ON t(k);
                       INSERT INTO t VALUES(1,4,'A'),(2,4,'B'),(3,5,'C');
                       CREATE TABLE keyed(s TEXT,k INTEGER PRIMARY KEY DESC) WITHOUT ROWID;
                       INSERT INTO keyed SELECT s,id FROM t;""")
        # All four statements in Turso's union_all.sqltest.
        self.compare(
            "SELECT 'A' AS dim, val FROM t1 UNION ALL SELECT 'B' AS dim, val FROM t2",
            "SELECT 'A' AS dim, val FROM t1 WHERE val = 'apple' UNION ALL "
            "SELECT 'B' AS dim, val FROM t2 WHERE val = 'xenon'",
            "SELECT 'A' AS dim, val FROM t1 WHERE id IN (SELECT id FROM t1 WHERE val = 'apple') "
            "UNION ALL SELECT 'B' AS dim, val FROM t2 WHERE id IN (SELECT id FROM t2 WHERE val = 'xenon')",
            "SELECT 'A' AS dim, val, 1 AS n FROM t1 WHERE id IN (SELECT id FROM t1 WHERE val = 'apple') "
            "UNION ALL SELECT 'B' AS dim, val, 2 AS n FROM t2 WHERE id IN (SELECT id FROM t2 WHERE val = 'xenon')",
            "SELECT 'it''s snow',val,1 AS n,-9223372036854775808,1.0,0x10,x'00FF',NULL FROM t1",
            "SELECT 'tag',*,NULL,0.25 FROM t ORDER BY id DESC",
            "SELECT 'tag' AS k,k FROM t ORDER BY k,id DESC",
            "SELECT 'tag' AS k,k FROM t ORDER BY t.k DESC,id",
            "SELECT 'tag' AS k,id FROM t WHERE k=4 ORDER BY id",
            "SELECT 1 FROM t WHERE k=4 ORDER BY id LIMIT 1 OFFSET 1",
            "SELECT DISTINCT 'tag' AS tag,k,NULL,1,1.0 FROM t ORDER BY 1,2 DESC",
            "SELECT DISTINCT 'same' FROM t",
            "SELECT DISTINCT 1 FROM t WHERE id<0",
            "SELECT 'tag',s,k FROM keyed ORDER BY k DESC",
            "SELECT DISTINCT 'tag',s,k FROM keyed ORDER BY 1,k DESC",
            "SELECT 'K',k,count(*) FROM t GROUP BY k ORDER BY 2",
            "SELECT 'empty',count(*),sum(k),x'ff',1.0 FROM t WHERE id<0",
            "SELECT count(*),'tag',min(s),x'' FROM t HAVING count(*)>0",
            "SELECT 'tag' AS label,count(*) FROM t GROUP BY label",
            "SELECT 'tag',id,row_number() OVER (ORDER BY s) FROM t ORDER BY id",
            "SELECT 'tag',id FROM t WHERE id IN (SELECT id FROM t WHERE k=4)",
            "SELECT 'tag',a.s,b.k FROM t a LEFT JOIN t b ON a.id=b.k ORDER BY a.id",
            "SELECT 'tag',k FROM (SELECT k FROM t ORDER BY id) a ORDER BY 1,k",
            "SELECT tag,k FROM (SELECT 'tag' AS tag,k FROM t) q ORDER BY k",
            "SELECT NULL AS label, count(*) FROM (SELECT k FROM t WHERE id<0) q",
        )
        for sql in ("SELECT 'x' AS tag,k FROM t WHERE tag='x'", "SELECT ? FROM t LIMIT 0",
                    "SELECT x'0' FROM t", "SELECT 'x' + id FROM t", "SELECT 'x' AS FROM t",
                    "SELECT ?1,id FROM t", "SELECT 'x',missing FROM t LIMIT 0"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_union_order(self):
        # Turso's compound-select-orderby.sqltest. Keep duplicates, even
        # if another SELECT has the same two fields on this page.
        self.create("""CREATE TABLE t1(a INTEGER,b TEXT,c INTEGER);
                       INSERT INTO t1 VALUES (3,'cherry',30),(1,'apple',10),(5,'elderberry',50),
                           (2,'banana',20),(4,'date',40);
                       CREATE TABLE t2(a INTEGER,b TEXT,c INTEGER);
                       INSERT INTO t2 VALUES (6,'fig',60),(2,'banana',20),(8,'honeydew',80),
                           (4,'date',40),(7,'grape',70);
                       CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT, b TEXT COLLATE NOCASE, c TEXT COLLATE RTRIM);
                       INSERT INTO t VALUES (1,'e','M','Z '),(2,'Z','a','Z'),(3,'c','z','A'),(4,NULL,NULL,NULL);
                       CREATE INDEX ix ON t(a);
                       CREATE TABLE u(n TEXT COLLATE NOCASE,k INTEGER PRIMARY KEY) WITHOUT ROWID;
                       INSERT INTO u SELECT b,id FROM t;""")
        self.compare(
            "SELECT a, b FROM t1 UNION ALL SELECT a, b FROM t2 ORDER BY 1",
            "SELECT a, b FROM t1 UNION ALL SELECT a, b FROM t2 ORDER BY b",
            "SELECT a, b FROM t1 UNION ALL SELECT a, b FROM t2 ORDER BY 1 DESC",
            "SELECT a, b FROM t1 UNION ALL SELECT a, b FROM t2 ORDER BY 2 DESC",
            "SELECT a, b, c FROM t1 UNION ALL SELECT a, b, c FROM t2 ORDER BY c, a",
            "SELECT a, b FROM t1 UNION ALL SELECT a, b FROM t2 ORDER BY 1 LIMIT 3",
            "SELECT a, b FROM t1 UNION ALL SELECT a, b FROM t2 ORDER BY 1 LIMIT 3 OFFSET 2",
            "SELECT a AS val, b AS label FROM t1 UNION ALL SELECT a, b FROM t2 ORDER BY val DESC",
            "SELECT a * 10 AS val FROM t1 UNION ALL SELECT a * 10 FROM t2 ORDER BY 1",
            "SELECT a + c FROM t1 UNION ALL SELECT a + c FROM t2 ORDER BY a + c",
            "SELECT a, b FROM t1 UNION ALL SELECT NULL, NULL ORDER BY 1",
            "SELECT a, b FROM t1 WHERE a > 2 UNION ALL SELECT a, b FROM t2 WHERE a < 7 ORDER BY 1",
            "SELECT a, b, c FROM t1 UNION ALL SELECT a, b, c FROM t2 ORDER BY c ASC, b DESC",
            "SELECT 'c' UNION ALL SELECT 'a' UNION ALL SELECT 'b' ORDER BY 1 DESC",
            "SELECT a FROM t1 UNION ALL SELECT a FROM t2 ORDER BY a",
            "SELECT 'a' AS x UNION ALL SELECT 'B' ORDER BY 1 COLLATE NOCASE",
            "SELECT 'b' AS x UNION ALL SELECT 'A' ORDER BY x COLLATE NOCASE",
            "SELECT 'a' AS x UNION ALL SELECT 'B' ORDER BY 1 COLLATE NOCASE DESC",
            "SELECT a,b AS a FROM t UNION ALL SELECT b,a FROM t WHERE 0 ORDER BY a",
            "SELECT a AS z,b FROM t UNION ALL SELECT b,a FROM t WHERE 0 ORDER BY a",
            "SELECT a AS z,b AS z FROM t UNION ALL SELECT b,a FROM t WHERE 0 ORDER BY z",
            "SELECT a AS z,b FROM t UNION ALL SELECT a,b AS later FROM t ORDER BY LaTeR NULLS LAST,1",
            'SELECT 9 AS x UNION ALL SELECT 2 AS "first name" ORDER BY "first name"',
            "SELECT 2 AS x UNION ALL SELECT 1 AS y ORDER BY y LIMIT 1",
            "SELECT n,k FROM u UNION ALL SELECT b,id FROM t ORDER BY n,2",
            "SELECT a FROM t WHERE a='c' UNION ALL SELECT b FROM t ORDER BY 1",
            "SELECT * FROM t UNION ALL SELECT * FROM t ORDER BY c,2,1",
            "SELECT c,id FROM t UNION ALL SELECT a,id FROM t ORDER BY c,2 DESC",
            "SELECT 'B' AS x UNION ALL SELECT b FROM t ORDER BY x",
            "SELECT 1 UNION ALL SELECT b FROM t WHERE 0 UNION ALL SELECT a FROM t ORDER BY 1",
            "SELECT a FROM t WHERE 0 UNION ALL SELECT b FROM t ORDER BY 1",
            "SELECT id FROM t WHERE 0 UNION ALL SELECT b FROM t ORDER BY 1",
            "SELECT b FROM t UNION ALL SELECT 'B' ORDER BY 1 COLLATE BINARY",
            "SELECT b,id FROM (SELECT id,b FROM t) q UNION ALL SELECT 'B',13 ORDER BY b",
            "SELECT b,id FROM t UNION ALL SELECT a,id FROM t ORDER BY b COLLATE RTRIM DESC NULLS FIRST,id",
            "SELECT a,count(*) AS cnt FROM t GROUP BY a UNION ALL SELECT 'x',2 ORDER BY cnt,a",
            "SELECT id,row_number() OVER (ORDER BY b) AS rn FROM t UNION ALL SELECT 1,3 ORDER BY rn,id",
            "SELECT count(*) AS n FROM t1 UNION ALL SELECT count(*) FROM u ORDER BY n LIMIT 1",
            "SELECT 1 UNION ALL SELECT 1.0 UNION ALL SELECT NULL UNION ALL SELECT x'00ff' "
            "UNION ALL SELECT '1' ORDER BY 1 DESC NULLS FIRST",
        )
        for sql in ("SELECT t1.b FROM t1 UNION ALL SELECT t2.b FROM t2 ORDER BY t1.c",
                    "SELECT t1.b FROM t1 UNION ALL SELECT t2.b FROM t2 ORDER BY t3.y"):
            with closing(sqlite3.connect(self.file)) as db, self.assertRaises(sqlite3.OperationalError):
                db.execute(sql)
            self.cli(sql, error=True)
        for term in ("0", "2", "-1", "6641019685895816357", "1.5", "a", "NULL", "?", "1+0",
                     "1 DESC ASC", "1 NULLS", "1 COLLATE custom", "1,", ",".join(["1"]*9)):
            with self.subTest(term=term):
                self.cli(f"SELECT 1 UNION ALL SELECT b FROM t ORDER BY {term} LIMIT 0", error=True)

    def test_union_budget(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER);
                       WITH RECURSIVE n(i) AS (VALUES (1) UNION ALL SELECT i+1 FROM n WHERE i<65537)
                       INSERT INTO t SELECT i, i%7 FROM n;""")
        sql = "SELECT k,id FROM t WHERE id<=32768 UNION ALL SELECT k,id FROM t WHERE id>32768 ORDER BY k"
        self.compare(sql + " LIMIT 1", sql + " LIMIT 5 OFFSET 9", sql + " LIMIT 2 OFFSET 65534")
        for suffix in ("", " LIMIT 1 OFFSET 65536"):
            self.assertIn("sort row", self.cli(sql + suffix, error=True))
        self.create("""CREATE TABLE t(k INTEGER,b BLOB);
                       INSERT INTO t VALUES(1,zeroblob(8388608)),(2,zeroblob(8388608)),(3,x'01');""")
        sql = "SELECT k,b FROM t WHERE k<3 UNION ALL SELECT k,b FROM t WHERE k=3 ORDER BY 1 DESC"
        self.compare(sql + " LIMIT 0", sql + " LIMIT 1")
        self.assertIn("sort payload", self.cli(sql, error=True))

    def test_set_operations(self):
        # Turso compound-select-orderby.sqltest, including duplicate
        # rows, left-to-right chains and names from the second SELECT.
        self.create("""CREATE TABLE t1(a INTEGER,b TEXT,c INTEGER);
                       INSERT INTO t1 VALUES (3,'cherry',30),(1,'apple',10),(5,'elderberry',50),
                           (2,'banana',20),(4,'date',40);
                       CREATE TABLE t2(a INTEGER,b TEXT,c INTEGER);
                       INSERT INTO t2 VALUES (6,'fig',60),(2,'banana',20),(8,'honeydew',80),
                           (4,'date',40),(7,'grape',70);
                       CREATE TABLE t3(x INTEGER,y TEXT);
                       INSERT INTO t3 VALUES (10,'zulu'),(1,'alpha'),(5,'echo');""")
        self.compare(
            "SELECT upper(b) FROM t1 UNION ALL SELECT upper(b) FROM t2 ORDER BY upper(b)",
            "SELECT t1.b FROM t1 UNION ALL SELECT t2.b FROM t2 ORDER BY t1.b",
            "SELECT t1.b FROM t1 UNION ALL SELECT t2.b FROM t2 ORDER BY t2.b",
            "SELECT t1.a FROM t1 UNION ALL SELECT t2.a FROM t2 ORDER BY t1.a DESC",
            "SELECT t1.b FROM t1 UNION ALL SELECT t2.b FROM t2 ORDER BY t1.b COLLATE NOCASE DESC",
            "SELECT b AS fruit FROM t1 UNION ALL SELECT b FROM t2 ORDER BY t1.b",
            "SELECT t1.b FROM t1 EXCEPT SELECT t2.b FROM t2 ORDER BY t1.b",
            "SELECT t1.b FROM t1 INTERSECT SELECT t2.b FROM t2 ORDER BY t2.b",
            "SELECT t1.b FROM t1 UNION SELECT t2.b FROM t2 UNION ALL SELECT t3.y FROM t3 ORDER BY t3.y",
            "SELECT a, b FROM t1 UNION SELECT a, b FROM t2 ORDER BY 1",
            "SELECT a, b FROM t1 UNION SELECT a, b FROM t2 ORDER BY b",
            "SELECT a, b FROM t1 UNION SELECT a, b FROM t2 ORDER BY 1 DESC",
            "SELECT a, b, c FROM t1 UNION SELECT a, b, c FROM t2 ORDER BY c DESC, a ASC",
            "SELECT a, b FROM t1 INTERSECT SELECT a, b FROM t2 ORDER BY 1",
            "SELECT a, b FROM t1 INTERSECT SELECT a, b FROM t2 ORDER BY 1 DESC",
            "SELECT a, b FROM t1 INTERSECT SELECT a, b FROM t2 ORDER BY b DESC",
            "SELECT a, b FROM t1 EXCEPT SELECT a, b FROM t2 ORDER BY 1",
            "SELECT a, b FROM t1 EXCEPT SELECT a, b FROM t2 ORDER BY 1 DESC",
            "SELECT a, b FROM t1 EXCEPT SELECT a, b FROM t2 ORDER BY b",
            "SELECT a, b FROM t1 UNION SELECT a, b FROM t2 ORDER BY 1 LIMIT 4",
            "SELECT a, b FROM t1 EXCEPT SELECT a, b FROM t2 ORDER BY 1 LIMIT 2",
            "SELECT a, b FROM t1 INTERSECT SELECT a, b FROM t2 ORDER BY 1 LIMIT 1",
            "SELECT a, b FROM t1 UNION SELECT a, b FROM t2 ORDER BY 1 LIMIT 3 OFFSET 3",
            "SELECT a FROM t1 UNION SELECT a FROM t2 INTERSECT SELECT x FROM t3 ORDER BY 1",
            "SELECT a AS num, b AS name FROM t1 UNION SELECT a, b FROM t2 ORDER BY num",
            "SELECT NULL AS a UNION SELECT 1 UNION SELECT 2 UNION SELECT NULL ORDER BY 1 DESC",
            "SELECT a, b FROM t2 EXCEPT SELECT a, b FROM t1 ORDER BY 1",
            "SELECT a FROM t1 INTERSECT SELECT a FROM t2 UNION SELECT x FROM t3 ORDER BY 1",
            "SELECT 'c' UNION SELECT 'a' UNION SELECT 'b' ORDER BY 1",
            "SELECT a FROM t1 UNION SELECT a FROM t2 ORDER BY 1 LIMIT 0",
            "SELECT a, b FROM t1 EXCEPT SELECT a, b FROM t2 ORDER BY 1 LIMIT 2 OFFSET 1",
            "SELECT a FROM t1 UNION SELECT b FROM t2 ORDER BY b",
            "SELECT a, b FROM t1 UNION SELECT a, b FROM t2 UNION ALL SELECT x, y FROM t3 ORDER BY 1",
            "SELECT a FROM t1 UNION ALL SELECT a FROM t2 EXCEPT SELECT x FROM t3 ORDER BY 1",
            "SELECT a,count(*) FROM t1 GROUP BY a INTERSECT SELECT a,1 FROM t2",
            "SELECT a FROM (SELECT a FROM t1 ORDER BY a LIMIT 2) q EXCEPT SELECT a FROM t2",
            "SELECT a,row_number() OVER (ORDER BY b) FROM t1 UNION SELECT x,x FROM t3 ORDER BY 2",
            "SELECT a FROM t1 EXCEPT SELECT a FROM t1 UNION SELECT x FROM t3",
            "SELECT a FROM t1 WHERE 0 INTERSECT SELECT a FROM t2 UNION SELECT 3",
            "SELECT 1 EXCEPT SELECT 1 UNION SELECT 1.0",
            "SELECT 'except' AS \"intersect\" EXCEPT SELECT 'EXCEPT' ORDER BY \"intersect\"",
            "SELECT 'INTERSECT' UNION SELECT 'UNION'; -- EXCEPT SELECT 3",
            " UNION ".join(f"SELECT {i%4}" for i in range(8)),
        )
        for sql in ("SELECT a FROM t1 UNION SELECT c FROM t1 ORDER BY a+1",
                    "SELECT 1 UNION SELECT 2 ORDER BY 6641019685895816357",
                    "SELECT 1 UNION DISTINCT SELECT 1", "SELECT 1 INTERSECT ALL SELECT 1",
                    "SELECT 1 EXCEPT ALL SELECT 1", "SELECT 1 UNION SELECT 2,3 LIMIT 0",
                    "SELECT 1 EXCEPT", "SELECT 2 INTERSECT DELETE FROM t2", "SELECT 1 EXCEPT SELECT ? LIMIT 0",
                    "SELECT 1 UNION SELECT 2 UNION SELECT missing FROM t2 LIMIT 1",
                    "SELECT a FROM t1 ORDER BY a INTERSECT SELECT a FROM t2",
                    "SELECT 1 EXCEPT SELECT 2 LIMIT 2 UNION SELECT 3", " UNION ".join(["SELECT 1"]*17)):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_compound_arithmetic(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b REAL,c INTEGER);
                       INSERT INTO t VALUES(1,4,4,2),(2,1,2,1),(3,8,NULL,8),(4,-2,1.5,4);""")
        for op in ("UNION ALL", "UNION", "INTERSECT", "EXCEPT"):
            query = ("SELECT a-b AS diff,b-a AS rev,id FROM t x WHERE id<4 "
                     f"{op} SELECT b-a,a-b,id FROM t y WHERE id>1 ORDER BY ")
            for order in ("a-b,2,3", "b-a DESC,1,3", "y.a-y.b,1,3", "x.b-x.a,1,3", "(x.a-b),2,3"):
                self.compare(query + order, query + order + " LIMIT 3 OFFSET 1")
        self.compare("SELECT a+c,id FROM t UNION ALL SELECT a+b,id FROM t ORDER BY a+b,2",
                     "SELECT a-b,b-a FROM (SELECT a,b FROM t) x UNION ALL SELECT 2,3 ORDER BY x.b-x.a,1",
                     "SELECT a/c FROM t EXCEPT SELECT b/a FROM t ORDER BY a/c",
                     "SELECT x.a+y.c,x.id FROM t x JOIN t y ON x.id=y.id UNION ALL SELECT 1,2 "
                     "ORDER BY x.a+y.c,2")
        for order in ("b+a", "a-b", "x.a+y.b", "a+c", "x.a+t.b", "total+b", "1+a", "a+b+c"):
            sql = "SELECT a+b AS total FROM t x UNION ALL SELECT a+b FROM t y ORDER BY " + order
            with self.subTest(order=order):
                self.cli(sql + " LIMIT 0", error=True)

    def test_compound_width(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY); INSERT INTO t VALUES(2),(1);")
        self.compare("SELECT 5 AS v UNION ALL SELECT 3 UNION ALL SELECT 7 UNION ALL SELECT 1 "
                     "UNION ALL SELECT 9 UNION ALL SELECT 2 UNION ALL SELECT 8 UNION ALL SELECT 4 "
                     "UNION ALL SELECT 6 UNION ALL SELECT 10 ORDER BY 1",
                     "SELECT 5 AS v UNION ALL SELECT 3 UNION ALL SELECT 7 UNION ALL SELECT 1 "
                     "UNION ALL SELECT 9 UNION ALL SELECT 2 UNION ALL SELECT 8 UNION ALL SELECT 4 "
                     "UNION ALL SELECT 6 UNION ALL SELECT 10 ORDER BY 1 DESC")
        for op in (" UNION ALL ", " UNION ", " INTERSECT ", " EXCEPT "):
            arms = [f"SELECT id AS a{i} FROM t" for i in range(16)]
            sql = op.join(arms)
            self.compare(sql + " ORDER BY a15 DESC LIMIT 3 OFFSET 1", f"SELECT count(*) FROM ({sql})")
            for extra in ("SELECT 1", "SELECT missing FROM t", "SELECT 1,2"):
                self.cli(sql + op + extra + " LIMIT 0", error=True)
            for last in ("SELECT missing FROM t", "SELECT 1,2"):
                self.cli(op.join(arms[:-1] + [last]) + " LIMIT 0", error=True)
        for n in (8, 12, 15):
            sql = " UNION ALL ".join(["SELECT 1"] * n) + " EXCEPT SELECT 2"
            sql += " UNION ALL SELECT 1" * (15 - n)
            self.compare(sql, sql + " ORDER BY 1 LIMIT 2")

    def test_compound_source(self):
        self.create("""CREATE TABLE t1(a INTEGER,b TEXT);
                       INSERT INTO t1 VALUES(3,'cherry'),(1,'apple'),(5,'elderberry'),(2,'banana'),(4,'date');
                       CREATE TABLE t2(a INTEGER,b TEXT);
                       INSERT INTO t2 VALUES(6,'fig'),(2,'banana'),(8,'honeydew'),(4,'date'),(7,'grape');""")
        self.compare("SELECT * FROM ( SELECT a, b FROM t1 UNION SELECT a, b FROM t2 ORDER BY 1 )",
                     "SELECT count(*) FROM (SELECT 1 UNION SELECT 2 LIMIT 0)",
                     "SELECT count(*) FROM (SELECT 1 UNION SELECT 2) LIMIT 1 OFFSET 1",
                     "SELECT q.* FROM (SELECT 2 AS a UNION ALL SELECT 1 ORDER BY 1) AS q",
                     "SELECT k,k FROM (SELECT x'00' AS k UNION SELECT NULL)",
                     "SELECT count(*) AS n FROM (SELECT NULL AS a UNION SELECT NULL) q",
                     "SELECT count(*) FROM (SELECT 1 AS a UNION SELECT 2 UNION ALL SELECT 1)",
                     "SELECT x FROM (SELECT 1 AS x UNION SELECT 1.0 AS y UNION ALL SELECT 'a') q")
        for op in ("UNION ALL", "UNION", "INTERSECT", "EXCEPT"):
            inner = f"SELECT a AS k,b FROM t1 {op} SELECT a,b FROM t2 ORDER BY b,a LIMIT 5 OFFSET 1"
            for output in ("*", "q.b,q.k AS id", "q.k", "count(*) AS n"):
                sql = f"SELECT {output} FROM ({inner}) q"
                self.compare(sql, sql+" LIMIT 1", sql+" LIMIT 3 OFFSET 2", sql+" LIMIT 7,3")
        source = "(SELECT a AS k,b FROM t1 UNION SELECT a,b FROM t2)"
        for sql in (f"SELECT bad FROM {source} LIMIT 0", f"SELECT x.k FROM {source} q",
                    f"SELECT count(*) FROM {source} WHERE k>1", f"SELECT * FROM {source} ORDER BY k",
                    f"SELECT count(k) FROM {source}", f"SELECT count(*) FILTER(WHERE k>0) FROM {source}",
                    f"SELECT upper(b) FROM {source}", f"SELECT DISTINCT k FROM {source}",
                    "SELECT * FROM (SELECT 1 AS a,2 AS A UNION SELECT 2,3)",
                    "SELECT count(*) FROM (SELECT 1 UNION SELECT missing FROM t1) LIMIT 0",
                    "SELECT * FROM (SELECT 1 UNION SELECT 2); DELETE FROM t2"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_compound_qualifiers(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, n TEXT COLLATE NOCASE, k INTEGER);
                       INSERT INTO t VALUES(1,'x',2),(2,'A',3),(3,'Z',1);
                       CREATE TABLE u(k INTEGER,n TEXT);
                       INSERT INTO u VALUES(4,'B'),(3,'b');""")
        self.compare(
            "SELECT n AS fruit,id FROM t UNION SELECT n,k FROM u ORDER BY t.n,2",
            "SELECT id,n FROM t UNION ALL SELECT k,n FROM u ORDER BY u.n,1",
            "SELECT n,id FROM t x UNION ALL SELECT n,k FROM u x ORDER BY x.k DESC,1",
            "SELECT k,id FROM t x UNION ALL SELECT n,k FROM u x ORDER BY x.k,2",
            "SELECT x.id,y.n FROM t x JOIN u y ON x.k=y.k UNION ALL SELECT id,n FROM t ORDER BY y.n,x.id",
            "SELECT * FROM t x UNION SELECT * FROM t y ORDER BY y.n,x.id",
            "SELECT 4,'c' UNION SELECT id,n FROM t x ORDER BY x.rowid",
            "SELECT n FROM t UNION SELECT x.n FROM (SELECT n FROM u) x ORDER BY x.n",
            "SELECT n FROM (SELECT n FROM t) q UNION SELECT 'A' ORDER BY q.n",
            'SELECT n FROM t AS "a.b" UNION ALL SELECT n FROM u ORDER BY "a.b"."n"',
            'SELECT n AS "x.k",id FROM t UNION SELECT n,k FROM u x ORDER BY x.k,1',
            "SELECT id AS v,n FROM t UNION ALL SELECT k,n FROM u ORDER BY U.K,2 LIMIT 3 OFFSET 1",
        )
        for key in ("x.fruit", "t.n", "t.fruit", "y.n", "x.k", "q.fruit", "u.n", "q.*"):
            sql = f"SELECT n AS fruit FROM t x UNION SELECT n FROM (SELECT n FROM u) q ORDER BY {key} LIMIT 0"
            with self.subTest(sql=sql):
                with closing(sqlite3.connect(self.file)) as db, self.assertRaises(sqlite3.OperationalError):
                    db.execute(sql)
                self.cli(sql, error=True)

    def test_compound_calls(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, n TEXT, k INTEGER);
                       INSERT INTO t VALUES(1,'Q',2),(2,'a',3),(3,'zzz',1);""")
        for call in ("lower", "upper", "typeof", "length"):
            self.compare(f"SELECT {call}(x.n) AS a,id FROM t x UNION SELECT {call}(n),id FROM t "
                         f"ORDER BY {call}(n),id",
                         f"SELECT n,id FROM t UNION ALL SELECT {call}(n),id FROM t x "
                         f"ORDER BY {call}(x.n) DESC NULLS FIRST,id",
                         f"SELECT {call}(q.n) FROM (SELECT n FROM t) q UNION SELECT NULL ORDER BY {call}(n)")
        self.compare("SELECT id,upper(n) AS k FROM t UNION ALL SELECT upper(n),id FROM t ORDER BY UPPER(n),1",
                     "SELECT lower(n),upper(n) FROM t INTERSECT SELECT lower(n),upper(n) FROM t "
                     "ORDER BY upper(n) COLLATE NOCASE",
                     "SELECT round(k),id FROM t UNION ALL SELECT 1,0 ORDER BY round(t.k),2 LIMIT 3")
        for key in ("lower(n)", "upper(k)", "upper(x.n)", "upper(v)", "n", "upper(?)"):
            sql = f"SELECT upper(n) AS v FROM t UNION ALL SELECT NULL ORDER BY {key} LIMIT 0"
            self.cli(sql, error=True)

    def test_mixed_sets(self):
        self.create("""CREATE TABLE t(k INTEGER,v TEXT);
                       INSERT INTO t VALUES (1,'z'),(2,'j'),(1,'a'),(1,'a'),(1,'z'),(2,NULL);""")
        for op in ("UNION", "INTERSECT", "EXCEPT"):
            for left in ("SELECT k,v FROM t", "SELECT k,v FROM t WHERE 0"):
                for prefix in ("", " UNION ALL SELECT 1,'a'"):
                    base = f"{left}{prefix} {op} SELECT k,v FROM t WHERE k=1"
                    tail = " UNION ALL SELECT k,v FROM t UNION ALL SELECT 1,'a'"
                    for order in ("", " ORDER BY k", " ORDER BY k DESC,v NULLS LAST"):
                        sql = base + tail + order
                        self.compare(sql, sql + " LIMIT 3", sql + " LIMIT 4 OFFSET 2",
                                     sql + " LIMIT 5,4", sql + " LIMIT 0")
        self.compare("SELECT 1 UNION ALL SELECT 2 INTERSECT SELECT 3",
                     "SELECT 1 EXCEPT SELECT 2 UNION ALL SELECT 3",
                     "SELECT 1 UNION ALL SELECT 1.0 EXCEPT SELECT 9 ORDER BY 1",
                     "SELECT 1 UNION SELECT 1.0 UNION ALL SELECT 1 ORDER BY 1",
                     "SELECT 1 UNION SELECT 1 UNION ALL SELECT 1 INTERSECT SELECT 1 UNION ALL SELECT 1",
                     "SELECT 2 UNION SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 1 ORDER BY 1 DESC LIMIT 1")
        for sql in ("SELECT 1 UNION SELECT 1 UNION ALL SELECT k,v FROM t LIMIT 0",
                    "SELECT 1 UNION ALL SELECT 1 EXCEPT SELECT missing FROM t LIMIT 0",
                    "SELECT 1 UNION SELECT 2 LIMIT 1 UNION ALL SELECT 3"):
            self.cli(sql, error=True)

    def test_set_equality(self):
        self.create("""CREATE TABLE names(a TEXT,b TEXT COLLATE NOCASE,c TEXT COLLATE RTRIM);
                       INSERT INTO names VALUES ('a','a','a'),('B','B','B'),(NULL,NULL,NULL),(x'41',x'41',x'41');""")
        for op in ("UNION", "INTERSECT", "EXCEPT"):
            for left, right in [("1", "1.0"), ("1.0", "1"), ("NULL", "NULL"), ("NULL,1", "NULL,1.0"),
                                ("1,'a'", "1,'b'"), ("x'41'", "'A'"), ("x'41'", "x'41'"), ("'7'", "7"),
                                ("9007199254740993", "9007199254740992.0"),
                                ("9223372036854775807", "9223372036854775808.0"),
                                ("b FROM names", "'A'"), ("c FROM names", "'a  '"), ("'A'", "b FROM names"),
                                ("a FROM names WHERE 0", "b FROM names"), ("b FROM names WHERE 0", "a FROM names"),
                                ("b FROM (SELECT b FROM names) q", "'A'")]:
                base = f"SELECT {left} {op} SELECT {right}"
                self.compare(base, base + " ORDER BY 1 DESC NULLS FIRST", base + " ORDER BY 1 COLLATE BINARY")
        # The fourth arm can change which pairs SQLite compares first.
        # 3.53 folds A and a on the right, though the left key is BINARY.
        self.create("""CREATE TABLE d(v);
                       INSERT INTO d VALUES (1),(1.0);
                       CREATE TABLE pair(a TEXT,b TEXT COLLATE NOCASE);
                       INSERT INTO pair VALUES ('A','A'),('a','a');""")
        prefix = "SELECT a FROM pair WHERE 0 UNION SELECT 1 UNION SELECT b FROM pair"
        self.compare(prefix, prefix + " ORDER BY 1",
                     "SELECT a FROM pair EXCEPT SELECT 1 UNION SELECT b FROM pair UNION SELECT 8",
                     "SELECT a FROM pair UNION SELECT 1 INTERSECT SELECT b FROM pair UNION SELECT 8")
        for suffix in ("", " ORDER BY 1", " LIMIT 0"):
            sql = "SELECT 'a' UNION SELECT 'A' UNION ALL SELECT b FROM pair WHERE 0" + suffix
            self.assertIn("late collation", self.cli(sql, error=True))
        for extra in (" UNION SELECT 8", " UNION SELECT 8 ORDER BY 1 LIMIT 0"):
            self.assertIn("conflicting collations", self.cli(prefix + extra, error=True))
        # SQLite 3.45/3.46 and 3.53 keep different storage classes for
        # duplicates from the same input without ORDER BY. Pin the latter.
        self.compare("SELECT v FROM d UNION SELECT 9 ORDER BY 1")
        sql = "SELECT v FROM d UNION SELECT 9"
        self.assertEqual(self.cli(sql), "[1]\n[9]\n")
        with closing(sqlite3.connect(self.file)) as db:
            if sqlite3.sqlite_version_info[:2] in ((3, 45), (3, 46)):
                self.assertIs(type(db.execute(sql).fetchone()[0]), float)
            elif sqlite3.sqlite_version_info[:2] == (3, 53):
                self.compare(sql)

    def test_set_limits(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER);
                       WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<65537)
                       INSERT INTO t SELECT i, (i*7919)%65536 FROM n;""")
        # Repeated keys do not fill the index. A later EXCEPT releases
        # slots for another UNION, even after many splits in the middle.
        sql = "SELECT k FROM t UNION SELECT k FROM t"
        self.compare(sql + " LIMIT 3 OFFSET 65533", sql + " ORDER BY 1 DESC LIMIT 4",
                     "SELECT k FROM t EXCEPT SELECT k FROM t WHERE id<=32768 UNION SELECT 65536 LIMIT 4",
                     "SELECT k FROM t INTERSECT SELECT k FROM t WHERE id<5 UNION SELECT 65536",
                     "SELECT k FROM t EXCEPT SELECT k FROM t UNION SELECT k FROM t LIMIT 1",
                     "SELECT 9 INTERSECT SELECT id FROM t")
        self.assertIn("sort row", self.cli(sql + " UNION SELECT 65536 LIMIT 1", error=True))
        mixed = sql + " UNION ALL SELECT k FROM t ORDER BY 1 DESC"
        self.compare(mixed + " LIMIT 3", mixed + " LIMIT 4 OFFSET 65532",
                     "SELECT k FROM t UNION ALL SELECT k FROM t EXCEPT SELECT k FROM t")
        self.assertIn("sort row", self.cli(mixed, error=True))
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,b BLOB);
                       INSERT INTO t VALUES(1,zeroblob(8388608)),(2,zeroblob(8388608)),(3,x'01');""")
        self.compare("SELECT b,id FROM t WHERE id<3 EXCEPT SELECT b,id FROM t WHERE id=1 "
                     "UNION SELECT b,id FROM t WHERE id=3 ORDER BY 2 DESC LIMIT 1",
                     "SELECT b FROM t UNION SELECT b FROM t ORDER BY 1 DESC LIMIT 0")
        self.assertIn("sort payload", self.cli("SELECT b,id FROM t WHERE id<3 UNION "
                                                "SELECT b,id FROM t WHERE id=3 LIMIT 1", error=True))

    def test_union_all(self):
        self.create("""CREATE TABLE co(x);
                       INSERT INTO co VALUES(3),(1),(1),(2);
                       CREATE TABLE t(id INTEGER, "UNION" TEXT);
                       INSERT INTO t VALUES(1,'one'),(2,'two');""")
        # Turso first-last-value-union-all-branches and compound-select-aggregate-arm-limit.
        self.compare(
            "SELECT first_value(x) OVER (ORDER BY x) FROM co UNION ALL "
            "SELECT last_value(x) OVER (ORDER BY x) FROM co;",
            "SELECT count(*) FROM t UNION ALL SELECT 9 LIMIT 1",
            "SELECT max(id) FROM t UNION ALL SELECT 9 LIMIT 1",
            "SELECT sum(id) FROM t UNION ALL SELECT 9 UNION ALL SELECT 10 LIMIT 2",
            "SELECT 1 UNION ALL SELECT count(*) FROM t UNION ALL SELECT 10 LIMIT 2",
            "SELECT count(*) FROM t UNION ALL SELECT 9 LIMIT 1 OFFSET 1",
            "SELECT max(id) FROM t UNION ALL SELECT 9 UNION ALL SELECT 10 LIMIT 2 OFFSET 1",
            "SELECT 1 UNION ALL SELECT count(*) FROM t UNION ALL SELECT 3 LIMIT 1 OFFSET 1",
            "SELECT 1 UNION ALL SELECT max(id) FROM t UNION ALL SELECT 3 LIMIT 1 OFFSET 1",
            "SELECT 1 UNION ALL SELECT 1.0 UNION ALL SELECT NULL UNION ALL SELECT x'00ff'",
            "SELECT 1 WHERE 0 UNION ALL SELECT 2 WHERE 0",
            "SELECT 3 AS x,4 AS x UNION ALL SELECT id,id FROM t LIMIT 2,3",
            "SELECT x FROM co WHERE x=1 uNiOn aLl SELECT id FROM t LIMIT 2+1 OFFSET -1",
            'SELECT "UNION" FROM t UNION ALL SELECT \'UNION ALL ?\' AS "?" LIMIT 1 OFFSET 2',
            "SELECT id FROM (SELECT id FROM t ORDER BY id DESC LIMIT 1) q UNION ALL SELECT 42",
            "SELECT x,count(*) FROM co GROUP BY x UNION ALL SELECT 0,NULL LIMIT 3 OFFSET 1",
            "SELECT 1 UNION ALL SELECT 2 LIMIT 0",
            "SELECT 1 UNION ALL SELECT 2; -- UNION ALL SELECT 3",
            " UNION ALL ".join(f"SELECT {i}" for i in range(8)),
        )
        self.assertEqual(self.cli("SELECT '?' AS x,? UNION ALL SELECT 'a?b',? LIMIT ? OFFSET ?",
                                  "4", "7", "1", "1"), '["a?b",7]\n')
        for sql in ["SELECT 1 UNION ALL", "SELECT 1 UNION ALL SELECT 1,2 LIMIT 0",
                    "SELECT 1 UNION ALL SELECT missing FROM t LIMIT 1",
                    "SELECT x FROM co ORDER BY x UNION ALL SELECT 2",
                    "SELECT 1 LIMIT 1 UNION ALL SELECT 2", "SELECT 1 UNION ALL SELECT 2 ORDER BY 1 UNION ALL SELECT 3",
                    "SELECT 1; UNION ALL SELECT 2", "SELECT 1 UNION ALL SELECT 2; SELECT 3",
                    "SELECT 1 UNION ALL SELECT 2 LIMIT 1 UNION ALL SELECT 3", "SELECT 1 UNION ALL VALUES(2)",
                    "SELECT 1 UNION ALL DELETE FROM t", "SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT ?",
                    "SELECT 1 UNION ALL SELECT 2 LIMIT NULL", "SELECT 1 UNION ALL SELECT 2 LIMIT 1; LIMIT 2",
                    " UNION ALL ".join(["SELECT 1"]*17)]:
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_union_roots(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,s TEXT);
                       CREATE INDEX ix ON t(k);
                       INSERT INTO t VALUES(1,4,'a'),(2,4,'b'),(3,5,'c');""")
        def trace(query, expected):
            run = subprocess.run([BINARY, self.file, "--stats", query], capture_output=True,
                                 check=True, text=True, timeout=10)
            roots = [dict(pair.split("=") for pair in row.split()) for row in run.stderr.splitlines()[1:]]
            self.assertEqual([(int(r["root"]), int(r["records_decoded"])) for r in roots], expected)
            self.compare(query)

        sql = "SELECT 'a' UNION ALL SELECT s FROM t INDEXED BY ix WHERE k=4 UNION ALL SELECT s FROM t"
        trace("SELECT 'tag',k,id FROM t INDEXED BY ix WHERE k=4 ORDER BY id", [(3, 2)])
        trace("SELECT 'tag',s FROM t INDEXED BY ix WHERE k=4 ORDER BY id LIMIT 1", [(3, 1), (2, 1)])
        trace(sql, [(3, 2), (2, 2), (2, 3)])
        trace(sql + " LIMIT 0", [])
        trace(sql + " LIMIT 1", [])
        trace(sql + " LIMIT 1 OFFSET 1", [(3, 1), (2, 1)])
        trace(sql + " LIMIT 2 OFFSET 2", [(3, 2), (2, 2), (2, 1)])
        trace("SELECT s FROM t UNION ALL SELECT s FROM t INDEXED BY ix WHERE k=4", [(2, 3), (3, 2), (2, 2)])

    def test_select(self):
        rows = [(-(1 << 63), "Ada", 3), (-10, None, -12.25), (0, "雪", 0),
                (1, "one", None), ((1 << 63) - 1, "end", 0.125)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, price REAL)", rows=rows)
        self.compare("SELECT * FROM t", "select rowid, ID, name, name from T;",
                     "select id, name from t order by rowid desc limit 2",
                     "select price from t order by id asc", "select count(*) from t",
                     "select * from t where id=-9223372036854775808",
                     "select * from t where rowid=9223372036854775807",
                     "select count(*) from t where id = 0 limit 1",
                     "select count(*) from t where rowid = -1",
                     "select name from t where rowid=23", "select * from t limit 0",
                     "select count(*) from t limit 0", "select type,name from sqlite_schema")
        self.assertIn("3.0", self.cli("select price from t limit 1"))

    def test_identifier_continuations(self):
        self.create('CREATE TABLE t(a$5雪 INTEGER, b_2 TEXT)', rows=[(47, "ok")])
        self.compare('SELECT a$5雪, B_2 FROM t WHERE a$5雪 = 47')
        self.cli("SELECT $5 FROM t", error=True)

    def test_stored_checks_preserve_layout(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,
            "a)" INTEGER NOT NULL CHECK("a)" >= 0 /* ) */),
            value TEXT CONSTRAINT named CHECK (length(value) > 0),
            CHECK ((value != 'x'')') AND ([a)] + 1 > 0 -- )
            )));
            CREATE UNIQUE INDEX by_rank ON t("a)");""",
                    rows=[(8, 9, "snow"), (-1, 1, "雪")])
        self.compare("SELECT * FROM t ORDER BY id",
                     'SELECT "a)", id FROM t INDEXED BY by_rank WHERE "a)" BETWEEN 0 AND 9 ORDER BY "a)"')
        self.compare('SELECT * FROM t WHERE "a)" >= 0')
        self.create("CREATE TABLE t(a INTEGER CHECK(a > 0), b INT AS (a + 1))")
        self.cli("SELECT * FROM t", error=True)

    def test_covering_null_filter_preserves_real_affinity(self):
        self.create("CREATE TABLE t(k REAL); CREATE INDEX ix ON t(k);",
                    rows=[(None,), (1.0,), (1.25,)])
        sql = "SELECT k FROM t INDEXED BY ix WHERE k IS NOT NULL ORDER BY k"
        self.compare(sql)
        self.assertIs(type(json.loads(self.cli(sql).splitlines()[0])[0]), float)

    def test_empty(self):
        self.create("CREATE TABLE t(x)")
        self.compare("SELECT * FROM t", "SELECT count(*) FROM t")

    def test_shadow_and_nonfirst_alias(self):
        self.create("CREATE TABLE t(rowid TEXT, id INTEGER PRIMARY KEY AUTOINCREMENT)",
                    rows=[("one", 22)])
        self.compare("SELECT * FROM t", "SELECT rowid, id FROM t WHERE id=22")
        self.cli("SELECT id FROM t WHERE rowid=22", error=True)

    def test_null_order(self):
        rows = [(v, i, 8-i, None if i%3 == 0 else i%3)
                for i, v in enumerate([None, 1, 2.5, "x", b"a", None, 1, "x", None])]
        for suffix in ("", " WITHOUT ROWID"):
            self.create('CREATE TABLE t(v, id INTEGER PRIMARY KEY, "null" INTEGER, g INTEGER)' + suffix, 512, rows)
            self.compare('SELECT id FROM t ORDER BY NULL,id', 'SELECT id FROM t ORDER BY "null",id',
                         'SELECT id FROM t ORDER BY NULL DESC, "null" DESC',
                         'SELECT id FROM t ORDER BY NULL NULLS LAST,id DESC',
                         'SELECT v,count(*) FROM t GROUP BY v ORDER BY NULL,v',
                         'SELECT id FROM (SELECT * FROM t) ORDER BY NULL,id DESC',
                         'SELECT v AS "null",id FROM t ORDER BY NULL,id',
                         'SELECT id FROM t ORDER BY NULL,' + "NULL,"*6 + 'id DESC')
            for direction in ("", "ASC", "DESC"):
                for where in ("FIRST", "LAST"):
                    order = f"{direction} NULLS {where}"
                    self.compare(f"SELECT id FROM t ORDER BY v {order},id",
                                 f"SELECT id FROM t ORDER BY g {order},v DESC NULLS FIRST,id LIMIT 5 OFFSET 2",
                                 f"SELECT DISTINCT v FROM t ORDER BY v {order}",
                                 f"SELECT g,count(*) FROM t GROUP BY g ORDER BY 1 {order}",
                                 f"SELECT g,min(id) AS m FROM t GROUP BY g ORDER BY g {order},m",
                                 f"SELECT id FROM (SELECT * FROM t ORDER BY id LIMIT 7) ORDER BY v {order},id",
                                 f"SELECT id FROM t ORDER BY id {order} LIMIT 3")
                    if not suffix:
                        self.compare(f"SELECT a.id,b.id FROM t a LEFT JOIN t b ON b.id=a.g "
                                     f"ORDER BY b.id {order},a.id")
                    if sqlite3.sqlite_version_info >= (3,44):
                        self.compare(f"SELECT json_group_array(id ORDER BY v {order},id) FROM t",
                                     f"SELECT group_concat(id ORDER BY NULL,g {order},id) FROM t")
            for key in ('v NULLS', 'v NULLS OTHER', 'v NULLS FIRST DESC', 'v NULLS LAST NULLS FIRST',
                        'NULL,', 'NULLS FIRST', 'NULL,'*8 + 'id'):
                self.cli('SELECT id FROM t ORDER BY ' + key, error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER); CREATE INDEX i ON t(k);"
                    "INSERT INTO t VALUES (1,NULL),(2,5),(3,3),(4,3),(5,NULL);")
        self.compare("SELECT id FROM t INDEXED BY i WHERE k>=1 ORDER BY k NULLS LAST,id",
                     "SELECT id FROM t INDEXED BY i WHERE k IS NULL ORDER BY id DESC NULLS FIRST",
                     "SELECT id FROM t ORDER BY k NULLS LAST,id")

    def test_reject_unsupported(self):
        self.create("CREATE TABLE t(x); CREATE TABLE u(x, y AS (x));")
        original = self.file.read_bytes()
        for sql in ("select 1 from", "delete from t", "select y from t", "select * from u",
                    "select * from t; drop table t", "select * from t order by x nulls wrong",
                    "select x from t where x = 7.5e", "select * from t where rowid=1.5.2",
                    "select * from t where rowid=9223372036854775808", "select * from t limit NULL"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)
        self.assertEqual(original, self.file.read_bytes())

    def test_bidirectional_ranges_and_counts(self):
        ids = [-(2**63), *range(-900, 900, 2), 2**63 - 1]
        rows = [(key, f"v{key}" * 12) for key in ids]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, value TEXT)", 512, rows)
        self.compare("select * from t order by id desc",
                     "select * from t order by id limit 1",
                     "select * from t order by id desc limit 123",
                     "select id from t where id between -680 and -20 order by id desc",
                     "select * from t where id between -5 and 10 order by id limit 7",
                     "select * from t where id between 5 and 1",
                     "select count(*) from t where rowid between 1 and 5 limit 1",
                     "select count(*) from t where id between 5 and 1",
                     "select count(*) from t where id between -2 and 10 limit 0",
                     "select * from t where rowid between 899 and 9223372036854775807",
                     "select * from t where id between -9223372036854775808 and -901")
        for sql in ("select * from t where id between 0 or 5", "select * from t where id between 9 and",
                    "select * from t where value between 0 and 1", "select * from t limit 9223372036854775808"):
            self.cli(sql, error=True)

    def test_count_skips_overflow(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, x BLOB)", 512,
                    [(k, bytes(8192)) for k in (1, 7, 12)])
        for suffix, expected in [("", 3), (" WHERE id BETWEEN 6 AND 12", 2),
                                 (" WHERE id = 2", 0)]:
            args = [BINARY, self.file, "--stats", "SELECT count(*) FROM t" + suffix]
            run = subprocess.run(args, text=True, timeout=10, capture_output=True, check=True)
            self.assertEqual(run.stdout, f"[{expected}]\n")
            self.assertEqual(run.stderr.splitlines()[-1], "root=2 pages_visited=1 records_decoded=0")

    def test_quoted_and_unicode_names(self):
        self.create('''CREATE TABLE [Music Library] ("track""name" TEXT, `a``b` INTEGER, 歌手 TEXT, [count]);
                    INSERT INTO [Music Library] VALUES ('Icarus', 7, '雪', NULL);''')
        self.compare('SELECT * FROM "Music Library"',
                     'SELECT "alias".* FROM "Music Library" "alias"',
                     'SELECT "track""name", [a`b], 歌手, count FROM [Music Library]',
                     'SELECT `a``b`, "歌手" FROM `Music Library` WHERE "rowid"=1')
        for sql in ('SELECT "unfinished FROM t', 'SELECT [track FROM t', "SELECT 'a' FROM t",
                    'SELECT `unterminated FROM t', 'SELECT "Music Library".* FROM "Music Library" "alias"'):
            self.cli(sql, error=True)

    def test_primary_key_spellings(self):
        for ddl, alias in [
            ("id INTEGER PRIMARY KEY ASC, label TEXT", True),
            ("id INTEGER PRIMARY KEY DESC, label TEXT", False),
            ("id INTEGER, label TEXT, CONSTRAINT pk PRIMARY KEY(id DESC)", True),
            ("id INT PRIMARY KEY, label TEXT", False),
            ("id INTEGER(8) PRIMARY KEY, label TEXT", False),
            ("id INTEGER, label TEXT, PRIMARY KEY(id, label)", False),
        ]:
            with self.subTest(ddl=ddl):
                self.create(f"CREATE TABLE t({ddl})", rows=[(17, "hello"), (4, "world")])
                self.compare("SELECT * FROM t ORDER BY rowid", "SELECT oid, id, _rowid_ FROM t ORDER BY rowid")
                if alias:
                    self.compare("SELECT * FROM t WHERE id = 17")
                else:
                    self.compare("SELECT * FROM t ORDER BY id")

    def test_table_constraints_and_affinity(self):
        self.create('''CREATE TABLE [t] (
            [k] INTEGER NOT NULL, [parent] INTEGER, [title] NVARCHAR(160) UNIQUE,
            [price] NUMERIC(10,2), [ratio] DOUBLE PRECISION, [date] DATETIME,
            CONSTRAINT [pk_t] PRIMARY KEY ([k]),
            FOREIGN KEY ([parent]) REFERENCES [t] ([k]) ON DELETE NO ACTION ON UPDATE CASCADE
        )''', rows=[(42, None, "Boston", 8.25, 2, "2026-01-01")])
        self.compare("SELECT * FROM t", "SELECT [date], [title] FROM t WHERE k=42")
        self.assertIs(type(json.loads(self.cli("SELECT ratio FROM t"))[0]), float)

    def test_rowid_synonyms_can_be_shadowed(self):
        self.create('CREATE TABLE t(OID TEXT, rowid INT, id INTEGER PRIMARY KEY)',
                    rows=[("hi", 100, 15)])
        self.compare("SELECT rowid, oid, _rowid_, id FROM t WHERE _rowid_=15")
        self.cli("SELECT * FROM t WHERE oid=15", error=True)

    def test_integer_parameters_are_values_not_sql_text(self):
        self.create('CREATE TABLE t(id INTEGER PRIMARY KEY, "?" TEXT, k INTEGER); CREATE INDEX ix ON t(k);',
                    rows=[(-(2**63), "雪", 1), (7, "two", 1), (2**63-1, "last", 4)])
        self.assertEqual(self.cli('SELECT "?" FROM t WHERE id=?', str(-(2**63))), '["雪"]\n')
        self.assertEqual(self.cli("SELECT id FROM t WHERE k BETWEEN ? AND ? ORDER BY k, id LIMIT ?",
                                  "1", "4", "2"), f"[{-2**63}]\n[7]\n")
        self.assertEqual(self.cli("SELECT count(*) FROM t WHERE id=? LIMIT 1", str(2**63-1)), "[1]\n")
        self.assertEqual(self.cli("SELECT count(*) FROM t LIMIT ?", "0"), "")
        for args in [("SELECT * FROM t WHERE id=?",), ("SELECT * FROM t", "1"),
                     ("SELECT * FROM t WHERE id=?", "0 OR 1=1"), ("SELECT * FROM t LIMIT ?", "null"),
                     ("SELECT * FROM t WHERE id=?", str(2**63)), ("SELECT * FROM t WHERE id=?0", "1")]:
            self.cli(*args, error=True)

    def test_numbered_parameters(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY); INSERT INTO t VALUES(1),(2),(3);")
        queries = [
            ("SELECT ?2,?1,?2,?,?001", [9, 2, 6]),
            ("SELECT id FROM (SELECT id FROM t WHERE id>=?2) AS q WHERE id<=?1 ORDER BY id LIMIT ?", [3, 2, 1]),
            ("SELECT id FROM t WHERE id=?2 UNION ALL SELECT id FROM t WHERE id=?1 LIMIT ?2", [1, 2]),
            ("SELECT count(*) FILTER (WHERE id=?2) FROM t WHERE id>?1", [0, 3]),
            ("SELECT id,lag(CASE WHEN id=?2 THEN ?1 ELSE id END,?) "
             "OVER (ORDER BY id) FROM t ORDER BY id", [7, 2, 1]),
        ]
        with closing(sqlite3.connect(self.file)) as db:
            for sql, args in queries:
                expected = [list(row) for row in db.execute(sql, args)]
                self.assertEqual(list(map(json.loads, self.cli(sql, *map(str, args)).splitlines())), expected)
        for marker in ("?0", "?32767", "?" + "9"*100, "?2", "? 1", ":name"):
            self.cli("SELECT " + marker, "1", error=True)

    def test_negative_limits(self):
        # Turso limit-i64-min-no-panic and limit-negative-no-limit.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k);",
                    rows=[(1, 7), (2, -7), (3, 7), (4, 7)])
        self.compare("SELECT 1 LIMIT -9223372036854775808",
                     "SELECT * FROM t ORDER BY k,id LIMIT -1 OFFSET 2",
                     "SELECT id FROM t ORDER BY id DESC LIMIT 1,-2",
                     "SELECT id FROM t ORDER BY id LIMIT -1 OFFSET 9223372036854775807",
                     "SELECT count(*) FROM t LIMIT -1", "SELECT count(*) FROM t LIMIT -2 OFFSET 1",
                     "SELECT k,count(*) FROM t GROUP BY k ORDER BY k LIMIT 0-2 OFFSET 1",
                     "SELECT id FROM (SELECT id FROM t ORDER BY id DESC LIMIT -1 OFFSET 1) q ORDER BY id",
                     "SELECT 1 UNION ALL SELECT 2 ORDER BY 1 LIMIT -1 OFFSET 1",
                     "WITH RECURSIVE q(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM q WHERE x<4 LIMIT -1) "
                     "SELECT x FROM q ORDER BY x")
        self.assertEqual(self.cli("SELECT id FROM t ORDER BY k,id LIMIT ? OFFSET ?", "-1", "2"), "[3]\n[4]\n")

    def test_pagination(self):
        rows = [(i, i % 19, str(i)) for i in range(2800)]
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, name TEXT);
                       CREATE INDEX ix ON t(k);""", size=512, rows=rows)
        self.compare("SELECT name FROM t ORDER BY id DESC LIMIT 11 OFFSET 512",
                     "SELECT name FROM t WHERE k=4 ORDER BY id LIMIT 7 OFFSET 23",
                     "SELECT k,id FROM t INDEXED BY ix WHERE k BETWEEN 3 AND 17 ORDER BY k,id LIMIT 110,9",
                     "SELECT k,id FROM t WHERE k=17 ORDER BY k DESC,id DESC LIMIT 7 OFFSET 81",
                     "SELECT id FROM t ORDER BY id LIMIT 4 OFFSET -1", "SELECT id FROM t ORDER BY id LIMIT -3,2",
                     "SELECT id FROM t ORDER BY id LIMIT 0 OFFSET 6", "SELECT id FROM t ORDER BY id LIMIT 7 OFFSET 5000",
                     "SELECT id FROM t ORDER BY id LIMIT 9223372036854775807 OFFSET 9223372036854775807",
                     "SELECT count(1) FROM t LIMIT 1", "SELECT count(1) FROM t WHERE k=4 LIMIT 1 OFFSET 1",
                     "SELECT count(*) FROM t WHERE id=7 LIMIT 0,1",
                     "SELECT COUNT(*) FROM t WHERE id=9000 LIMIT 1 OFFSET 1")
        self.assertEqual(self.cli("SELECT id FROM t ORDER BY id LIMIT ?,?", "2", "1"), "[2]\n")
        self.assertEqual(self.cli("SELECT id FROM t ORDER BY id LIMIT ? OFFSET ?", "2", "1"), "[1]\n[2]\n")
        for sql in ("SELECT * FROM t LIMIT 1 OFFSET", "SELECT * FROM t OFFSET 1",
                    "SELECT * FROM t LIMIT 1,2 OFFSET 3", "SELECT * FROM t LIMIT 1,NULL",
                    "SELECT * FROM t LIMIT 2 OFFSET ?", "SELECT count(NULL) FROM t"):
            self.cli(sql, error=True)

    def test_pagination_without_rowid(self):
        self.create("CREATE TABLE t(k INTEGER PRIMARY KEY DESC, label TEXT) WITHOUT ROWID",
                    size=512, rows=[(i, f"name {i}") for i in range(1800)])
        self.compare("SELECT k,label FROM t ORDER BY k LIMIT 9 OFFSET 128",
                     "SELECT k FROM t WHERE k BETWEEN 10 AND 999 ORDER BY k DESC LIMIT 117,13",
                     "SELECT count(1) FROM t LIMIT 1 OFFSET 3")

    def test_qualified_columns_and_aliases(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, "a.b" TEXT, k INTEGER);
                       CREATE INDEX ix ON t(k);""", rows=[(2, "two", 5), (5, "five", 1), (1, "one", 5)])
        self.compare('SELECT main.t.id FROM main.t WHERE main.t.id=2',
                     'SELECT t.*, t."a.b" FROM t ORDER BY t.rowid',
                     'SELECT a.id AS "Track Id", a."a.b" AS title FROM t AS a ORDER BY "Track Id" DESC',
                     'SELECT k, x.*, "x".oid FROM t x WHERE X.k=5 ORDER BY x.id',
                     'SELECT [t].id, [t].k FROM t WHERE [t].id=1',
                     'SELECT count(1) AS records FROM t w WHERE w.k=5',
                     'SELECT id AS k FROM t ORDER BY k', 'SELECT id FROM t GROUP BY id',
                     'SELECT t.id AS r, t.k AS sort FROM t INDEXED BY ix '
                     'WHERE t.k BETWEEN 1 AND 5 ORDER BY sort, r LIMIT 2 OFFSET 1')
        for sql in ('SELECT x.id FROM t', 'SELECT t.id FROM t x', 'SELECT main.t.* FROM t',
                    'SELECT temp.t.id FROM t', 'SELECT * FROM t WHERE q.id=1',
                    'SELECT id FROM t AS x ORDER BY t.id', 'SELECT t.* FROM t AS x',
                    'SELECT count(1) FROM t JOIN u', 'SELECT id FROM t GROUP BY u.id',
                    'SELECT id FROM t WHERE', 'SELECT x.id AS FROM t x', 'SELECT id AS where FROM t',
                    'SELECT id FROM t AS JOIN', 'SELECT * FROM t AS', 'SELECT id AS FROM t'):
            self.cli(sql, error=True)

    def test_qualified_primary_index(self):
        self.create("CREATE TABLE t(x TEXT, id INTEGER PRIMARY KEY) WITHOUT ROWID", rows=[("ok", 3)])
        self.compare('SELECT z.*, Z.x AS name FROM t z ORDER BY z.id',
                     'SELECT a.x AS column_name FROM t AS a WHERE a.id=3')
        self.cli('SELECT a.rowid FROM t AS a', error=True)

    def test_rowid_comparisons(self):
        lo, hi = -(2**63), 2**63 - 1
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, value TEXT)", 512,
                    [(i, str(i)) for i in [lo, *range(-100, 100), 2**53+1, hi]])
        for op in ("<", "<=", ">", ">=", "==", "!=", "<>"):
            for bound in (lo, -1, 2**53, hi):
                self.compare(f"SELECT id FROM t WHERE rowid {op} {bound} ORDER BY id DESC LIMIT 7",
                             f"SELECT count(1) FROM t WHERE id {op} {bound}")
        self.compare("SELECT * FROM t WHERE id IS NULL", "SELECT count(*) FROM t WHERE id IS NOT NULL",
                     "SELECT id FROM t WHERE id < NULL", "SELECT count(*) FROM t WHERE id<>NULL")
        self.assertEqual(self.cli("SELECT id FROM t WHERE id>? ORDER BY id LIMIT ?", "98", "2"),
                         "[99]\n[9007199254740993]\n")
        for predicate in ("id > = 1", "id < > 2", "id IS DISTINCT 1", "id IS NOT", "id ! 3", "id > 9223372036854775808"):
            self.cli("SELECT id FROM t WHERE " + predicate, error=True)

    def test_open_bounds_and_nulls(self):
        # One-sided ranges include fractional values and storage classes beyond integers.
        values = [None, -(2**63), -1.5, 0, 0.25, 1.5, 2**53, 2**53+1, 2**63-1,
                  float(2**63), -1e24, "hello", b"\x10", b"x"*1800]
        rows = [(i, v, str(i)) for i, v in enumerate(values * 16)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, label TEXT); CREATE INDEX ix ON t(k)",
                    size=512, rows=rows)
        for predicate in ("IS NULL", "IS NOT NULL", "ISNULL", "NOTNULL", "< 1", "<= -1", "> 0", ">= 2",
                          "> 9223372036854775807", "< -9223372036854775808", ">= 9007199254740993", "< NULL"):
            self.compare(f"SELECT id FROM t NOT INDEXED WHERE k {predicate} ORDER BY id",
                         f"SELECT k, id FROM t INDEXED BY ix WHERE k {predicate} ORDER BY k,id",
                         f"SELECT id FROM t WHERE k {predicate} ORDER BY k DESC, id DESC LIMIT 9 OFFSET 2",
                         f"SELECT count(1) FROM t INDEXED BY ix WHERE k {predicate}")
        self.compare("SELECT id FROM t WHERE k != 0 ORDER BY id",
                     "SELECT count(1) FROM t WHERE k <> 1", "SELECT label FROM t WHERE k IS NULL ORDER BY id")

    def test_null_filter_without_rowid(self):
        self.create("CREATE TABLE t(v TEXT, k INTEGER PRIMARY KEY) WITHOUT ROWID", rows=[(None, 1), ("ok", 4)])
        self.compare("SELECT k FROM t WHERE v IS NULL", "SELECT k FROM t WHERE v NOT NULL",
                     "SELECT count(*) FROM t WHERE k>2", "SELECT count(*) FROM t WHERE k<>4")

    def test_mixed_range_does_not_change_text_order(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER COLLATE NOCASE);
                       CREATE INDEX ix ON t(k COLLATE BINARY);""",
                    rows=[(1, "Z"), (2, "a"), (3, None)])
        for pred in ("k > 0", "k IS NOT NULL"):
            self.compare(f"SELECT k FROM t WHERE {pred} ORDER BY id")
            self.compare(f"SELECT k FROM t WHERE {pred} ORDER BY k",
                         f"SELECT k FROM t WHERE {pred} ORDER BY k COLLATE BINARY LIMIT 1")
            self.cli(f"SELECT k FROM t INDEXED BY ix WHERE {pred} ORDER BY k", error=True)

    def test_combined_conditions_and_literals(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, n TEXT);
                       CREATE INDEX by_n ON t(n)""", 512,
                    [(i, None if i % 5 == 0 else i % 7, [None, "it's ?", "雪", "a", ""][i % 5])
                     for i in range(1, 1201)])
        for expr in ("id=4 AND NOT k=1", "id=3 OR k=2 AND id>50", "(id=3 OR k=2) AND id>50",
                     "k IS NULL OR k=3 OR k=3", "(k>0 AND (n='雪' OR id=700)) OR k<NULL",
                     "n='it''s ?' OR n='' AND (k BETWEEN 2 AND 6 OR k IS NULL)",
                     "k = NULL OR id=1", "k = NULL AND id=1", "id<10 AND id>20",
                     "id BETWEEN -5 AND 60 AND id!=4 AND k>0", "n='x;--'' OR 1=1'"):
            self.compare(f"SELECT id FROM t WHERE {expr} ORDER BY id DESC LIMIT 7 OFFSET 2",
                         f"SELECT count(*) FROM t WHERE {expr}")
        self.compare("SELECT id FROM t INDEXED BY by_n WHERE (n='it''s ?') ORDER BY id")
        sql = "SELECT id FROM t WHERE n='it''s ?' AND id > ? AND id < ? ORDER BY id LIMIT ? OFFSET ?"
        self.assertEqual(self.cli(sql, "995", "1010", "1", "1"), "[1001]\n")
        stats = subprocess.check_output([BINARY, self.file, "--stats", sql, "995", "1010", "1", "1"],
                                        stderr=subprocess.STDOUT, text=True)
        self.assertIn("records_decoded=6", stats)
        for bad in ("n='x", "n='two' 'literals'", "n='x' OR", "n=? AND id=1", "id=1 AND ()",
                    "(k=1 OR n='') AND (k>4", "id=4 OR unknown=3", "id=4 AND NOT k=",
                    "("*40 + "k=3" + ")"*40, " OR ".join(["k=1"]*65)):
            self.cli("SELECT id FROM t WHERE " + bad, error=True)

    def test_in_lists(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, a INTEGER, n TEXT, v, x TEXT COLLATE NOCASE);
                       CREATE INDEX by_a ON t(a);""", 512,
                    [(i, a, n, v, "x") for i, (a, n, v) in enumerate([
                        (None, None, None), (1, "a", 1), (1, "a", 1.0), (0, "1", b"1"), (2, "雪", "1"),
                        (3, "", 3.5), (-2, "abc", b"abc"), (7, "ABC", b"\xff")])])
        for condition in ("a IN (NULL, 99) OR id=1", "id NOT IN (1, NULL) OR a=3",
                          "n IN ('雪','abc', NULL)", "n NOT IN ('abc','abc')", "n != 'abc'", "n <> '1'",
                          "v IN (1,'1',x'31')", "v NOT IN (1,'1',x'31')", "v IN (1.0, 3.5, 1)",
                          "a IN ()", "a NOT IN ()", "v IN (NULL)", "v NOT IN (NULL)",
                          "a IN (-2,1,1) AND id != 2", "a NOT IN (7,8,9,10) AND n!='a'",
                          "id IN (1,2.0,3.5,2,NULL,9)", "id NOT IN (6,7) AND n IS NOT NULL",
                          "id IN (1,3) OR id=4 AND a NOT IN (NULL,5)", "v IN (1+2, x'ff')"):
            self.compare(f"SELECT id FROM t WHERE {condition} ORDER BY id DESC LIMIT 5 OFFSET 1",
                         f"SELECT count(*) FROM t WHERE {condition}")
        self.assertEqual(self.cli("SELECT id FROM t WHERE a IN (?,?) ORDER BY id", "3", "-2"), "[5]\n[6]\n")
        self.assertEqual(self.cli("SELECT id FROM t WHERE n NOT IN (?,?) ORDER BY id", "text:a", "text:abc"),
                         "[3]\n[4]\n[5]\n[7]\n")
        self.compare("SELECT id FROM t WHERE n IN (SELECT n FROM t) ORDER BY id",
                     "SELECT id FROM t WHERE n NOT IN (SELECT n FROM t) ORDER BY id")
        for where in ("n IN (1)", "a IN ('7')", "x IN ('X')", "a IN (1,)", "n IN (SELECT a FROM t)",
                      "a IN (1", "id NOT IN (a)", "id IN (" + ",".join(["1"]*65) + ")"):
            self.cli("SELECT id FROM t WHERE " + where, error=True)
        self.compare("SELECT id FROM t INDEXED BY by_a WHERE a IN (1,2) ORDER BY a,id")
        self.create("CREATE TABLE t(n TEXT, k INTEGER PRIMARY KEY) WITHOUT ROWID", 512,
                    [(None, 1), ("a", 2), ("b", 3)])
        self.compare("SELECT k FROM t WHERE n IN ('a','b') ORDER BY k", "SELECT count(*) FROM t WHERE n NOT IN ()",
                     "SELECT k FROM t WHERE k IN (3, 2) AND n NOT IN (NULL,'a') ORDER BY k")

    def test_in_seeks(self):
        # Repeated index keys straddle leaf and interior pages. Rowids restart
        # at each new key, while OFFSET and LIMIT span the entire list.
        keys = [None, -1, 0, 3, 1.5, "3", "雪", b"3", 2**63-1]
        rows = [(i, keys[i % len(keys)], f"data{i}") for i in range(-850, 851)]
        rows += [(-(2**63), -1, "min"), (2**63-1, "雪", "max")]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v TEXT); CREATE INDEX ix ON t(k);", 512, rows)
        for values in ("(3,3,-1,0,892,NULL)", "('雪','3',x'33',3,'雪',NULL)", "(NULL)", "()",
                       "(9223372036854775807,-1,-1)", "(3,0,'雪')"):
            for direction in ("ASC", "DESC"):
                order = f" ORDER BY k {direction},id {direction}"
                base = f" FROM t INDEXED BY ix WHERE k IN {values}"
                self.compare("SELECT k,id" + base + order,
                             "SELECT id,k,v" + base + order + " LIMIT 67 OFFSET 180",
                             "SELECT v" + base + order + " LIMIT 21 OFFSET 480",
                             "SELECT *" + base + order + " LIMIT 0",
                             "SELECT count(*)" + base)
        self.compare("SELECT v FROM t WHERE k IN (1.5,-1,3) ORDER BY k,id",
                     "SELECT id FROM t WHERE k NOT IN (-1,3) ORDER BY id",
                     "SELECT v FROM t WHERE id IN (22,1,1,-5,8,990) ORDER BY id DESC LIMIT 2 OFFSET 1",
                     "SELECT count(*) FROM t WHERE id IN (-9223372036854775808,9223372036854775807,NULL,2,2)",
                     "SELECT id FROM t WHERE id IN (0,12,17) ORDER BY k,id")
        for where in ("k IN (1.5,3)", "k NOT IN (1,3)", "k IN (1,3) ORDER BY id",
                      "k IN (1,3) ORDER BY k,id DESC"):
            self.cli("SELECT v FROM t INDEXED BY ix WHERE " + where, error=True)

    def test_shared_rowid_path(self):
        rng = random.Random(2026)
        ids = [-2**63, *range(-300, 301, 2), 2**63-1]
        for size in (512, 4096, 65536):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", size, [(i, "x"*42) for i in ids])
            for _ in range(12):
                keys = [-2**63, -2**63 + 1, 2**63-2, 2**63-1] + [rng.randrange(-304, 305) for _ in range(58)]
                base = " FROM t WHERE id IN (" + ",".join(map(str, keys)) + ",0,NULL)"
                self.compare("SELECT count(*)" + base, "SELECT id,s" + base + " ORDER BY id DESC LIMIT 20 OFFSET 2",
                             "SELECT id" + base + " ORDER BY id ASC")
            for expr, decoded in (("id", 4), ("count(*)", 0)):
                sql = f"SELECT {expr} FROM t WHERE id IN (-2,0,1,2,4,0,NULL)"
                run = subprocess.run([BINARY, self.file, "--stats", sql], text=True, capture_output=True, check=True)
                self.assertIn(f"records_decoded={decoded}", run.stderr.splitlines()[-1])
                if size == 65536:
                    self.assertIn("pages_visited=1 ", run.stderr.splitlines()[-1])

    def test_real_column_integer_boundaries(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, x REAL, n TEXT); CREATE INDEX ix ON t(x)", 512,
                    [(i, v, str(i)) for i, v in enumerate([None, -1.5, -1, 1.0, 1.25, 2**53, 2**53+1,
                                                          2**63-1, -(2**63), "abc", b"1"] * 65)])
        for expr in ("=1", ">=1", "<-1", ">9007199254740993", "=9007199254740993",
                     "=9223372036854775807", "BETWEEN 1 AND 9007199254740993"):
            self.compare(f"SELECT x,id FROM t INDEXED BY ix WHERE x {expr} ORDER BY x,id",
                         f"SELECT x,id FROM t NOT INDEXED WHERE x {expr} ORDER BY x,id",
                         f"SELECT count(*) FROM t WHERE x {expr}")
        self.compare("SELECT id, n FROM t WHERE x=1 ORDER BY id DESC",
                     "SELECT id FROM t WHERE x IN (1.25,-1.5,9007199254740993) ORDER BY id",
                     "SELECT count(*) FROM t WHERE x NOT IN (NULL,1,2)",
                     "SELECT id FROM t WHERE x>0 AND n!='3' ORDER BY x,id LIMIT 7")

    def test_combined_primary_tree(self):
        self.create("CREATE TABLE t(n TEXT, k INTEGER, id INTEGER PRIMARY KEY) WITHOUT ROWID",
                    rows=[("a", 0, 4), (None, 7, 6), ("b", 3, 9), ("a", 3, 10)])
        self.compare("SELECT id FROM t WHERE (n='a' AND k>2) OR n IS NULL ORDER BY id",
                     "SELECT count(*) FROM t WHERE n IS NULL OR id=4 AND k=0")

    def test_like_unicode_and_wildcards(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, n TEXT)",
                    rows=list(enumerate([None, "", "AAaa", "snow", "sNOW", "é", "É", "😃", "雪a",
                                         "a雪b", "a\x00z", "a%", "it's?", "a_b", "a\nb", "ababa",
                                         "\ufffd", "\ufffe", "\uffff", "𐅀", "Straße", "a" * 1030])))
        for pattern in ("", "%", "%a", "a%", "%A%a", "a__", "a_b", "a%b", "_", "__", "___",
                        "SnoW", "É", "%雪_", "%😃", "s%_%", "it''s?", "%b%b%", "a%%a", "\ufffd", "straSSe"):
            self.compare(f"SELECT id FROM t WHERE n LIKE '{pattern}' ORDER BY id",
                         f"SELECT id FROM t WHERE n NOT LIKE '{pattern}' ORDER BY id DESC")
        self.compare("SELECT id FROM t WHERE n LIKE NULL", "SELECT id FROM t WHERE n NOT LIKE NULL",
                     "SELECT count(*) FROM t WHERE n IS NULL OR n LIKE 'a%' AND id>4")
        self.assertEqual(self.cli("SELECT id FROM t WHERE n LIKE ? AND id > ?", "text:雪_", "1"), "[8]\n")
        self.assertEqual(self.cli("SELECT id FROM t WHERE n = ?", "text:it's?"), "[12]\n")
        self.assertEqual(self.cli("SELECT id FROM t WHERE n = ?", "text:"), "[1]\n")
        self.assertEqual(self.cli("SELECT id FROM t WHERE n = ?", "text:' OR 1=1 --"), "")
        for sql, args in (("n LIKE 's%' ESCAPE 'xx'", []), ("n LIKE ?", ["42"]), ("id LIKE '1'", []),
                          ("n LIKE ?", ["text:"+"a"*50001]), ("n LIKE ?", [])):
            self.cli("SELECT id FROM t WHERE " + sql, *args, error=True)

    def test_sqlalchemy_reflection(self):
        self.create("""CREATE TABLE sqliteXdemo(id INTEGER PRIMARY KEY AUTOINCREMENT);
                       CREATE TABLE orders(value TEXT);
                       CREATE VIEW active AS SELECT * FROM orders;""")
        query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE "
        self.compare(query + "'sqlite~_%' ESCAPE '~' ORDER BY name")
        self.assertEqual(self.cli(query + "?2 ESCAPE ?1 ORDER BY name LIMIT ?3",
                                  "text:~", "text:sqlite~_%", "2"), '["orders"]\n["sqliteXdemo"]\n')

    def test_like_escape(self):
        # Turso like.sqltest #94 and #138-166, plus escaped wildcards
        # after retries, non-ASCII escapes, NULL and a literal escape.
        values = [None, "", "Walter", "Wal#ter", "abc%", "abc5", "abc", "abcX%", "abc%%",
                  "a_b", "a~b", "ab", "a雪", "%", "_", "A", "ab%a_B", "a\0_", "\ufffd%", "a5%", "_item", "~x", "a%"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,n TEXT)", rows=list(enumerate(values)))
        for pattern, escape in (("Wal#ter", "#"), ("abcX%", "X"), ("%~_b", "~"), ("a~~b", "~"),
                                ("%雪_", "雪"), ("a🐍%", "🐍"), ("%a~%b", "~"), ("%_%", "_"),
                                ("a%_", "%"), ("%%", "%"), ("_", "_"), ("a%", "%"), ("%~", "~"),
                                ("a~雪", "~"), ("a~A", "~"), ("\ufffe%", "\ufffd")):
            expr = f"LIKE '{pattern}' ESCAPE '{escape}'"
            self.compare(f"SELECT id,n {expr},like('{pattern}',n,'{escape}') FROM t ORDER BY id",
                         f"SELECT id FROM t WHERE n NOT {expr} ORDER BY id")
        self.compare("SELECT n LIKE NULL ESCAPE '!', n NOT LIKE '%' ESCAPE NULL FROM t ORDER BY id",
                     "SELECT id FROM t WHERE NOT (n NOT LIKE '%' ESCAPE NULL OR id=1)",
                     "SELECT n LIKE '~_%' ESCAPE '~',n LIKE '~_%' ESCAPE '!',count(*) "
                     "FROM t GROUP BY 1,2 ORDER BY 1,2",
                     "SELECT n FROM t GROUP BY n HAVING n NOT LIKE '%~_' ESCAPE '~' ORDER BY n",
                     "SELECT count(*) FROM t WHERE like('%~_%',n,'~')=1")
        query = "SELECT id FROM t WHERE n LIKE ? ESCAPE ? AND id>? ORDER BY id"
        self.assertEqual(self.cli(query, "text:a雪_b", "text:雪", "1"), "[9]\n")
        self.assertEqual(self.cli(query, "text:a5%", "5", "1"), "[22]\n")
        self.assertEqual(self.cli(query, "text:%", "null", "1"), "")
        self.assertEqual(self.cli(query, "null", "text:!", "1"), "")
        for bad in ("text:", "text:ab", "text:雪雪", "10"):
            self.assertIn("single character", self.cli(query, "text:%", bad, "1", error=True))
        self.cli("SELECT id FROM t WHERE n LIKE NULL ESCAPE ?", error=True)

    def test_like_escape_matrix(self):
        # Turso like_ascii_escaped_agrees_with_pattern_compare, shortened
        # and checked against SQLite. Include both wildcards as escapes.
        def words(alphabet):
            return ["".join(w) for n in range(4) for w in itertools.product(alphabet, repeat=n)]
        rows = list(itertools.product(words("aA%_\\"), words("a%_\\")))
        self.create("CREATE TABLE t(s TEXT,p TEXT)", 512, rows)
        for escape in ("\\", "%", "_", "a"):
            source = f"s LIKE p ESCAPE '{escape}'"
            self.compare(f"SELECT rowid FROM t WHERE {source} ORDER BY rowid",
                         f"SELECT count(*) FROM t WHERE NOT like(p,s,'{escape}')")
        self.compare("SELECT n FROM (SELECT rowid AS n,s,p FROM t) WHERE s NOT LIKE p ESCAPE '%' ORDER BY n",
                     "SELECT count(*) FROM (SELECT s,p FROM t) WHERE like(p,s,NULL) IS NULL",
                     "SELECT count(*) FROM t WHERE NOT (s LIKE p ESCAPE NULL)")

    def test_glob_sets_and_restarts(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, n TEXT)",
                    rows=list(enumerate([None, "", "a", "A", "b", "ab", "aa", "a\x00b", "-", "]", "^", "[",
                                         "c", "d", "*", "?", "É", "é", "雪", "雪a", "👋", "x雪b", "aba",
                                         "a\nb", "ba", "a-", "abc", "\ufffe", "\uffff", "\ufffd", "🐍"])))
        patterns = ("", "*", "?", "*?", "a?", "A*", "*A", "*b*", "?*a", "a**b", "[a-b]", "[b-a]",
                    "[A-a]", "[^a]", "[a^b]", "[^]", "[]]", "[]-]", "[-a]", "[a-]", "[a-c-e]",
                    "[a-b-c]", "[a-z]*", "[^A-Z]?", "[*]", "[?]", "[[]", "[]", "[", "[a", "*[",
                    "*[^a]", "*[a-c]*b", "*?[^b]", "*?[a-z]*", "[É-é]", "[雪-🐍]", "?雪[ab]",
                    "a?b", "a*b", "*[\ufffd]", "\uffff", "👋", "[^^]", "[]^-]", "[^]]", "a[-]")
        for pattern in patterns:
            self.compare(f"SELECT id FROM t WHERE n GLOB '{pattern}' ORDER BY id",
                         f"SELECT id FROM t WHERE n NOT GLOB '{pattern}' ORDER BY id DESC")
        self.compare("SELECT id FROM t WHERE n GLOB NULL", "SELECT id FROM t WHERE n NOT GLOB NULL",
                     "SELECT id FROM (SELECT id,n FROM t ORDER BY id) WHERE n GLOB '[a-z]*' LIMIT 4",
                     "SELECT count(*) FROM t WHERE n IS NULL OR n GLOB 'a*' AND id>3")
        self.assertEqual(self.cli("SELECT id FROM t WHERE n GLOB ?", "text:雪?"), "[19]\n")
        for term in ("n GLOB 'x' ESCAPE '!'", "id GLOB '*'", "n GLOB 1", "n GLOB ?"):
            self.cli("SELECT id FROM t WHERE " + term, error=True)
        self.cli("SELECT id FROM t WHERE n GLOB ?", "text:" + "*"*50001, error=True)

    def test_glob_matrix(self):
        rng = random.Random(882)
        letters = "abcABC-[]^*?雪Éé\ufffe\ufffd🐍"
        words = ["", None, *letters]
        words.extend("".join(rng.choices(letters+"\0", k=rng.randrange(1, 7))) for _ in range(200))
        patterns = ["".join(rng.choices(letters+"**??[[[]--", k=rng.randrange(1, 8))) for _ in range(600)]
        patterns.extend("*[" + "".join(rng.choices(letters, k=rng.randrange(1, 9))) + "]*" for _ in range(300))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, s TEXT)", rows=list(enumerate(words)))
        self.compare(*(f"SELECT id FROM t WHERE s GLOB '{pattern}' ORDER BY id" for pattern in patterns))
        self.compare(*(f"SELECT id,glob('{p}',s) FROM t WHERE glob('{p}',s)=1 ORDER BY id" for p in patterns))

    def test_three_valued_not(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(a INTEGER,b INTEGER,id INTEGER PRIMARY KEY,s TEXT)" + layout,
                        rows=[(a,b,3*i+j,s) for i, (a,s) in enumerate(((0,"off"),(1,"on"),(None,None)))
                              for j,b in enumerate((0,1,None))])
            for test in ("NOT (id=1)", "NOT id<4", "NOT NOT id=4", "NOT id>2 AND NOT id>7",
                         "NOT (a=1 AND b=1)", "NOT (a=1 OR b=1)", "NOT (a=1 AND NOT b=1)",
                         "NOT a=1 AND b=1 OR b IS NULL", "NOT (a IS NULL OR b IS NOT NULL)",
                         "NOT (NULL AND b=0)", "NOT (NULL OR b=1)", "NOT (1/0)", "NOT (NOT (NULL))",
                         "NOT (a=NULL)", "NOT (id<>NULL)", "NOT (s LIKE NULL)", "NOT (s NOT GLOB NULL)",
                         "NOT (s='off' OR s LIKE 'o_')", "NOT s GLOB 'o??'", "NOT s NOT LIKE 'of%'",
                         "NOT (a IN (1,NULL))", "NOT (a NOT IN (0,NULL))", "NOT a IN ()", "NOT a NOT IN ()",
                         "NOT id BETWEEN 1 AND 5", "id NOT BETWEEN 1 AND 5", "NOT id NOT BETWEEN 1 AND 5",
                         "a NOT BETWEEN NULL AND 0", "a NOT BETWEEN 1 AND NULL", "NOT (id BETWEEN NULL AND 3)",
                         "a NOT BETWEEN NULL AND 1", "a BETWEEN NULL AND 0 OR b=1", "NOT (a BETWEEN NULL AND NULL)",
                         "id NOT BETWEEN 4 AND NULL", "NOT (a NOT BETWEEN NULL AND 0)",
                         "a NOT BETWEEN 2 AND 1", "NOT (a BETWEEN 2 AND 1)", "NOT a IS NULL",
                         "NOT ((a=1 OR b=0) AND NOT (s GLOB 'o*' OR b IS NULL))"):
                self.compare(f"SELECT id,a,b FROM t WHERE {test} ORDER BY id", f"SELECT count(*) FROM t WHERE {test}")
            self.compare("SELECT id FROM (SELECT * FROM t ORDER BY id) WHERE id NOT BETWEEN 2 AND 6")
        for sql in ("NOT", "NOT ()", "NOT a", "NOT (a=1 OR)", "NOT a=1 AND NOT", "a NOT BETWEEN NULL AND '1'",
                    "a NOT BETWEEN 1 AND", "NOT "*18 + "id=1"):
            self.cli("SELECT id FROM t WHERE " + sql, error=True)
        self.compare("SELECT count(*) FROM t WHERE " + " AND ".join(["NOT id=1"]*64))
        self.cli("SELECT count(*) FROM t WHERE " + " OR ".join(["NOT id=1"]*65), error=True)

    def test_boolean_truth_table(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, a INTEGER, b INTEGER, c INTEGER)",
                    rows=[(i*9+j*3+k, a, b, c)
                          for i, a in enumerate((1, 0, None)) for j, b in enumerate((1, 0, None))
                          for k, c in enumerate((1, 0, None))])
        for x in ("AND", "OR"):
            for y in ("AND", "OR"):
                for a in ("a=1", "NOT a=1"):
                    for b in ("b=1", "NOT b=1"):
                        for c in ("c=1", "NOT c=1"):
                            for expr in (f"NOT ({a} {x} {b}) {y} {c}", f"NOT ({a} {x} ({b} {y} {c}))",
                                         f"{a} {x} NOT ({b} {y} {c})", f"NOT ({a} {x} {b} {y} {c})"):
                                self.compare(f"SELECT id FROM t WHERE {expr} ORDER BY id")

    def test_boolean_bounds(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, n INTEGER)", rows=[(0, 1), (1, 0), (2, None)])
        self.compare("SELECT id FROM t WHERE id BETWEEN true AND 2 ORDER BY id",
                     "SELECT id FROM t WHERE n BETWEEN FALSE AND true ORDER BY id",
                     "SELECT id FROM t WHERE n=TRUE OR id=false ORDER BY id",
                     "SELECT id FROM t WHERE n!=FALSE ORDER BY id",
                     "SELECT n AS true FROM t WHERE id=true ORDER BY id")
        for query in ("SELECT n AS true FROM t WHERE id BETWEEN true AND 2",
                      "SELECT n AS false FROM t WHERE id IN (false)",
                      "SELECT n AS true FROM t WHERE true", "SELECT 1 AS false WHERE false",
                      "SELECT n AS true FROM (SELECT id,n FROM t) WHERE id=true",
                      "SELECT n AS true FROM t WHERE EXISTS(SELECT 1 FROM t x WHERE x.id=true)"):
            self.cli(query, error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, true INTEGER)", rows=[(1, 10)])
        self.cli("SELECT id FROM t WHERE id BETWEEN true AND 2", error=True)
        self.compare("SELECT id FROM t WHERE id=true")
        self.compare("SELECT id FROM t WHERE true=10")

    def test_stored_patterns(self):
        values = [None, "", "a", "A", "a\0b", "ab", "a?", "a*", "*", "%", "a_", "[a-z]", "[", "^", "雪", "雪🪐"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, text TEXT, pat TEXT)", 512,
                    [(i*len(values)+j, s, p) for i,s in enumerate(values) for j,p in enumerate(values)])
        for op, wildcard in (("GLOB", "*"), ("LIKE", "%")):
            for pattern in ("pat", f"concat(pat,'{wildcard}')", f"concat(NULL,'{wildcard}',pat,'{wildcard}')"):
                if pattern.startswith("concat") and sqlite3.sqlite_version_info < (3, 44):
                    continue
                call = f"{op}({pattern},text)"
                for test in (f"text {op} {pattern}", f"text NOT {op} {pattern}", f"NOT ({call})",
                             f"{call} IS NULL", f"{call}=1 OR id=10", f"{call} BETWEEN 0 AND 1"):
                    self.compare(f"SELECT id FROM t WHERE {test} ORDER BY id",
                                 f"SELECT count(*) FROM t WHERE {test}")
        self.compare("SELECT text AS x,pat AS y FROM t WHERE x LIKE y ORDER BY id",
                     "SELECT id FROM (SELECT id FROM t WHERE text NOT GLOB pat) ORDER BY id",
                     "SELECT x.id,y.text FROM t x LEFT JOIN t y ON x.id=y.id AND y.text GLOB x.pat ORDER BY x.id",
                     "SELECT a.id,b.pat FROM t a JOIN t b ON b.id=a.id WHERE like(b.pat,a.text)=0 ORDER BY a.id")
        self.create("CREATE TABLE t(s TEXT,concat TEXT,id INTEGER PRIMARY KEY) WITHOUT ROWID",
                    rows=[("one","o*",5), ("Two","T_",3), (None,None,1)])
        self.compare("SELECT id FROM t WHERE s GLOB concat ORDER BY id",
                     "SELECT count(*) FROM t WHERE NOT like(concat,s)")

    def test_stored_pattern_limits(self):
        self.create("CREATE TABLE t(s TEXT,p TEXT)", 512, [("abc", "é"*25000)])
        self.compare("SELECT count(*) FROM t WHERE s LIKE p")
        self.cli("SELECT count(*) FROM t WHERE s GLOB concat(p,'*')", error=True)
        for pattern in ("é"*25001, b"abc"):
            self.create("CREATE TABLE t(s TEXT,p)", 512, [("abc",pattern)])
            self.cli("SELECT count(*) FROM t WHERE s GLOB p", error=True)
            self.cli("SELECT count(*) FROM t WHERE like(p,s)", error=True)
        self.create("CREATE TABLE t(s TEXT,p TEXT,n INTEGER,x TEXT COLLATE NOCASE)", 512,
                    [("a"*6000, "*" + "a"*3000 + "z", 2, "%")])
        self.assertIn("work limit", self.cli("SELECT count(*) FROM t WHERE s GLOB p", error=True))
        for term in ("n LIKE p", "s GLOB rowid", "x GLOB p", "s GLOB x", "s LIKE concat(p,s)",
                     "s LIKE concat(p,1)", "s GLOB concat(p,?)", "s GLOB unknown", "s LIKE wrong.p",
                     "glob(p,NULL)", "like(p,s,10)", "s LIKE p ESCAPE ''"):
            self.cli("SELECT count(*) FROM t WHERE " + term, error=True)

    def test_like_work_limit(self):
        self.create("CREATE TABLE t(n TEXT)", rows=[("a"*7000,)])
        msg = self.cli("SELECT n FROM t WHERE n LIKE ?", "text:%" + "a"*3000 + "z", error=True)
        self.assertIn("work limit", msg)
        self.assertIn("work limit", self.cli("SELECT n FROM t WHERE n LIKE ? ESCAPE '~'",
                                             "text:%" + "~a"*3000 + "z", error=True))
        for pattern in ("*" + "a"*3000 + "z", "*[" + "b"*3000 + "]"):
            for sql in ("SELECT n FROM t WHERE n GLOB ?", "SELECT glob(?,n) FROM t",
                        "SELECT n FROM t WHERE glob(?,n)", "SELECT count(*) FROM t GROUP BY glob(?,n)"):
                self.assertIn("work limit", self.cli(sql, "text:" + pattern, error=True))

    def test_sort_comparisons_and_ties(self):
        # Above 2**53, converting every integer to a float loses precision.
        values = [None, -(2**63), -1e30, -2.5, -1, 0, 0.25, 1.0, 2**53+1, float(2**53),
                  2**63-1, float(2**63), b"", b"a", b"a\0", "Z", "a", "a\0", "雪", ""]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k, label TEXT, price REAL)", 512,
                    [(i, v, str(100-i), float(i%3)) for i, v in enumerate(values * 6)])
        self.compare("SELECT id FROM t ORDER BY k, id DESC",
                     "SELECT label,id FROM t ORDER BY k DESC, id LIMIT 22 OFFSET 9",
                     "SELECT id FROM t ORDER BY price DESC, id",
                     "SELECT k, id AS x FROM t ORDER BY k, x DESC LIMIT 0",
                     "SELECT id, label AS artist FROM t ORDER BY artist DESC LIMIT 7,12",
                     "SELECT id FROM t WHERE label LIKE '1%' AND price IS NOT NULL ORDER BY k DESC, id",
                     "SELECT * FROM t WHERE id BETWEEN 10 AND 71 ORDER BY k, price DESC, id",
                     "SELECT id FROM t ORDER BY k LIMIT 81",
                     "SELECT *, k AS id FROM t ORDER BY id",
                     "SELECT id, k AS id FROM t ORDER BY id, t.id",
                     "SELECT k AS id, * FROM t ORDER BY id, t.id",
                     "SELECT id FROM t ORDER BY k DESC LIMIT 10 OFFSET 9223372036854775807")
        self.compare("SELECT id FROM t ORDER BY k COLLATE nocase")
        self.cli("SELECT id FROM t ORDER BY " + ",".join(["id"]*9), error=True)

    def test_order_collations(self):
        values = [None, 1, 1.0, -1.5, 7, b"A", b"a", "", "A", "a", "b", "Z",
                  "a ", "a  ", "a\t", "É", "é", "a\0x", "A\0y", "A\0zz"]
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k COLLATE NOCASE, r COLLATE RTRIM, v);
                       CREATE INDEX ix ON t(v);""", 512,
                    [(i, x, x, x) for i, x in enumerate(values * 3, 1)])
        for expr in ("k", "r", "v", "k COLLATE [binary]", "r COLLATE NoCase", 'v COLLATE "rtrim"'):
            for direction in ("ASC NULLS LAST", "DESC NULLS FIRST"):
                for limit in ("", " LIMIT 11 OFFSET 8"):
                    self.compare(f"SELECT id,k FROM t ORDER BY {expr} {direction},id DESC{limit}")
        self.compare(
            "SELECT k AS v,id FROM t ORDER BY v,id",
            "SELECT k AS v,id FROM t ORDER BY t.v COLLATE NOCASE,id",
            "SELECT r AS x,id FROM t ORDER BY 1 COLLATE NOCASE,2",
            "SELECT id FROM t ORDER BY k,k COLLATE BINARY,id DESC LIMIT 14 OFFSET 10",
            "SELECT id FROM t ORDER BY k COLLATE RTRIM DESC NULLS LAST LIMIT 12 OFFSET 9",
            "SELECT id FROM (SELECT id,k FROM t ORDER BY id LIMIT 41) q ORDER BY q.k,id",
            "WITH q(i,s) AS (SELECT id,r FROM t) SELECT s AS x,i FROM q ORDER BY x,i",
            "SELECT s AS x,id FROM (SELECT id,k AS s FROM t) ORDER BY x COLLATE BINARY DESC,2",
            "SELECT s,id FROM (SELECT id,k AS s FROM t) ORDER BY 1 COLLATE RTRIM,id",
            "SELECT id,k,rank() OVER (ORDER BY v) FROM t ORDER BY k,id",
            "SELECT DISTINCT v FROM t NOT INDEXED ORDER BY v COLLATE NOCASE,v",
            "SELECT v,count(*) FROM t NOT INDEXED GROUP BY v ORDER BY v COLLATE NOCASE,v",
            "SELECT v,count(*) FROM t NOT INDEXED GROUP BY v ORDER BY v COLLATE NOCASE",
            "SELECT x.id FROM t x JOIN t y ON x.id=y.id ORDER BY y.r,x.id LIMIT 10",
        )
        for pred in ("v IS NOT NULL", "v>0", "v IN ('Z','a','A','a ')"):
            self.compare(f"SELECT v,id FROM t WHERE {pred} ORDER BY v COLLATE NOCASE,id LIMIT 21",
                         f"SELECT v FROM t WHERE {pred} ORDER BY v COLLATE RTRIM,v")
            self.cli(f"SELECT v FROM t INDEXED BY ix WHERE {pred} ORDER BY v COLLATE NOCASE", error=True)

    def test_primary_key_order_collations(self):
        for declared in ("BINARY", "NOCASE", "RTRIM"):
            self.create(f"""CREATE TABLE t(id INTEGER, k TEXT COLLATE {declared} PRIMARY KEY DESC)
                            WITHOUT ROWID""", rows=[(1, "Z"), (2, "a"), (3, "b "), (4, "b!")])
            self.compare("SELECT k FROM t ORDER BY k LIMIT 2",
                         "SELECT id FROM t ORDER BY k COLLATE NOCASE DESC LIMIT 1 OFFSET 1",
                         "SELECT id,k FROM t ORDER BY 2 COLLATE BINARY",
                         "SELECT id FROM t ORDER BY k COLLATE RTRIM LIMIT 3")

    def test_reject_unknown_order_collations(self):
        with closing(sqlite3.connect(self.file)) as db:
            db.create_collation("private", lambda a, b: (a > b) - (a < b))
            db.executescript("CREATE TABLE t(id INTEGER PRIMARY KEY, k TEXT COLLATE private);"
                             "INSERT INTO t VALUES (1,'a'),(2,'Z');")
        self.compare("SELECT id FROM t ORDER BY k COLLATE NOCASE", "SELECT id FROM t ORDER BY k COLLATE BINARY",
                     "SELECT 'B' AS x UNION ALL SELECT k FROM t ORDER BY x COLLATE NOCASE")
        self.cli("SELECT 'B' AS x UNION ALL SELECT k FROM t WHERE 0 ORDER BY x LIMIT 0", error=True)
        for term in ("k", "k COLLATE custom", "k COLLATE NOCASE COLLATE BINARY", "k DESC COLLATE BINARY"):
            for source in ("t", "(SELECT id,k FROM t)"):
                self.cli(f"SELECT id FROM {source} ORDER BY {term} LIMIT 0", error=True)
        self.cli("SELECT DISTINCT k FROM t ORDER BY k COLLATE BINARY", error=True)
        self.cli("SELECT k FROM t UNION SELECT 'A' ORDER BY 1 COLLATE BINARY LIMIT 0", error=True)

    def test_sort_without_rowid(self):
        self.create("CREATE TABLE t(label TEXT, k INTEGER, id INTEGER PRIMARY KEY DESC) WITHOUT ROWID",
                    rows=[(n, i%3, i) for i,n in enumerate(["a", "a", "Z", None, "b", "abc"])])
        self.compare("SELECT id FROM t ORDER BY label DESC, id LIMIT 3",
                     "SELECT label, id FROM t WHERE k>0 ORDER BY k, id DESC",
                     "SELECT k FROM t ORDER BY label, id DESC",
                     "SELECT * FROM t ORDER BY id, k")

    def test_sort_limits_and_projection(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, payload BLOB);
                       WITH RECURSIVE n(i) AS (VALUES (1) UNION ALL SELECT i+1 FROM n WHERE i<257)
                       INSERT INTO t SELECT i, 257-i, zeroblob(65536) FROM n;""")
        self.compare("SELECT id FROM t ORDER BY k LIMIT 10", "SELECT payload FROM t ORDER BY k LIMIT 0")
        # All 257 payloads exceed the budget. Each replacement releases
        # the previous 64 KiB. A live set of 257 still fails before output.
        self.compare("SELECT id,payload FROM t ORDER BY k LIMIT 1",
                     "SELECT id,payload FROM t ORDER BY k DESC LIMIT 1",
                     "SELECT id,payload FROM t ORDER BY k LIMIT 1 OFFSET 255")
        self.assertIn("sort payload limit", self.cli("SELECT payload FROM t ORDER BY k LIMIT 257", error=True))
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER);
                       WITH RECURSIVE n(i) AS (VALUES (1) UNION ALL SELECT i+1 FROM n WHERE i<65537)
                       INSERT INTO t SELECT i, 65538-i FROM n;""")
        self.compare("SELECT id FROM t ORDER BY id DESC LIMIT 1",
                     "SELECT id FROM t ORDER BY k LIMIT 3",
                     "SELECT id FROM t ORDER BY k LIMIT 1 OFFSET 65535")
        for sql in ("SELECT id FROM t ORDER BY k", "SELECT id FROM t ORDER BY k LIMIT 1 OFFSET 65536",
                    "SELECT id FROM t ORDER BY k LIMIT -1 OFFSET 2",
                    "SELECT DISTINCT id,k FROM t ORDER BY k LIMIT 1"):
            self.assertIn("sort row", self.cli(sql, error=True))
        # When replacing one row, the outgoing payload can be shorter.
        self.create("""CREATE TABLE t(k INTEGER, b BLOB);
                       INSERT INTO t VALUES (3, x'00'), (2, zeroblob(8388608)), (1, zeroblob(8388609));""")
        self.assertIn("sort payload limit", self.cli("SELECT b FROM t ORDER BY k LIMIT 2", error=True))
