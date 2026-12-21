"""Scalar functions on stored columns and on subquery outputs."""
from contextlib import closing
import json
import sqlite3

from support import DatabaseCase


class Functions(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT,n INTEGER,r REAL,b BLOB);
                       CREATE INDEX words ON t(s);""", size=512, rows=[
            (1, None, None, None, None), (2, "", 0, 1.25, b""),
            (3, "a\0Bc", -7, 2.0, b"\0\xff"), (4, "Straße 雪 Éé🪐", -(1 << 63), -1.5, bytes(700)),
            (5, "A" * 6000, 7, 0.25, b"x")])

    def compare(self, *queries):
        with closing(sqlite3.connect(self.file.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = [tuple({"hex": v.hex()} if isinstance(v, bytes) else v for v in row)
                                for row in db.execute(sql)]
                    actual = [tuple(json.loads(line)) for line in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    for row, ref in zip(actual, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, ref)))

    def test_byte_comparison(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(s TEXT,raw,id INTEGER PRIMARY KEY,folded TEXT COLLATE NOCASE)" + layout,
                        512, [(v, v, i, v) for i, v in enumerate([
                            None, "", "a", "A", "a\0b", "雪", "雪", "it's", "雪"*900, b"a", 7])])
            for op in ("=", "==", "<>", "!="):
                for literal in ("'a'", "'雪'", "'7'", "'it''s'", "NULL"):
                    expr = f"s {op} {literal}"
                    self.compare(f"SELECT id,{expr} AS flag,raw {op} {literal} FROM t ORDER BY id",
                                 f"SELECT {expr},count(*) FROM t GROUP BY {expr} ORDER BY 1",
                                 f"SELECT {expr} AS flag,count(*) FROM t GROUP BY flag ORDER BY flag",
                                 f"SELECT count(*) FROM t GROUP BY {expr} ORDER BY {expr}",
                                 f"SELECT {expr} AS flag,length(s),count(*) FROM t GROUP BY 1,2 ORDER BY 1,2")
            self.compare("SELECT s='a' AS a,s='A' AS b,count(*) FROM t GROUP BY a,b ORDER BY a,b",
                         "SELECT (s='a'),count(*) FROM t GROUP BY 1 ORDER BY 1",
                         "SELECT s='a',s='a',count(*) FROM t GROUP BY t.s='a' ORDER BY 1",
                         "SELECT flag,n FROM (SELECT s='雪' AS flag,count(*) AS n FROM t GROUP BY s='雪') ORDER BY n,flag",
                         "WITH q AS (SELECT s='雪' AS flag,count(*) AS n FROM t GROUP BY 1) SELECT * FROM q ORDER BY flag",
                         "SELECT id FROM (SELECT id,raw='a' AS flag FROM t) WHERE flag=1 ORDER BY id",
                         "SELECT id FROM (SELECT id,s='a' AS flag FROM t) WHERE flag IS NULL ORDER BY id")
            join = "FROM t x LEFT JOIN t y ON x.id=y.id AND y.id>3"
            for sql in (f"SELECT x.s='a',y.s='雪' {join} ORDER BY x.id",
                        f"SELECT y.s='雪',count(*) {join} GROUP BY y.s='雪' ORDER BY 1"):
                if layout:
                    self.cli(sql, error=True)
                else:
                    self.compare(sql)
            self.assertEqual(self.cli("SELECT id FROM (SELECT id,s=? AS flag FROM t) WHERE flag=1", "text:雪"),
                             "[5]\n[6]\n")
            for expr in ("folded='A'", "id='7'", "s=7", "s > 'a'", "s=s", "s='a'=1", "upper(s)='A'"):
                self.cli("SELECT " + expr + " FROM t", error=True)
            for clause in ("s", "s='b'", "s!='a'", "raw='a'"):
                self.cli("SELECT s='a',count(*) FROM t GROUP BY " + clause, error=True)
            self.cli("SELECT count(*) FROM t GROUP BY folded='a'", error=True)
        self.create("CREATE TABLE t(s TEXT,id INTEGER PRIMARY KEY); CREATE INDEX i ON t(s);",
                    rows=[("a",1), ("b",2), (None,3)])
        self.compare("SELECT s='a' AS flag FROM t INDEXED BY i WHERE s='a'",
                     "SELECT x.s='a' FROM t x WHERE x.s IN ('a','b') ORDER BY id")
        self.cli("SELECT s='a' FROM t INDEXED BY i WHERE s='a' GROUP BY 1", error=True)

    def test_length_filter(self):
        for col in ("id", "s", "t.n", "b", "rowid"):
            for test in ("", " IS NULL", " NOT IN (1,NULL)", " BETWEEN 1 AND 10", ">=2", "=0", "<>1"):
                condition = f"length({col}){test}"
                self.compare(f"SELECT id FROM t WHERE {condition} ORDER BY id",
                             f"SELECT count(*) FROM t WHERE NOT ({condition}) OR id=4")
        self.compare("SELECT count(*) FROM t WHERE length(s) AND id>2",
                     "SELECT count(*) FROM t WHERE NOT length(s)",
                     "SELECT count(*) FROM t WHERE id IN (SELECT id FROM t z WHERE length(z.s)>1)",
                     "SELECT x.id,y.id FROM t x LEFT JOIN t y ON x.id=y.id AND length(y.s)>1 ORDER BY x.id",
                     "SELECT count(*) FROM t WHERE length(s) IN (0,1,2,3)")
        self.assertEqual(self.cli("SELECT id FROM t WHERE length(b)=?", "700"), "[4]\n")
        for sql in ("SELECT count(*) FROM t WHERE length(r)=3", "SELECT id FROM t WHERE length(*)",
                    "SELECT count(*) FROM t WHERE length(b) LIKE '7%'", "SELECT id FROM t WHERE length()",
                    "SELECT count(*) FROM t INDEXED BY words WHERE length(s)>2"):
            self.cli(sql, error=True)

    def test_length_group(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(s TEXT, payload BLOB, n INTEGER, id INTEGER PRIMARY KEY)" + layout, 512,
                        [(s, b, n, i) for i,(s,b,n) in enumerate([
                            (None,None,None), ("",b"",1), ("雪",b"123",22), ("a\0b",b"\0",22),
                            ("a",bytes(750),10), ("雪🪐",bytes(750),-10), ("b",b"xyz",441),
                            ("雪"*950,b"a",5), ("ab",b"xy",6)])])
            self.compare("SELECT length(s),count(*) FROM t GROUP BY length(s) ORDER BY 1",
                         "SELECT count(*),length(s) AS k FROM t GROUP BY k ORDER BY k DESC",
                         "SELECT length(s) AS k,sum(id),count(s) FROM t GROUP BY 1 ORDER BY k",
                         "SELECT length(payload),count(DISTINCT id) FROM t GROUP BY length(payload) ORDER BY 1",
                         "SELECT length(s),length(n),count(*) FROM t GROUP BY length(s),length(n) ORDER BY 1,2",
                         "SELECT length(id),sum(id) FROM t WHERE length(payload) GROUP BY length(id)",
                         "SELECT length(s),count(*) FROM t GROUP BY length(s) HAVING count(*)>1 ORDER BY 1",
                         "SELECT count(*) FROM t GROUP BY length(s) ORDER BY count(*)",
                         "SELECT length(s),count(s) FROM t WHERE length(n)>99 GROUP BY length(s)",
                         "SELECT id FROM t WHERE length(payload)>3 ORDER BY id",
                         "SELECT DISTINCT length(s) FROM t GROUP BY length(s) ORDER BY 1")
            self.compare("SELECT s FROM t GROUP BY length(s)")
            for query in ("SELECT length(s) FROM t GROUP BY s",
                          "SELECT length(s) FROM t GROUP BY length(payload)", "SELECT count(*) FROM t GROUP BY length(*)"):
                self.cli(query, error=True)
        self.create("CREATE TABLE t(length INTEGER, id INTEGER PRIMARY KEY)", rows=[(1, 11), (0, 3)])
        self.compare("SELECT id FROM t WHERE length=1", "SELECT length(length),count(*) FROM t GROUP BY length(length)")
        self.create("CREATE TABLE t(s TEXT,id INTEGER PRIMARY KEY); INSERT INTO t VALUES('a',1),('b',2),('abc',3)")
        self.compare("SELECT length(s),count(*) FROM t GROUP BY length(s) ORDER BY length(s)",
                     "SELECT count(*) FROM t GROUP BY length(s) ORDER BY length(s)",
                     "SELECT length(rowid),count(*) FROM t GROUP BY length(rowid)",
                     "SELECT length(x.s),count(y.s) FROM t x JOIN t y ON x.id=y.id "
                     "GROUP BY length(x.s) ORDER BY 1",
                     "SELECT count(*) FROM (SELECT length(s) AS size FROM t GROUP BY length(s)) WHERE size>1")

    def test_columns(self):
        self.compare("SELECT upper(s), lower(s),length(s),typeof(s),s FROM t ORDER BY id",
                     "SELECT length(b),typeof(b),length(n),typeof(n),upper(n),lower(id),typeof(r) FROM t ORDER BY n,id",
                     "SELECT typeof(rowid),length(rowid),upper(t.s) AS label FROM t WHERE id=3",
                     "SELECT upper(s),lower(s) FROM t INDEXED BY words WHERE s='a' ORDER BY id",
                     "SELECT upper(s),length(s) FROM t INDEXED BY words WHERE s='' ORDER BY id",
                     "SELECT upper(a.s),lower(b.s) FROM t a LEFT JOIN t b ON a.id=b.n ORDER BY a.id",
                     "WITH w AS (SELECT s AS x FROM t ORDER BY id LIMIT 4) SELECT lower(x), upper(w.x), x FROM w",
                     "SELECT length(x.s), upper(x.s) FROM (SELECT s FROM t ORDER BY id DESC LIMIT 3) x",
                     "SELECT typeof(n),length(n) FROM (SELECT count(*) AS n FROM t WHERE id>900)")
        self.create("CREATE TABLE t(upper TEXT,length INTEGER); INSERT INTO t VALUES('a',2);")
        self.compare("SELECT upper, length, upper(upper), length(length) FROM t")

    def test_concat(self):
        if sqlite3.sqlite_version_info < (3, 44):
            self.skipTest("SQLite concat needs 3.44")
        self.compare("SELECT concat(s),concat('a',s,'b'),concat(n,'!'),concat(NULL,s,NULL) FROM t ORDER BY id",
                     "SELECT upper(x.v),concat('☽ ',v,'?') FROM "
                     "(SELECT concat(t.s,'!!!') AS v FROM t ORDER BY id LIMIT 4) x",
                     "WITH x AS (SELECT concat('O''Brien ',s) AS v FROM t WHERE id=1) SELECT x.* FROM x")

    def test_table_fallbacks(self):
        for col in ("n", "s", "b", "r", "rowid"):
            for default in ("NULL", "0", "0.5", "-9223372036854775808", "'no credit'", "x'ff00'", "''"):
                self.compare(f"SELECT id,coalesce(NULL,{col},NULL,{default}),ifnull({default},t.{col}) "
                             "FROM t ORDER BY id",
                             f"SELECT coalesce({default},NULL,{col}), ifnull({col},{default}) FROM t ORDER BY id")
        self.compare("SELECT coalesce(NULL,1),ifnull('x','y') FROM t ORDER BY id LIMIT 1",
                     "SELECT coalesce(NULL,NULL),coalesce(NULL,n) FROM t WHERE id>100",
                     "SELECT coalesce(NULL," + "NULL,"*62 + "id) FROM t ORDER BY id",
                     "SELECT coalesce(s,'lost'),ifnull(NULL,1) FROM t INDEXED BY words WHERE s='' ORDER BY id",
                     "SELECT x.id,coalesce(y.id,-1),ifnull(y.s,'?') FROM t x LEFT JOIN t y "
                     "ON x.id=y.id AND y.id>2 ORDER BY x.id",
                     "SELECT x FROM (SELECT coalesce(NULL,s,'empty') AS x FROM t ORDER BY id LIMIT 2)",
                     "SELECT ifnull(t.r,0),ifnull(s,'?') AS s FROM t ORDER BY t.s,id")
        self.create("CREATE TABLE t(v TEXT,k INTEGER PRIMARY KEY) WITHOUT ROWID", rows=[(None,1),("two",2)])
        self.compare("SELECT coalesce(v,'one'),ifnull(NULL,1),coalesce(k,NULL) FROM t ORDER BY k")
        self.create("CREATE TABLE t(coalesce,ifnull)", rows=[(1,2)])
        self.compare("SELECT coalesce,ifnull,coalesce(NULL,ifnull),ifnull(coalesce,1) FROM t")

    def test_fallback_errors(self):
        for expr in ("coalesce()", "coalesce(s)", "ifnull(s)", "ifnull(n,1,2)", "coalesce(1,missing)",
                     "coalesce(x.s,1)", "coalesce(id,s)", "ifnull(1,*)", "coalesce(1,?,'two')",
                     "coalesce(" + "NULL,"*64 + "1)", "coalesce(s,length(n))", "ifnull(1,1+2)"):
            self.cli("SELECT " + expr + " FROM t", error=True)
        for sql in ("SELECT DISTINCT ifnull(n,0) FROM t", "SELECT ifnull(n,1) FROM t GROUP BY n",
                    "SELECT ifnull(n,1) AS k FROM t ORDER BY k", "SELECT coalesce(s,0) FROM t ORDER BY 1"):
            self.cli(sql, error=True)

    def test_pattern_functions(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(s TEXT, id INTEGER PRIMARY KEY, glob TEXT)" + layout, 512,
                        [(v, i, "a") for i, v in enumerate([None,"","A","aa","a\0b","é","雪","🐍","a"*7000])])
            for fn, patterns in (("glob", ("'*'", "'a*'", "'[A-a]*'", "'?'", "'[^a]*'", "'['", "NULL")),
                                 ("like", ("'%'", "'a%'", "'_'", "'é'", "'雪%'", "NULL"))):
                for pattern in patterns:
                    call = f"{fn}({pattern}, t.s)"
                    infix = f"s {fn} {pattern}"
                    self.compare(f"SELECT id,{call},{infix},s NOT {fn} {pattern} FROM t ORDER BY id",
                                 f"SELECT id FROM t WHERE {call} ORDER BY id",
                                 f"SELECT count(*) FROM t WHERE NOT {call}=0 OR {call} IS NULL",
                                 f"SELECT count(*) FROM t WHERE {call} IN (1,NULL) AND id>0",
                                 f"SELECT {call} AS hit,count(*) FROM t GROUP BY hit ORDER BY hit",
                                 f"SELECT {call},count(*) FROM t GROUP BY {infix} ORDER BY 1",
                                 f"SELECT {infix},count(*) FROM t GROUP BY {call} ORDER BY 1")
            self.compare("SELECT glob('a',glob),glob FROM t WHERE glob='a' ORDER BY id",
                         "SELECT count(*) FROM t WHERE CASE WHEN glob('A*',s) THEN 1 ELSE 0 END",
                         "SELECT glob('*',s),like('*',s),count(*) FROM t GROUP BY 1,2 ORDER BY 1,2",
                         "SELECT count(*) FROM t WHERE glob('x','x')",
                         "SELECT count(*) FROM t WHERE NOT glob(NULL,s)",
                         "SELECT id FROM t WHERE glob('a*',s) NOT NULL ORDER BY id")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT); CREATE INDEX words ON t(s)",
                    rows=[(1,"ok"), (2,""), (3,None)])
        self.compare("SELECT glob('o*',s) FROM t INDEXED BY words WHERE s='ok' ORDER BY id",
                     "SELECT x.id,y.id,glob('o*',y.s) FROM t x LEFT JOIN t y ON x.id=y.id AND glob('o*',y.s) "
                     "ORDER BY x.id")
        self.assertEqual(self.cli("SELECT glob(?,s) FROM t WHERE like(?,s)=? ORDER BY id",
                                  "text:o*", "text:O%", "1"), "[1]\n")

    def test_pattern_refusals(self):
        for sql in ("SELECT glob('a',id) FROM t", "SELECT glob('a',missing) FROM t",
                    "SELECT glob('a',x.s) FROM t", "SELECT glob(?,s) FROM t",
                    "SELECT glob(1,s) FROM t", "SELECT like('%',s,'!') FROM t",
                    "SELECT id FROM t WHERE glob('a',s,1)", "SELECT glob('a',s) FROM t ORDER BY 1",
                    "SELECT glob('a',s),count(*) FROM t GROUP BY like('a',s)",
                    "SELECT glob('a',s),count(*) FROM t GROUP BY glob('b',s)",
                    "SELECT glob('a',b) FROM t WHERE id=2"):
            self.cli(sql, error=True)
        self.cli("SELECT glob(?,s) FROM t", "text:" + "é"*25001, error=True)
        self.cli("SELECT id FROM t WHERE like(?,s)", "text:" + "é"*25001, error=True)

    def test_reject(self):
        for sql in ("SELECT upper(*) FROM t", "SELECT length(s,s) FROM t", "SELECT concat() FROM t",
                    "SELECT concat(s,n) FROM t", "SELECT lower(missing.s) FROM t",
                    "SELECT upper(s) AS s FROM t ORDER BY s", "SELECT lower(s) FROM t ORDER BY 1",
                    "SELECT DISTINCT upper(s) FROM t", "SELECT lower(s) FROM t GROUP BY s",
                    "SELECT typeof(b)+1 FROM t", "SELECT lower(b) FROM t WHERE id=3",
                    "SELECT length(r) FROM t WHERE id=2", "SELECT upper(x.s) FROM (SELECT s FROM t) y"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_output_budget_is_shared(self):
        self.create("CREATE TABLE t(s TEXT)", rows=[("x" * 1048577,)])
        sql = "SELECT " + ",".join(["lower(s)"] * 16) + " FROM t"
        self.assertIn("payload limit", self.cli(sql, error=True))
