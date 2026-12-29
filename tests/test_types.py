"""SQLite accepts any type name. Compare ordinary ones, and some that mislead."""
from contextlib import closing
import json
import sqlite3

from support import DatabaseCase

NAMES = """INTEGER INT BIGINT TINYINT SMALLINT INT8 MEDIUMINT BOOL BOOLEAN DATE DATETIME TIMESTAMP TIME UUID JSON
    STRING MONEY ENUM TEXT CLOB VARCHAR(255) CHARACTER(20) BLOB REAL DOUBLE FLOAT NUMERIC DECIMAL(10,2) POINT
    CHARINT BLOBTEXT XREAL""".split() + [
    "UNSIGNED BIG INT", "BIGINT UNSIGNED", "INTEGER(4)", "DOUBLE PRECISION", "FLOATING POINT", "VARYING CHARACTER(255)",
    "NATIVE CHARACTER(70)", "LONG VARCHAR", "TIMESTAMP WITH TIME ZONE", "DECIMAL(-5, +2)", '"my type"', "'odd'", "", "weiß"]
VALUES = ("7", "-300", "2.5", "3.0", "'7'", "'abc'", "'3.0'", "x'00ff'", "NULL", "9007199254740993", "''")


class TypeNameTests(DatabaseCase):
    def compare(self, *queries):
        with closing(sqlite3.connect(self.file)) as db:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = [[{"hex": v.hex()} if isinstance(v, bytes) else v for v in row] for row in db.execute(sql)]
                    found = [json.loads(line) for line in self.cli(sql).splitlines()]
                    self.assertEqual(found, expected)
                    # 3.0 and 3 are equal in Python, and different types in SQLite.
                    self.assertEqual([[type(v) for v in row] for row in found],
                                     [[type(v) for v in row] for row in expected])

    def test_any_type_name(self):
        for name in NAMES:
            rows = "".join(f"INSERT INTO t(v) VALUES ({v});" for v in VALUES)
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY, v {name}, w {name} NOT NULL DEFAULT 1);{rows}")
            with self.subTest(name=name):
                self.compare("SELECT id, v, w FROM t ORDER BY id", "SELECT typeof(v), typeof(w) FROM t ORDER BY id",
                             "SELECT count(v), count(*) FROM t", "SELECT v FROM t WHERE v IS NULL",
                             "SELECT length(v) FROM t WHERE id = 6")

    def test_django_foreign_keys(self):
        self.create("""
            CREATE TABLE a(id INTEGER PRIMARY KEY, label TEXT);
            CREATE TABLE b(id INTEGER PRIMARY KEY, a_id bigint REFERENCES a(id));
            CREATE TABLE c(id INTEGER PRIMARY KEY, b_id bigint REFERENCES b(id));
            CREATE TABLE d(id INTEGER PRIMARY KEY, c_id bigint REFERENCES c(id), kind INTEGER);
            CREATE INDEX fk ON b(a_id);
            INSERT INTO a VALUES(17, 'one'),(42, 'two');
            INSERT INTO b VALUES(5, '017'),(6, 17),(8, 42),(9, NULL);
            INSERT INTO c VALUES(101, 5),(102, 6),(103, 8);
            INSERT INTO d VALUES(1, 101, 7),(2, 102, 7),(3, 103, 8);
        """)
        self.compare("SELECT a.id,b.id FROM a INNER JOIN b ON (a.id=b.a_id) ORDER BY b.id",
                     "SELECT COUNT(*) FROM (SELECT DISTINCT a.id AS k, a.label AS name FROM a "
                     "INNER JOIN b ON (a.id=b.a_id) INNER JOIN c ON (b.id=c.b_id) "
                     "INNER JOIN d ON (c.id=d.c_id) WHERE d.kind=7) subquery")

        # Affinity cannot certify the stored type. Preserve the join's refusal.
        with closing(sqlite3.connect(self.file)) as db:
            db.executescript("INSERT INTO b VALUES(10, 'abc'),(11, 17.5);")
        error = self.cli("SELECT a.id,b.id FROM a INNER JOIN b ON (a.id=b.a_id) ORDER BY b.id", error=True)
        self.assertIn("stored integer keys", error)

    def test_integer_affinity(self):
        # INT takes precedence even in CHARINT and FLOATING POINT.
        for name in ("BIGINT", "INT", "CHARINT", "FLOATING POINT", "UNSIGNED BIG INT", "INTEGER(4)"):
            with self.subTest(name=name):
                rows = "".join(f"INSERT INTO t(v) VALUES ({v});" for v in VALUES)
                self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY, v {name}); CREATE INDEX ix ON t(v);{rows}")
                self.compare("SELECT id,v,typeof(v) FROM t WHERE v=7 ORDER BY id",
                             "SELECT id,v,typeof(v) FROM t WHERE v>2 ORDER BY id",
                             "SELECT id FROM t WHERE v IN (3,7) ORDER BY id")

    def test_only_plain_integer_names_the_rowid(self):
        for name, alias in (("INTEGER", True), ("integer", True), ('"INTEGER"', True), ("[integer]", True),
                            ("'INTEGER'", True), ("`integer`", True), ("INT", False), ("INTEGER(4)", False),
                            ("BIGINT", False), ("CHARINT", False), ('"BIGINT"', False), ("[int]", False)):
            for key in ("PRIMARY KEY", "PRIMARY KEY DESC", ", PRIMARY KEY(id DESC)"):
                with self.subTest(name=name, key=key):
                    self.create(f"CREATE TABLE t(v TEXT, id {name} {key}); INSERT INTO t VALUES ('x', 50);")
                    raw = json.loads(self.cli("--scan", "t"))
                    self.assertEqual(raw, [50, "x", None] if alias and key != "PRIMARY KEY DESC" else [1, "x", 50])
                    self.compare("SELECT id, v FROM t", "SELECT rowid, id FROM t WHERE id=50",
                                 "PRAGMA table_info(t)")
