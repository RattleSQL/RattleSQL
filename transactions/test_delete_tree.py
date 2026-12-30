"""Finish a job below the table root or in the middle of a priority index."""
from contextlib import closing
import json
import sqlite3
from struct import pack_into, unpack_from
import subprocess
import unittest

import batches
import crash
import test_index_delete as delete
import test_index_insert as insert
import test_index_reuse as reuse
import test_update as update
from test_split_chain import BASE, PAGE

LEAF_PAGES = (1, 3, 7)
DIVIDER_PAGES = (1, 4, 6, 7)


def statement(key):
    return f"DELETE FROM tasks WHERE id={key}"


def build_divider(path, direction="ASC"):
    # Turso InteriorNodeReplacement. Three jobs with identical priorities
    # land on the left child, parent and right child, in signed id order.
    step = 3 if direction == "ASC" else -3
    with closing(sqlite3.connect(path)) as db:
        db.execute(delete.TABLE)
        db.executemany("INSERT INTO tasks VALUES(?,?)",
                       ((BASE+i, BASE+step*(184 if 183 <= i <= 185 else i)) for i in range(355)))
        db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
        db.commit()
    return statement(BASE+184)


def build_leaf(path, direction="ASC"):
    build_divider(path, direction)
    return statement(BASE+176)


