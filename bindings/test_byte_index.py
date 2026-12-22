"""BINARY index scans and table lookups, including separators with spilled keys."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import rattlesql


class ByteIndex(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "index.db"

    def test_prefixes_duplicates_and_spills(self):
        for page in (512, 4096, 65536):
            self.path.unlink(missing_ok=True)
            common = b"\x00" * (page // 3)
            text = "雪" * (page // 8)
            keys = [None, -2, 1.25, 7, "7", b"7", "", b"", "x", b"x", "x\0", b"x\0",
                    text, text + "\0", text + "A", text + "a", common, common + b"\0",
                    common + b"\x01", common + b"\xff", "é", "e\u0301", "🪐"]
            rows = [(i, key, f"record {i}") for i, key in enumerate(keys * 22)]
            rows += [(-(2**63), text, "min"), (2**63 - 1, text, "max")]
            with closing(sqlite3.connect(self.path)) as db:
                db.executescript(f"PRAGMA page_size={page}; CREATE TABLE t(id INTEGER PRIMARY KEY,k,tag TEXT);"
                                 "CREATE INDEX ix ON t(k COLLATE BINARY);")
                db.executemany("INSERT INTO t VALUES(?,?,?)", rows)
                db.commit()
                cases = []
                for v in keys[4:] + [text[:-1], text + "B", common[:-1], common + b"\x02", "missing", b"no"]:
                    for fields, order in [("id, k", " ORDER BY id"), ("id", " ORDER BY id DESC LIMIT 7"),
                                          ("count(*)", ""), ("k,tag", " ORDER BY id DESC LIMIT 5 OFFSET 3"),
                                          ("tag,id", " ORDER BY id"),
                                          ("id", " ORDER BY tag COLLATE NOCASE,id DESC LIMIT 5 OFFSET 3")]:
                        sql = f"SELECT {fields} FROM t WHERE k=?{order}"
                        cases.append((sql, v, db.execute(sql, [v]).fetchall()))
                many = [common, text, text, None, common + b"\x01", 7, "7", b"7"]
                sql = ("SELECT id,k,tag FROM t WHERE k IN (?,?,?,?,?,?,?,?) "
                       "ORDER BY k DESC,id DESC LIMIT 82 OFFSET 38")
                expected = db.execute(sql, many).fetchall()
            image = self.path.read_bytes()
            forced = sql.replace("FROM t", "FROM t INDEXED BY ix")
            self.assertEqual(rattlesql.query(self.path, forced, many), expected)
            self.assertEqual(rattlesql.query_image(image, sql, many), expected)
            self.assertEqual(image[page * 2], 2)  # Interior index root.
            for sql, v, rows in cases:
                with self.subTest(page=page, sql=sql, key=repr(v)[:15], length=len(v)):
                    forced = sql.replace("FROM t", "FROM t INDEXED BY ix")
                    self.assertEqual(rattlesql.query(self.path, forced, [v]), rows)
                    self.assertEqual(rattlesql.query_image(image, sql, [v]), rows)
            for v in (text, common):
                query = "SELECT k,id FROM t NOT INDEXED WHERE k=? ORDER BY id"
                self.assertEqual(rattlesql.query(self.path, query, [v]),
                                 rattlesql.query(self.path, query.replace(" NOT INDEXED", ""), [v]))

    def test_text_interval_budget(self):
        # Four entries fit on one leaf. The two binary searches between
        # them visit every slot before the first row can be returned.
        bounds = ["x"*65536, "z"]
        query = " FROM t INDEXED BY ix WHERE k BETWEEN ? AND ?"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("PRAGMA page_size=65536; CREATE TABLE t(k TEXT); CREATE INDEX ix ON t(k)")
            db.executemany("INSERT INTO t VALUES(?)", [("x"*(4 << 20),)]*4)
        sizes = []
        self.assertTrue(rattlesql.visit(self.path, "SELECT k" + query,
                                        lambda row: sizes.append(len(row[0])), bounds))
        self.assertEqual(sizes, [4 << 20]*4)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE t SET k=k||'y' WHERE rowid=4")
            expected = db.execute("SELECT count(*)" + query, bounds).fetchall()
        with self.assertRaisesRegex(rattlesql.OperationalError, "index probe payload limit"):
            rattlesql.visit(self.path, "SELECT k" + query, self.fail, bounds)
        # A count needs no retained keys, even for the larger interval.
        self.assertEqual(rattlesql.query(self.path, "SELECT count(*)" + query, bounds), expected)

    def test_text_interval_cycle(self):
        key = "z" * 2000
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("PRAGMA page_size=512; CREATE TABLE t(k TEXT); CREATE INDEX ix ON t(k)")
            db.execute("INSERT INTO t VALUES(?)", [key])
            root, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='ix'").fetchone()
        image = bytearray(self.path.read_bytes())
        self.assertEqual(image[(root-1)*512], 10)
        image[root*512-4:root*512] = root.to_bytes(4, "big")
        sql = "SELECT k FROM t INDEXED BY ix WHERE k BETWEEN ? AND ?"
        self.assertEqual(rattlesql.query_image(bytes(image), sql, ["a", "b"]), [])
        # Locating the strict boundary still needs the bytes of the
        # excluded key. A count must not hide a cycle in that comparison.
        for op in ("<", "<="):
            count = f"SELECT count(*) FROM t INDEXED BY ix WHERE k{op}?"
            self.assertEqual(rattlesql.query_image(bytes(image), count, ["b"]), [(0,)])
            with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
                rattlesql.query_image(bytes(image), count, [key])
        for bounds in ([key, key+"a"], ["z", key], ["a", "雪"]):
            with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
                rattlesql.query_image(bytes(image), sql, bounds)

    def test_conflicting_table_key(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""PRAGMA page_size=512;
                CREATE TABLE t(k TEXT, tag TEXT);
                CREATE INDEX by_k ON t(k);
                INSERT INTO t VALUES ('Solstice','ok');""")
        image = self.path.read_bytes()
        self.assertEqual(image.count(b"Solstice"), 2)
        damaged = image.replace(b"Solstice", b"Equinox!", 1)
        with self.assertRaisesRegex(rattlesql.OperationalError, "index key mismatch"):
            rattlesql.query_image(damaged, "SELECT tag FROM t INDEXED BY by_k WHERE k=?", ["Solstice"])
        with self.assertRaisesRegex(rattlesql.OperationalError, "index key mismatch"):
            rattlesql.query_image(damaged, "SELECT rowid FROM t WHERE k=? ORDER BY tag LIMIT 1", ["Solstice"])
        # A stale record can belong to the overall IN list and still be
        # wrong for the specific index entry that led to the table.
        with self.assertRaisesRegex(rattlesql.OperationalError, "index key mismatch"):
            rattlesql.query_image(damaged, "SELECT tag FROM t WHERE k IN (?,?) ORDER BY k", ["Solstice", "Equinox!"])
        self.assertEqual(rattlesql.query_image(damaged, "SELECT tag FROM t WHERE k=? LIMIT 1 OFFSET 1",
                                                ["Solstice"]), [])

    def test_collation_override(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("CREATE TABLE t(k TEXT); CREATE INDEX insensitive ON t(k COLLATE NOCASE);"
                             "INSERT INTO t VALUES('A'),('a'),('b');")
        self.assertEqual(rattlesql.query(self.path, "SELECT k FROM t WHERE k=?", ["A"]), [("A",)])
        with self.assertRaisesRegex(rattlesql.OperationalError, "cannot cover"):
            rattlesql.query(self.path, "SELECT k FROM t INDEXED BY insensitive WHERE k=?", ["a"])

    def test_only_follow_overflow_after_a_matching_prefix(self):
        key = b"z" * 2000
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("PRAGMA page_size=512; CREATE TABLE t(id INTEGER PRIMARY KEY, k BLOB);"
                             "CREATE INDEX ix ON t(k);")
            db.execute("INSERT INTO t VALUES(128,?)", [key])
            db.commit()
            root = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='ix'").fetchone()[0]
        image = bytearray(self.path.read_bytes())
        start = (root - 1) * 512
        self.assertEqual(image[start], 10)
        # One index entry, so its final four bytes link to overflow.
        image[start + 508:start + 512] = root.to_bytes(4, "big")
        bad = bytes(image)
        sql = "SELECT id FROM t WHERE k=?"
        for short in (b"a", b"z", b"zzz", b"zzzy", b"\xff", "z" * len(key)):
            self.assertEqual(rattlesql.query_image(bad, sql, [short]), [])
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.query_image(bad, sql, [key])
        self.assertEqual(rattlesql.query_image(bad, sql.replace("t WHERE", "t NOT INDEXED WHERE"), [key]),
                         [(128,)])
