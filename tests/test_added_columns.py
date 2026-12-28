"""SQLite leaves old records short when it appends nullable columns."""
import json
import sqlite3
from contextlib import closing

from support import DatabaseCase


def quoted(sql):
    return "'" + sql.replace("'", "''") + "'"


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
                    actual = [tuple(json.loads(row, object_hook=lambda obj: bytes.fromhex(obj["hex"])))
                              for row in self.cli(sql).splitlines()]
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
        for value in ("5.0", "'NULL'", '"NULL"', "('NULL')", "X'00'"):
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
        self.compare_queries(("SELECT a FROM t",))
        self.create("""CREATE TABLE t(a); INSERT INTO t VALUES(1); PRAGMA writable_schema=ON;
            UPDATE sqlite_schema SET sql='CREATE TABLE t(a, b DEFAULT (NULL IS NULL))' WHERE name='t';""")
        self.assertIn("declared columns", self.cli("SELECT a FROM t", error=True))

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

    def test_integer_defaults_across_record_widths(self):
        self.create("""
            CREATE TABLE t(id INTEGER PRIMARY KEY, title TEXT);
            INSERT INTO t VALUES(1,'old'),(2,'rewrite'),(3,'override');
            ALTER TABLE t ADD COLUMN score INTEGER DEFAULT (-7);
            UPDATE t SET score=NULL WHERE id=2;
            UPDATE t SET score=42 WHERE id=3;
            ALTER TABLE t ADD COLUMN weight INTEGER NOT NULL DEFAULT + 008;
            INSERT INTO t(id,title) VALUES(4,'new');
            INSERT INTO t VALUES(5,'zero',0,0);
            CREATE INDEX ix ON t(score);
            CREATE TABLE keys(k INTEGER);
            INSERT INTO keys VALUES(-7),(42);
        """)
        self.compare_queries((
            "SELECT * FROM t ORDER BY id",
            "SELECT id FROM t WHERE score IS NULL ORDER BY id",
            "SELECT id,score,weight FROM t NOT INDEXED WHERE score=-7 ORDER BY id",
            "SELECT id,score,weight FROM t INDEXED BY ix WHERE score=-7 ORDER BY id",
            "SELECT id,score FROM t INDEXED BY ix WHERE score=-7 ORDER BY id",
            "SELECT id,score,weight FROM t ORDER BY weight DESC,id LIMIT 3",
            "SELECT score,count(*),sum(weight) FROM t GROUP BY score ORDER BY score",
            "SELECT count(score),sum(score),sum(weight) FROM t",
            "SELECT id FROM t WHERE score IN (SELECT k FROM keys) ORDER BY id",
            "SELECT t.id,t.weight FROM keys JOIN t ON keys.k=t.score ORDER BY t.id",
        ))

    def test_integer_default_limits(self):
        values = ("0", "-1", "+001", "(- 002)", "((+3))", "-32768", "2147483648",
                  "9007199254740993", "-9223372036854775808", "+9223372036854775807",
                  "000000000000000000000000007")
        for size in (512, 4096, 65536):
            for value in values:
                with self.subTest(page_size=size, default=value):
                    self.create(f"""
                        CREATE TABLE t(id INTEGER PRIMARY KEY, x TEXT);
                        WITH RECURSIVE r(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM r WHERE i<101)
                            INSERT INTO t SELECT i,printf('item%d',i) FROM r;
                        ALTER TABLE t ADD COLUMN k INTEGER DEFAULT {value};
                        UPDATE t SET k=NULL WHERE id%4=1;
                        UPDATE t SET k=-13 WHERE id%4=2;
                        INSERT INTO t(id,x) VALUES(102,'last');
                        CREATE INDEX ix ON t(k);
                    """, size=size)
                    key = int(value.translate(str.maketrans("", "", "() ")))
                    self.compare_queries((
                        "SELECT id,k FROM t ORDER BY id",
                        "SELECT k,count(*) FROM t GROUP BY k ORDER BY k",
                        "SELECT id,k FROM t ORDER BY k,id LIMIT 15",
                        "SELECT id FROM t WHERE k IS NULL ORDER BY id",
                        f"SELECT x,k FROM t INDEXED BY ix WHERE k={key} ORDER BY id",
                        "SELECT id FROM t WHERE k IN (-13,0,1) ORDER BY id",
                        "SELECT x,k FROM t WHERE id IN (1,2,3,4,102) ORDER BY id",
                    ))

    def test_unsupported_integer_defaults(self):
        for clause in ("TEXT DEFAULT 7", "REAL DEFAULT 7", "INTEGER DEFAULT 9223372036854775808",
                       "INTEGER DEFAULT -9223372036854775809", "INTEGER DEFAULT 0x10",
                       "INTEGER DEFAULT '7'", "INTEGER DEFAULT 7.0", "INTEGER DEFAULT 7e0"):
            with self.subTest(clause=clause):
                self.create(f"CREATE TABLE t(a); INSERT INTO t VALUES(1); ALTER TABLE t ADD COLUMN b {clause};")
                self.cli("SELECT * FROM t", error=True)

    def test_text_defaults_across_record_widths(self):
        for value in ("", "NULL", "O'Brien", "雪🎵", "007", " 'a', (b)\n"):
            with self.subTest(value=value):
                literal = "'" + value.replace("'", "''") + "'"
                self.create(f"""
                    CREATE TABLE t(id INTEGER PRIMARY KEY, title TEXT);
                    INSERT INTO t VALUES(1,'old'),(2,'rewrite'),(3,'override');
                    ALTER TABLE t ADD COLUMN label TEXT DEFAULT (({literal}));
                    UPDATE t SET label=NULL WHERE id=2;
                    UPDATE t SET label='other' WHERE id=3;
                    ALTER TABLE t ADD COLUMN tag VARCHAR(30) NOT NULL DEFAULT 'it''s 雪';
                    INSERT INTO t(id,title) VALUES(4,'new');
                    CREATE INDEX ix ON t(label);
                    CREATE TABLE keys(k INTEGER);
                    INSERT INTO keys VALUES(1),(2),(4);
                """)
                self.compare_queries((
                    "SELECT * FROM t ORDER BY id",
                    "SELECT id,length(label) FROM t ORDER BY id",
                    "SELECT id FROM t WHERE label IS NULL ORDER BY id",
                    f"SELECT id,label,tag FROM t NOT INDEXED WHERE label={literal} ORDER BY id",
                    f"SELECT id,label,tag FROM t INDEXED BY ix WHERE label={literal} ORDER BY id",
                    f"SELECT id,label FROM t INDEXED BY ix WHERE label={literal} ORDER BY id",
                    "SELECT label,count(*),count(tag) FROM t GROUP BY label ORDER BY label",
                    "SELECT t.id,t.label,t.tag FROM keys JOIN t ON keys.k=t.id ORDER BY t.id",
                ))

    def test_text_default_budget_counts_decoded_bytes_per_table(self):
        for extra in ("", "a"):
            with self.subTest(extra=extra):
                self.create(f"""
                    CREATE TABLE t(a); INSERT INTO t VALUES(1);
                    ALTER TABLE t ADD COLUMN b TEXT DEFAULT '{"é"*16384}';
                    ALTER TABLE t ADD COLUMN c TEXT DEFAULT '{"''"*32768}{extra}';
                """)
                if extra:
                    self.assertIn("default", self.cli("SELECT a FROM t", error=True))
                else:
                    self.compare_queries(("SELECT a FROM t", "SELECT b,c FROM t"))

    def test_unsupported_text_defaults(self):
        for clause in ('TEXT DEFAULT "NULL"', "TEXT DEFAULT ('a'||'b')", "BLOB DEFAULT 'abc'",
                       "TEXT DEFAULT X'61'", "TEXT DEFAULT CURRENT_TIMESTAMP"):
            with self.subTest(clause=clause):
                # SQLite stored the value in this row. The declaration plays no part.
                self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY, b {clause}); INSERT INTO t(b) VALUES ('x');")
                self.compare_queries(("SELECT * FROM t",))
                self.create(f"""CREATE TABLE t(id INTEGER PRIMARY KEY); INSERT INTO t VALUES (1);
                    PRAGMA writable_schema=ON; UPDATE sqlite_schema
                    SET sql={quoted(f"CREATE TABLE t(id INTEGER PRIMARY KEY, b {clause})")} WHERE name='t';""")
                self.assertIn("declared columns", self.cli("SELECT id FROM t", error=True))

    def test_ordinary_defaults_leave_the_table_readable(self):
        """Schemas from common frameworks. Every row holds its own value."""
        clauses = ["BOOLEAN NOT NULL DEFAULT 0", "INT DEFAULT 0", "BIGINT DEFAULT -5", "NUMERIC DEFAULT 12",
                   "TINYINT(1) DEFAULT '0'", "REAL DEFAULT 1", "REAL DEFAULT 0.5", "REAL DEFAULT -1.5e-3",
                   "DECIMAL(10,2) DEFAULT 9.99", "INTEGER DEFAULT 0x10", "BOOLEAN DEFAULT FALSE", "BOOLEAN DEFAULT TRUE",
                   "DATETIME DEFAULT CURRENT_TIMESTAMP", "TEXT DEFAULT CURRENT_DATE",
                   "TEXT DEFAULT (strftime('%s', 'now') || ')')", "INTEGER DEFAULT (1 + (2 * 3))",
                   'TEXT DEFAULT "quoted"', "DEFAULT 'loose'", "BLOB DEFAULT x'00ff' NOT NULL"]
        for clause in clauses:
            with self.subTest(clause=clause):
                self.create(f"""CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT, b {clause}, c TEXT DEFAULT 'end');
                    INSERT INTO t(a) VALUES ('one'),('two'); INSERT INTO t VALUES (9, 'x', 3, 'y');
                    CREATE INDEX i ON t(a);""")
                self.compare_queries(("SELECT * FROM t", "SELECT c, b FROM t WHERE a = 'two'",
                                      "SELECT count(*) FROM t", "PRAGMA table_info(t)"))

    def test_integer_defaults_on_other_numeric_columns(self):
        for kind in ("BOOLEAN", "INT", "BIGINT", "NUMERIC", "TINYINT(1)", "DATE", ""):
            for value in ("0", "1", "-7", "(12)", "9223372036854775807"):
                with self.subTest(kind=kind, value=value):
                    self.create(f"""CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT); INSERT INTO t(a) VALUES ('old');
                        ALTER TABLE t ADD COLUMN b {kind} DEFAULT {value}; INSERT INTO t(a) VALUES ('new');""")
                    self.compare_queries(("SELECT * FROM t", "SELECT typeof(b), b FROM t", "SELECT max(b), count(b) FROM t"))

    def test_stream_inherited_labels_without_materializing_wide_suffix(self):
        self.create(f"""
            CREATE TABLE t(id INTEGER PRIMARY KEY);
            WITH RECURSIVE r(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM r WHERE i<1000000)
                INSERT INTO t SELECT i FROM r;
            ALTER TABLE t ADD COLUMN label TEXT DEFAULT 'O''Brien 🎵';
            UPDATE t SET label=NULL WHERE id%10000=0;
            ALTER TABLE t ADD COLUMN unused TEXT DEFAULT '{"z"*65520}';
        """)
        self.compare_queries((
            "SELECT label IS NULL AS absent,count(*),count(label) FROM t GROUP BY absent ORDER BY absent",
        ))

    def test_blob_defaults_across_record_widths(self):
        for literal in ("x''", "X'00'", "x'00ff80'", "X'0102aB'", "X'4e554c4c'"):
            with self.subTest(literal=literal):
                self.create(f"""
                    CREATE TABLE t(id INTEGER PRIMARY KEY, title TEXT);
                    INSERT INTO t VALUES(1,'old'),(2,'edited'),(3,'override');
                    ALTER TABLE t ADD COLUMN data BLOB DEFAULT (({literal}));
                    UPDATE t SET data=NULL WHERE id=2;
                    UPDATE t SET data=X'FE' WHERE id=3;
                    ALTER TABLE t ADD COLUMN marker BLOB NOT NULL DEFAULT X'FF';
                    INSERT INTO t(id,title) VALUES(4,'new');
                    CREATE INDEX ix ON t(data);
                    CREATE TABLE keys(k INTEGER);
                    INSERT INTO keys VALUES(1),(2),(4);
                """)
                self.compare_queries((
                    "SELECT * FROM t ORDER BY id",
                    "SELECT id,length(data) FROM t ORDER BY id",
                    "SELECT id FROM t WHERE data IS NULL ORDER BY id",
                    f"SELECT id,data,marker FROM t NOT INDEXED WHERE data={literal} ORDER BY id",
                    f"SELECT id,data,marker FROM t INDEXED BY ix WHERE data={literal} ORDER BY id",
                    f"SELECT id,data FROM t INDEXED BY ix WHERE data={literal} ORDER BY id",
                    "SELECT data,count(*),count(marker) FROM t GROUP BY data ORDER BY data",
                    "SELECT t.id,t.data,t.marker FROM keys JOIN t ON keys.k=t.id ORDER BY t.id",
                ))

    def test_mixed_default_byte_budget(self):
        for extra in ("", "00"):
            with self.subTest(extra=extra):
                self.create(f"""
                    CREATE TABLE t(a); INSERT INTO t VALUES(1);
                    ALTER TABLE t ADD COLUMN b TEXT DEFAULT '{"é"*16384}';
                    ALTER TABLE t ADD COLUMN c BLOB DEFAULT X'{"80"*32768}{extra}';
                """)
                if extra:
                    self.assertIn("64 KiB", self.cli("SELECT a FROM t", error=True))
                else:
                    self.compare_queries(("SELECT a FROM t", "SELECT b,c FROM t"))

    def test_invalid_blob_defaults(self):
        for literal in ("x'1'", "X'zz'", "X'+1'", "x'雪'", "X '00'", "X'00'||X'01'"):
            with self.subTest(literal=literal):
                self.create(f"""CREATE TABLE t(a); INSERT INTO t VALUES(1);
                    PRAGMA writable_schema=ON;
                    UPDATE sqlite_schema SET sql='CREATE TABLE t(a,b BLOB DEFAULT {literal.replace("'", "''")})'
                    WHERE name='t';""")
                self.cli("SELECT a FROM t", error=True)
