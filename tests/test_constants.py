"""Type, spelling, truth and pagination for scalar SQL."""
from contextlib import closing
import itertools
import json
import math
import random
import sqlite3
import subprocess

from support import BINARY, DatabaseCase


def encoded(x):
    if isinstance(x, bytes):
        return {"hex": x.hex()}
    if isinstance(x, float) and math.isinf(x):
        return {"real": "Infinity" if x > 0 else "-Infinity"}
    return x


class ConstantTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY); INSERT INTO t VALUES(1),(2),(3),(4);")

    def compare(self, *queries):
        with closing(sqlite3.connect(self.file)) as db:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = [[encoded(x) for x in row]
                                for row in db.execute(sql)]
                    actual = [json.loads(row) for row in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    self.assertEqual([list(map(type, r)) for r in actual], [list(map(type, r)) for r in expected])

    def test_one_row(self):
        self.compare("SELECT 1, -2, +3, -9223372036854775808, 9223372036854775807",
                     "SELECT -(9223372036854775808), -009223372036854775808, -9223372036854775808.0",
                     "SELECT '  345e2' & 255, '  345e2' % 9, ~'1e2', '12e2' + 1, -'1e2'",
                     "SELECT true, false, null, 'a''b', x'ff00', X'', 0xdead, -0Xf, 0xFFFFFFFFFFFFFFFF",
                     "SELECT 1 + 2 * 3, (1 + 2) * 3, -7 / 3, -7 % 3, 1 / 0, 1 + NULL, 2 % 0.5",
                     "SELECT 9223372036854775807+1, -9223372036854775808/-1, -9223372036854775808%-1",
                     "SELECT -1.25, .5*3, 2.0/4, 1e2, 1e-5, -(-3), ~0, 1 | 2 & 4, 5 << -1, -10 >> 63",
                     "SELECT 'a' LIKE 'a%', 'a' NOT LIKE 'A%', NULL IS NULL, NULL IS NOT NULL, 0 NOTNULL",
                     "SELECT 'from' AS x WHERE true LIMIT 1", "SELECT 'x' WHERE 0", "SELECT 3 LIMIT 1 OFFSET 1",
                     "SELECT 1 LIMIT 0", "SELECT 1 LIMIT 0, 1", "SELECT 1 WHERE null")
        proc = subprocess.run([BINARY, self.file, "--stats", "SELECT 1"], text=True, capture_output=True, check=True)
        self.assertEqual(proc.stdout, "[1]\n")
        self.assertEqual(len(proc.stderr.splitlines()), 1)
        self.assertEqual(self.cli("SELECT ?+1 AS a, ? AS b WHERE ?", "5", "text:?", "1"), '[6,"?"]\n')

    def test_arithmetic_matrix(self):
        values = ["0", "-1", "1", "2", "-7", "1.0", "-1.5", "0.1", "NULL", "9223372036854775807",
                  "-9223372036854775808", "-9223372036854775807", "1e99", "1e309", "'0.0'", "'a'",
                  "'3foo'", "'  345e2'", "'0x10'", "'1.5'", "0x8000000000000000", "1e-309", "true", "false"]
        ops = ["+", "-", "*", "/", "%", "<", "=", ">=", "|", "&", "<<", ">>"]
        cases = [f"{a} {op} {b}" for a, b, op in itertools.product(values, values, ops)]
        rng = random.Random(73)
        for _ in range(500):
            cases.append(" ".join(rng.choice(items) for items in [values, ops, values, ops, values]))
        # Batch independent expressions to keep the full matrix in the fast test loop.
        self.compare(*("SELECT " + ", ".join(cases[i:i+48]) for i in range(0, len(cases), 48)))

    def test_truth(self):
        for expr in ("true", "false", "1", "0", "~1", "-1", "'0.0'", "'-1'", "'1.5'", "6.66", "null",
                     "'hamburger'", "null ISNULL", "1 IS NOT NULL", "1!=1", "1+2", "7 >> 1", "4%2", "1/0"):
            self.compare(f"SELECT 1 WHERE {expr}", f"SELECT count(*) FROM t WHERE {expr}")
        self.compare("SELECT id FROM t WHERE (id>1 OR FALSE) AND TRUE ORDER BY id",
                     "SELECT id FROM t WHERE 1!=1 OR id=3", "SELECT id FROM t WHERE id=1 AND 0",
                     "SELECT id FROM t WHERE id>1 AND 2*3 OR FALSE ORDER BY id")
        self.create("CREATE TABLE t(true INTEGER, false INTEGER); INSERT INTO t VALUES(0,1)")
        self.compare("SELECT true, false FROM t WHERE true=0")
        self.cli("SELECT true FROM t WHERE true", error=True)
        self.cli("SELECT true FROM t LIMIT true", error=True)

    def test_pagination(self):
        for expr in ("1+2+3", "(1+1)*2", "1 + '1'", "true+2", "false", "5-2-3", "('false'+2)", "'2'",
                     "2*2 - 1", "(1+'1')*(1+1)-(5/5)", "1+1 OFFSET 1+1", "1+1, 1"):
            self.compare("SELECT id FROM t ORDER BY id LIMIT " + expr)
        self.assertEqual(self.cli("SELECT id FROM t ORDER BY id LIMIT ?+1 OFFSET ?*2", "1", "1"), "[3]\n[4]\n")

    def test_column_arithmetic(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, x INTEGER, y REAL, name TEXT);"
                    "CREATE INDEX ix ON t(x)", 512,
                    [(-(2**63), 2, 3.25, "a"), (1, 0, 0.0, "b"), (2, None, None, "c"),
                     (3, 2, -2.0, "d"), (4, 2**63-1, 0.5, "e")])
        self.compare("SELECT id, x*0.3048 AS metres, y*2, x+1, x%2 FROM t ORDER BY id",
                     "SELECT (t.y + 100), t.id / -1 FROM t ORDER BY t.id DESC",
                     "SELECT y - 0.5, y / 0 FROM t ORDER BY name",
                     "SELECT id, x+1, x*2, x-1 FROM t INDEXED BY ix WHERE x=2 ORDER BY id",
                     "SELECT t.*, t.id + 1 FROM t WHERE x=2 ORDER BY id",
                     "SELECT a.id, b.y*3 AS triple FROM t a LEFT JOIN t b ON b.id=a.x ORDER BY a.id",
                     "SELECT id * -1 AS id, id FROM t ORDER BY t.id")
        self.assertEqual(self.cli("SELECT id-? AS previous FROM t WHERE x=? ORDER BY id DESC LIMIT ?", "1", "2", "1"),
                         "[2]\n")
        for sql in ("SELECT x+y FROM t", "SELECT *+1 FROM t", "SELECT x+1 FROM t ORDER BY 1",
                    "SELECT id*-1 AS id FROM t ORDER BY id", "SELECT y+1 AS k FROM t ORDER BY k",
                    "SELECT x+1 FROM t GROUP BY x", "SELECT DISTINCT x+1 FROM t",
                    "SELECT sum(y)*2 FROM t", "SELECT x+1*3 FROM t", "SELECT name+1 FROM t"):
            self.cli(sql, error=True)
        self.create("CREATE TABLE t(x INTEGER)", rows=[("no",)])
        self.assertIn("stored numbers", self.cli("SELECT x+1 FROM t", error=True))
        self.create("CREATE TABLE t(x REAL, id INTEGER PRIMARY KEY) WITHOUT ROWID", rows=[(3, 1), (None, 2)])
        self.compare("SELECT id+1,x/2 FROM t ORDER BY id", "SELECT id%2, x*10 FROM t ORDER BY x")

    def test_refusal(self):
        for sql in ("SELECT 1; SELECT 2", "SELECT 1AS x", "SELECT 1--2", "SELECT 1/*2", "SELECT 1 OR 0", "SELECT x'0'",
                    "SELECT x'gg'", "SELECT 0x", "SELECT -0x8000000000000000", "SELECT *", "SELECT ?+1", "SELECT 1/0 FROM missing",
                    "SELECT 1 WHERE missing", "SELECT id FROM t LIMIT NULL", "SELECT 1 LIMIT 0.5",
                    "SELECT 1 LIMIT 'abc'", "SELECT " + "("*100 + "0" + ")"*100):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)
