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
        with closing(sqlite3.connect(self.file.as_uri() + "?mode=ro", uri=True)) as ref:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = ref.execute(sql).fetchall()
                    actual = [tuple(json.loads(row)) for row in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    self.assertEqual([list(map(type, r)) for r in actual], [list(map(type, r)) for r in expected])

    def test_default_not_silently_null(self):
        self.create("CREATE TABLE t(a); INSERT INTO t VALUES(1); ALTER TABLE t ADD COLUMN b INTEGER DEFAULT 7;")
        self.cli("SELECT b FROM t", error=True)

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
