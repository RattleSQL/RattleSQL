"""Remove the last job on a child page, then reuse the returned pages."""
from contextlib import closing
import sqlite3
from struct import pack_into, unpack_from
import unittest

import batches
import test_index_delete as delete
import test_index_insert as insert
import test_index_reuse as reuse
import test_update as update
from test_delete_tree import statement
from test_split_chain import BASE, PAGE

INDEX_PAGES = (1, 4, 5, 6, 7)
MERGE_PAGES = (1, 5, 6, 8, 9)
TABLE_PAGES = (1, 2, 3, 4, 5)
PRUNE_PAGES = (1, 2, 5, 8)
MERGES_PAGES = (1, 2, 5, 6, 8, 9)
COLLAPSE_PAGES = (1, 2, 3, 4, 5, 6, 7)
TRUNK_PAGES = (*COLLAPSE_PAGES, 8)


def build_index(path, direction="ASC"):
    # Turso test_delete_balancing. The final index child has only one
    # record, while the last table page retains another eight rows.
    insert.populate(path, 186, direction)
    return statement(BASE+185)


def build_merge(path, direction="ASC"):
    insert.populate(path, 372, direction)
    return statement(BASE+371)


def build_rotate(path, direction="ASC"):
    sql = build_index(path, direction)
    # Fill the donor without touching the singleton on the right. The
    # remaining 186 entries need both leaves, even after the deletion.
    with closing(sqlite3.connect(path)) as db:
        db.execute("INSERT INTO tasks VALUES(?,?)", (BASE+186, BASE))
        db.commit()
    return sql


def build_table(path, direction="ASC"):
    insert.populate(path, 178, direction)
    return statement(BASE+177)


def build_prune(path, direction="ASC"):
    insert.populate(path, 355, direction)
    return statement(BASE+354)


def build_merges(path, direction="ASC"):
    # Four shorter rowids let one more job fit on the first table
    # page. Both trees now end with a one-record third child.
    insert.populate(path, 372, direction, first=insert.FIRST)
    return statement(insert.FIRST+371)


def build_collapse(path, free=0, direction="ASC"):
    # Eight-byte rowids and priorities make the first 185 jobs fit
    # in a single leaf on both sides. Return all four children at once.
    first = 2**49
    insert.populate(path, 186, direction, first=first)
    if free:
        reuse.retire(path, free)
    return statement(first+185)


def build_trunk(path, direction="ASC"):
    return build_collapse(path, 2, direction)


# Same layouts for the power model and syscall tests. Build, written
# pages, starting page count, new freelist head and new free count.
MERGES = {
    "fold index": (build_index, INDEX_PAGES, 7, 6, 2),
    "join index": (build_merge, MERGE_PAGES, 9, 9, 1),
    "rebalance": (build_rotate, INDEX_PAGES, 7, 0, 0),
    "fold table": (build_table, TABLE_PAGES, 5, 4, 2),
    "prune": (build_prune, PRUNE_PAGES, 8, 5, 1),
    "join both": (build_merges, MERGES_PAGES, 9, 9, 2),
    "fold both": (build_collapse, COLLAPSE_PAGES, 7, 6, 4),
    "extend trunk": (build_trunk, TRUNK_PAGES, 9, 8, 6),
}


