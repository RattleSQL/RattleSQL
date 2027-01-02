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


def by_priority(path):
    from test_index_update import ordered

    with closing(sqlite3.connect(path)) as db:
        return [ordered(db, hint) for hint in ('INDEXED BY "by priority"', "NOT INDEXED")]


def queue_edits(baseline, *, growth=False):
    """Compare a fixed set of previously refused edits from the crash model."""
    from power import EDITS

    full = "the new row would split the leaf"
    child = "DELETE requires a table root leaf"
    pair = "need two integer columns and one ordinary index"
    cases = (
        ("fourth append", full), ("fourth reuse", full),
        ("long job", "unsupported SQL or table definition"), ("unique", "an index uses this column"),
        ("spill append", pair), ("spill reuse", pair),
    ) if growth else (
        ("first table split", full), ("four children", full), ("third append", full), ("both reuse", full),
        ("tied divider", child), ("join both", child), ("fold both", child),
        ("widen", "the new value has a different size"), ("long body", "the row uses overflow pages"),
    )
    for name, reason in cases:
        build, writes, *_ = EDITS[name]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "transfer.db"
            sql = build(path)
            measure(path, sql, name, baseline, writes, by_priority, reason, queue_edit=True)


def reuse(baseline):
    from test_index_ownership import build_mixed, WRITES
    from test_index_reuse import build_reuse, build_leaf, PAGES, LEAF_PAGES
    from test_singleton import build_collapse, build_merge, build_eight, COLLAPSE_PAGES, MERGE_PAGES, EIGHT_PAGES

    no_leaf = "index split needs at most one free page and no auto-vacuum"
    no_merge = "the index move would empty a leaf"
    for name, build, writes, refusal in (
        ("trunk", build_reuse, PAGES, None),
        ("leaf", build_leaf, LEAF_PAGES, no_leaf),
        ("merge", build_merge, MERGE_PAGES, no_merge),
        ("collapse", build_collapse, COLLAPSE_PAGES, no_merge),
        ("rotate five leaves", build_eight, EIGHT_PAGES, no_merge),
        ("mixed trees", build_mixed, WRITES, no_leaf),
    ):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "transfer.db"
            sql = build(path)
            measure(path, sql, name, baseline, writes, by_priority, refusal)


def measure(path, sql, label, baseline, pages, read=scans, refusal=None, *, queue_edit=False):
    def layout(data):
        free = int.from_bytes(data[36:40], "big")
        return f"{len(data)//4096} pages ({free} free)"

    def results():
        # typed also requires integrity_check to pass.
        tasks = typed(path, ("tasks",))
        index, table = read(path)
        if index != table:
            raise AssertionError("scans disagree")
        return tasks, table

    edit = {"UPDATE": experimental.update, "INSERT": experimental.insert,
            "DELETE": experimental.delete}[sql.split()[0].upper()]
    inode = path.stat().st_ino
    before, token = path.read_bytes(), update_demo.counter(path)
    with closing(sqlite3.connect(path)) as db:
        if db.execute(sql).rowcount != 1:
            raise AssertionError(sql)
        db.commit()
    expected = results()
    sqlite_layout = layout(path.read_bytes())
    print(f"{label} · {layout(before)} · SQLite ends with {sqlite_layout}")
    writers = (("baseline", baseline), ("candidate", experimental.WRITER))
    times = {name: [] for name, _ in writers}
    changes = {}
    refused = False
    # Alternate who runs first. Neither writer sees the other's layout.
    for i in range(20):
        for name, writer in writers if i % 2 else reversed(writers):
            path.write_bytes(before)
            with patch.object(experimental, "WRITER", writer):
                start = perf_counter_ns()
                try:
                    ok = edit(path, sql, expected_counter=token, experimental=True)
                except experimental.Refused as error:
                    if name != "baseline" or str(error) != refusal:
                        raise
                    if path.read_bytes() != before or list(path.parent.iterdir()) != [path]:
                        raise AssertionError("refused edit left changes")
                    refused = True
                    continue
                times[name].append((perf_counter_ns() - start) / 1e6)
            if path.stat().st_ino != inode or list(path.parent.iterdir()) != [path]:
                raise AssertionError("commit replaced the file or left a sidecar")
            after = path.read_bytes()
            writes = [1+j//4096 for j in range(0, len(after), 4096) if before[j:j+4096] != after[j:j+4096]]
            if not ok or results() != expected:
                raise AssertionError((name, sql))
            if name == "candidate" and writes != list(pages):
                raise AssertionError((writes, pages))
            if name == "candidate" and label == "rotate five leaves":
                if layout(after) != sqlite_layout or after[32:40] != before[32:40]:
                    raise AssertionError("five-leaf move consumed a free page")
            if queue_edit:
                if name == "baseline":
                    raise AssertionError(f"{label}: expected the baseline refusal")
                if layout(after) != sqlite_layout or len(after) % 4096:
                    raise AssertionError((label, len(after), layout(after), sqlite_layout))
            change = layout(after), writes
            if changes.setdefault(name, change) != change:
                raise AssertionError("unstable page counts")
    if refused:
        if times.pop("baseline"):
            raise AssertionError("inconsistent baseline refusal")
        print(f"  baseline refused · {refusal}")
    for name, ms in times.items():
        size, writes = changes[name]
        print(f"  {name}: {size} · wrote {writes} · {len(ms)} commits · median {median(ms):.2f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="previous transactions executable")
    fixtures = parser.add_mutually_exclusive_group()
    fixtures.add_argument("--queues", action="store_true", help="compare the three recorded queue sizes")
    fixtures.add_argument("--reuse", action="store_true", help="compare six freelist and merge cases")
    fixtures.add_argument("--queue-edits", action="store_true", help="compare nine indexed edits with v0.3.2")
    fixtures.add_argument("--queue-growth", action="store_true", help="compare six edits with the M54 writer")
    args = parser.parse_args()
    baseline = args.baseline.resolve(strict=True)
    if args.queue_edits or args.queue_growth:
        queue_edits(baseline, growth=args.queue_growth)
        raise SystemExit(0)
    if args.reuse:
        reuse(baseline)
        raise SystemExit(0)
    if args.queues:
        for jobs in (1400, 1699, 1700):
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "transfer.db"
                _, sql, _, pages = update_demo.build_queue(path, jobs)
                measure(path, sql, f"{jobs:,} jobs", baseline, pages)
        raise SystemExit(0)
    case = Comparison("test_sqlite_between_moves")
    case.baseline = baseline
    case.counts = Counter()
    case.debug()
    print(f"SQLite {sqlite3.sqlite_version} · {case.counts.total()} attempts · baseline → candidate")
    for (old, new), count in case.counts.most_common():
        print(f"{count:3}  {old} → {new}")
