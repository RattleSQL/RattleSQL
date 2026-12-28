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
    def test_any_type_name(self):
        for name in NAMES:
            rows = "".join(f"INSERT INTO t(v) VALUES ({v});" for v in VALUES)
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY, v {name}, w {name} NOT NULL DEFAULT 1);{rows}")
            with closing(sqlite3.connect(self.file)) as db:
                for sql in ("SELECT id, v, w FROM t ORDER BY id", "SELECT typeof(v), typeof(w) FROM t ORDER BY id",
                            "SELECT count(v), count(*) FROM t", "SELECT v FROM t WHERE v IS NULL",
                            "SELECT length(v) FROM t WHERE id = 6"):
                    with self.subTest(name=name, sql=sql):
                        expected = [[{"hex": v.hex()} if isinstance(v, bytes) else v for v in row] for row in db.execute(sql)]
                        found = [json.loads(line) for line in self.cli(sql).splitlines()]
                        self.assertEqual(found, expected)
                        # 3.0 and 3 are equal in Python, and different types in SQLite.
                        self.assertEqual([[type(v) for v in row] for row in found],
                                         [[type(v) for v in row] for row in expected])

    def test_only_plain_integer_names_the_rowid(self):
        for name, alias in (("INTEGER", True), ("integer", True), ("INT", False), ("INTEGER(4)", False), ("BIGINT", False)):
            with self.subTest(name=name):
                self.create(f"CREATE TABLE t(id {name} PRIMARY KEY, v TEXT); INSERT INTO t VALUES (50, 'x');")
                raw = json.loads(self.cli("--scan", "t"))
                self.assertEqual(raw, [50, None, "x"] if alias else [1, 50, "x"])
                self.assertEqual(json.loads(self.cli("SELECT id, v FROM t")), [50, "x"])
