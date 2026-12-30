"""Guards for the upstream test comparisons, without Docker or downloads."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from application_shadow import SUITES, compare, ranking, run


class Comparisons(unittest.TestCase):
    def test_outcomes(self):
        control = dict(tests={"passed": 1}, fingerprint="a", sqlite="sqlite", python="python")
        experiment = dict(control, shapes=[("SELECT ?", False, {"same": 1})])
        compare(control, experiment)
        with self.assertRaisesRegex(RuntimeError, "fingerprint"):
            compare(control, dict(experiment, fingerprint="b"))
        for counts in ({"incomplete": 1}, {"same": 1, "different": 1}):
            with self.assertRaises(RuntimeError):
                compare(control, dict(experiment, shapes=[("SELECT ?", True, counts)]))

    def test_rebuild_between_suites(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".local").mkdir()
            output = root / "reader.so"
            output.write_bytes(b"first")
            seen = []

            def measure(name, library, digest):
                output.write_bytes(b"rebuilt")
                self.assertEqual(library.read_bytes(), b"first")
                self.assertEqual(digest, sha256(b"first").hexdigest())
                seen.append(library)
                return []

            with patch("package.ROOT", root), patch.dict(os.environ, RATTLESQL_LIB=str(output)), \
                    patch("application_shadow.measure", measure):
                self.assertEqual(list(run("all")), list(SUITES))
            self.assertEqual(len(set(seen)), 1)
            self.assertFalse(seen[0].exists())

    def test_ranking(self):
        rows = [("Q", False, {"same": 4, "RSQL_SQL": 2, "RSQL_BIND": 1, "incomplete": 5}),
                ("Q", True, {"RSQL_SQL": 6}), ("Z", False, {"conversion": 4})]
        suites = {"first": rows + [(str(i), False, {"RSQL_SQL": 5}) for i in range(11)], "second": rows}
        self.assertEqual(ranking(suites, False)[0], ("Q", {"first": 3, "second": 3}))
        self.assertEqual(len(ranking(suites, False)), 12)
        self.assertEqual(ranking(suites, True), [("Q", {"first": 6, "second": 6})])
