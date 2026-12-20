"""Number rows in window order, then sort and page the result."""
from contextlib import closing
import json
import sqlite3

from support import DatabaseCase


class WindowTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.create("""
            CREATE TABLE t(id INTEGER PRIMARY KEY, album, score REAL, title TEXT, alt TEXT COLLATE NOCASE);
            INSERT INTO t VALUES
              (-7, NULL, 2, 'é', 'A'), (3, 'B', 2, 'a', 'a'), (9, 'A', 3, 'c', NULL),
              (10, 'B', NULL, '', NULL), (13, NULL, NULL, 'd', NULL), (15, 'A', 3, 'b', NULL),
              (18, 'B', 4.5, 'f', NULL), (21, 'A', 1, 'g', NULL), (22, 1, 3, 'h', NULL),
              (23, 1.0, 4, 'j', NULL), (24, '1', 4, 'k', NULL), (26, x'31', 4, 'l', NULL);
            CREATE TABLE w(id INTEGER PRIMARY KEY) WITHOUT ROWID;
            CREATE TABLE names(row_number TEXT);
            INSERT INTO names VALUES ('x');
        """, 512)

    def compare(self, *queries):
        with closing(sqlite3.connect(self.file)) as db:
            for query in queries:
                with self.subTest(query=query):
                    expected = [list(row) for row in db.execute(query)]
                    actual = [json.loads(line) for line in self.cli(query).splitlines()]
                    self.assertEqual(actual, expected)
                    for row, ref in zip(actual, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, ref)))

    def test_window_and_output_order(self):
        # The pinned Turso window-row-number-order-by case uses VALUES (3),(1),(2).
        self.create("CREATE TABLE t(v); INSERT INTO t VALUES (3),(1),(2);")
        self.compare("SELECT v, row_number() OVER (ORDER BY v) FROM t ORDER BY v",
                     "SELECT row_number() OVER (ORDER BY v) AS n, v FROM t ORDER BY rowid",
                     "SELECT *, row_number() OVER (ORDER BY v DESC) FROM t ORDER BY 2 LIMIT 1 OFFSET 1")

    def test_hidden_keys_and_aliases(self):
        expr = "row_number() OVER (PARTITION BY album ORDER BY score DESC NULLS FIRST, id)"
        self.compare(f"SELECT title, {expr} AS n FROM t ORDER BY id DESC",
                     f"SELECT id, {expr} AS n, score FROM t WHERE id>3 ORDER BY n, id LIMIT 5 OFFSET 2",
                     f"SELECT id, {expr} AS id FROM t ORDER BY id DESC, t.id",
                     f"SELECT {expr} AS title, t.title FROM t ORDER BY title, t.title",
                     f"SELECT id, {expr} FROM t WHERE id< -7 ORDER BY 2",
                     f"SELECT {expr} FROM t LIMIT 4 OFFSET 2",
                     "SELECT x.oid, row_number() OVER (PARTITION BY x.album ORDER BY "
                     "x.score NULLS LAST, x._rowid_ DESC) AS num FROM t x ORDER BY num, x.id",
                     "SELECT row_number FROM names")

    def test_top_two(self):
        self.compare("SELECT title, n FROM (SELECT id, title, row_number() OVER "
                     "(PARTITION BY album ORDER BY score DESC, id) AS n FROM t) "
                     "WHERE n <= 2 ORDER BY id")

    def test_default_frame(self):
        self.compare(
            "SELECT id, count(*) OVER () AS n FROM t WHERE id>=9 ORDER BY id",
            "SELECT id, count(score) OVER (PARTITION BY album) AS n FROM t ORDER BY n,id",
            "SELECT id, count() OVER (ORDER BY score DESC NULLS FIRST) AS n FROM t ORDER BY id",
            "SELECT id, count(1) OVER (PARTITION BY album ORDER BY score) AS n FROM t ORDER BY n,id",
            "SELECT id, max(title) OVER (ORDER BY score NULLS LAST) AS m FROM t ORDER BY m,id",
            "SELECT id, min(oid) OVER (PARTITION BY album ORDER BY score DESC) FROM t ORDER BY id",
            "SELECT id, max(score) OVER (PARTITION BY album) AS best FROM t ORDER BY best,id",
            "SELECT id, sum(id) OVER (ORDER BY score DESC) FROM t ORDER BY score DESC,id LIMIT 1 OFFSET 1",
            "SELECT id, total(score) OVER (ORDER BY album,score) FROM t ORDER BY id",
            "SELECT id, avg(score) OVER (PARTITION BY album ORDER BY title) FROM t ORDER BY id",
            "SELECT id, min(score) OVER () FROM t WHERE score IS NULL ORDER BY id",
            "SELECT id, sum(score) OVER () AS s FROM t WHERE id>100 ORDER BY id",
            "SELECT title, high FROM (SELECT title, max(score) OVER (PARTITION BY album) AS high "
            "FROM t) WHERE high>3 ORDER BY title",
        )

    def test_peer_values_and_hidden_keys(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k, x, amount INTEGER);
            INSERT INTO t VALUES(1,1,1.0,2),(2,1.0,1,3),(3,1.0,'t',5),
            (4,2,2,NULL),(5,NULL,NULL,NULL),(6,NULL,NULL,NULL);""")
        self.compare("SELECT id, sum(amount) OVER (ORDER BY k) AS n FROM t ORDER BY id",
                     "SELECT id, max(x) OVER (PARTITION BY k) AS m FROM t ORDER BY m,id",
                     "SELECT id, min(x) OVER (ORDER BY k) FROM t ORDER BY id",
                     "SELECT id, sum(amount) OVER (ORDER BY k,id) AS n FROM t ORDER BY n,id",
                     "SELECT id, total(amount) OVER (PARTITION BY k) AS s FROM t ORDER BY id")

    def test_window_field_limit(self):
        # Fifteen stored slots, the materialized rowid and one result use
        # exactly 17 fields per row, even when most columns are skipped.
        columns = ",".join(f"v{i}" for i in range(15))
        fit = 1048576 // 17
        self.create(f"""CREATE TABLE t({columns});
            WITH RECURSIVE c(v) AS (VALUES(1) UNION ALL SELECT v+1 FROM c WHERE v<{fit+1})
            INSERT INTO t(v0) SELECT v FROM c;""")
        query = "SELECT max(v0) OVER () FROM t"
        self.compare(query + f" WHERE rowid <= {fit} ORDER BY rowid LIMIT 1")
        self.assertIn("sort row or field limit", self.cli(query + " LIMIT 1", error=True))

    def test_aggregate_bounds(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, a INTEGER, b BLOB);
            INSERT INTO t VALUES(1,9223372036854775807,zeroblob(1048576));
            INSERT INTO t VALUES(2,1,NULL);
            WITH RECURSIVE c(v) AS (VALUES(3) UNION ALL SELECT v+1 FROM c WHERE v<16)
            INSERT INTO t SELECT v,NULL,NULL FROM c;""")
        self.assertIn("overflow", self.cli("SELECT sum(a) OVER (ORDER BY id) FROM t", error=True))
        self.assertIn("payload limit", self.cli("SELECT max(b) OVER () FROM t LIMIT 1", error=True))
        self.compare("SELECT count(b) OVER () FROM t LIMIT 1")

    def test_frame_refusals(self):
        for expr in ["count(DISTINCT album) OVER ()", "min(DISTINCT album) OVER ()",
                     "sum(score) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING)",
                     "max(alt) OVER ()", "max(bad.id) OVER ()", "sum(title) OVER ()",
                     "max(id) OVER (),min(id) OVER ()", "count(*) OVER (PARTITION BY id, album)",
                     "group_concat(title) OVER ()", "count(*) OVER (ORDER BY score RANGE CURRENT ROW)"]:
            with self.subTest(expr=expr):
                self.cli(f"SELECT {expr} FROM t", error=True)

    def test_limits(self):
        self.create("""CREATE TABLE t(x);
            WITH RECURSIVE c(v) AS (VALUES(1) UNION ALL SELECT v+1 FROM c WHERE v<65537)
            INSERT INTO t SELECT v FROM c;""")
        query = "SELECT row_number() OVER (ORDER BY x DESC) FROM t"
        self.assertIn("sort row or field limit", self.cli(query + " LIMIT 1", error=True))
        self.compare(query + " WHERE rowid<=65536 ORDER BY rowid LIMIT 1", query + " LIMIT 0")

    def test_refusals(self):
        expr = "row_number() OVER (ORDER BY id)"
        for sql in ["row_number() FROM t", "row_number(1) OVER (ORDER BY id) FROM t",
                    "row_number() OVER () FROM t", "row_number() OVER (ORDER BY 1) FROM t",
                    "row_number() OVER (ORDER BY alt) FROM t",
                    "row_number() OVER (PARTITION BY alt ORDER BY id) FROM t",
                    "row_number() OVER (ORDER BY id ROWS CURRENT ROW) FROM t",
                    "row_number() OVER (ORDER BY bad.id) FROM t",
                    "row_number() OVER (ORDER BY id) FROM t a JOIN t b ON a.id=b.id",
                    f"{expr} AS n FROM t WHERE n>2", f"{expr} FROM w",
                    f"{expr}, {expr} FROM t", f"{expr}, count(*) FROM t",
                    f"{expr} FROM t GROUP BY album", f"DISTINCT {expr} FROM t",
                    "id AS k, row_number() OVER (ORDER BY k) FROM t"]:
            with self.subTest(sql=sql):
                self.cli("SELECT " + sql, error=True)
