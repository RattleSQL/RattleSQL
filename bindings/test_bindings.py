"""Exercise both public consumers against real snapshots produced by SQLite."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import subprocess
import tempfile
import unittest

import rattlesql
from fixture import create, FAILURES

ROOT = Path(__file__).resolve().parents[1]


class BindingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "星.db"
        self.rows = create(self.path)

    def test_c_consumer(self):
        subprocess.run([ROOT / ".local/test-consumer", self.path], check=True, timeout=10)

    def test_retained_cells_and_types(self):
        data = self.path.read_bytes()
        result = rattlesql.query(self.path, "SELECT * FROM t ORDER BY id")
        self.assertEqual(result, self.rows)
        self.assertEqual(rattlesql.query(os.fsencode(self.path), "SELECT * FROM t ORDER BY id"), self.rows)
        self.assertIsInstance(result[0][2], float)
        for _ in range(40):
            self.assertEqual(rattlesql.query(self.path, "SELECT count(*) FROM t"), [(3,)])
        self.assertEqual(result, self.rows)
        self.assertEqual(self.path.read_bytes(), data)

    def test_bound_ranges_and_covering_seeks(self):
        for sql, params in [
            ("SELECT * FROM t WHERE id BETWEEN ? AND ? ORDER BY id DESC LIMIT ?", (-(2**63), 2**63-1, 2)),
            ("SELECT s, s, b FROM t WHERE id=?", (42,)),
            ("SELECT n,id FROM t WHERE n BETWEEN ? AND ? ORDER BY n DESC", (-100, 200)),
            ("SELECT id FROM t WHERE id=?", (10,)),
            ("SELECT count(*) FROM t WHERE n = ?", (-99,)),
        ]:
            with closing(sqlite3.connect(self.path)) as db:
                expected = db.execute(sql, params).fetchall()
            self.assertEqual(rattlesql.query(self.path, sql, params), expected)

    def test_failure_codes(self):
        for connect, source in [(rattlesql.connect, self.path), (rattlesql.connect_image, self.path.read_bytes())]:
            with closing(connect(source)) as db:
                cursor = db.cursor()
                for sql, params, code in FAILURES:
                    with self.subTest(sql=sql, params=params):
                        with self.assertRaises(rattlesql.OperationalError) as error:
                            cursor.execute(sql, params)
                        self.assertEqual(error.exception.code, code)
                        self.assertIsNone(cursor.description)
                        self.assertEqual(cursor.fetchall(), [])
                        self.assertEqual(cursor.execute("SELECT count(*) FROM t").fetchone(), (3,))
        for connect, source in [(rattlesql.connect, self.path.with_name("missing.db")),
                                (rattlesql.connect_image, b"bad")]:
            with self.assertRaises(rattlesql.OperationalError) as error:
                connect(source)
            self.assertEqual(error.exception.code, "RSQL_OPEN")

    def test_errors_are_not_an_empty_result(self):
        for sql, params in [("DELETE FROM t", ()), ("SELECT * FROM missing", ()),
                            ("SELECT * FROM t WHERE id=?", ()), ("SELECT * FROM t", (7,)),
                            ("SELECT * FROM t LIMIT ?", (None,)), ("SELECT * FROM t\0", ())]:
            with self.assertRaises(rattlesql.Error):
                rattlesql.query(self.path, sql, params)
        with self.assertRaises(OverflowError):
            rattlesql.query(self.path, "SELECT * FROM t WHERE id=?", [2**63])
        with self.assertRaises(rattlesql.OperationalError):
            rattlesql.query(self.path, "SELECT * FROM t WHERE id=?", ["0 OR 1=1"])
        with self.assertRaises(rattlesql.Error):
            rattlesql.query(str(self.path) + "\x00suffix", "SELECT * FROM t")
        sidecar = Path(str(self.path) + "-wal")
        sidecar.write_bytes(b"unrecovered")
        with self.assertRaisesRegex(rattlesql.Error, "WAL"):
            rattlesql.query(self.path, "SELECT * FROM t")
        self.assertEqual(sidecar.read_bytes(), b"unrecovered")

    def test_cancellation_and_consumer_errors(self):
        seen = []

        def stop(row):
            seen.append(row)
            return False

        self.assertFalse(rattlesql.visit(self.path, "SELECT * FROM t ORDER BY rowid", stop))
        self.assertEqual(seen, self.rows[:1])
        seen.clear()
        page = "SELECT * FROM t ORDER BY rowid LIMIT ? OFFSET ?"
        self.assertFalse(rattlesql.visit(self.path, page, stop, [-1, 1]))
        self.assertEqual(seen, self.rows[1:2])

        def fail(row):
            raise LookupError("consumer error")

        with self.assertRaisesRegex(LookupError, "consumer error"):
            rattlesql.visit(self.path, "SELECT * FROM t", fail)
        self.assertTrue(rattlesql.visit(self.path, "SELECT * FROM t WHERE id=0", fail))

    def test_late_failure(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("INSERT INTO t(s) VALUES (?)", [("test"*40,)] * 100)
            db.commit()
        data = bytearray(self.path.read_bytes())
        self.assertEqual(data[512], 5)
        data[520:524] = (2).to_bytes(4, "big")
        self.path.write_bytes(data)
        seen = []
        sql = "SELECT id FROM t ORDER BY id"
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page") as error:
            rattlesql.visit(self.path, sql, seen.append)
        self.assertEqual(error.exception.code, "RSQL_READ")
        self.assertTrue(seen)
        with self.assertRaises(rattlesql.OperationalError) as error:
            rattlesql.query_image(bytes(data), sql)
        self.assertEqual(error.exception.code, "RSQL_READ")
        with self.assertRaises(rattlesql.Error):
            rattlesql.query(self.path, sql)
        with closing(rattlesql.connect(self.path)) as db:
            cursor = db.cursor()
            with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
                cursor.execute(sql)
            self.assertIsNone(cursor.description)
            self.assertEqual(cursor.fetchall(), [])
