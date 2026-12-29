"""Move an existing key across one or more SQLite index separators."""
from contextlib import closing
import random
import sqlite3
import unittest

import batches
import experimental
import priority as replay
import test_update as update
import update_demo


def build(path, direction="ASC", *, count=1100, free=True):
    root = update_demo.build_tree(path, direction, count, free)
    image = path.read_bytes()
    page = image[(root-1)*4096:root*4096]
    assert page[0] == 2
    pointer = int.from_bytes(page[12:14], "big")
    first = int.from_bytes(page[pointer:pointer+4], "big")
    last = int.from_bytes(page[8:12], "big")
    return 1, 1 + update.leaf_start(image, b"first-job") // 4096, first, last


def cells(page):
    return int.from_bytes(page[3:5], "big")


class CrossIndex(update.UpdateCase):
    def check_move(self, before, path, reference, torn=False):
        index, table = replay.scans(path)
        after = path.read_bytes()
        pages = [1+i//4096 for i in range(0, len(before), 4096) if before[i:i+4096] != after[i:i+4096]]
        if torn:
            self.assertNotEqual(index, table)
            self.assertEqual([v for v, i in table if i == 1], [3])
            # After the first child write the entry is duplicated or missing.
            keys = [3, 7] if self.direction == "ASC" else []
            self.assertEqual([v for v, i in index if i == 1], [7] if len(pages) == 2 else keys)
            return
        self.assertEqual(index, table)
        copy = self.root / "reference.db"
        copy.write_bytes(reference)
        self.assertEqual(update.typed(path, ("tasks",)), update.typed(copy, ("tasks",)))
        self.assertEqual(len(after), len(before))
        self.assertEqual(tuple(pages), self.pages)
        for page in self.pages[:2]:
            span = slice((page-1)*4096, page*4096)
            self.assertEqual(after[span], reference[span])
        deltas = (1, -1) if self.direction == "ASC" else (-1, 1)
        for page, delta in zip(self.pages[2:], deltas):
            span = slice((page-1)*4096, page*4096)
            leaf = after[span]
            self.assertEqual(leaf[:3], b"\x0a\0\0")
            self.assertEqual(leaf[7], 0)
            self.assertEqual(cells(leaf), cells(before[span]) + delta)

    def recovered(self, path):
        index, table = replay.scans(path)
        self.assertEqual(index, table)

    def test_interrupt(self):
        for self.direction in ("ASC", "DESC"):
            with self.subTest(direction=self.direction):
                self.path.unlink(missing_ok=True)
                self.pages = build(self.path, self.direction)
                self.interrupt(self.direction, update_demo.MOVE, ("tasks",), self.check_move,
                               recovered=self.recovered, index_pages=2)

    def test_equal_to_separator_priority(self):
        # The new priority equals a root key. Rowid breaks the tie on
        # opposite sides of that key, even when priorities descend.
        for self.direction, target, marker in (("ASC", 1, b"first-job"), ("DESC", 1100, b"job 1100")):
            with self.subTest(direction=self.direction):
                self.path.unlink(missing_ok=True)
                _, _, first, last = build(self.path, self.direction)
                before = self.path.read_bytes()
                self.pages = (1, 1 + update.leaf_start(before, marker) // 4096, first, last)
                with closing(sqlite3.connect(self.path)) as db:
                    keys = db.execute("SELECT priority,id FROM tasks NOT INDEXED "
                                      f"ORDER BY priority {self.direction},id").fetchall()
                if self.direction == "ASC":
                    priority, separator = keys[cells(before[(first-1)*4096:first*4096])]
                    self.assertLess(target, separator)
                else:
                    priority, separator = keys[-1-cells(before[(last-1)*4096:last*4096])]
                    self.assertGreater(target, separator)
                sql = f"UPDATE tasks SET priority={priority} WHERE id={target}"
                reference = self.sqlite_does(sql)
                batches.complete(self.root, "commit", ["update", sql])
                self.check_move(before, self.path, reference)

    def move(self, sql, token):
        self.assertTrue(experimental.update(self.path, sql, expected_counter=token, experimental=True), sql)
        return True

    def test_sqlite_between_moves(self):
        # Exercise all seven widths and both insertion orders. Every fifth
        # edit goes through SQLite on the same file, which can rebalance it.
        rng = random.Random(71853)
        bands = [(0, 1)] + [(-2**n, 2**n - 1) for n in (7, 15, 23, 31, 47, 63)]
        flip = {v: w for lo, hi in bands for v, w in ((lo, hi), (hi, lo))}
        extremes = [-2**63, 2**63-1, 0, -1, 1]
        for order in ("ASC", "DESC"):
            for index_first in (False, True):
                self.path.unlink(missing_ok=True)
                ids = list(range(-995, 996)) + extremes[:2]
                entries = [(k, rng.choice(bands[i % len(bands)])) for i, k in enumerate(ids)]
                rng.shuffle(entries)
                schema = f"CREATE INDEX queue ON tasks(priority {order})"
                with closing(sqlite3.connect(self.path)) as db:
                    db.executescript("""PRAGMA page_size=4096;
                        CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER, body BLOB);""")
                    if index_first:
                        db.execute(schema)
                    db.executemany("INSERT INTO tasks VALUES(?,?,zeroblob(23))", entries)
                    if not index_first:
                        db.execute(schema)
                    db.execute("DELETE FROM tasks WHERE id % 7 = 4")
                    db.commit()
                    values = dict(db.execute("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id"))
                ids = list(values)
                writes = set()
                for step in range(72):
                    key = extremes[step] if step < len(extremes) else rng.choice(ids)
                    priority = flip[values[key]]
                    sql = f"UPDATE tasks SET priority={priority} WHERE id={key}"
                    if step % 5 == 4:
                        with closing(sqlite3.connect(self.path)) as db:
                            db.execute(sql)
                            db.commit()
                    else:
                        before = self.path.read_bytes()
                        token = int.from_bytes(before[24:28], "big")
                        # Only compare_updates can skip an edit, when replaying a
                        # refusal by a previous writer. All 232 must work here.
                        if not self.move(sql, token):
                            self.assertEqual(self.path.read_bytes(), before)
                            self.assertFalse(self.log.exists())
                            continue
                        after = self.path.read_bytes()
                        self.assertEqual(len(before), len(after))
                        writes.add(sum(before[i:i+4096] != after[i:i+4096] for i in range(0, len(before), 4096)))
                    values[key] = priority
                    expected = sorted((p, k) for k, p in values.items())
                    self.assertEqual(replay.scans(self.path), [expected, expected], (order, index_first, step, sql))
                    with closing(sqlite3.connect(self.path)) as db:
                        self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertTrue({3, 4} <= writes <= {3, 4, 5, 6}, writes)

    def test_split_replay(self):
        data = replay.record(self.root, split=True)
        self.assertEqual([(q["jobs"], q["beforePages"], q["sqlitePages"], len(q["stops"]))
                          for q in data["queues"]], [(1400, 11, 11, 8), (1699, 13, 13, 9), (1700, 13, 14, 8)])
        replay.check(data)

    def test_queue_replay(self):
        replay.check(replay.record(self.root))

    def test_redistribute_with_third_leaf(self):
        # The new entry needs seven bytes including its slot. The destination
        # lacks one byte. Only the middle leaf can take the demoted separator.
        _, table, first, last = build(self.path, free=False)
        image = self.path.read_bytes()
        leaf = image[(first-1)*4096:first*4096]
        self.assertEqual(int.from_bytes(leaf[5:7], "big") - 8 - 2*cells(leaf), 6)
        parent, middle = first-1, first+1
        self.assertEqual(last, middle+1)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT rootpage FROM sqlite_schema WHERE name='queue'").fetchone(), (parent,))

        def check(before, path, reference, torn=False):
            after = path.read_bytes()
            self.assertEqual(len(after), len(before))
            pages = [1+i//4096 for i in range(0, len(before), 4096) if before[i:i+4096] != after[i:i+4096]]
            index, rows = replay.scans(path)
            if torn:
                self.assertNotEqual(index, rows)
                self.assertEqual([p for p, i in index if i == 1], [7] if first not in pages else [3, 7])
                self.assertEqual(len(index), len(rows) + (middle in pages))
                return
            self.assertEqual(pages, [1, table, parent, first, middle, last])
            copy = self.root / "reference.db"
            copy.write_bytes(reference)
            self.assertEqual(update.typed(path, ("tasks",)), update.typed(copy, ("tasks",)))
            self.assertEqual(index, rows)
            for n, delta in ((parent, 0), (first, 0), (middle, 1), (last, -1)):
                span = slice((n-1)*4096, n*4096)
                self.assertEqual(cells(after[span]), cells(before[span]) + delta)

        self.interrupt("third", update_demo.MOVE, ("tasks",), check, recovered=self.recovered, index_pages=4)

    def test_boundaries(self):
        for count in (469, 470):
            with self.subTest(count=count):
                self.path.unlink(missing_ok=True)
                self.direction = "ASC"
                self.pages = build(self.path, count=count, free=False)
                last = self.pages[-1]
                before = self.path.read_bytes()
                self.assertEqual(cells(before[(last-1)*4096:last*4096]), count - 468)
                reference = self.sqlite_does(update_demo.MOVE)
                steps = batches.complete(self.root, "commit", ["update", update_demo.MOVE])
                if count == 469:
                    # The source would be empty. Promote a new divider and
                    # put the old one in the single slot on the right.
                    self.assertEqual(steps[6:-3], [f"write-{p}" for p in (1, 3, 5, 6, 7)])
                    after = self.path.read_bytes()
                    self.assertEqual(len(after), len(before))
                    self.assertEqual([cells(after[(n-1)*4096:n*4096]) for n in (5, 6, 7)], [1, 467, 1])
                    copy = self.root / "reference.db"
                    copy.write_bytes(reference)
                    self.assertEqual(replay.scans(self.path), replay.scans(copy))
                    self.assertEqual(update.typed(self.path, ("tasks",)), update.typed(copy, ("tasks",)))
                else:
                    self.check_move(before, self.path, reference)


if __name__ == "__main__":
    unittest.main()
