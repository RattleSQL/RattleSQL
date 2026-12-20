"""The image API has no pathname and cannot discover a missing journal."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import rattlesql


class Images(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.db"
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""PRAGMA page_size=512;
                    CREATE TABLE t(id INTEGER PRIMARY KEY, text TEXT, x REAL, data BLOB);""")
                db.executemany("INSERT INTO t VALUES(?,?,?,?)", [
                    (-(2**63), None, 7.0, b""), (0, "a\0b", -0.125, b"\x00\xff"),
                    (2**63 - 1, "雪", None, bytes(range(256)) * 64)])
                db.commit()
                self.rows = db.execute("SELECT * FROM t ORDER BY id").fetchall()
            self.image = path.read_bytes()

    def test_source_was_removed(self):
        rows = rattlesql.query_image(self.image, "SELECT * FROM t WHERE id BETWEEN ? AND ? ORDER BY id",
                                     [-(2**63), 2**63 - 1])
        self.assertEqual(rows, self.rows)
        self.assertIs(type(rows[0][2]), float)
        self.assertIs(type(rows[0][3]), bytes)
        del self.image
        self.assertEqual(rows, self.rows)

    def test_cancel_fail_and_reuse(self):
        sql = "SELECT * FROM t ORDER BY id"
        seen = []

        def stop(row):
            seen.append(row)
            return False

        def fail(row):
            raise LookupError("application callback")

        self.assertFalse(rattlesql.visit_image(self.image, sql, stop))
        self.assertEqual(seen, self.rows[:1])
        with self.assertRaisesRegex(LookupError, "application callback"):
            rattlesql.visit_image(self.image, sql, fail)
        self.assertTrue(rattlesql.visit_image(self.image, sql + " LIMIT ?", fail, [0]))
        self.assertEqual(rattlesql.query_image(self.image, sql), self.rows)

    def test_invalid_input_never_falls_back_to_a_path(self):
        sql = "SELECT * FROM t"
        for bad in (bytearray(self.image), memoryview(self.image), "source.db", Path("source.db")):
            with self.assertRaises(TypeError):
                rattlesql.query_image(bad, sql)
        wal = self.image[:18] + b"\x02\x02" + self.image[20:]
        for broken in (b"", b"source.db", self.image[:99], self.image[:-1], self.image[:-512], wal):
            with self.assertRaises(rattlesql.Error):
                rattlesql.query_image(broken, sql)
        for malformed in ("SELECT * FROM t\0", "DELETE FROM t", "SELECT * FROM t WHERE id=?"):
            with self.assertRaises(rattlesql.Error):
                rattlesql.query_image(self.image, malformed)
        with self.assertRaises(OverflowError):
            rattlesql.query_image(self.image, "SELECT id FROM t WHERE id=?", [2**63])
