"""Grow the first table leaf, alone and in the same commit as the index root."""
from contextlib import closing
import sqlite3
from struct import pack_into, unpack_from
import unittest

import batches
import test_delete_overflow as described
import test_index_insert as insert
import test_index_reuse as reuse
import test_update as update
from test_split_chain import BASE, PAGE

ROOT_PAGES = (1, 2, 3, 4, 5)
ROOTS_PAGES = (*ROOT_PAGES, 6, 7)


def build_root(path, free=0, direction="ASC"):
    # Nine-byte rowids make the table split before the index does.
    sql = insert.populate(path, 177, direction)
    if free:
        reuse.retire(path, free)
    return sql


def build_roots(path, free=0, direction="ASC"):
    # With eight-byte rowids both leaves pay 22 bytes per cell and slot.
    # The 186th job overflows both roots at once.
    sql = insert.populate(path, 185, direction, first=2**49)
    if free:
        reuse.retire(path, free)
    return sql


class DescriptionSplit(described.DescriptionCase):
    def test_four_leaf_window(self):
        # Two jobs share page 5. The new description's 2,606 local
        # bytes fit beside neither one. The job on page 6 also needs
        # a leaf to itself. The two outer leaves must stay untouched.
        update.build(self.path, described.SCHEMA)
        rows = [(0, 3300), (10, 1900), (30, 1900), (40, 2600), (50, 3500)]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT INTO tasks VALUES(?,1,?)", ((k, "x"*n) for k, n in rows))
        before = bytearray(self.path.read_bytes())
        self.assertEqual(unpack_from(">B2xH3xI", before, PAGE), (5, 3, 7))
        # Leave slack on both sides as SQLite can after a deletion.
        for i, high in ((0, 8), (2, 48)):
            slot, = unpack_from(">H", before, PAGE+12+2*i)
            pack_into(">B", before, PAGE+slot+4, high)
        self.path.write_bytes(before)
        original = self.scans(self.path)
        sql = "INSERT INTO tasks VALUES(20,1,'" + "t"*(2600+2*(PAGE-4)) + "')"
        reference = self.root / "control.db"
        reference.write_bytes(self.sqlite_does(sql))
        folder = update.batches_copy(self.root, "four-leaves")
        args = ["insert", sql]
        steps = batches.complete(folder, "commit", args)
        pages = (1, 2, 3, 5, 6, 8, 9, 10, 11)
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
        path = folder / "transfer.db"
        expected = self.scans(reference)
        self.readers(path, reference)
        after = path.read_bytes()
        self.assertEqual(unpack_from(">B2xH3xI", after, PAGE), (5, 5, 7))
        for i, link in enumerate(((4, 8), (5, 10), (6, 20), (8, 30), (9, 48))):
            slot, = unpack_from(">H", after, PAGE+12+2*i)
            self.assertEqual(unpack_from(">IB", after, PAGE+slot), link)
        for n in (4, 7):
            self.assertEqual(after[(n-1)*PAGE:n*PAGE], before[(n-1)*PAGE:n*PAGE])
        self.assertEqual(unpack_from(">I", after, 9*PAGE), (11,))
        self.assertEqual(unpack_from(">I", after, 10*PAGE), (0,))
        reuse.check_cuts(self, "four", args, bytes(before), after, original, expected, pages, self.scans)


