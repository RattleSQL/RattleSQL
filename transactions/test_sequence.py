"""Keep two short histories in the ordinary crash suite."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

import sequence


class Sequences(unittest.TestCase):
    def test_constraints_without_error_codes(self):
        for kind in ("UNIQUE", "CHECK"):
            error = sqlite3.IntegrityError(f"{kind} constraint failed: items.rank")
            self.assertEqual(sequence.constraint(error), kind)
        with self.assertRaisesRegex(AssertionError, "unexpected constraint"):
            sequence.constraint(sqlite3.IntegrityError("NOT NULL constraint failed: items.value"))

    def test_restarts_across_batches(self):
        for seed in (1949, 798):
            with self.subTest(seed=seed):
                counts = sequence.run(seed, 64)
                self.assertEqual(counts["kills"], 36)
                self.assertEqual(counts["restarts"], 32)
                self.assertEqual(counts["commit"] + counts["lost-ack"], 20)
                self.assertEqual(counts["rollback"], 8)
                self.assertEqual(counts["UNIQUE"] + counts["CHECK"], 8)
                self.assertGreater(counts["grow"], 0)
                self.assertGreater(counts["shrink"], 0)

    def test_repeated_index_resizes(self):
        for boundary in (185, 371):
            with self.subTest(boundary=boundary):
                supplied = sequence.run(1949, 32, boundary=boundary)
                direct = sequence.run(1949, 32, from_file=True, boundary=boundary)
                self.assertEqual(supplied, direct)
                self.assertEqual((direct["grow"], direct["shrink"]), (5, 5))
                self.assertEqual((direct["kills"], direct["restarts"]), (18, 16))
                self.assertEqual((direct["lost-ack"], direct["UNIQUE"]), (2, 4))

    def test_report_combines_independent_databases(self):
        script = Path(__file__).with_name("sequence.py")
        raw = subprocess.check_output([sys.executable, script, "--seeds", "2", "--seed", "0",
                                       "--steps", "16", "--from-file", "--json"], timeout=30)
        report = json.loads(raw)
        self.assertEqual(report["seeds"], 2)
        self.assertEqual(report["first_seed"], 0)
        self.assertEqual(report["steps_per_seed"], 16)
        self.assertTrue(report["from_file"])
        self.assertEqual(report["counts"]["restarts"], 16)
        self.assertEqual(report["counts"]["kills"], 18)
