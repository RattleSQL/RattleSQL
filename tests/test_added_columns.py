"""SQLite leaves old records short when it appends nullable columns."""
import json
import sqlite3
from contextlib import closing

from support import DatabaseCase


class AddedColumns(DatabaseCase):
    def test_mixed_width(self):
        self.create("""
            CREATE TABLE t(id INTEGER PRIMARY KEY, title TEXT NOT NULL, artist INTEGER);
            INSERT INTO t VALUES(1,'first',1),(4,'second',1);
            ALTER TABLE t ADD COLUMN score INTEGER;
            UPDATE t SET score=8 WHERE id=4;
            ALTER TABLE t ADD COLUMN note TEXT;
            INSERT INTO t VALUES(5,'third',2,3,'new');
            CREATE INDEX by_artist ON t(artist);
            CREATE TABLE names(k INTEGER PRIMARY KEY, name TEXT);
            INSERT INTO names VALUES(1,'one'),(2,'two');
        """)
        queries = (
            "SELECT title FROM t ORDER BY id",
            "SELECT * FROM t ORDER BY id",
            "SELECT id,score FROM t WHERE artist=1 ORDER BY id",
            "SELECT id,score FROM t INDEXED BY by_artist WHERE artist IN (1,2) ORDER BY artist,id",
            "SELECT id FROM t WHERE score IS NULL ORDER BY id",
            "SELECT id,score FROM t ORDER BY score DESC LIMIT 2",
            "SELECT id FROM t ORDER BY length(note),id",
            "SELECT count(score),sum(score),count(note) FROM t",
            "SELECT score,count(*) FROM t GROUP BY score ORDER BY score",
            "SELECT t.id,t.note,n.name FROM t JOIN names n ON t.artist=n.k ORDER BY t.id",
            "SELECT id FROM t WHERE score IN (SELECT score FROM t) ORDER BY id",
        )
        self.compare_queries(queries)

    def compare_queries(self, queries):
        with closing(sqlite3.connect(self.file.as_uri() + "?mode=ro", uri=True)) as ref:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = ref.execute(sql).fetchall()
                    actual = [tuple(json.loads(row)) for row in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    self.assertEqual([list(map(type, r)) for r in actual], [list(map(type, r)) for r in expected])

    def test_explicit_null_defaults(self):
        for default in ("NULL", "(null)", "( ( NuLl ) )"):
            with self.subTest(default=default):
                self.create(f"""
                    CREATE TABLE t(id INTEGER PRIMARY KEY, title TEXT DEFAULT NULL);
                    INSERT INTO t VALUES(1,'original'),(2,'edited');
                    ALTER TABLE t ADD COLUMN score INTEGER CONSTRAINT initial DEFAULT {default};
                    UPDATE t SET score=8 WHERE id=2;
                    INSERT INTO t(id) VALUES(3);
                    ALTER TABLE t ADD COLUMN note TEXT DEFAULT {default} COLLATE BINARY;
                    UPDATE t SET note='NULL' WHERE id=3;
                    INSERT INTO t VALUES(4,'new',0,'');
                    CREATE INDEX ix ON t(score);
                """)
                self.compare_queries((
                    "SELECT * FROM t ORDER BY id",
                    "SELECT id,score,note FROM t WHERE score IS NULL ORDER BY id",
                    "SELECT id,score FROM t INDEXED BY ix WHERE score IS NULL ORDER BY id",
                    "SELECT id FROM t WHERE note='NULL' ORDER BY id",
                    "SELECT id FROM t WHERE note IS NULL ORDER BY id",
                    "SELECT score,count(*),count(note) FROM t GROUP BY score ORDER BY score",
                ))

    def test_default_not_silently_null(self):
        for value in ("7", "5.0", "'NULL'", '"NULL"', "('NULL')", "X'00'"):
            with self.subTest(value=value):
                self.create(f"""CREATE TABLE t(a); INSERT INTO t VALUES(1);
                    ALTER TABLE t ADD COLUMN b DEFAULT {value};""")
                self.cli("SELECT b FROM t", error=True)
                self.cli("SELECT a FROM t", error=True)

    def test_non_ascii_space_is_part_of_a_default_name(self):
        for prefix in ("\u00a0", "\u2003"):
            with self.subTest(prefix=prefix):
                self.create(f"""CREATE TABLE t(a); INSERT INTO t VALUES(1);
                    ALTER TABLE t ADD COLUMN b DEFAULT {prefix}NULL;""")
                with closing(sqlite3.connect(self.file.as_uri() + "?mode=ro", uri=True)) as db:
                    self.assertEqual(db.execute("SELECT b FROM t").fetchone(), (prefix + "NULL",))
                self.cli("SELECT b FROM t", error=True)

    def test_nonbreaking_space_distinguishes_columns(self):
        self.create("CREATE TABLE t(a INTEGER, \u00a0a INTEGER); INSERT INTO t VALUES(1,2);")
        self.compare_queries(("SELECT a, \u00a0a FROM t",))

    def test_default_expression_is_not_a_null_literal(self):
        self.create("CREATE TABLE t(a DEFAULT (NULL IS NULL)); INSERT INTO t DEFAULT VALUES;")
        self.cli("SELECT a FROM t", error=True)

    def test_required_and_excess_fields(self):
        for ddl in ("a,b NOT NULL", "a,b INTEGER PRIMARY KEY", "a,b,PRIMARY KEY(a,b)", "a,b UNIQUE"):
            with self.subTest(ddl=ddl):
                self.create(f"""CREATE TABLE t(a); INSERT INTO t VALUES(1);
                    PRAGMA writable_schema=ON;
                    UPDATE sqlite_schema SET sql='CREATE TABLE t({ddl})' WHERE name='t';""")
                self.assertIn("declared columns", self.cli("SELECT a FROM t", error=True))
        self.create("""CREATE TABLE t(a,b); INSERT INTO t VALUES(1,2);
            PRAGMA writable_schema=ON;
            UPDATE sqlite_schema SET sql='CREATE TABLE t(a)' WHERE name='t';""")
        self.assertIn("declared columns", self.cli("SELECT a FROM t", error=True))

    def test_truncated_body_is_not_an_absent_field(self):
        self.create("CREATE TABLE t(a); INSERT INTO t VALUES('abc'); ALTER TABLE t ADD COLUMN b;")
        data = bytearray(self.file.read_bytes())
        self.assertEqual(data[-4:], b'\x13abc')
        data[-4] = 21  # claim four text bytes when only three remain
        self.file.write_bytes(data)
        self.assertIn("short record body", self.cli("SELECT b FROM t", error=True))

    def test_key_before_nullable_suffix(self):
        self.create("""CREATE TABLE t(id INTEGER, "order" NUMERIC, val INTEGER, PRIMARY KEY(id,"order"));
            INSERT INTO t VALUES(1,2,3); ALTER TABLE t ADD COLUMN added REAL;""")
        self.assertEqual(json.loads(self.cli("SELECT * FROM t")), [1, 2, 3, None])
