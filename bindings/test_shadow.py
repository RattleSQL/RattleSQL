"""SQLite owns the cursor, including failures and Python callbacks."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import rattlesql
import rattlesql.shadow as shadow


def counts(db):
    return tuple(sum(row[key] for row in db.shadow_report()) for key in ("same", "refused", "different"))


def fake(rows, columns=("v",)):
    def visit(image, sql, emit, params, *, on_columns):
        on_columns(columns)
        for row in rows:
            emit(row)
        return True
    return patch.object(rattlesql, "visit_image", visit)


class Shadow(unittest.TestCase):
    def setUp(self):
        self.db = shadow.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("CREATE TABLE t(v); INSERT INTO t VALUES(1),(2),(1);")

    def test_sqlite_owns_answers_and_errors(self):
        self.assertIs(shadow.OperationalError, sqlite3.OperationalError)
        self.assertIsInstance(self.db, sqlite3.Connection)
        with patch.object(rattlesql, "visit_image", side_effect=RuntimeError("private detail")):
            self.assertEqual(list(self.db.execute("SELECT v FROM t")), [(1,), (2,), (1,)])
        with self.assertRaises(sqlite3.OperationalError):
            self.db.execute("SELECT v FROM missing")
        self.assertEqual(counts(self.db), (0, 1, 0))
        self.assertNotIn("private", str(self.db.shadow_report()))
        report = self.db.shadow_report()
        report[0]["reasons"].clear()
        self.assertEqual(counts(self.db), (0, 1, 0))

    def test_task_redaction_and_exception_cleanup(self):
        sql = "SELECT v AS private FROM t WHERE v=:secret"
        with self.assertRaises(sqlite3.OperationalError):
            with shadow.task() as checkout:
                with self.assertRaisesRegex(ValueError, "^unknown shadow operation$"):
                    with checkout.operation("/private/customer-123"):
                        self.fail("accepted arbitrary label")
                self.db.execute(sql, {"secret": 9876}).fetchall()
                with checkout.operation("load"):
                    self.db.execute("SELECT v FROM missing")
        # Neither the failed SQLite statement nor reads outside this task count.
        self.db.execute(sql, {"secret": 123}).fetchall()
        expected = [dict(operation="other", same=0, different=0, refused=1, reasons={"parameters": 1})]
        self.assertEqual(json.loads(json.dumps(checkout.report())), expected)
        self.assertEqual(self.db.shadow_report(), [
            dict(shape="SELECT ? AS ? FROM ? WHERE ? = ?", python=False,
                 same=0, different=0, refused=2, reasons={"parameters": 2}),
        ])

    def test_task_across_connections(self):
        with shadow.task() as customer, customer.operation("lookup"):
            with patch.object(shadow.Connection, "serialize", create=True,
                              side_effect=OSError("/private/path")):
                with closing(shadow.connect(":memory:")) as second:
                    for db in (self.db, second):
                        self.assertEqual(db.execute("SELECT ?", ("secret",)).fetchall(), [("secret",)])
        self.assertEqual(customer.report(), [
            dict(operation="lookup", same=0, different=0, refused=2, reasons={"snapshot": 2}),
        ])

    @unittest.skipUnless(hasattr(sqlite3.Connection, "serialize"), "requires sqlite3.serialize")
    def test_task_scopes_and_deferred_fetch(self):
        self.db.create_function("private_rank", 1, lambda v: v)
        with shadow.task() as best_trial:
            with best_trial.operation("lookup"):
                cursor = self.db.execute("SELECT v FROM t")
            with best_trial.operation("rank"):
                with shadow.task() as independent, fake([(9,)]):
                    self.assertEqual(self.db.execute("SELECT v FROM t").fetchall(), [(1,), (2,), (1,)])
                result = self.db.execute("SELECT private_rank(v) FROM t WHERE v=?", (2,)).fetchall()
                self.assertEqual(result, [(2,)])
        self.assertEqual(independent.report(), [
            dict(operation="other", same=0, different=1, refused=0, reasons={}),
        ])
        before = best_trial.report()
        self.assertEqual(before[0]["reasons"], {"incomplete": 1})
        before[1]["reasons"].clear()
        # A fetch outside the original scope resolves the original operation only.
        with shadow.task() as later:
            self.assertEqual(cursor.fetchall(), [(1,), (2,), (1,)])
        self.assertEqual(later.report(), [])
        self.assertEqual(best_trial.report(), [
            dict(operation="lookup", same=1, different=0, refused=0, reasons={}),
            dict(operation="rank", same=0, different=0, refused=1, reasons={"RSQL_SQL": 1}),
        ])
        self.assertEqual(counts(self.db), (1, 1, 1))

    def test_execute_once_and_no_early_fetch(self):
        calls = []
        def tap(x):
            calls.append(x)
            return x
        self.db.create_function("tap", 1, tap)
        cur = self.db.execute("SELECT tap(v) FROM t")
        self.assertEqual(calls, [1])
        self.assertEqual(cur.fetchall(), [(1,), (2,), (1,)])
        self.assertEqual(calls, [1, 2, 1])
        self.assertTrue(self.db.shadow_report()[0]["python"])
        self.assertEqual(counts(self.db), (0, 1, 0))

    def test_infix_function_and_cte(self):
        self.db.create_function("regexp", 2, lambda pattern, value: value == 1)
        sql = "WITH q AS (SELECT v FROM t) SELECT v FROM q WHERE v REGEXP ?"
        self.assertEqual(self.db.execute(sql, ("private",)).fetchall(), [(1,), (1,)])
        self.db.execute("WITH q AS (SELECT v FROM t) DELETE FROM t WHERE v=2")
        report, = self.db.shadow_report()
        self.assertTrue(report["python"])
        self.assertNotIn("private", str(report))

    def test_aggregate_and_named_function(self):
        class Total:
            n = 0
            def step(self, x):
                self.n += x
            def finalize(self):
                return self.n
        self.db.create_aggregate("custom_total", 1, Total)
        self.assertEqual(self.db.execute('SELECT "custom_total"(v) FROM t').fetchall(), [(4,)])
        self.assertTrue(self.db.shadow_report()[0]["python"])
        self.assertNotIn("custom_total", str(self.db.shadow_report()))

    def test_late_failure_and_converters(self):
        self.db.execute("INSERT INTO t VALUES (?)", (-(2**63),))
        with fake([(1,), (2,)]):
            cur = self.db.execute("SELECT abs(v) AS v FROM t")
            with self.assertRaises(shadow.OperationalError):
                cur.fetchall()
            self.assertEqual(cur.fetchall(), [])
            self.db.row_factory = lambda cur, row: ("changed",)
            self.assertEqual(self.db.execute("SELECT v FROM t LIMIT 1").fetchall(), [("changed",)])
        self.assertEqual(counts(self.db), (0, 2, 0))

    def test_article_dates(self):
        # Django reads a datetime object. Native rows contain TEXT. A
        # successful native comparison of the filter cannot bridge that gap.
        stamp = "2005-07-27 00:00:00"
        calls = []
        def convert(raw):
            calls.append(raw)
            return datetime.fromisoformat(raw.decode())
        sql = ("SELECT id,pub_date FROM article WHERE (pub_date=? AND id>?) OR pub_date>?"
               " ORDER BY pub_date,id LIMIT 1")
        with patch.dict(sqlite3.converters, DATETIME=convert):
            for detect in (0, sqlite3.PARSE_DECLTYPES):
                with closing(shadow.connect(":memory:", detect_types=detect)) as db:
                    db.execute("CREATE TABLE article(id INTEGER PRIMARY KEY,pub_date datetime)")
                    db.executemany("INSERT INTO article VALUES(?,?)", [(1, stamp), (2, stamp)])
                    row = db.execute(sql, (stamp, 1, stamp)).fetchall()
                    self.assertEqual(row, [(2, datetime.fromisoformat(stamp) if detect else stamp)])
                    self.assertEqual(db.execute(sql, (stamp, 2, stamp)).fetchall(), [])
                    self.assertEqual(counts(db), (1, 1, 0) if detect else (2, 0, 0))
                    report, = db.shadow_report()
                    self.assertEqual(report["reasons"], {"conversion": 1} if detect else {})
                    self.assertNotIn(stamp, str(report))
        self.assertEqual(calls, [stamp.encode()])

    def test_fetchmany_size(self):
        class Size:
            def __index__(self):
                return 2
        cur = self.db.execute("SELECT v FROM t")
        with self.assertRaises(TypeError):
            cur.fetchmany(None)
        self.assertEqual(cur.fetchmany(Size()), [(1,), (2,)])
        self.assertEqual(cur.fetchmany(size=10), [(1,)])

    def test_shape_only(self):
        for sql, params in [
            ("SELECT v AS [secret] FROM t WHERE v=:secret -- secret", {"secret": 918273}),
            ("SELECT 'secret''secret', x'ABCD', 0xBAD, 12.34e56, 1_234 /* secret */ FROM t", ()),
            ('SELECT "v" AS "secret" FROM t WHERE v=?', ("secret",)),
            ("SELECT v FROM t WHERE v IN ('secret', 'secret')", ()),
        ]:
            if "_" in sql and sqlite3.sqlite_version_info < (3, 46):
                sql = sql.replace("1_234", "1234")
            self.db.execute(sql, params).fetchall()
        report = json.dumps(self.db.shadow_report()).lower()
        for private in ("secret", "abcd", "bad", "918273", "12.34", "1234", "1_234"):
            self.assertNotIn(private, report)
        self.assertIn("select", report)
        self.assertEqual(sum(counts(self.db)), 4)

    @unittest.skipUnless(hasattr(sqlite3.Connection, "serialize"), "requires sqlite3.serialize")
    def test_compare_typed_rows_names_multiplicity_and_order(self):
        cases = [
            ([(1,), (1,), (2,)], "", True),
            ([(1,), (1,), (2,)], " /* ORDER BY v */", True),
            ([(1,), (1,), (2,)], " WHERE 'order by' IS NOT NULL", True),
            ([(1,), (1,), (2,)], " WHERE v IN (SELECT v FROM t ORDER BY v)", True),
            ([(2,), (1,), (1,)], " ORDER /* comment */ BY v", False),
            ([(1.0,), (2,), (1,)], "", False),
            ([(1,), (2,), (2,)], "", False),
            ([(1,), (2,), (3,)], "", False),
            ([(1,), (2,)], "", False),
        ]
        for rows, suffix, same in cases:
            with self.subTest(suffix=suffix, rows=rows), fake(rows):
                before = counts(self.db)
                result = self.db.execute("SELECT v FROM t" + suffix).fetchall()
                self.assertCountEqual(result, [(1,), (2,), (1,)])
                self.assertEqual(counts(self.db), (before[0]+same, 0, before[2]+(not same)))
        with fake([], ("other",)):
            cur = self.db.execute("SELECT v FROM t WHERE 0")
            self.assertEqual(cur.description[0][0], "v")
            self.assertEqual(cur.fetchall(), [])
            self.assertEqual(counts(self.db), (4, 0, 6))

    @unittest.skipUnless(hasattr(sqlite3.Connection, "serialize"), "requires sqlite3.serialize")
    def test_cursor_fetch_and_reuse(self):
        self.db.row_factory = shadow.Row
        class AppCursor(shadow.Cursor):
            pass
        cur = self.db.cursor(factory=AppCursor)
        self.assertIs(cur.execute("SELECT v FROM t"), cur)
        self.assertEqual(cur.fetchone()["v"], 1)
        self.assertEqual(cur.fetchmany(1)[0]["v"], 2)
        self.assertEqual([r["v"] for r in cur], [1])
        cur.execute("SELECT v FROM t WHERE v=?", (9,))
        self.assertIsNone(cur.fetchone())
        cur.arraysize = 2
        cur.execute("SELECT v FROM t")
        self.assertEqual(len(cur.fetchmany()), 2)
        self.assertEqual(len(cur.fetchmany(3)), 1)
        self.assertEqual(counts(self.db), (3, 0, 0))
        cur.execute("SELECT v FROM t").fetchone()
        self.assertEqual(cur.execute("UPDATE t SET v=3 WHERE v=2").rowcount, 1)
        self.assertEqual(counts(self.db), (3, 1, 0))
        self.assertEqual(sum(r["reasons"].get("incomplete", 0) for r in self.db.shadow_report()), 1)

    @unittest.skipUnless(hasattr(sqlite3.Connection, "serialize"), "requires sqlite3.serialize")
    def test_live_wal_uncommitted_rollback_and_reuse(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.db"
            with closing(shadow.connect(path)) as db, closing(sqlite3.connect(path)) as peer:
                self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
                db.executescript("CREATE TABLE t(v); INSERT INTO t VALUES(1);")
                visits = []
                real = rattlesql.visit_image
                def capture(image, *args, **kwargs):
                    visits.append(image)
                    return real(image, *args, **kwargs)
                def read(expected):
                    self.assertEqual(db.execute("SELECT v FROM t ORDER BY v").fetchall(), [(expected,)])
                with patch.object(rattlesql, "visit_image", capture):
                    read(1)
                    read(1)
                    self.assertIs(visits[0], visits[1])
                    db.execute("UPDATE t SET v=2")
                    read(2)
                    self.assertEqual(peer.execute("SELECT v FROM t").fetchone(), (1,))
                    db.execute("SAVEPOINT s")
                    db.execute("UPDATE t SET v=3")
                    read(3)
                    db.execute("ROLLBACK TO s")
                    read(2)
                    db.rollback()
                    read(1)
                    peer.execute("UPDATE t SET v=4")
                    peer.commit()
                    read(4)
                self.assertEqual(counts(db), (7, 0, 0))
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("wal",))
                self.assertTrue(Path(str(path)+"-wal").exists())
                self.assertEqual(db.serialize()[18:20], b"\x02\x02")
                self.assertTrue(all(image[18:20] == b"\x01\x01" for image in visits))

    @unittest.skipUnless(hasattr(sqlite3.Connection, "serialize"), "requires sqlite3.serialize")
    def test_spill_and_held_snapshot(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "spill.db"
            with closing(shadow.connect(path)) as db, closing(sqlite3.connect(path)) as peer:
                db.executescript("PRAGMA journal_mode=WAL; PRAGMA cache_size=4;"
                                 "CREATE TABLE t(v); INSERT INTO t VALUES(1);")
                sql = "SELECT count(*) FROM t"
                db.executemany("INSERT INTO t VALUES(?)", [("x"*2000,)]*100)
                self.assertEqual(db.execute(sql).fetchall(), [(101,)])
                self.assertEqual(peer.execute(sql).fetchall(), [(1,)])
                db.rollback()
                db.execute("BEGIN")
                self.assertEqual(db.execute(sql).fetchall(), [(1,)])
                peer.execute("INSERT INTO t VALUES(2)")
                peer.commit()
                self.assertEqual(db.execute(sql).fetchall(), [(1,)])
                db.commit()
                self.assertEqual(db.execute(sql).fetchall(), [(2,)])
                self.assertEqual(counts(db), (4, 0, 0))

    def test_shadow_snapshot_failure(self):
        with patch.object(shadow.Connection, "serialize", create=True, side_effect=OSError("private")):
            cur = self.db.execute("SELECT v FROM t")
            self.assertEqual(cur.fetchall(), [(1,), (2,), (1,)])
        self.assertEqual(counts(self.db), (0, 1, 0))


if __name__ == "__main__":
    unittest.main()
