"""Joins and subqueries on closed snapshots."""
from contextlib import closing
import json
import sqlite3
import subprocess

from support import BINARY, DatabaseCase


class JoinTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, title TEXT, num REAL);
                       CREATE TABLE b(name TEXT, k INTEGER, id INTEGER PRIMARY KEY);
                       INSERT INTO a VALUES(-9223372036854775808, 'min', 1.0), (1, 'α', 2.0),
                           (5, 'b', 3.5), (6, 'orphan', NULL), (9223372036854775807, 'max', 0);
                       INSERT INTO b VALUES ('min', -9223372036854775808, 1), ('one', 1, 5),
                           ('two', 1, 2), ('three', 5, 7), ('absent', 0, 9),
                           ('nil', NULL, 10), ('max', 9223372036854775807, 11);""", 512)

    def compare(self, *queries):
        with closing(sqlite3.connect(self.file)) as db:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = [list(row) for row in db.execute(sql)]
                    rows = [json.loads(line) for line in self.cli(sql).splitlines()]
                    self.assertEqual(rows, expected)
                    for row, reference in zip(rows, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, reference)))

    def test_lookup_and_group(self):
        self.compare("SELECT title,name FROM a JOIN b ON a.id=b.k ORDER BY b.id",
                     "SELECT y.name, x.num FROM b y INNER JOIN a x ON y.k=x.id ORDER BY x.id, y.id",
                     "SELECT b.id, a.id, b.k FROM b JOIN a ON a.id=b.k ORDER BY b.id LIMIT 2 OFFSET 1",
                     "SELECT x.title,y.name FROM a AS x JOIN b AS y ON y.k=x.id WHERE x.id=1 ORDER BY y.name",
                     "SELECT b.name FROM a JOIN b ON a.id=b.k WHERE a.id=99",
                     "SELECT count(*) FROM a JOIN b ON b.k=a.id",
                     "SELECT count(1) FROM b JOIN a ON a.id=b.k WHERE k>=1 AND b.name LIKE 't%'",
                     "SELECT a.id, title, count(*) AS n FROM a JOIN b ON b.k=a.id GROUP BY a.id,title "
                     "ORDER BY n DESC, a.id LIMIT 4",
                     "SELECT a.id, sum(b.id), max(b.name) FROM a JOIN b ON a.id=b.k GROUP BY a.id ORDER BY a.id",
                     "SELECT count(*) FROM a JOIN b ON a.id=b.id WHERE b.id IS NULL",
                     "SELECT a.id, b.id FROM a JOIN b ON a.id=b.id ORDER BY a.id",
                     "SELECT x.id, y.title FROM a x JOIN a y ON x.id=y.id ORDER BY x.id",
                     "SELECT a.id FROM a JOIN b ON a.id=b.k LIMIT 0")
        sql = "SELECT y.name FROM b y JOIN a x ON x.id=y.k WHERE x.id=? ORDER BY y.id LIMIT ?"
        self.assertEqual(self.cli(sql, "1", "1"), '["two"]\n')
        run = subprocess.run([BINARY, self.file, "--stats", sql, "1", "1"],
                             capture_output=True, text=True, check=True)
        schema, left, right = run.stderr.splitlines()
        for root, stats in zip((1, 3, 2), (schema, left, right)):
            self.assertTrue(stats.startswith(f"root={root} "))
        self.assertIn("records_decoded=1", right)

    def test_left_join(self):
        self.compare("SELECT * FROM a LEFT JOIN b ON a.id=b.k ORDER BY 1,6",
                     "SELECT b.*, a.title FROM a JOIN b ON a.id=b.k ORDER BY 3",
                     "SELECT a.*, b.* FROM a LEFT JOIN b ON a.id=b.k ORDER BY a.id, b.id",
                     "SELECT DISTINCT a.id, title FROM a LEFT JOIN b ON a.id=b.k ORDER BY 1",
                     "SELECT DISTINCT b.name FROM a LEFT JOIN b ON a.id=b.k ORDER BY 1 DESC LIMIT 3",
                     "SELECT a.id, count(DISTINCT b.k) FROM a LEFT JOIN b ON a.id=b.k GROUP BY 1 ORDER BY 1",
                     "SELECT a.id,b.id,name FROM a LEFT JOIN b ON a.id=b.k ORDER BY a.id,b.id",
                     "SELECT name,num FROM b LEFT OUTER JOIN a ON a.id=b.k ORDER BY b.id DESC",
                     "SELECT a.id, count(*), count(b.id), sum(b.id) FROM a LEFT JOIN b ON b.k=a.id "
                     "GROUP BY a.id ORDER BY a.id",
                     "SELECT b.id,a.title FROM b LEFT JOIN a ON a.id=b.k WHERE a.id IS NULL ORDER BY b.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k WHERE b.k IS NULL ORDER BY a.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k WHERE b.name IS NOT NULL ORDER BY a.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k WHERE b.id=7 OR a.id=6 ORDER BY a.id",
                     "SELECT a.id,b.name FROM a LEFT JOIN b ON a.id=b.k WHERE a.id>=1 ORDER BY b.id DESC LIMIT 3 OFFSET 1",
                     "SELECT b.id, a.num FROM b LEFT JOIN a ON b.k=a.id WHERE a.id=1 ORDER BY b.id",
                     "SELECT a.id, b.name FROM a LEFT JOIN b ON a.id=b.id ORDER BY a.id DESC LIMIT 4",
                     "SELECT x.id, y.id FROM b x LEFT JOIN b y ON y.id=x.k ORDER BY x.id",
                     "SELECT count(1) FROM a LEFT JOIN b ON a.id=b.k",
                     "SELECT count(*) FROM b LEFT JOIN a ON a.id=b.k WHERE a.id IS NULL",
                     "SELECT a.title FROM a LEFT JOIN b ON a.id=b.k LIMIT 0",
                     "SELECT a.rowid,b._rowid_ FROM a LEFT JOIN b ON b.oid=a.rowid ORDER BY a.rowid")
        # A right-hand WHERE test must not create an unmatched row by
        # removing a real match before evaluating ON.
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY);
                       CREATE TABLE b(k INTEGER, rowid TEXT);
                       INSERT INTO a VALUES(1),(2),(3);
                       INSERT INTO b VALUES (1, 'a'),(2, NULL);""")
        self.compare("SELECT a.id,b.rowid FROM a LEFT JOIN b ON b.k=a.id WHERE b.rowid IS NULL ORDER BY a.id",
                     "SELECT a.id,b.rowid FROM a LEFT JOIN b ON b.k=a.id WHERE b.rowid LIKE 'a%' ORDER BY a.id")
        self.cli("SELECT b.oid FROM a LEFT JOIN b ON b.k=a.id", error=True)

    def test_empty_and_invalid_references(self):
        self.create("CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER); INSERT INTO a VALUES (1)")
        self.compare("SELECT a.id,b.k FROM a LEFT JOIN b ON a.id=b.k",
                     "SELECT a.id,b.k FROM b LEFT JOIN a ON a.id=b.k")
        self.create("CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);"
                    "INSERT INTO a VALUES (1); INSERT INTO b VALUES(1.5)")
        for sql in ("SELECT a.id FROM a LEFT JOIN b ON b.k=a.id", "SELECT a.id FROM b LEFT JOIN a ON b.k=a.id"):
            self.assertIn("integer", self.cli(sql, error=True))

    def test_integer_membership(self):
        self.compare("SELECT a.id FROM a WHERE a.id IN (SELECT b.k FROM b) ORDER BY a.id",
                     "SELECT title FROM a WHERE id NOT IN (SELECT k FROM b) ORDER BY id",
                     "SELECT title FROM a WHERE id NOT IN (SELECT k FROM b WHERE k IS NOT NULL) ORDER BY id",
                     "SELECT title FROM a WHERE id IN (SELECT k FROM b WHERE id=10) ORDER BY id",
                     "SELECT id FROM b WHERE k NOT IN (SELECT id FROM a WHERE id IS NULL) ORDER BY id",
                     "SELECT b.k,b.name FROM b WHERE b.k IN (SELECT id FROM a WHERE id>=1) ORDER BY b.id DESC",
                     "SELECT count(*) FROM b WHERE k NOT IN (SELECT id FROM a)",
                     "SELECT count(*) FROM b WHERE k IN (SELECT id FROM a WHERE title LIKE 'a%')",
                     "SELECT DISTINCT k FROM b WHERE k IN (SELECT id FROM a) ORDER BY 1 DESC",
                     "SELECT k,count(*) FROM b WHERE k IN (SELECT id FROM a) GROUP BY k ORDER BY k",
                     "SELECT name FROM b WHERE k IN (SELECT id FROM b) ORDER BY id DESC LIMIT 2 OFFSET 1",
                     "SELECT b.id FROM b WHERE rowid IN (SELECT rowid FROM a) ORDER BY b.id",
                     "SELECT id FROM a WHERE id IN (SELECT k FROM b) LIMIT 0")
        sql = "SELECT id FROM a WHERE id IN (SELECT k FROM b WHERE id>?) ORDER BY id LIMIT ? OFFSET ?"
        self.assertEqual(self.cli(sql, "1", "1", "1"), "[5]\n")
        run = subprocess.run([BINARY, self.file, "--stats", sql, "1", "1", "1"], text=True,
                             capture_output=True, check=True)
        self.assertEqual([line.split()[0] for line in run.stderr.splitlines()], ["root=1", "root=3", "root=2"])
        for bad in ("SELECT id FROM a WHERE id IN (SELECT title FROM a)",
                    "SELECT id FROM a WHERE title IN (SELECT k FROM b)",
                    "SELECT id FROM a WHERE id IN (SELECT k,id FROM b)",
                    "SELECT id FROM a WHERE id IN (SELECT k FROM b WHERE k=a.id)",
                    "SELECT id FROM a WHERE id IN (SELECT a.id FROM b)",
                    "SELECT id FROM a WHERE id IN (SELECT k FROM b LIMIT 1)",
                    "SELECT id FROM a WHERE id IN (SELECT k FROM b) OR id=1"):
            self.cli(bad, error=True)

    def test_membership_limits(self):
        self.create("CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);"
                    "INSERT INTO a VALUES(1); INSERT INTO b VALUES(1.25)")
        sql = "SELECT id FROM a WHERE id IN (SELECT k FROM b)"
        self.assertIn("integer", self.cli(sql, error=True))
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);
                       INSERT INTO a VALUES(1);
                       WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<=65536)
                       INSERT INTO b SELECT i FROM n;""")
        self.assertIn("limit", self.cli(sql, error=True))
        self.compare(sql + " LIMIT 0")

    def test_derived_projection_and_count(self):
        for inner, outer in [
            ("SELECT * FROM a ORDER BY id DESC LIMIT 2", "q.num, q.title AS n, id, q.num"),
            ("SELECT a.id AS n, a.title, num*1.5 AS scale FROM a ORDER BY id", "q.*"),
            ("SELECT title FROM a WHERE id=0", "title"),
            ("SELECT name AS [from)], k FROM b WHERE k IS NULL", "q.[from)], q.k"),
            ("SELECT title, id FROM a WHERE title IN ('(?)','b')", "title, q.id"),
            ("SELECT id FROM a WHERE id IN (SELECT k FROM b)", "count(1)"),
            ("SELECT DISTINCT k FROM b", "count(*) AS total"),
            ("SELECT name FROM b WHERE id=0", "count(*)"),
            ("SELECT count(*) FROM a", "count(1)"),
            ("SELECT k,count(*) AS n FROM b GROUP BY k ORDER BY n,k", "q.n, k"),
            ("SELECT a.title,b.name FROM a LEFT JOIN b ON a.id=b.k ORDER BY a.id,b.id", "*"),
            ("SELECT 1 AS x, 'text' AS y, NULL AS z", "q.z, q.y, q.x"),
        ]:
            self.compare(f"SELECT {outer} FROM ({inner}) AS q", f"WITH q AS ({inner}) SELECT {outer} FROM q")
        self.compare("SELECT id FROM (SELECT * FROM a WHERE num IS NULL)",
                     "WITH s AS (SELECT rowid FROM a) SELECT q.rowid FROM s q")
        sql = "WITH owners AS (SELECT k FROM b WHERE id>? ORDER BY id LIMIT ?) SELECT count(*) FROM owners"
        self.assertEqual(self.cli(sql, "1", "2"), "[2]\n")
        self.cli(sql, "1", error=True)
        self.cli(sql, "1", "2", "3", error=True)

    def test_derived_rejections(self):
        for sql in ("SELECT * FROM (SELECT id FROM a;)",
                    "SELECT * FROM (SELECT title FROM a) q WHERE q.title='b'",
                    "SELECT * FROM (SELECT id FROM a) ORDER BY id",
                    "SELECT q.id FROM (SELECT id FROM a)",
                    "SELECT q.title FROM (SELECT id FROM a) q",
                    "SELECT a.id FROM (SELECT id FROM a) q",
                    "SELECT rowid FROM (SELECT * FROM a)",
                    "SELECT * FROM (SELECT id, ID FROM a)",
                    "SELECT count(*), id FROM (SELECT id FROM a)",
                    "SELECT * FROM (SELECT * FROM (SELECT * FROM a))",
                    "WITH q AS (SELECT id FROM a) SELECT * FROM b",
                    "WITH q AS (SELECT id FROM a) SELECT q.id FROM q AS t",
                    "WITH a AS (SELECT id FROM a) SELECT * FROM a",
                    "WITH q AS (SELECT id FROM q) SELECT * FROM q",
                    "WITH q AS (SELECT id FROM a), s AS (SELECT * FROM q) SELECT * FROM s"):
            self.cli(sql, error=True)

    def test_rejections(self):
        for sql in ("SELECT id FROM a JOIN b ON a.id=b.k",
                    "SELECT a.id FROM a a1 JOIN b ON a1.id=b.k",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k WHERE id=1",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k ORDER BY id",
                    "SELECT a.id FROM a RIGHT JOIN b ON a.id=b.k",
                    "SELECT a.id FROM a FULL OUTER JOIN b ON a.id=b.k",
                    "SELECT rowid FROM a LEFT JOIN b ON a.id=b.k",
                    "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k AND b.id=1",
                    "SELECT a.id FROM a JOIN b ON a.id=b.name",
                    "SELECT a.id FROM a JOIN b ON a.id=a.id",
                    "SELECT a.id FROM a JOIN b ON a.id>b.k",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k AND b.id=1",
                    "SELECT a.id FROM a JOIN b USING(id)",
                    "SELECT a.id FROM a JOIN a ON a.id=a.id",
                    "SELECT x.k FROM b x JOIN b y ON x.k=y.k",
                    "SELECT z.* FROM a JOIN b ON a.id=b.id",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k JOIN a x ON x.id=b.id"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_projection_skips_unneeded_overflow(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, pad BLOB);
                       CREATE TABLE b(k INTEGER, pad BLOB);
                       INSERT INTO a VALUES(1, zeroblob(100000));
                       INSERT INTO b VALUES(1, zeroblob(100000))""", 512)
        run = subprocess.run([BINARY, self.file, "--stats", "SELECT a.id FROM b JOIN a ON a.id=b.k"],
                             text=True, capture_output=True, check=True)
        self.assertEqual(run.stdout, "[1]\n")
        for stats in run.stderr.splitlines()[1:]:
            self.assertIn("pages_visited=1 ", stats)