class DeleteMerge(delete.DeleteCase):
    def edit(self, build, direction, pages, **kwargs):
        self.path.unlink(missing_ok=True)
        sql = build(self.path, direction=direction, **kwargs)
        before = self.path.read_bytes()
        old = self.scans(self.path)
        reference = self.root / "control.db"
        reference.write_bytes(self.sqlite_does(sql))
        new = self.scans(reference)
        label = f"{build.__name__}-{direction}-{kwargs.get('free', 0)}"
        folder = update.batches_copy(self.root, label)
        args = ["delete", sql]
        path = folder / "transfer.db"
        steps = batches.complete(folder, "commit", args)
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
        self.readers(path, new)
        after = path.read_bytes()
        self.assertEqual(len(after), len(before))
        reuse.check_cuts(self, label, args, before, after, old, new, pages, self.scans)

        # SQLite may choose a different sibling and layout. It must still
        # be able to reclaim the deleted id without losing adjacent ties.
        job, = set(old) - set(new)
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO tasks VALUES(?,?)", (job[1], job[0]))
            db.commit()
        self.readers(path, old)
        return after

    def test_index_child(self):
        for direction in ("ASC", "DESC"):
            for build in (build_index, build_merge, build_rotate):
                with self.subTest(direction=direction, build=build.__name__):
                    pages = MERGE_PAGES if build is build_merge else INDEX_PAGES
                    data = self.edit(build, direction, pages)
                    if build is build_index:
                        self.assertEqual(unpack_from(">III", data, 28), (7, 6, 2))
                        self.assertEqual(unpack_from(">B2xH", data, 4*PAGE), (10, 185))
                        self.assertEqual(unpack_from(">III", data, 5*PAGE), (0, 1, 7))
                        self.assertEqual(data[6*PAGE:], bytes(PAGE))
                    elif build is build_merge:
                        self.assertEqual(unpack_from(">III", data, 28), (9, 9, 1))
                        self.assertEqual(unpack_from(">B2xH3xI", data, 5*PAGE), (2, 1, 8))
                        self.assertEqual(unpack_from(">B2xH", data, 7*PAGE), (10, 185))
                        self.assertEqual(data[8*PAGE:], bytes(PAGE))
                    else:
                        self.assertEqual(unpack_from(">III", data, 28), (7, 0, 0))
                        self.assertEqual(unpack_from(">B2xH3xI", data, 4*PAGE), (2, 1, 7))
                        self.assertEqual(unpack_from(">B2xH", data, 5*PAGE), (10, 184))
                        self.assertEqual(unpack_from(">B2xH", data, 6*PAGE), (10, 1))

    def test_table_child(self):
        for direction in ("ASC", "DESC"):
            for build, pages in ((build_table, TABLE_PAGES), (build_prune, PRUNE_PAGES),
                                 (build_merges, MERGES_PAGES)):
                with self.subTest(direction=direction, build=build.__name__):
                    data = self.edit(build, direction, pages)
                    if build is build_table:
                        self.assertEqual(unpack_from(">III", data, 28), (5, 4, 2))
                        self.assertEqual(unpack_from(">B2xH", data, PAGE), (13, 177))
                        self.assertEqual(unpack_from(">III", data, 3*PAGE), (0, 1, 3))
                        continue
                    self.assertEqual(unpack_from(">B2xH3xI", data, PAGE), (5, 1, 4))
                    if build is build_prune:
                        self.assertEqual(unpack_from(">III", data, 28), (8, 5, 1))
                        self.assertEqual(data[4*PAGE:5*PAGE], bytes(PAGE))
                    else:
                        self.assertEqual(unpack_from(">III", data, 28), (9, 9, 2))
                        self.assertEqual(unpack_from(">B2xH3xI", data, 5*PAGE), (2, 1, 8))
                        self.assertEqual(unpack_from(">III", data, 8*PAGE), (0, 1, 5))
                        self.assertEqual(data[4*PAGE:5*PAGE], bytes(PAGE))

    def test_two_roots(self):
        for direction in ("ASC", "DESC"):
            for free, pages in ((0, COLLAPSE_PAGES), (2, TRUNK_PAGES)):
                with self.subTest(free=free, direction=direction):
                    data = self.edit(build_collapse, direction, pages, free=free)
                    for root, tag in ((2, 13), (5, 10)):
                        self.assertEqual(unpack_from(">B2xH", data, (root-1)*PAGE), (tag, 185))
                    if free:
                        self.assertEqual(unpack_from(">III", data, 28), (9, 8, 6))
                        self.assertEqual(unpack_from(">7I", data, 7*PAGE), (0, 5, 9, 6, 7, 4, 3))
                    else:
                        self.assertEqual(unpack_from(">III", data, 28), (7, 6, 4))
                        self.assertEqual(unpack_from(">5I", data, 5*PAGE), (0, 3, 7, 4, 3))
                    for page in (3, 4, 7):
                        self.assertEqual(data[(page-1)*PAGE:page*PAGE], bytes(PAGE))

                    # Restore the same row through RattleSQL. The roots
                    # split together without extending the original file.
                    old = self.scans(self.path)
                    inode = self.path.stat().st_ino
                    batches.complete(self.root, "commit", ["delete", statement(old[-1][1])])
                    self.assertEqual(self.path.read_bytes(), data)
                    priority, key = old[-1]
                    batches.complete(self.root, "commit", ["insert", insert.statement(key, priority)])
                    self.readers(self.path, old)
                    self.assertEqual(self.path.stat().st_ino, inode)
                    after = self.path.read_bytes()
                    self.assertEqual(len(after), len(data))
                    self.assertEqual(unpack_from(">I", after, 36), (free,))

    def test_drain_and_refill(self):
        # Delete an entire middle range, as in Turso test_delete_balancing.
        # The two surviving index leaves eventually hold one job each.
        # Delete their divider before either child, then drain to empty.
        insert.populate(self.path, 355, "DESC", first=-BASE)
        original = self.scans(self.path)
        inode = self.path.stat().st_ino
        size = self.path.stat().st_size
        remaining = set(original)

        def check(free):
            self.assertEqual(self.path.stat().st_ino, inode)
            self.assertEqual(self.path.stat().st_size, size)
            self.assertEqual(unpack_from(">I", self.path.read_bytes(), 36), (free,))
            self.readers(self.path, [job for job in original if job in remaining])

        for ids, free in ((range(177, 354), 1), (range(175), 1), ([176], 3), ([175], 5), ([354], 5)):
            for i in ids:
                priority, key = original[i]
                batches.complete(self.root, "commit", ["delete", statement(key)])
                remaining.remove((priority, key))
            check(free)

        # SQLite can still write the empty roots. Keep the middle of the
        # queue for the native insert path, including every growth step.
        with closing(sqlite3.connect(self.path)) as db:
            priority, key = original[0]
            db.execute("INSERT INTO tasks VALUES(?,?)", (key, priority))
            db.commit()
            remaining.add(original[0])
        check(5)
        for i in range(1, 355):
            priority, key = original[i]
            batches.complete(self.root, "commit", ["insert", insert.statement(key, priority)])
            remaining.add(original[i])
            if i in (177, 185, 354):
                check({177: 3, 185: 1, 354: 0}[i])

        with closing(sqlite3.connect(self.path)) as db:
            db.execute(statement(original[-1][1]))
            db.commit()
        self.readers(self.path, original[:-1])

    def test_trunk_boundary(self):
        # Returning four children can fill a trunk before the last page
        # is released. A trunk that starts full must stay byte-identical.
        for room in (3, 1, 0):
            with self.subTest(room=room):
                self.path.unlink(missing_ok=True)
                sql = build_collapse(self.path)
                leaves = 1016 - room
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("CREATE TABLE filler(x)")
                    db.execute("INSERT INTO filler VALUES(zeroblob(?))", (4092*leaves,))
                    db.execute("DROP TABLE filler")
                    db.commit()
                before = self.path.read_bytes()
                self.assertEqual(unpack_from(">II", before, 32), (9, leaves+1))
                old = self.scans(self.path)
                steps = batches.complete(self.root, "commit", ["delete", sql])
                pages = (*COLLAPSE_PAGES, 9) if room else COLLAPSE_PAGES
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
                after = self.path.read_bytes()
                retired = (6, 7, 4, 3)
                head = retired[room]
                self.assertEqual(unpack_from(">II", after, 32), (head, leaves+5))
                self.assertEqual(unpack_from(f">{5-room}I", after, (head-1)*PAGE),
                                 (9, 3-room, *retired[room+1:]))
                self.assertEqual(unpack_from(">II", after, 8*PAGE), (0, 1016))
                if room:
                    self.assertEqual(unpack_from(f">{room}I", after, 8*PAGE+8+4*leaves), retired[:room])
                else:
                    self.assertEqual(before[8*PAGE:], after[8*PAGE:])
                self.readers(self.path, old[:-1])

    def test_bad_freelist(self):
        sql = build_trunk(self.path)
        before = self.path.read_bytes()
        for page in (3, 4, 6, 7):
            image = bytearray(before)
            pack_into(">I", image, 7*PAGE+8, page)
            self.path.write_bytes(image)
            self.refuse(sql)

    def test_many_children(self):
        # An existing large root can lose a link without rebuilding
        # any other table page. The fourth child becomes the right link.
        insert.populate(self.path, 709, "ASC")
        old = self.scans(self.path)
        steps = batches.complete(self.root, "commit", ["delete", statement(BASE+708)])
        self.assertEqual(steps[6:-3], ["write-1", "write-2", "write-7", "write-12"])
        self.assertEqual(unpack_from(">B2xH3xI", self.path.read_bytes(), PAGE), (5, 3, 6))
        self.readers(self.path, old[:-1])


if __name__ == "__main__":
    unittest.main()
