"""Compare grouped and scalar aggregates with the SQLite file that produced the rows."""
import json
from contextlib import closing
import sqlite3

from support import DatabaseCase


class GroupTests(DatabaseCase):
    def compare(self, *statements):
        with closing(sqlite3.connect(self.file)) as db:
            for sql in statements:
                with self.subTest(sql=sql):
                    expected = [[{"hex": x.hex()} if isinstance(x, bytes) else x for x in row]
                                for row in db.execute(sql)]
                    actual = [json.loads(r) for r in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    for row, reference in zip(actual, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, reference)))

    def test_groups(self):
        rows = [(i, ["j", None, "é", "A", "B", "a"][i % 6], None if i%7 == 0 else i%31,
                 float(i % 8)) for i in range(-120, 300)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, n TEXT, v INTEGER, r REAL)", 512, rows)
        self.compare("SELECT n, count(*) AS items, sum(v) AS total FROM t GROUP BY n ORDER BY n",
                     "SELECT count(v), n, min(v), max(v), sum(v), count(1) FROM t GROUP BY n",
                     "SELECT n, sum(v) AS total FROM t GROUP BY n ORDER BY total DESC, n LIMIT 3 OFFSET 1",
                     "SELECT x.n, sum(x.id) FROM t AS x GROUP BY x.n ORDER BY x.n DESC LIMIT 3",
                     "SELECT v, n, count(*) AS c FROM t GROUP BY v,n ORDER BY c DESC, n, v LIMIT 25",
                     "SELECT v, n, count(1) FROM t GROUP BY 1,2 ORDER BY 2,1 DESC LIMIT 2,11",
                     "SELECT n FROM t GROUP BY n LIMIT 5", "SELECT count(*) FROM t GROUP BY n",
                     "SELECT count(*) FROM t WHERE v IS NULL GROUP BY n ORDER BY 1 DESC",
                     "SELECT n, count(id), count(v), sum(v) FROM t WHERE id>5 AND v>3 GROUP BY n",
                     "SELECT sum(v), count(*), min(r), max(n), min(id), max(id) FROM t",
                     "SELECT n, min(r), max(r) FROM t GROUP BY n ORDER BY n",
                     "SELECT count(v) FROM t WHERE id>0 LIMIT 1 OFFSET 1")
        self.assertTrue(self.cli("SELECT count(*) FROM t GROUP BY n ORDER BY 1 LIMIT ?", "1"))
        for bad in ("SELECT n, count(*) FROM t", "SELECT n, sum(v) FROM t GROUP BY v",
                    "SELECT sum(n) FROM t", "SELECT *, count(*) FROM t GROUP BY n",
                    "SELECT count(*) FROM t GROUP BY 1", "SELECT n FROM t GROUP BY 2",
                    "SELECT v, count(*) FROM t GROUP BY v HAVING count(*)>1",
                    "SELECT n, sum(v) FROM t GROUP BY n ORDER BY r", "SELECT sum(*) FROM t"):
            self.cli(bad, error=True)

    def test_group_empty(self):
        self.create("CREATE TABLE t(k, v INTEGER)", rows=[(None, None), (None, None), ("x", None)])
        self.compare("SELECT k,sum(v),count(v),count(*),min(v),max(v) FROM t GROUP BY k",
                     "SELECT sum(v),count(v),count(*),min(k),max(k) FROM t WHERE rowid>4",
                     "SELECT k,sum(v),count(*) FROM t WHERE rowid>4 GROUP BY k",
                     "SELECT sum(v) FROM t LIMIT 0", "SELECT count(*),sum(v) FROM t WHERE k=NULL")

    def test_storage_classes(self):
        self.create("CREATE TABLE t(k, v INTEGER)", rows=[(v, i) for i,v in enumerate(
            [None, -1, 1.0, 1, 1.25, 2**53, float(2**53), 2**53+1, "1", b"1", b"", "1", None])])
        self.compare("SELECT k, sum(v), count(k), count(1) FROM t GROUP BY k ORDER BY k",
                     "SELECT min(k), max(k), max(v) FROM t")
        self.create("CREATE TABLE t(n TEXT COLLATE NOCASE)", rows=[("a",), ("A",)])
        for sql in ("SELECT n, count(*) FROM t GROUP BY n", "SELECT max(n) FROM t"):
            self.cli(sql, error=True)

    def test_aggregate_ties(self):
        # Turso groupby/proper-sort-order. SQLite visits tied groups in reverse key order.
        self.create("CREATE TABLE t(k TEXT)", rows=[(n,) for n in "B CADDEEC"])
        self.compare("SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c DESC",
                     "SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c DESC LIMIT 2",
                     "SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c ASC",
                     "SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c DESC,k")

    def test_checked_sum(self):
        for pair in ((2**63 - 1, 1), (-(2**63), -1)):
            self.create("CREATE TABLE t(k INTEGER, v INTEGER)", rows=[(1, 9), (2, pair[0]), (2, pair[1])])
            query = "SELECT k,sum(v) FROM t GROUP BY k ORDER BY k"
            with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
                db.execute(query).fetchall()
            self.assertIn("overflow", self.cli(query, error=True))
            self.compare("SELECT sum(v) FROM t WHERE rowid=2")
        self.create("CREATE TABLE t(v INTEGER)", rows=[(2,), (0.5,)])
        self.assertIn("integer", self.cli("SELECT sum(v) FROM t", error=True))

    def test_group_primary_tree(self):
        self.create("CREATE TABLE t(v INTEGER, n TEXT, id INTEGER PRIMARY KEY DESC) WITHOUT ROWID",
                    rows=[(None, "a", 2), (30, "b", 7), (3, "b", 4), (-4, "a", 10)])
        self.compare("SELECT n,count(v),sum(v),min(id) FROM t WHERE id>2 GROUP BY n ORDER BY n",
                     "SELECT n, id, count(*) FROM t WHERE v IS NOT NULL GROUP BY 1,2 ORDER BY 2",
                     "SELECT sum(v) FROM t WHERE n='a'")
