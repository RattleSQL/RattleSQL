"""Two-table joins on closed snapshots."""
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

    def test_rejections(self):
        for sql in ("SELECT id FROM a JOIN b ON a.id=b.k",
                    "SELECT a.id FROM a a1 JOIN b ON a1.id=b.k",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k WHERE id=1",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k ORDER BY id",
                    "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k",
                    "SELECT a.id FROM a JOIN b ON a.id=b.name",
                    "SELECT a.id FROM a JOIN b ON a.id=a.id",
                    "SELECT a.id FROM a JOIN b ON a.id>b.k",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k AND b.id=1",
                    "SELECT a.id FROM a JOIN b USING(id)",
                    "SELECT a.id FROM a JOIN a ON a.id=a.id",
                    "SELECT x.k FROM b x JOIN b y ON x.k=y.k",
                    "SELECT * FROM a JOIN b ON a.id=b.id",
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
