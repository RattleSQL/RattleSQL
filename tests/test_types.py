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

    def test_django_get_next_previous_by(self):
        # Django 6.0.11 tests/lookup/tests.py, test_get_next_previous_by.
        # Three articles share a date. The last of the three has the
        # largest id but still has a successor ordered by publication time.
        dates = ["2005-07-" + day + " 00:00:00" for day in ("26", "27", "27", "28")]
        dates += ["2005-08-01 09:00:00", "2005-08-01 08:00:00", dates[1]]
        self.create("""CREATE TABLE t(id integer PRIMARY KEY AUTOINCREMENT, headline varchar(100) NOT NULL,
                     pub_date datetime NOT NULL, author_id bigint, slug varchar(50) UNIQUE)""",
                    rows=[(i, f"Article {i}", date, 1, str(i)) for i, date in enumerate(dates, 1)])
        prefix = "SELECT t.id,t.headline,t.pub_date,t.author_id,t.slug FROM t WHERE "
        with closing(sqlite3.connect(self.file)) as db:
            for op, order in ((">", "ASC"), ("<", "DESC")):
                tie = f"t.pub_date=? AND t.id{op}?"
                other = f"t.pub_date{op}?"
                page = f" ORDER BY t.pub_date {order},t.id {order} LIMIT 1"
                for i, date in enumerate(dates, 1):
                    for predicate, params in (
                        (tie, [date, i]), (other, [date]), ("?=t.pub_date", [date]),
                        (f"(({tie}) OR {other})", [date, i, date]),
                        (f"t.headline LIKE ? ESCAPE ? AND (({tie}) OR {other})", ["%6", "!", date, i, date]),
                    ):
                        sql = prefix + predicate + page
                        args = ["text:" + v if isinstance(v, str) else str(v) for v in params]
                        actual = [json.loads(row) for row in self.cli(sql, *args).splitlines()]
                        self.assertEqual(actual, [list(row) for row in db.execute(sql, params)], (i, sql))

    def test_numeric_affinity_text(self):
        # Turso core/vdbe/affinity.rs, test_apply_numeric_affinity_partial_numbers.
        # NUMERIC storage can hold numbers below the text range and BLOBs above it.
        inputs = ["123abc", "-53093015420544-15062897", "123.45xyz", "", "1e-", "0xFF", "雪"]
        values = [None, 20, 1.25, "001", b"0", *inputs]
        for name in ("DATETIME", "NUMERIC", "STRING"):
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,v {name}); CREATE INDEX ix ON t(v)", 512,
                        list(enumerate(values)))
            for text in inputs:
                for op in ("=", "<>", "<", "<=", ">", ">="):
                    predicate = f"v{op}'{text}'"
                    self.compare(f"SELECT id FROM t WHERE {predicate} ORDER BY id",
                                 f"SELECT id FROM t WHERE NOT ({predicate}) ORDER BY id")
            self.compare("SELECT id FROM t WHERE v>='123abc' AND v<'雪' ORDER BY id",
                         "SELECT id FROM (SELECT id,v FROM t) WHERE v<'123abc' ORDER BY id")
            self.cli("SELECT v FROM t INDEXED BY ix WHERE v<'123abc'", error=True)
            # Complete numbers require conversion. Include SQLite's vertical tab.
            for number in ("123", "123.45", "  -456  ", "\v12", "12\v", "1.e-3", ".5", "1e999"):
                self.cli("SELECT id FROM t WHERE v<?", "text:" + number, error=True)
        for name in ("DATETIME COLLATE NOCASE", "INTEGER", "REAL"):
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,v {name})")
            self.cli("SELECT id FROM t WHERE v='abc'", error=True)
            self.cli("SELECT id FROM t WHERE v<'abc'", error=True)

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
