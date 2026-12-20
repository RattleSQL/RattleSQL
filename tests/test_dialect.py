"""The coverage report must fail on wrong answers, even after partial output."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from support import ROOT

with patch.object(sys, "path", [str(ROOT / "tools"), *sys.path]):
    import dialect


class Dialect(unittest.TestCase):
    def test_selection(self):
        text = ""
        for name, sql in (("included", "SELECT ';'; -- note"), ("multiple", "SELECT 1; SELECT 2"),
                          ("version", "select sqlite_version()"), ("nondeterministic", "SELECT random()"),
                          ("error", "SELECT * FROM missing"), ("explain", "EXPLAIN SELECT 1")):
            expectation = " error" if name == "error" else ""
            text += f"test {name} {{\n  {sql}\n}}\nexpect{expectation} {{\n}}\n"
        self.assertEqual(list(dialect.queries(text)), [("included", 1, "SELECT ';'; -- note")])

    def test_navigation_rebuilds_each_named_setup(self):
        source = """setup songs {
CREATE TABLE track(id INTEGER PRIMARY KEY, title TEXT);
INSERT INTO track VALUES (1,'one'),(6,'six');
}
@setup songs
test previous {
SELECT id,lag(title) OVER (ORDER BY id) FROM track ORDER BY id;
}
expect {
}
test no-setup {
SELECT id FROM track;
}
expect {
}
@setup songs
test unsupported {
SELECT sqlite_source_id() FROM track;
}
expect {
}
"""
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            pinned = folder / "example.sqltest"
            pinned.write_text(source)
            with patch.object(dialect, "source", return_value=pinned):
                scores = dialect.window_suites(folder, {"example": (2, "test")}, False)
            self.assertEqual(len(list(folder.glob("*.db"))), 2)
            self.assertEqual(scores, {"example": {"queries": 2, "matches": {"previous": 6}}})

    def test_invalid_queries_need_sqlite_error_and_no_partial_output(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("CREATE TABLE t(n); INSERT INTO t VALUES(1),(2),(0);")

            def run(sql):
                return dialect.check_invalid(db, "unused", "nth_value", "bad-position", sql)

            sql = "SELECT nth_value(n,n) OVER (ORDER BY rowid) FROM t"
            with self.assertRaisesRegex(ValueError, "SQLite accepted"):
                run("SELECT nth_value(n,1) OVER () FROM t")
            with self.assertRaisesRegex(ValueError, "unexpected SQLite error"):
                run("SELECT n FROM missing")
            result = subprocess.CompletedProcess([], 1, "", "rattlesql: invalid position")
            with patch.object(subprocess, "run", return_value=result):
                self.assertEqual(run(sql), "rattlesql: invalid position")
                for status, out, err in [(1, "[1]\n", "rattlesql: bad"), (0, "", ""),
                                         (-9, "", "rattlesql: killed"), (1, "", "rattlesql: ")]:
                    result.returncode, result.stdout, result.stderr = status, out, err
                    with self.assertRaisesRegex(ValueError, "diagnostic without rows"):
                        run(sql)

    def test_wrong_frame_edge_is_not_the_expected_error(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("CREATE TABLE t(n); INSERT INTO t VALUES(1);")
            sql = "SELECT sum(n) OVER (ORDER BY n ROWS BETWEEN CURRENT ROW AND -1 FOLLOWING) FROM t"
            result = subprocess.CompletedProcess([], 1, "", "rattlesql: negative ROWS offset")
            with patch.object(subprocess, "run", return_value=result) as run:
                with self.assertRaisesRegex(ValueError, "unexpected SQLite error"):
                    dialect.check_invalid(db, "unused", "rows_frame", "rows-negative-literal-offset", sql)
                run.assert_not_called()
                actual = dialect.check_invalid(db, "unused", "rows_frame", "rows-negative-end-offset", sql)
                self.assertEqual(actual, result.stderr)

    def test_comparison(self):
        result = subprocess.CompletedProcess([], 0, '[1,{"hex":"ff"}]\n', "")
        self.assertTrue(dialect.compare(result, [(1, b"\xff")], "SELECT * FROM t"))
        for wrong in ([], [(1.0, b"\xff")], [(1, "ff")]):
            with self.assertRaises(ValueError):
                dialect.compare(result, wrong, "SELECT * FROM t")
        result.returncode = 1
        result.stderr = "rattlesql: unsupported SQL token"
        with self.assertRaises(subprocess.CalledProcessError):
            dialect.compare(result, [], "SELECT * FROM t")
        result.stdout = ""
        self.assertFalse(dialect.compare(result, [], "SELECT * FROM t"))
        result.returncode = -9
        with self.assertRaises(subprocess.CalledProcessError):
            dialect.compare(result, [], "SELECT * FROM t")

    def test_unordered_preserves_multiplicity_and_types(self):
        result = subprocess.CompletedProcess([], 0, '[1]\n[1]\n[2]\n', "")
        expected = [(2,), (1,), (1,)]
        sql = "SELECT k FROM t"
        self.assertEqual(dialect.compare(result, expected, sql), "different order")
        for suffix in (" ORDER BY k", " order\nby k DESC", " LIMIT 3", " LIMIT 3 OFFSET 1"):
            with self.assertRaises(ValueError):
                dialect.compare(result, expected, sql + suffix)
        for wrong in ([(2,), (2,), (1,)], [(2,), (1,), (1.0,)], [(2,), (1,)]):
            with self.assertRaises(ValueError):
                dialect.compare(result, wrong, sql)
