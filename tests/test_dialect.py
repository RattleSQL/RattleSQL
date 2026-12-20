"""The coverage report must fail on wrong answers, even after partial output."""
import subprocess
import sys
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

    def test_comparison(self):
        result = subprocess.CompletedProcess([], 0, '[1,{"hex":"ff"}]\n', "")
        self.assertTrue(dialect.compare(result, [(1, b"\xff")]))
        for wrong in ([], [(1.0, b"\xff")], [(1, "ff")]):
            with self.assertRaises(ValueError):
                dialect.compare(result, wrong)
        result.returncode = 1
        result.stderr = "rattlesql: unsupported SQL token"
        with self.assertRaises(subprocess.CalledProcessError):
            dialect.compare(result, [])
        result.stdout = ""
        self.assertFalse(dialect.compare(result, []))
        result.returncode = -9
        with self.assertRaises(subprocess.CalledProcessError):
            dialect.compare(result, [])
