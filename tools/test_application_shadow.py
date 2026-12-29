"""Guards for the upstream test comparisons, without Docker or downloads."""
import unittest

from application_shadow import compare, ranking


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

    def test_ranking(self):
        rows = [("Q", False, {"same": 4, "RSQL_SQL": 2, "RSQL_BIND": 1, "incomplete": 5}),
                ("Q", True, {"RSQL_SQL": 6}), ("Z", False, {"conversion": 4})]
        suites = {"first": rows + [(str(i), False, {"RSQL_SQL": 5}) for i in range(11)], "second": rows}
        self.assertEqual(ranking(suites, False)[0], ("Q", {"first": 3, "second": 3}))
        self.assertEqual(len(ranking(suites, False)), 12)
        self.assertEqual(ranking(suites, True), [("Q", {"first": 6, "second": 6})])
