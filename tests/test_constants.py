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

    def test_values(self):
        rows = "(2,'b',NULL),(1,'a',x'00ff'),(1,'a',x''),(3,'雪',0)"
        self.compare(f"VALUES {rows}", "VALUES (1,NULL,'x'),(-1,2.5,x'00ff')",
                     "VALUES (CASE WHEN 0 THEN 1 ELSE -3 END,7%3),(NULL,COALESCE(NULL,1))",
                     "SELECT column1 FROM (VALUES(123))", "SELECT * FROM (VALUES(1),(2)) LIMIT 1 OFFSET 1",
                     "SELECT v.column2,v.column1 FROM (VALUES (2,0.5),(1,7),(0,NULL)) v ORDER BY 2",
                     f"SELECT count(*) FROM (VALUES {rows})",
                     f"SELECT DISTINCT column2,column1 FROM (VALUES {rows}) ORDER BY 2",
                     f"WITH q AS (VALUES {rows}) SELECT column2,count(*) FROM q GROUP BY column2 ORDER BY 1",
                     f"WITH q AS (VALUES {rows}), r AS (SELECT column1 AS k FROM q WHERE column2='a') "
                     "SELECT count(*) FROM r WHERE k>0",
                     f"SELECT column3 FROM (VALUES {rows}) WHERE column1=1 ORDER BY column3",
                     "SELECT count(*) FROM (VALUES (NULL),(1),(1.0),('1'),(x'31')) WHERE column1=1",
                     "SELECT column1 FROM (VALUES (1),(2),(3),(4)) ORDER BY 1 DESC LIMIT 2 OFFSET 1",
                     "SELECT count(*) FROM (VALUES " + ",".join(f"({i})" for i in range(64)) + ")")
        proc = subprocess.run([BINARY, self.file, "--stats", "SELECT * FROM (VALUES (1),(2))"],
                              text=True, capture_output=True, check=True)
        self.assertEqual(proc.stdout, "[1]\n[2]\n")
        self.assertEqual(len(proc.stderr.splitlines()), 1)
        for sql in ("VALUES", "VALUES ()", "VALUES (1),(1,2)", "VALUES (1,2),(2)", "VALUES (1) LIMIT 1",
                    "VALUES (1) ORDER BY 1", "VALUES (1 AS k)", "VALUES (1); SELECT 2", "VALUES (1),",
                    "SELECT column2 FROM (VALUES (1))", "SELECT rowid FROM (VALUES (1))",
                    "WITH x AS (VALUES (1,2),(3)) SELECT * FROM x",
                    "VALUES ("+"1,"*64+"1)", "VALUES " + "(1),"*64+"(1)"):
            self.cli(sql, error=True)

    def test_values_join(self):
        rows = "(1,3),(2,1),(3,3),(4,99),(5,NULL)"
        for join in ("JOIN", "LEFT JOIN"):
            for on in ("t.id=q.column2", "t.id=q.column2 AND q.column1>1", "q.column2=t.id"):
                for where in ("", "WHERE t.id IS NULL", "WHERE t.id<>1", "WHERE q.column1>2"):
                    sql = f"SELECT q.column1,t.id FROM {{}} {join} t ON {on} {where} ORDER BY q.column1"
                    self.compare(sql.format(f"(VALUES {rows}) q"), f"WITH q AS (VALUES {rows}) " + sql.format("q"))
        self.compare("SELECT q.column1,t.id FROM (VALUES (1),(1),(2)) q JOIN t ON t.id=q.column1 ORDER BY 1",
                     "SELECT q.column1,t.id FROM t LEFT JOIN (VALUES (1),(1),(2)) q ON t.id=q.column1 ORDER BY 2",
                     "SELECT * FROM (VALUES (1),(2)) x JOIN (VALUES (2),(3)) y USING(column1)",
                     "SELECT * FROM (VALUES (1),(NULL)) x LEFT JOIN (VALUES (1),(2)) y ON x.column1=y.column1 ORDER BY 1",
                     "WITH x AS (VALUES (1),(2)) SELECT count(*) FROM x CROSS JOIN t")
        # An equality seek can discard duplicate probes, never duplicate inputs.
        for ids, expected, visits, decoded in (("(3),(3),(99),(NULL)", "[3]\n[3]\n[null]\n[null]\n", 1, 1),
                                               ("(NULL),(NULL)", "[null]\n[null]\n", 0, 0)):
            query = f"SELECT t.id FROM (VALUES {ids}) q LEFT JOIN t ON t.id=q.column1"
            proc = subprocess.run([BINARY, self.file, "--stats", query], text=True, capture_output=True, check=True)
            self.assertEqual(proc.stdout, expected)
            self.assertEqual(proc.stderr.splitlines()[1:],
                             [f"root=2 pages_visited={visits} records_decoded={decoded}"])
        self.cli("SELECT * FROM (VALUES (1),('1')) q JOIN t ON t.id=q.column1", error=True)

    def test_trailing_comments(self):
        self.compare("SELECT 1; -- ignored ? FROM t", "SELECT '-- quoted' -- trailing",
                     "SELECT -1.7976931348623157e308 - 1e308 -- overflow",
                     "SELECT 1.7976931348623157e308 + 1e308; -- overflow",
                     "SELECT id FROM t WHERE id>1 ORDER BY id LIMIT 2 -- page\n",
                     "SELECT count(*) FROM (SELECT * FROM t) -- ;\n  -- ?",
                     "VALUES ('--'),('/*'); -- ignored")
        for sql in ("SELECT 1 -- comment\nSELECT 2", "SELECT 1; -- comment\n; SELECT 2", "SELECT 1; ;",
                    "SELECT 1 -- line\n+ 2", "SELECT 1--2", "SELECT -- here\n1", "SELECT 1 /* block */",
                    "SELECT * FROM (SELECT id FROM t -- )\n)", "SELECT 'a -- b' junk -- c"):
            self.cli(sql, error=True)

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

    def test_conditional_expressions(self):
        self.compare("SELECT CASE WHEN 0 THEN 'zero' WHEN 1 THEN 'one' ELSE 'two' END",
                     "SELECT CASE 1 WHEN 0 THEN 'zero' WHEN 1 THEN 'one' END",
                     "SELECT CASE NULL WHEN NULL THEN 1 ELSE 2 END, CASE WHEN NULL THEN 1 END",
                     "SELECT CASE WHEN 1 THEN NULL WHEN 1 THEN 'wrong' ELSE 4 END",
                     "SELECT CASE WHEN '1x' THEN 1.0 WHEN 'true' THEN 2 ELSE 3 END",
                     "SELECT CASE WHEN 3 IS NOT NULL THEN CASE x'00' WHEN x'00' THEN x'ff' END END",
                     "SELECT CASE WHEN 'a' LIKE 'A' THEN 4 WHEN x'00'+1 THEN 0 END * 2",
                     "SELECT CASE WHEN 1 THEN 3 ELSE x'80'+1 END, CASE 1 WHEN 1 THEN 7 ELSE ~x'00' END",
                     "SELECT CASE 0 WHEN 1 THEN 3 ELSE 1+2*3 END + 1, 5 - CASE WHEN 1 THEN 2 END",
                     "SELECT coalesce(NULL,1/0,NULL,'',7), ifnull(NULL,x'00ff'), COALESCE(NULL,NULL)",
                     "SELECT coalesce(0,x'80'+1), ifnull(1,CASE WHEN x'01' THEN 0 END)",
                     "SELECT coalesce(NULL,CASE WHEN 1 THEN 2.0 END), IFNULL(-1,2) + 1",
                     "SELECT id FROM t WHERE CASE WHEN 1=1 THEN 1 ELSE 0 END ORDER BY id "
                     "LIMIT COALESCE(NULL,0+1) OFFSET ifnull(NULL,1)",
                     "SELECT 1 WHERE CASE WHEN 0 THEN 1 END",
                     "SELECT 4 WHERE IFNULL(NULL,3)>1")
        values = ("NULL", "0", "1", "1.0", "9007199254740993", "9007199254740992.0", "'1'", "x'31'")
        self.compare(*(f"SELECT CASE {x} WHEN {y} THEN 'match' ELSE 0 END, coalesce({x},{y})"
                       for x, y in itertools.product(values, repeat=2)))
        sql = "SELECT CASE ? WHEN ? THEN ? WHEN ? THEN ? ELSE ? END, coalesce(?, ?, ?), ?"
        self.assertEqual(self.cli(sql, "4", "4", "text:a", "0", "0", "99", "1", "2", "3", "4"), '["a",1,4]\n')

    def test_nested_conditional_matrix(self):
        rng = random.Random(25128)
        values = ["NULL", "0", "true", "false", "1.0", "-2", "-1.5", "1e3", "'3'", "'snow'",
                  "-9223372036854775808", "9223372036854775807", "'雪'", "'0.01xyz'"]

        def expression(depth):
            if not depth or not rng.randrange(6):
                return rng.choice(values)

            def arg():
                return expression(depth - 1)

            kind = rng.randrange(8)
            if kind == 0:
                return f"ifnull({arg()},{arg()})"
            if kind == 1:
                return "coalesce(" + ",".join(arg() for _ in range(rng.randrange(2, 5))) + ")"
            if kind == 2:
                return f"({arg()} IS NULL)"
            if kind <= 4:
                return f"({arg()} {rng.choice(['*', '+', '>', '=', '!='])} {arg()})"
            start = "CASE " + (arg() + " " if kind == 5 else "")
            arms = "".join(f"WHEN {arg()} THEN {arg()} " for _ in range(rng.choice([1, 2])))
            return start + arms + (f"ELSE {arg()} " if kind != 6 else "") + "END"

        self.compare(*("SELECT " + ", ".join(expression(3) for _ in range(36)) for _ in range(100)))

    def test_conditional_rejections(self):
        for expr in ("CASE END", "CASE 1 END", "CASE WHEN 1 THEN 1", "CASE WHEN 1 THEN 1 ELSE missing END",
                     "CASE WHEN 1 THEN 1 ELSE 2+ END", "CASE 1 WHEN 1 THEN 2 WHEN 0 END",
                     "CASE WHEN 0 THEN 1 ELSE x'80'+1 END", "CASE WHEN 1 THEN 1 ELSE ? END",
                     "coalesce()", "coalesce(1)", "ifnull(1)", "ifnull(1,2,3)", "coalesce(1,?)",
                     "coalesce(1,missing)", "coalesce(1,"*34 + "2" + ")"*34,
                     "CASE WHEN 0 THEN 1 ELSE "*34 + "2" + " END"*34,
                     "CASE " + "WHEN 1 THEN 1 "*65 + "END", "coalesce(" + "1,"*64 + "2)"):
            self.cli("SELECT " + expr, error=True)

    def test_postfix_not_null(self):
        self.compare("SELECT NULL NOT NULL, 0 NOT NULL, 'hi' NOT NULL, X'' NOT NULL",
                     "SELECT (1/0) NOT NULL, (1+2) NOT NULL, NULL NOTNULL",
                     "SELECT 1 IS NOT NULL, 'x' NOT GLOB '1'")
        self.cli("SELECT 1 NOT NULL NULL", error=True)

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

    def test_pattern_calls(self):
        self.compare("SELECT glob('a*','A'),like('a%','A'),glob('[雪-🐍]','雪')",
                     "SELECT glob(NULL,'s'),like('%',NULL),glob('x','x')+1",
                     "SELECT CASE WHEN 1 THEN 'ok' ELSE glob(7,'x') END,coalesce(1,like(1,2))")
        for expr in ("glob('a')", "glob('a','b','c')", "glob(7,'s')", "like('%',x'11')"):
            self.cli("SELECT " + expr, error=True)

    def test_like_escape(self):
        # Turso like.sqltest #249-263 and #341-381.
        self.compare("SELECT like('ÄX%','ä%','X'),like('ÄX%','Ä%','X')",
                     r"SELECT '' LIKE '' ESCAPE 0,'abc' LIKE 'abc\' ESCAPE '\',"
                     "'a%bc' LIKE 'a5%%' ESCAPE 5,'' LIKE '' ESCAPE NULL",
                     "SELECT CASE WHEN 1 THEN 3 ELSE 'abc' LIKE 'a%' ESCAPE '' END")
        self.assertEqual(self.cli("SELECT coalesce(1,like(?,?,?)),? LIKE ? ESCAPE ?",
                                  "text:%", "text:x", "text:!!", "text:_", "text:!!_", "text:!"), "[1,0]\n")
        for escape in ("10", "1.5", "''", "'AB'", "x'12'"):
            self.cli("SELECT '' LIKE '' ESCAPE " + escape, error=True)

    def test_integer_cast(self):
        values = ("NULL", "0", "true", "0.99", "-1.99", "1e99", "-1e99", "-9223372036854775808",
                  "'9223372036854775808'", "'-9223372036854775809'", "'+0x10'", "'0012.3'", "'1e4'",
                  "'-3.5e2'", "'\v+56'", "'12345678901234567890'", "'-0'", "'雪'", "''",
                  "x'2d34320031'", "x'3132ff33'", "x'ff31'", "x'0021'", "x'0b3132'", "x'20'")
        self.compare(*(f"SELECT CAST({x} AS integer), cast({x} AS INT)+1" for x in values))
        self.compare("SELECT count(*) FROM t WHERE cast('1' as integer)",
                     "SELECT count(*) FROM t WHERE cast('0' as integer)",
                     "SELECT cast(1+2 as int) * 2", "SELECT id FROM t LIMIT CAST('2.8' AS INTEGER)",
                     "SELECT 'a' GLOB '[a-z]', 'A' NOT GLOB 'a', 'snow' GLOB 's*?', NULL GLOB 'a'",
                     "SELECT CASE WHEN '雪' GLOB '[雪]' THEN 1 ELSE 2 END")
        for expr in ("CAST(1 AS REAL)", "CAST('1')", "CAST( AS INTEGER)", "CAST(1 AS INT, 1)", "1 GLOB 1"):
            self.cli("SELECT " + expr, error=True)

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
                     "SELECT sum(y)*2 FROM t", "SELECT sum(name)*2 FROM t",
                     "SELECT id * -1 AS id, id FROM t ORDER BY t.id")
        self.assertEqual(self.cli("SELECT id-? AS previous FROM t WHERE x=? ORDER BY id DESC LIMIT ?", "1", "2", "1"),
                         "[2]\n")
        self.compare("SELECT x+y FROM t ORDER BY id", "SELECT x+1 FROM t ORDER BY 1",
                     "SELECT id*-1 AS id FROM t ORDER BY id", "SELECT y+1 AS k FROM t ORDER BY k",
                     "SELECT DISTINCT x+1 FROM t ORDER BY 1",
                     "SELECT id FROM t ORDER BY y/-2 NULLS LAST,id",
                     "SELECT id, y*3.0 AS triple FROM t ORDER BY triple DESC,id LIMIT 2 OFFSET 1",
                     "SELECT a.id,b.y*2 AS v FROM t a LEFT JOIN t b ON b.id=a.x ORDER BY v,a.id",
                     "SELECT x+2 AS v FROM t UNION ALL SELECT y-2 FROM t ORDER BY v")
        for sql in ("SELECT x+y+1 FROM t", "SELECT *+1 FROM t",
                    "SELECT x+1 FROM t GROUP BY x", "SELECT x+1 FROM t GROUP BY x+2",
                    "SELECT x+1 FROM t ORDER BY x+1*3", "SELECT x FROM t ORDER BY name*2",
                    "SELECT x+1 FROM t ORDER BY x+'2'", "SELECT x FROM t ORDER BY other.x+1",
                    "SELECT x+1*3 FROM t", "SELECT name+1 FROM t"):
            self.cli(sql, error=True)
        self.create("CREATE TABLE t(x INTEGER)", rows=[("no",)])
        self.assertIn("stored numbers", self.cli("SELECT x+1 FROM t", error=True))
        self.create("CREATE TABLE t(x REAL, id INTEGER PRIMARY KEY) WITHOUT ROWID", rows=[(3, 1), (None, 2)])
        self.compare("SELECT id+1,x/2 FROM t ORDER BY id", "SELECT id%2, x*10 FROM t ORDER BY x")

    def test_numeric_sort_keys(self):
        rows = [(1, 5, 1), (-5, 2, 2), (None, 1.25, 3), (0, None, 4), (3, -1, 5),
                (2**63-1, -8, 6), (-2**63, 7.25, 7), (2, 0, 8)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(x INTEGER,r REAL,id INTEGER PRIMARY KEY)" + layout, rows=rows)
            for op in ("+", "-", "*", "/", "%", "&", "|", "<<", ">>"):
                self.compare(f"SELECT id,x {op} -1 AS a,r{op}2 FROM t ORDER BY a,3,id",
                             f"SELECT r{op}2,id FROM t ORDER BY (r{op}2),id",
                             f"SELECT 2{op}r,r{op}2,id FROM t ORDER BY 2{op}r,r{op}2,id",
                             f"SELECT 100{op}x,id FROM t ORDER BY 100{op}x DESC,id",
                             f"SELECT -2.5{op}x,id FROM t ORDER BY -2.5{op}x,id",
                             f"SELECT id FROM t ORDER BY x{op}2.0 DESC,id",
                             f"SELECT DISTINCT x{op}2,x{op}2.0 FROM t ORDER BY 1,2",
                             f"SELECT x{op}2,count(*) FROM t GROUP BY x{op}2 ORDER BY 1")
            self.compare("SELECT x/2 AS a,x/2.0,x/3,x*2,id FROM t ORDER BY x/2.0,a,3,4,id",
                         "SELECT x/2 AS bin,count(*) FROM t GROUP BY bin ORDER BY bin",
                         "SELECT r/2 AS bin,count(*) FROM t GROUP BY 1 ORDER BY 1",
                         "SELECT id,x%0 FROM t ORDER BY x%0,x+NULL,id",
                         "SELECT 2*x,count(*) FROM t GROUP BY 2*x ORDER BY 2*x",
                         "SELECT (0-x),id FROM t ORDER BY 0-x,id",
                         "SELECT NULL-x,id FROM t ORDER BY NULL-x,id",
                         "SELECT 2-x AS k,x-2,id FROM t ORDER BY k,2,id",
                         "SELECT id,id*-1 AS id FROM t ORDER BY t.id DESC")
        self.create("CREATE TABLE t(x INTEGER)", rows=[(1,), ("bad",)])
        for query in ("SELECT x FROM t ORDER BY x*2 LIMIT 1", "SELECT DISTINCT x+1 FROM t"):
            self.assertIn("stored numbers", self.cli(query, error=True))

    def test_numeric_pairs(self):
        # Both sides of a whole REAL may occupy integer slots. Swap
        # operand order and test the same keys before and after sorting.
        rows = [(0, 0, 0, 1), (1, -1, 2, 2), (2**63-1, 1, -2, 3),
                (-2**63, -1, 1.5, 4), (None, 3, None, 5), (-5, 2, 4, 6), (3, 0, 0, 7)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(x INTEGER,y INTEGER,r REAL,id INTEGER PRIMARY KEY)" + layout, rows=rows)
            for op in ("+", "-", "*", "/", "%", "&", "|", "<<", ">>"):
                self.compare(f"SELECT x{op}y,y{op}x,x{op}r,r{op}x,r{op}r,id{op}x,x{op}id FROM t ORDER BY id",
                             f"SELECT (x {op} r) AS v,r{op}x,x{op}y,id FROM t ORDER BY v,2,id",
                             f"SELECT id FROM t ORDER BY x{op}y,y{op}x DESC,id LIMIT 4 OFFSET 1",
                             f"SELECT DISTINCT x{op}r FROM t ORDER BY 1",
                             f"SELECT x{op}r,count(*) FROM t GROUP BY x{op}r ORDER BY 1")
            self.compare("SELECT x+y AS s,y-x AS d,r*y,id FROM t ORDER BY d,s,id",
                         "SELECT x+y AS y,x-y AS x,id FROM t ORDER BY t.x-t.y,id",
                         "SELECT x/y,r/y,x%r,mod(x,r),id FROM t ORDER BY mod(x,r),x%r,id",
                         "SELECT q.x+q.r AS total,q.id FROM (SELECT id,r,x FROM t) q ORDER BY total,q.id")
        self.cli("SELECT x+rowid FROM t", error=True)

    def test_numeric_predicates(self):
        # Include a zero divisor, a stored integer with REAL affinity,
        # overflow to REAL and both values of an unknown truth test.
        rows = [(0, 0, 0, 1), (1, -1, 2, 2), (2**63-1, 1, -2, 3),
                (-2**63, -1, 1.5, 4), (None, 3, None, 5), (-5, 2, 4, 6), (3, 0, 0, 7)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(x INTEGER,y INTEGER,r REAL,id INTEGER PRIMARY KEY)" + layout, rows=rows)
            for op in ("+", "-", "*", "/", "%", "&", "|", "<<", ">>"):
                self.compare(f"SELECT id FROM t WHERE x{op}y>0 ORDER BY id",
                             f"SELECT id FROM t WHERE (x{op}r) BETWEEN -1 AND 2 ORDER BY id",
                             f"SELECT id FROM t WHERE NOT r{op}2 OR (2{op}r AND x IS NULL) ORDER BY id",
                             f"SELECT id FROM t WHERE (x{op}y IS NULL OR id<3) AND id>1 ORDER BY id",
                             f"SELECT count(*) FILTER (WHERE y{op}x),count(*) FILTER (WHERE NOT y{op}x),"
                             f"count(*) FILTER (WHERE y{op}x IS NULL) FROM t")
            self.compare("SELECT id FROM t WHERE x/y IS NULL ORDER BY id",
                         "SELECT id FROM t WHERE NULL - y IS NULL ORDER BY id",
                         "SELECT id FROM t WHERE id*2 IN (2,6,10) ORDER BY id",
                         "SELECT id FROM t WHERE (id%2)=1 AND NOT (x/2=0 OR x-y<0) ORDER BY id",
                         "SELECT y,count(*) FILTER (WHERE r/x>0) FROM t GROUP BY y ORDER BY y")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,r REAL,s TEXT);"
                    "CREATE INDEX ix ON t(k);", rows=[(1, 1, 5, 'a'), (2, 1, 3, 'b'), (3, 2, None, 'c')])
        self.compare("SELECT a.id,b.id FROM t a LEFT JOIN t b ON a.k=b.id AND b.r-a.r<1 ORDER BY a.id",
                     "SELECT a.id,b.id FROM t a LEFT JOIN t b ON a.k=b.id WHERE a.id+b.r>5 ORDER BY a.id")
        for hint in ("NOT INDEXED", "INDEXED BY ix"):
            source = f" FROM t {hint} WHERE k=1"
            self.compare("SELECT count(*) FILTER (WHERE rowid-k),count(*) FILTER (WHERE k-rowid<=0)" + source,
                         "SELECT rowid" + source + " AND k-rowid < 0 ORDER BY rowid",
                         "SELECT id" + source + " AND r/2>1.5 ORDER BY id",
                         "SELECT id" + source + " AND id%2=1 ORDER BY id")
        for expr in ("x + k", "k+s", "k+1+1", "k+1=s", "t.k+other.k", "k+'2'", "k*2<id"):
            self.cli("SELECT id FROM t WHERE " + expr + " LIMIT 0", error=True)
        self.create("CREATE TABLE t(x INTEGER,y REAL)", rows=[("bad", 2)])
        for expr in ("x+y>1", "2-x", "y/x IS NULL"):
            self.assertIn("stored numbers", self.cli("SELECT count(*) FROM t WHERE " + expr, error=True))

    def test_pair_inputs(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,y INTEGER,x REAL,s TEXT);
                       INSERT INTO t VALUES(1,3,5,'a'),(2,3,-1.5,'b'),(3,4,2,'c'),(4,NULL,2,'d');
                       CREATE INDEX ix ON t(y);""")
        for access in ("INDEXED BY ix", "NOT INDEXED"):
            self.compare(f"SELECT rowid-y,y-id,id*id FROM t {access} WHERE y=3 ORDER BY id",
                         f"SELECT y-x,id+x,y/x FROM t {access} WHERE y=3 ORDER BY id",
                         f"SELECT id,x-y AS d FROM t {access} WHERE y=3 ORDER BY d,id")
        self.compare("SELECT a.id,b.id,a.x+b.y,b.rowid-a.y FROM t a LEFT JOIN t b ON b.id=a.y ORDER BY a.id",
                     "SELECT a.id,b.id,a.x+b.y AS s FROM t a LEFT JOIN t b ON b.id=a.y ORDER BY s,a.id",
                     "SELECT id,x+y,row_number() OVER (ORDER BY id) FROM t ORDER BY id")
        for sql in ("SELECT x+s FROM t", "SELECT s+x FROM t", "SELECT x+u.y FROM t",
                    "SELECT x+y FROM t WHERE x+y+1>2", "SELECT x+rowid FROM t a JOIN t b ON a.id=b.id",
                    "SELECT a.x+y FROM t a JOIN t b ON a.id=b.id", "SELECT x AS a,a+y FROM t",
                    "SELECT x+y AS k FROM t ORDER BY x+y+1", "SELECT x+y*z FROM t"):
            self.cli(sql + " LIMIT 0", error=True)
        self.create("CREATE TABLE t(x INTEGER,y REAL)", rows=[(1, "bad"), (b"2", 1)])
        for query in ("SELECT x+y FROM t", "SELECT y+x FROM t", "SELECT x FROM t ORDER BY x+y"):
            self.assertIn("stored numbers", self.cli(query, error=True))

    def test_refusal(self):
        for sql in ("SELECT 1; SELECT 2", "SELECT 1AS x", "SELECT 1--2", "SELECT 1/*2", "SELECT 1 OR 0", "SELECT x'0'",
                    "SELECT x'gg'", "SELECT 0x", "SELECT -0x8000000000000000", "SELECT *", "SELECT ?+1", "SELECT 1/0 FROM missing",
                    "SELECT 1 WHERE missing", "SELECT id FROM t LIMIT NULL", "SELECT 1 LIMIT 0.5",
                    "SELECT 1 LIMIT 'abc'", "SELECT " + "("*100 + "0" + ")"*100):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)
