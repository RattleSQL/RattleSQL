"""Replay a previous writer's exact inputs against the current writer and SQLite."""
import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

import experimental
import update_demo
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


def queues(folder, jobs, baseline):
    path = folder / "transfer.db"
    _, sql, _, pages = update_demo.build_queue(path, jobs)
    before, token = path.read_bytes(), update_demo.counter(path)
    with closing(sqlite3.connect(path)) as db:
        if db.execute(sql).rowcount != 1:
            raise AssertionError(sql)
        db.commit()
    expected = typed(path, ("tasks",))
    rows, table = scans(path)
    if rows != table:
        raise AssertionError("SQLite scans disagree")
    print(f"{jobs:,} jobs · {len(before)//4096} pages · SQLite ends with {path.stat().st_size//4096}")
    writers = (("baseline", baseline), ("candidate", experimental.WRITER))
    times = {name: [] for name, _ in writers}
    changes = {}
    # Alternate who runs first. Neither writer sees the other's layout.
    for i in range(20):
        for name, writer in writers if i % 2 else reversed(writers):
            path.write_bytes(before)
            with patch.object(experimental, "WRITER", writer):
                start = perf_counter_ns()
                ok = experimental.update(path, sql, expected_counter=token, experimental=True)
                times[name].append((perf_counter_ns() - start) / 1e6)
            after = path.read_bytes()
            writes = [1+j//4096 for j in range(0, len(after), 4096) if before[j:j+4096] != after[j:j+4096]]
            if not ok or typed(path, ("tasks",)) != expected or scans(path) != [rows, rows]:
                raise AssertionError((name, sql))
            if name == "candidate" and writes != pages:
                raise AssertionError((writes, pages))
            change = len(after)//4096, writes
            if changes.setdefault(name, change) != change:
                raise AssertionError("unstable page counts")
    for name, ms in times.items():
        size, writes = changes[name]
        print(f"  {name}: {size} pages · wrote {writes} · {len(ms)} commits · median {median(ms):.2f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="previous transactions executable")
    parser.add_argument("--queues", action="store_true", help="compare the three recorded queue sizes")
    args = parser.parse_args()
    baseline = args.baseline.resolve(strict=True)
    if args.queues:
        for jobs in (1400, 1699, 1700):
            with TemporaryDirectory() as tmp:
                queues(Path(tmp), jobs, baseline)
        raise SystemExit(0)
    case = Comparison("test_sqlite_between_moves")
    case.baseline = baseline
    case.counts = Counter()
    case.debug()
    print(f"SQLite {sqlite3.sqlite_version} · {case.counts.total()} attempts · baseline → candidate")
    for (old, new), count in case.counts.most_common():
        print(f"{count:3}  {old} → {new}")
