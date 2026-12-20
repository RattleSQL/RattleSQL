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
                self.compare("SELECT count(1) FROM t WHERE id=id",
                             "SELECT id FROM t WHERE NOT a=a OR b IS NULL ORDER BY id DESC LIMIT 17",
                             "SELECT id FROM t WHERE id<50 AND a=b ORDER BY id",
                             "SELECT id FROM t WHERE a<>b OR id=20 ORDER BY id LIMIT 10")

    def test_names(self):
        self.create("""CREATE TABLE t(k INTEGER, padding BLOB, id INTEGER PRIMARY KEY, "null" INTEGER,
                                    "a.b" INTEGER, rowid INTEGER);
                       CREATE INDEX ki ON t(k);
                       INSERT INTO t VALUES(1,zeroblob(5000),1,1,3,5),(2,NULL,3,NULL,2,3),(NULL,NULL,6,7,7,6);""", 512)
        self.compare('SELECT id FROM t WHERE k="null" ORDER BY id', 'SELECT id FROM t WHERE k=null',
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
        for expr in ("k=s", "s=b", "k=b", "v<r", "c=s", "s=c", "k=n", "n=id", "k=missing",
                     "k=x.id", "k=k+", "k=", "k=(id)", "k=1+id", "k=t.alias", "k=id COLLATE NOCASE",
                     " AND ".join(["k=id"] * 65)):
            self.cli("SELECT k AS alias FROM t WHERE " + expr, error=True)