class DeleteTree(delete.DeleteCase):
    def readers(self, path, expected):
        self.assertEqual(self.scans(path), expected)
        for query, rows in (
            (["--index", "by priority"], expected),
            (["SELECT priority,id FROM tasks NOT INDEXED ORDER BY id"], sorted(expected, key=lambda r: r[1])),
        ):
            out = subprocess.check_output([crash.READER, path, *query], timeout=10)
            self.assertEqual([tuple(json.loads(line)) for line in out.splitlines()], rows)

    def divider(self, data, row, priority):
        root = data[5*PAGE:6*PAGE]
        self.assertEqual(unpack_from(">B2xH3xI", root), (2, 1, 8))
        slot, = unpack_from(">H", root, 12)
        self.assertEqual(unpack_from(">I4Bqq", root, slot), (7, 19, 3, 6, 6, priority, BASE+row))

    def test_leaves_and_dividers(self):
        for build, row, pages in ((build_leaf, 176, LEAF_PAGES), (build_divider, 184, DIVIDER_PAGES)):
            for direction in ("ASC", "DESC"):
                with self.subTest(row=row, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build(self.path, direction)
                    before = self.path.read_bytes()
                    priority = BASE + 184*(3 if direction == "ASC" else -3)
                    self.divider(before, 184, priority)
                    old = self.scans(self.path)
                    self.assertEqual([job for p, job in old if p == priority], [BASE+183, BASE+184, BASE+185])
                    reference = self.root / "control.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    new = self.scans(reference)
                    self.assertEqual(new, old[:row]+old[row+1:])
                    label = direction + str(row)
                    folder = update.batches_copy(self.root, label)
                    path = folder / "transfer.db"
                    args = ["delete", sql]
                    batches.complete(folder, "commit", args)
                    self.readers(path, new)
                    after = path.read_bytes()
                    self.divider(after, 183 if row == 184 else 184, priority)
                    self.assertEqual(len(after), 8*PAGE)
                    self.assertEqual(after[:PAGE], reference.read_bytes()[:PAGE])
                    self.assertEqual(after[PAGE:2*PAGE], before[PAGE:2*PAGE])
                    self.assertEqual(unpack_from(">B2xH", after, 6*PAGE), (10, 183))
                    reuse.check_cuts(self, label, args, before, after, old, new, pages, self.scans)

                    # A stale table bound must still route the exact rowid to its
                    # original child. Let both engines restore this row in turn.
                    with closing(sqlite3.connect(path)) as db:
                        db.execute("INSERT INTO tasks VALUES(?,?)", (BASE+row, old[row][0]))
                        db.commit()
                    self.readers(path, old)
                    batches.complete(folder, "commit", args)
                    self.readers(path, new)
                    batches.complete(folder, "commit", ["insert", insert.statement(BASE+row, old[row][0])])
                    self.readers(path, old)

    def test_signed(self):
        # The left bound is negative and both extremes occur in a tied run.
        ids = [-(2**63), *range(-BASE, -BASE+180), *range(BASE, BASE+170), 2**63-1]
        for direction in ("ASC", "DESC"):
            self.path.unlink(missing_ok=True)
            with closing(sqlite3.connect(self.path)) as db:
                db.execute(delete.TABLE)
                db.executemany("INSERT INTO tasks VALUES(?,?)", ((key, BASE+i%3) for i, key in enumerate(ids)))
                db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
                db.commit()
            for key in (ids[176], ids[0], ids[-1]):
                with self.subTest(direction=direction, key=key):
                    sql = statement(key)
                    reference = self.root / "control.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    batches.complete(self.root, "commit", ["delete", sql])
                    self.readers(self.path, self.scans(reference))
                    self.refuse(sql, "no such row")

    def test_full_parent(self):
        # As in test_chain_parent, 185 dividers fill exactly 4,084 bytes.
        # The predecessor requires an extra byte. Only the successor fits
        # with a three-byte rowid. Widen that too and we need a third level.
        for fits in (True, False):
            self.path.unlink(missing_ok=True)
            widths = {i*228-1: w for i, w in enumerate((8, 8, 8, 6, 3, 3, 6), 1)}
            if fits:
                widths[5*228] = 3

            def key(i):
                return (1 << (8*widths.get(i, 4)-2)) + i

            with closing(sqlite3.connect(self.path)) as db:
                db.execute(delete.TABLE)
                db.executemany("INSERT INTO tasks VALUES(?,?)", ((key(i), BASE+3*i) for i in range(228*185)))
                db.execute('CREATE INDEX "by priority" ON tasks(priority)')
                db.commit()
                n, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='by priority'").fetchone()
            before = self.path.read_bytes()
            root = before[(n-1)*PAGE:n*PAGE]
            self.assertEqual(unpack_from(">BHHH", root), (2, 0, 185, 12+2*185))
            slot, = unpack_from(">H", root, 12+2*4)
            left, = unpack_from(">I", root, slot)
            row = 5*228-1
            self.assertEqual(int.from_bytes(root[slot+16:slot+19], "big"), key(row))
            sql = statement(key(row))
            if not fits:
                self.refuse(sql, "DELETE needs an index rebalance")
                continue
            expected = self.root / "control.db"
            expected.write_bytes(self.sqlite_does(sql))
            batches.complete(self.root, "commit", ["delete", sql])
            after = self.path.read_bytes()
            self.assertEqual(len(after), len(before))
            self.assertEqual(after[(left-1)*PAGE:left*PAGE], before[(left-1)*PAGE:left*PAGE])
            rebuilt = after[(n-1)*PAGE:n*PAGE]
            slot, = unpack_from(">H", rebuilt, 12+2*4)
            self.assertEqual(unpack_from(">I4Bq", rebuilt, slot), (left, 14, 3, 6, 3, BASE+3*(row+1)))
            self.assertEqual(int.from_bytes(rebuilt[slot+16:slot+19], "big"), key(row+1))
            self.assertEqual(self.scans(self.path), self.scans(expected))

    def test_singletons(self):
        build_divider(self.path)
        self.refuse(statement(BASE+354), "DELETE would empty a table child")
        self.path.unlink()
        insert.populate(self.path, 186, "ASC")
        self.refuse(statement(BASE+185), "DELETE would empty an index child")

    def test_damage(self):
        sql = build_divider(self.path)
        reuse.retire(self.path, 2)
        original = self.path.read_bytes()
        slot, = unpack_from(">H", original, PAGE+12)
        for at, value in (
            (PAGE+slot+12, 175),  # upper bound misses the largest left row
            (PAGE+slot+12, 177),  # bound also claims the smallest right row
            (PAGE+7, 1),         # undeclared gap in table root
            (4*PAGE+7, 1),       # untouched table sibling
            (7*PAGE+7, 1),       # untouched index sibling
        ):
            with self.subTest(at=at, value=value):
                image = bytearray(original)
                image[at] = value
                self.path.write_bytes(image)
                self.refuse(sql)
        image = bytearray(original)
        pack_into(">I", image, 8*PAGE+8, 7)  # donor is on the freelist
        self.path.write_bytes(image)
        self.refuse(sql, "invalid freelist trunk")


if __name__ == "__main__":
    unittest.main()
