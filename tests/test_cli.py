"""Observable CLI behavior, including commands that fail after emitting rows."""
import json
from pathlib import Path
import subprocess
import unittest

from support import BINARY, DatabaseCase


class CliTests(DatabaseCase):
    def test_help_and_version_do_not_need_a_database(self):
        for flag in ("--help", "-h", "--version"):
            result = subprocess.run([BINARY, flag], text=True, capture_output=True, timeout=5, check=True)
            self.assertIn("RattleSQL", result.stdout)
            if flag != "--version":
                self.assertIn("--tables", result.stdout)
                self.assertIn("up to 500 placeholders", result.stdout)
            self.assertFalse(result.stderr)
        usage = subprocess.run([BINARY], text=True, capture_output=True, timeout=5)
        self.assertEqual(usage.returncode, 1)
        self.assertIn("usage:", usage.stderr)
        self.assertFalse(usage.stdout)

    def test_discovery_and_read_only(self):
        self.create('''CREATE TABLE "odd""name"(x BLOB);
                       CREATE INDEX i ON "odd""name"(x);
                       CREATE VIEW v AS SELECT * FROM "odd""name";
                       CREATE TABLE t(id INTEGER PRIMARY KEY, note TEXT);
                       INSERT INTO t VALUES (3,'a');''')
        before = (self.file.stat().st_mtime_ns, self.file.read_bytes())
        self.assertEqual([json.loads(r) for r in self.cli("--tables").splitlines()],
                         [['odd"name', 2], ['t', 4]])
        for args in ((), ("--schema",), ("--scan", "t"), ("SELECT * FROM t",)):
            self.cli(*args)
        self.assertEqual(before, (self.file.stat().st_mtime_ns, self.file.read_bytes()))
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    def test_bad_arguments_and_absent_database(self):
        self.assertIn("cannot open", self.cli("--tables", error=True))
        self.assertFalse(self.file.exists())
        self.create("CREATE TABLE t(c)")
        for args in (("--scan",), ("--stats",), ("--tables", "extra"),
                     ("SELECT * FROM absent",), ("--scan", "missing"), ("--schema", "more")):
            self.cli(*args, error=True)

    def test_late_cycle_requires_discarding_rows(self):
        self.create("CREATE TABLE t(x)", 512, [(str(i) * 30,) for i in range(1, 101)])
        data = bytearray(self.file.read_bytes())
        self.assertEqual(data[512], 5)
        data[520:524] = (2).to_bytes(4, "big")  # rightmost child points back to root
        self.file.write_bytes(data)
        result = subprocess.run([BINARY, self.file, "SELECT rowid FROM t ORDER BY rowid"],
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertIn("repeated page", result.stderr)
        rows = result.stdout.splitlines()
        self.assertGreater(len(rows), 0)
        self.assertLess(len(rows), 100)
        self.assertEqual(rows, [f"[{i+1}]" for i in range(len(rows))])

    @unittest.skipUnless(Path("/dev/full").exists(), "needs Linux output fault device")
    def test_output_failure_is_a_cli_error(self):
        self.create("CREATE TABLE t(x)", rows=[(1,)])
        with open("/dev/full", "wb") as sink:
            for args in ((), ("--schema",), ("--scan", "t"), ("SELECT x FROM t",), ("SELECT count(*) FROM t",)):
                result = subprocess.run([BINARY, self.file, *args], text=True, stdout=sink,
                                        stderr=subprocess.PIPE, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertIn("rattlesql: cannot write", result.stderr)
