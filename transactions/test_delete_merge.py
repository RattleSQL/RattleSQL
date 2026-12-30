"""Remove the last job on a child page, then reuse the returned pages."""
from contextlib import closing
import sqlite3
from struct import unpack_from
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


if __name__ == "__main__":
    unittest.main()