class TableRoot(insert.InsertCase):
    def test_validate_integer_pairs_and_routes(self):
        # A scan projecting only the priority overlooks the rowid alias.
        sql = build_roots(self.path)
        data = bytearray(self.path.read_bytes())
        slot, = unpack_from(">H", data, PAGE+8)
        cell = PAGE + slot
        self.assertEqual(data[cell+9:cell+12], bytes([3, 0, 6]))
        data[cell+10] = 8
        self.path.write_bytes(data)
        with self.subTest("alias"):
            self.refuse(sql, "expected a local integer pair")

        # The last key in the left child must be reachable by point seek,
        # even if the insert only changes the right child and the index.
        self.path.unlink()
        sql = insert.build_insert(self.path, free=0)
        data = bytearray(self.path.read_bytes())
        slot, = unpack_from(">H", data, PAGE+12)
        self.assertEqual(data[PAGE+slot+12], 176)
        data[PAGE+slot+12] = 175
        self.path.write_bytes(data)
        with self.subTest("rowid bound"):
            self.refuse(sql, "invalid table divider")

    def test_first_split(self):
        for free, children in ((0, (4, 5)), (1, (4, 5)), (2, (5, 4)), (4, (5, 6))):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.split(build_root, 178, free, direction, children)

    def test_simultaneous_splits(self):
        # Allocate the index pair first. Consume page 4 only after its leaves.
        for free, children in (
            (0, (4, 5, 6, 7)), (1, (4, 5, 6, 7)), (2, (5, 4, 6, 7)),
            (3, (5, 6, 4, 7)), (4, (5, 6, 7, 4)), (6, (5, 6, 7, 8)),
        ):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.split(build_roots, 186, free, direction, children)

    def split(self, build, count, free, direction, children):
        self.path.unlink(missing_ok=True)
        sql = build(self.path, free, direction)
        before = self.path.read_bytes()
        self.assertEqual(unpack_from(">III", before, 28), (3+free, 4 if free else 0, free))
        for base, kind in ((PAGE, 13), (2*PAGE, 10)):
            self.assertEqual(unpack_from(">B2xH", before, base), (kind, count-1))
        original = self.scans(self.path)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        label = f"grow-{count}-{direction}-{free}"
        folder = update.batches_copy(self.root, label)
        args = ["insert", sql]
        steps = batches.complete(folder, "commit", args)
        path = folder / "transfer.db"
        rows = self.readers(path, reference)
        self.assertEqual(len(rows), count)
        after = path.read_bytes()
        pages = tuple(range(1, max(children)+1))
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
        self.assertEqual(len(after), (3+max(free, len(children)))*PAGE)
        self.assertEqual(after[24:40], reference.read_bytes()[24:40])
        if free > len(children):
            # One old leaf stays on the trunk with all of its bytes intact.
            self.assertEqual(unpack_from(">III", after, 3*PAGE), (0, 1, 3+free))
            self.assertEqual(after[-PAGE:], before[-PAGE:])
        if len(children) == 2:
            key = b"\x88" + b"\x80"*7 + bytes([88])  # BASE+88
            self.assertEqual(unpack_from(">B2xH", after, 2*PAGE), (10, count))
        else:
            key = b"\x81" + b"\x80"*6 + bytes([92])  # 2**49+92
            left, right = children[:2]
            self.assertEqual(unpack_from(">B2xH3xI", after, 2*PAGE), (2, 1, right))
            slot, = unpack_from(">H", after, 2*PAGE+12)
            self.assertEqual(unpack_from(">I4Bqq", after, 2*PAGE+slot), (left, 19, 3, 6, 6, *rows[93]))
            for page, size in ((left, 93), (right, 92)):
                self.assertEqual(unpack_from(">B2xH", after, (page-1)*PAGE), (10, size))
        self.check_divider(after, count//2, key, count, children[-2:])
        reuse.check_cuts(self, label, args, before, after, original, rows, pages, self.scans)

        # A SQLite insert reaches the new left child and ties the first priority.
        for target in (path, reference):
            with closing(sqlite3.connect(target)) as db:
                db.execute(insert.statement(-1, BASE))
                db.commit()
        self.assertEqual(len(self.readers(path, reference)), count+1)

    def test_negative_bound(self):
        # All priorities tie. The new minimum pushes -1 into the right
        # child and leaves the copy of -2 in the parent.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(insert.TABLE)
            ids = (*range(-89, 0), *range(BASE, BASE+88))
            db.executemany("INSERT INTO tasks VALUES(?,?)", ((key, BASE) for key in ids))
            db.execute('CREATE INDEX "by priority" ON tasks(priority DESC)')
            db.commit()
        reuse.retire(self.path, 2, survivor=True)
        before = self.path.read_bytes()
        sql = insert.statement(-2**63, BASE)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        steps = batches.complete(self.root, "commit", ["insert", sql])
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in ROOT_PAGES])
        after = self.path.read_bytes()
        self.assertEqual(after[5*PAGE:], before[5*PAGE:])  # survivor
        self.check_divider(after, 89, b"\xff"*8 + b"\xfe", 178, (5, 4))
        self.assertEqual(self.readers(self.path, reference)[88:90], [(BASE, -2), (BASE, -1)])

    def test_split_between_untouched_leaves(self):
        # Four full leaves. Replace the third maximum with a lower
        # ticket, leaving its old inclusive bound in the parent.
        lost = BASE + 2*530
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(insert.TABLE)
            db.executemany("INSERT INTO tasks VALUES(?,?)", ((BASE+2*i, BASE+3*i) for i in range(708)))
            db.execute('CREATE INDEX "by priority" ON tasks(priority)')
            db.execute("DELETE FROM tasks WHERE id=?", (lost,))
            db.execute(insert.statement(lost-3, BASE))
            db.commit()

        def divider(image, i):
            at, = unpack_from(">H", image, PAGE+12+2*i)
            return unpack_from(">I9s", image, PAGE+at)

        before = self.path.read_bytes()
        self.assertEqual(unpack_from(">B2xH3xI", before, PAGE), (5, 3, 6))
        upper = b"\x88" + b"\x80"*6 + b"\x84\x24"
        self.assertEqual(divider(before, 2), (5, upper))
        sql = insert.statement(BASE+399, BASE)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["insert", sql])
        after = self.path.read_bytes()
        self.assertEqual(unpack_from(">B2xH3xI", after, PAGE), (5, 4, 6))
        self.assertEqual(divider(after, 0), divider(before, 0))
        self.assertEqual(divider(after, 3), (len(after)//PAGE, upper))
        for page in (3, 6):
            self.assertEqual(after[(page-1)*PAGE:page*PAGE], before[(page-1)*PAGE:page*PAGE])
        self.assertEqual(len(self.readers(self.path, reference)), 709)

        # SQLite must be able to refill the old maximum in the new leaf.
        for path in (self.path, reference):
            with closing(sqlite3.connect(path)) as db:
                db.execute(insert.statement(lost, -BASE))
                db.commit()
        self.assertEqual(len(self.readers(self.path, reference)), 710)

    def test_bad_fourth_allocation(self):
        sql = build_roots(self.path, free=5)
        damaged = bytearray(self.path.read_bytes())
        # The last table allocation would overwrite the new left index child.
        pack_into(">I", damaged, 3*PAGE+20, 5)
        self.path.write_bytes(damaged)
        self.refuse(sql, "invalid freelist trunk")


if __name__ == "__main__":
    unittest.main()
