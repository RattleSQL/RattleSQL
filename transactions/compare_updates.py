"""Replay a previous writer's exact inputs against the current writer and SQLite."""
import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

import experimental
from priority import scans
from test_index_cross import CrossIndex
from test_update import typed


class Comparison(CrossIndex):
    def probe(self, sql, token):
        # Only the baseline writer may change the input to the next step.
        before = self.path.read_bytes()
        with TemporaryDirectory() as folder:
            candidate = Path(folder) / "transfer.db"
            candidate.write_bytes(before)
            try:
                changed = experimental.update(candidate, sql, expected_counter=token, experimental=True)
            except experimental.Refused as error:
                self.assertIn(str(error), ("cannot update a promoted index key",
                                           "the index move would split a leaf"))
                self.assertEqual(candidate.read_bytes(), before)
                self.assertEqual(list(candidate.parent.iterdir()), [candidate])
                return str(error)
            self.assertTrue(changed, sql)
            reference = Path(folder) / "reference.db"
            reference.write_bytes(before)
            with closing(sqlite3.connect(reference)) as db:
                self.assertEqual(db.execute(sql).rowcount, 1)
                db.commit()
            # typed also checks integrity. Compare the index and table scans separately.
            self.assertEqual(typed(candidate, ("tasks",)), typed(reference, ("tasks",)), sql)
            self.assertEqual(scans(candidate), scans(reference), sql)
            return "matched"

    def move(self, sql, token):
        result = self.probe(sql, token)
        with patch.object(experimental, "WRITER", self.baseline):
            try:
                changed = super().move(sql, token)
            except experimental.Refused as error:
                self.assertIn(str(error), ("cannot update a promoted index key",
                                           "the index move would split a leaf"))
                self.counts[str(error), result] += 1
                return False
        self.counts["matched", result] += 1
        self.assertEqual(result, "matched", f"lost a supported edit: {sql}")
        return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="previous transactions executable")
    case = Comparison("test_sqlite_between_moves")
    case.baseline = parser.parse_args().baseline.resolve(strict=True)
    case.counts = Counter()
    case.debug()
    print(f"SQLite {sqlite3.sqlite_version} · {case.counts.total()} attempts · baseline → candidate")
    for (old, new), count in case.counts.most_common():
        print(f"{count:3}  {old} → {new}")
