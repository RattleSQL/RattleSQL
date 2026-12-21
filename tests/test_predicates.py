"""SQLite column comparison order, affinity and field selection."""
from contextlib import closing
import itertools
import json
import sqlite3

from support import DatabaseCase


class PredicateTests(DatabaseCase):
    def compare(self, *queries):
        with closing(sqlite3.connect(self.file.as_uri() + "?immutable=1", uri=True)) as db:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = [list(row) for row in db.execute(sql)]
                    actual = [json.loads(row) for row in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    self.assertEqual([[type(v) for v in row] for row in actual],
                                     [[type(v) for v in row] for row in expected])

    def test_identity(self):
        values = [None, 0, 1, 2, -2, 0.001, "0", "1x", " -.02e+1", "0x4", "true", "x", "",
                  b"", b"2\xff", b"\0", b"7", b"\xff", 2**53+1, 2**63-1]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v)", 512, list(enumerate(values)))
        for op, rhs in itertools.product(("IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM"),
                                         ("NULL", "0", "1", "TRUE", "FALSE", "'0'", "X'37'", "9007199254740992.0")):
            test = f"v {op} {rhs}"
            self.compare(f"SELECT id FROM t WHERE {test} ORDER BY id",
                         f"SELECT id FROM t WHERE NOT ({test}) ORDER BY id",
                         f"SELECT count(*) FILTER(WHERE {test}),count(*) FILTER(WHERE NOT ({test})) FROM t")
        self.compare("SELECT id FROM t WHERE id IS 1", "SELECT count(*) FROM t WHERE id IS NOT 1",
                     "SELECT count(*) FROM t WHERE id IS TRUE", "SELECT id FROM t WHERE id IS FALSE",
                     "SELECT id FROM t WHERE CASE WHEN v IS NOT TRUE THEN 0 ELSE 1 END IS 1 ORDER BY id")
        for term in ("v IS NOT DISTINCT 1", "v IS DISTINCT FROM", "v IS NOT NOT TRUE", "v IS id",
                     "id IS -9223372036854775808.0", "v IS DISTINCT FROM ?"):
            self.cli(f"SELECT id FROM t WHERE {term}", error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v, true, false)")
        for term in ("v IS TRUE", "v IS NOT FALSE", "v IS DISTINCT FROM TRUE"):
            self.cli(f"SELECT id FROM t WHERE {term}", error=True)

    def test_null_argument(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)", 512,
                    [(1, None), (2, ""), (3, "null"), (4, "NULL")])
        sql = "SELECT id FROM t WHERE v IS ? ORDER BY id"
        for i, arg in enumerate(("null", "text:", "text:null", "text:NULL"), 1):
            self.assertEqual(self.cli(sql, arg), f"[{i}]\n")
        self.assertEqual(self.cli("SELECT id FROM t WHERE v=? ORDER BY id", "null"), "")
        self.cli(sql, "nul", error=True)

    def test_case_filter(self):
        rows = [(k, i, label, n) for i, (k, label, n) in enumerate(itertools.product(
            [None, 0, 1, -1], ["x", "雪", None], [1, None, 3]))]
        for suffix in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(k INTEGER,id INTEGER PRIMARY KEY,label TEXT,n INTEGER)" + suffix, 512, rows)
            for expr in ("CASE WHEN k>0 THEN 1 ELSE 0 END",
                         "CASE k WHEN 0 THEN 0 ELSE 1 END",
                         "CASE k WHEN NULL THEN 1 WHEN 0 THEN NULL ELSE -2 END",
                         "CASE WHEN k=n THEN 2 WHEN n IS NULL THEN 1 END",
                         "CASE label WHEN 'x' THEN NULL WHEN '雪' THEN 0 ELSE 1 END",
                         "CASE WHEN label LIKE 'x%' OR n>=3 THEN 2 WHEN k IS NOT NULL THEN 0 ELSE -1 END",
                         "CASE WHEN k>0 THEN NULL WHEN k>=0 THEN 1 ELSE 2 END",
                         "CASE WHEN id=0 THEN 2 WHEN id>0 THEN 1 END",
                         "CASE id WHEN 1 THEN 1 ELSE 2 END",
                         "CASE WHEN k=1 AND (n<4 OR id>=9) THEN 0 WHEN k IS NULL THEN 1 END",
                         "CASE WHEN CASE k WHEN 1 THEN 1 ELSE 0 END THEN 1 ELSE NULL END"):
                for test in ("", " IS NULL", " IN (0,2,NULL)", ">=1", " BETWEEN 1 AND 2"):
                    cond = expr + test
                    self.compare(f"SELECT id FROM t WHERE {cond} ORDER BY id",
                                 f"SELECT id FROM t WHERE NOT ({cond}) ORDER BY id",
                                 f"SELECT count(*) FROM t WHERE id>1 AND ({cond} OR n=1)")
            self.compare("SELECT id FROM t WHERE CASE WHEN k IS NULL THEN 1 ELSE 0 END AND "
                         "CASE WHEN id=0 THEN 0 ELSE 1 END ORDER BY id",
                         "SELECT k AS mode,count(*) FROM t WHERE CASE mode WHEN 0 THEN 1 END GROUP BY k")
            join = ("SELECT a.id,b.id FROM t a LEFT JOIN t b ON CASE WHEN a.id=b.id THEN 1 ELSE 0 END "
                    "WHERE a.id<4 ORDER BY a.id")
            if suffix:
                self.cli(join, error=True)
            else:
                self.compare(join,
                             "SELECT a.id,b.id FROM t a JOIN t b ON CASE WHEN a.id=b.id THEN 0 ELSE 1 END "
                             "WHERE a.id<3 AND b.id<4 ORDER BY a.id,b.id")

    def test_case_guards(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,v,s TEXT COLLATE NOCASE);"
                    "INSERT INTO t VALUES(1, X'00','a'),(2,'abc','B'),(3,NULL,NULL)")
        # The second WHEN cannot apply LIKE to BLOB values. Only reach it
        # for text or NULL, even if the selected THEN is itself NULL.
        self.compare("SELECT id FROM t WHERE CASE WHEN id=1 THEN NULL WHEN v LIKE 'a%' THEN 1 END ORDER BY id",
                     "SELECT id FROM t WHERE CASE WHEN id=1 THEN 1 WHEN v LIKE 'z%' THEN 2 END IS NOT NULL",
                     "SELECT id FROM t WHERE CASE WHEN id=1 THEN NULL WHEN id=1 THEN 1 ELSE 0 END IS NULL",
                     "SELECT id FROM t WHERE CASE rowid WHEN 1 THEN 0 ELSE 1 END ORDER BY id")
        for expr in ("CASE v WHEN 'abc' THEN id END", "CASE s WHEN 'a' THEN 1 END",
                     "CASE id WHEN '1' THEN 1 END", "CASE WHEN id=1 THEN 1 WHEN missing=2 THEN 0 END",
                     "CASE WHEN id=1 THEN 1 ELSE 0", "CASE WHEN id=1 THEN 1 ELSE v END",
                     "CASE WHEN id=1 THEN 1 ELSE 0 END+1", "CASE WHEN id=1 THEN 1 ELSE X'01' END",
                     "CASE " + "WHEN id=1 THEN 1 " * 65 + "END"):
            self.cli(f"SELECT id FROM t WHERE {expr}", error=True)

    def test_pairs(self):
        values = [None, -2**63, -2**63 + 1, -2.5, 0, 0.5, 1, 2**53, 2**53 + 1, 2**63 - 1,
                  float(2**63), "1", "", "A", "a", "a\0雪", "a\0z", b"a", b"a\0b"]
        rows = [(x, i, y) for i, (x, y) in enumerate(itertools.product(values, repeat=2))]
        for layout in ("", " WITHOUT ROWID"):
            for x, y in (("INTEGER", "INTEGER"), ("INTEGER", "REAL"), ("REAL", "INTEGER"),
                         ("REAL", "REAL"), ("TEXT", "TEXT"), ("BLOB", ""), ("", "")):
                self.create(f"CREATE TABLE t(a {x},id INTEGER PRIMARY KEY,b {y})" + layout, 512, rows)
                for op in ("=", "==", "!=", "<>", "<", ">", "<=", ">="):
                    self.compare(f"SELECT id FROM t q WHERE a{op}q.b ORDER BY id",
                                 f"SELECT count(*) FROM t WHERE NOT (b{op}a)")
                for op in ("IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM"):
                    self.compare(f"SELECT id FROM t q WHERE a {op} q.b ORDER BY id",
                                 f"SELECT id FROM t WHERE NOT (b {op} a) OR a=b ORDER BY id",
                                 f"SELECT count(*) FILTER(WHERE a {op} b),count(*) FILTER(WHERE a=b) FROM t")
                self.compare("SELECT a=b,a<>b,a IS b,a IS NOT b,a IS DISTINCT FROM b FROM t ORDER BY id",
                             "SELECT a<b,b>a,a<=b,b>=a,a==b,a!=b FROM t ORDER BY id",
                             "SELECT count(1) FROM t WHERE id=id",
                             "SELECT id FROM t WHERE NOT a=a OR b IS NULL ORDER BY id DESC LIMIT 17",
                             "SELECT id FROM t WHERE id<50 AND a=b ORDER BY id",
                             "SELECT id FROM t WHERE a<>b OR id=20 ORDER BY id LIMIT 10")

    def test_names(self):
        self.create("""CREATE TABLE t(k INTEGER, padding BLOB, id INTEGER PRIMARY KEY, "null" INTEGER,
                                    "a.b" INTEGER, rowid INTEGER);
                       CREATE INDEX ki ON t(k);
                       INSERT INTO t VALUES(1,zeroblob(5000),1,1,3,5),(2,NULL,3,NULL,2,3),(NULL,NULL,6,7,7,6);""", 512)
        self.compare('SELECT id FROM t WHERE k="null" ORDER BY id', 'SELECT id FROM t WHERE k=null',
                     'SELECT id FROM t WHERE k IS "null" ORDER BY id',
                     'SELECT k AS x, "a.b" AS y FROM t WHERE x IS DISTINCT FROM y ORDER BY id',
                     'SELECT id FROM t WHERE _rowid_ IS NOT rowid ORDER BY id',
                     'SELECT t.id FROM t WHERE k=t.[a.b] ORDER BY id', 'SELECT k FROM t WHERE rowid=_rowid_',
                     'SELECT count(*) FROM t WHERE k<main.t.oid', 'SELECT id AS k FROM t WHERE id=k',
                     'SELECT k,count(*) FROM t WHERE k<=id GROUP BY k ORDER BY k',
                     'SELECT id FROM t WHERE NOT (k<id OR k IS NULL) ORDER BY id')
        self.cli("SELECT id FROM t INDEXED BY ki WHERE k=id", error=True)
        self.assertEqual(self.cli("SELECT id FROM t WHERE k=id AND id>=?", "0"), "[1]\n")

    def test_alias_scopes(self):
        rows = [(1, 3, 'a'), (2, 1, 'b'), (3, 2, 'c'), (4, 2, 'b'), (5, None, 'c')]
        for extra in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, label TEXT)" + extra, 512, rows)
            self.compare("SELECT k AS point,id FROM t WHERE PoInT>1 ORDER BY point,id",
                         "SELECT k AS point,id FROM t WHERE id<point ORDER BY id",
                         "SELECT id AS k,label FROM t WHERE k=2 ORDER BY k",
                         "SELECT label AS [title.x] FROM t WHERE [title.x] IN ('a','b') ORDER BY id",
                         "SELECT k AS x, id AS x FROM t WHERE x=2 ORDER BY id",
                         "SELECT id AS x,k AS y FROM t WHERE x<y OR y IS NULL ORDER BY x",
                         "SELECT k AS point,count(*) AS total FROM t WHERE point<3 GROUP BY point "
                         "HAVING total>=1 ORDER BY total DESC,point",
                         "SELECT k AS item,count(*)>1 AS repeated FROM t GROUP BY item ORDER BY repeated,item",
                         "SELECT id AS k,count(*) FROM t GROUP BY id, k ORDER BY k",
                         "SELECT k AS x,sum(id)*-1 AS amount FROM t GROUP BY x HAVING amount<-2 ORDER BY amount,x",
                         "SELECT count(*) AS c FROM t HAVING c>0",
                         "SELECT count(*) AS c FROM t ORDER BY c",
                         "SELECT count(*)>0 AS [got rows] FROM t ORDER BY [got rows]",
                         "SELECT count(*) AS c FROM t HAVING c>6",
                         "SELECT count(*)-count(k) AS missing FROM t HAVING missing+1=2")
            for expr in ("SELECT k AS x FROM t WHERE t.x=2", "SELECT k+1 AS x FROM t WHERE x=2",
                         "SELECT count(*) AS k FROM t GROUP BY label HAVING k=2",
                         "SELECT count(*) AS c FROM t WHERE c>0", "SELECT k AS a,a FROM t",
                         "SELECT label AS x FROM t GROUP BY t.x", "SELECT count(*) AS c FROM t GROUP BY c",
                         "SELECT sum(k) AS c FROM t HAVING t.c=1",
                         "SELECT k+1 AS x,id AS x FROM t WHERE x=2"):
                self.cli(expr, error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, label TEXT); CREATE INDEX ik ON t(k)", 512, rows)
        self.compare("SELECT k AS rowid,id FROM t WHERE rowid=1 ORDER BY rowid",
                     "SELECT k AS word,id FROM t INDEXED BY ik WHERE word=2 ORDER BY id",
                     "SELECT k AS id,count(*) FROM t GROUP BY t.id,k ORDER BY t.id",
                     "SELECT x.id AS i,y.id AS j FROM t x JOIN t y ON x.k=y.k WHERE i<j ORDER BY i,j")
        self.cli("SELECT x.k AS id FROM t x JOIN t y ON x.k=y.k WHERE id=2", error=True)

    def test_alias_keeps_pattern_type_guard(self):
        self.create("CREATE TABLE t(s TEXT)", rows=[(b"a",)])
        sql = "SELECT s AS word,count(*) FROM t WHERE word LIKE 'a%' GROUP BY word"
        self.assertIn("stored text", self.cli(sql, error=True))

    def test_refuse_coercion(self):
        self.create("""CREATE TABLE t(k INTEGER,s TEXT,b BLOB,v,r REAL,c TEXT COLLATE NOCASE,
                                      n INTEGER COLLATE RTRIM,id INTEGER PRIMARY KEY)""")
        for expr in ("k IS s", "v IS NOT r", "c IS s", "n IS DISTINCT FROM k", "k IS NOT DISTINCT id",
                     "k IS missing", "k IS t.x", "k IS id COLLATE NOCASE", "k IS DISTINCT FROM id+1",
                     "k=s", "s=b", "k=b", "v<r", "c=s", "s=c", "k=n", "n=id", "k=missing",
                     "k=x.id", "k=k+", "k=", "k=(id)", "k=1+id", "k=t.alias", "k=id COLLATE NOCASE",
                     " AND ".join(["k=id"] * 65)):
            self.cli("SELECT k AS alias FROM t WHERE " + expr, error=True)
        for expr in ("k IS s", "s=b", "v<r", "c IS s", "k=n", "missing IS v", "k IS q.id", "n IS NOT id"):
            self.cli(f"SELECT {expr} FROM t LIMIT 0", error=True)
            self.cli(f"SELECT id FROM t ORDER BY {expr} LIMIT 0", error=True)
