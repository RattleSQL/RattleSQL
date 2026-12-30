"""Insert a row through the experimental writer and grow its index in place."""
from contextlib import closing
import json
from random import Random
import sqlite3
from struct import pack_into, unpack_from
import subprocess
import unittest

import batches
import crash
import test_index_reuse as reuse
import test_index_update as index
import test_update as update
from test_split_chain import BASE, PAGE
from test_update_limit import digest

TABLE = "CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER)"
INSERT_PAGES = (1, 4, 5, 6, 7)


def statement(key, priority):
    return f"INSERT INTO tasks VALUES({key},{priority})"


def populate(path, count, direction):
    # Adapt Turso's padded_index depth test to full-width keys and
    # rowids. With its two-byte slot each entry costs 22 bytes.
    step = 3 if direction == "ASC" else -3
    with closing(sqlite3.connect(path)) as db:
        db.execute(TABLE)
        db.executemany("INSERT INTO tasks VALUES(?,?)", ((BASE+i, BASE+i*step) for i in range(count)))
        db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
        db.commit()
    return statement(BASE+count, BASE+30*step+1)


def build_insert(path, free=2, direction="ASC"):
    # One more entry changes the root type without moving it.
    sql = populate(path, 185, direction)
    if free:
        reuse.retire(path, free)
        # Preserve the live pointers but fill unused bytes and retired leaves
        # with stale contents. All of them must come back on rollback.
        data = bytearray(path.read_bytes())
        end = 5*PAGE + 8 + (free-1)*4
        data[end:] = b"\xab" * (len(data) - end)
        path.write_bytes(data)
    return sql


class IndexedInsert(update.UpdateCase):
    def scans(self, path):
        with closing(sqlite3.connect(path)) as db:
            table = index.ordered(db, "NOT INDEXED")
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), table)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            return table

    def readers(self, path, reference):
        expected = self.scans(reference)
        self.assertEqual(self.scans(path), expected)
        output = subprocess.check_output([crash.READER, path, "--index", "by priority"], timeout=10)
        self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], expected)
        return expected

    def test_split(self):
        # Grow by two, grow by one, consume the trunk, or keep it with a
        # third free leaf untouched. Each index direction uses the same IDs.
        for free in (0, 1, 2, 4):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build_insert(self.path, free, direction)
                    self.split(f"{direction}-{free}", sql, free)

    def split(self, label, sql, free):
        before = self.path.read_bytes()
        original = self.scans(self.path)
        self.assertEqual(unpack_from(">III", before, 28), (5+free, 6 if free else 0, free))
        self.assertEqual(unpack_from(">B2xH", before, 4*PAGE), (10, 185))
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))

        folder = update.batches_copy(self.root, label + "-insert")
        args = ["insert", sql]
        steps = batches.complete(folder, "commit", args)
        path = folder / "transfer.db"
        rows = self.readers(path, reference)
        self.assertEqual(len(rows), 186)
        after = path.read_bytes()
        pages = (*INSERT_PAGES, 8) if free == 4 else INSERT_PAGES
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
        self.assertEqual(len(after), max(7, 5+free)*PAGE)
        # The header, table root and both table leaves match SQLite.
        self.assertEqual(after[:4*PAGE], reference.read_bytes()[:4*PAGE])
        self.assertEqual(after[PAGE:3*PAGE], before[PAGE:3*PAGE])
        if free == 4:
            self.assertEqual(unpack_from(">III", after, 5*PAGE), (0, 1, 9))
            self.assertEqual(after[8*PAGE:], before[8*PAGE:])

        # The promoted record keeps its rowid. Turso takes the first
        # available page, so the left link can exceed the right one.
        left, right = {0: (6, 7), 1: (6, 7), 2: (7, 6), 4: (7, 8)}[free]
        root = 4*PAGE
        self.assertEqual(unpack_from(">B2xH3xI", after, root), (2, 1, right))
        slot, = unpack_from(">H", after, root+12)
        self.assertEqual(unpack_from(">I4Bqq", after, root+slot), (left, 19, 3, 6, 6, *rows[93]))
        for child, count in ((left, 93), (right, 92)):
            base = (child-1)*PAGE
            self.assertEqual(unpack_from(">B2xH", after, base), (10, count))
            self.assertEqual(after[base+8+2*count:base+PAGE-20*count], bytes(PAGE-8-22*count))

        reuse.check_cuts(self, label, args, before, after, original, rows, pages, self.scans)

    def test_two_trunks(self):
        # Each child comes from an empty trunk. The second allocation
        # must follow the link from the first trunk before overwriting it.
        sql = build_insert(self.path)
        data = bytearray(self.path.read_bytes())
        pack_into(">II", data, 5*PAGE, 7, 0)
        pack_into(">II", data, 6*PAGE, 0, 0)
        self.path.write_bytes(data)
        self.scans(self.path)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["insert", sql])
        self.readers(self.path, reference)
        self.assertEqual(unpack_from(">III", self.path.read_bytes(), 28), (7, 0, 0))

    def test_full_child(self):
        # Full-width keys fill the first one, two or three leaves.
        # Charge every demoted separator even without a donor record.
        for count, free, pages in (
            (372, 2, (1, 5, 6, 7, 8)),
            (558, 2, (1, 6, 7, 8, 9, 10)),
            (744, 0, (1, 7, 8, 9, 14)),
            (744, 2, (1, 7, 8, 9, 14, 15)),
        ):
            for direction in ("ASC", "DESC"):
                with self.subTest(count=count, free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = populate(self.path, count, direction)
                    reuse.retire(self.path, free)
                    before = self.path.read_bytes()
                    reference = self.root / "reference.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    steps = batches.complete(self.root, "commit", ["insert", sql])
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
                    after = self.path.read_bytes()
                    self.assertEqual(len(after), len(before) + (PAGE if not free else 0))
                    self.assertEqual(after[28:40], reference.read_bytes()[28:40])
                    self.readers(self.path, reference)

    def alternate(self, edits):
        copy = self.root / "reference.db"
        copy.write_bytes(self.path.read_bytes())
        inode = self.path.stat().st_ino
        for sql, native in edits:
            with closing(sqlite3.connect(copy)) as db:
                db.execute(sql)
                db.commit()
            if native:
                batches.complete(self.root, "commit", ["insert", sql])
            else:
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute(sql)
                    db.commit()
            self.assertEqual(self.path.stat().st_ino, inode)
            self.assertFalse(self.log.exists())
            self.readers(self.path, copy)

    def test_take_turns(self):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_insert(self.path, direction=direction)
                # Insert repeated keys on opposite sides of a promoted
                # separator, then at both signed limits.
                values = (BASE, BASE, BASE-2, BASE+600, BASE+600, -(2**63), 2**63-1, 2**63-1)
                edits = [sql] + [statement(BASE+i, key) for i, key in enumerate(values, 186)]
                self.alternate((edit, i % 2 == 0) for i, edit in enumerate(edits))

    def test_refill(self):
        # Refill gaps from 60 deletions per tree, leaving SQLite to
        # perform every third insert. New keys can land in any leaf.
        rng = Random(10611)
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                populate(self.path, 744, direction)
                ids = [BASE+i for i in rng.sample(range(710), 60)]
                with closing(sqlite3.connect(self.path)) as db:
                    db.executemany("DELETE FROM tasks WHERE id=?", ((i,) for i in ids))
                    db.commit()
                edits = []
                for i, key in enumerate(ids):
                    priority = rng.choice([0, 1, -1, 2**63-1, -(2**63), BASE+rng.randrange(-2000, 2000)])
                    edits.append((statement(key, priority), i % 3 != 2))
                self.alternate(edits)

    def test_last_two_pages(self):
        # Use overflow in an unrelated tree to put the second append
        # exactly at the 64 MiB limit, then one page beyond it.
        for pages in (16382, 16383):
            with self.subTest(pages=pages):
                self.path.unlink(missing_ok=True)
                sql = build_insert(self.path, 0)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("CREATE TABLE other(x BLOB)")
                    count, = db.execute("PRAGMA page_count").fetchone()
                    db.execute("INSERT INTO other VALUES(zeroblob(?))", ((pages-count)*(PAGE-4),))
                    db.commit()
                    self.assertEqual(db.execute("PRAGMA page_count").fetchone(), (pages,))
                before = digest(self.path)
                run = subprocess.run([crash.WRITER, "commit", "insert", sql], cwd=self.root,
                                     input=b"+"*14, timeout=45, capture_output=True)
                self.assertFalse(self.log.exists())
                if pages == 16383:
                    self.assertEqual(run.returncode, 1)
                    self.assertEqual(run.stdout.splitlines(), [b"ready"])
                    self.assertIn(b"invalid transaction image length", run.stderr)
                    self.assertEqual(digest(self.path), before)
                else:
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(run.stdout.splitlines()[9:11], [b"write-16383", b"write-16384"])
                    self.assertEqual(self.path.stat().st_size, 64*1024**2)
                    self.assertIn((BASE+91, BASE+185), self.scans(self.path))

    def test_signed_ids(self):
        # Start with an empty index. Insert at either end and in the middle.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(TABLE)
            db.execute('CREATE INDEX "by priority" ON tasks(priority DESC)')
        for key, value in [(0, 1), (2**63-1, 0), (-(2**63), 1), (-1, -1), (1, -1)]:
            sql = f"INSERT INTO tasks(id,priority) VALUES({key},{value})"
            reference = self.root / "reference.db"
            reference.write_bytes(self.sqlite_does(sql))
            batches.complete(self.root, "commit", ["insert", sql])
            self.readers(self.path, reference)
            self.refuse(sql, "duplicate rowid")

    def refuse(self, sql, reason=None):
        before = self.path.read_bytes()
        run = batches.execute(self.root, "commit", ["insert", sql])
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [b"ready"])
        if reason:
            self.assertIn(reason.encode(), run.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), before)

    def test_full_table_leaf(self):
        build_insert(self.path)
        # Page 3 has 17 free bytes. This row needs 23 including its slot.
        # SQLite balances the two table leaves and grows the index root
        # in one edit. Keep the successful comparison next to our refusal.
        before = self.path.read_bytes()
        self.assertEqual(unpack_from(">HHH", before, 2*PAGE+1), (0, 177, 8+177*2+17))
        self.assertEqual(unpack_from(">H", before, 3*PAGE+3), (8,))
        full = statement(BASE-1, BASE)
        expected = self.sqlite_does(full)
        self.assertEqual(len(expected), len(before))
        self.assertEqual(unpack_from(">II", expected, 32), (0, 0))
        self.assertEqual(unpack_from(">B2xH", expected, 4*PAGE), (2, 1))
        for i in (2, 3):
            self.assertEqual(unpack_from(">B2xH", expected, i*PAGE), (13, 93))
        self.refuse(full, "split the leaf")
        # Deleting an interior row gives the table and the index exactly
        # one reusable slot each, without freeing a whole page.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DELETE FROM tasks WHERE id=?", (BASE+25,))
            db.commit()
        edit = statement(BASE+25, BASE+3)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(edit))
        steps = batches.complete(self.root, "commit", ["insert", edit])
        self.assertEqual(steps[6:-3], ["write-1", "write-3", "write-5"])
        self.readers(self.path, reference)
        self.assertEqual(unpack_from(">III", self.path.read_bytes(), 28), (7, 6, 2))

    def test_dependencies(self):
        ordinary = "CREATE INDEX by_key ON tasks(priority)"
        for ddl, indexes in (
            (TABLE, "CREATE UNIQUE INDEX by_key ON tasks(priority)"),
            (TABLE, ordinary + " WHERE priority>0"),
            (TABLE, ordinary + ";CREATE INDEX extra ON tasks(id)"),
            (TABLE, ordinary + ";CREATE TRIGGER t AFTER INSERT ON tasks BEGIN SELECT 1; END"),
            (TABLE.replace("PRIMARY KEY", "PRIMARY KEY AUTOINCREMENT"), ordinary),
            (TABLE.replace("priority INTEGER", "priority REAL"), ordinary),
            (TABLE[:-1] + " CHECK(priority>0))", ordinary),
            (TABLE[:-1] + " REFERENCES tasks(id))", ordinary),
        ):
            with self.subTest(ddl=ddl, indexes=indexes):
                self.path.unlink(missing_ok=True)
                with closing(sqlite3.connect(self.path)) as db:
                    db.executescript(f"{ddl};{indexes};INSERT INTO tasks VALUES(1,1)")
                self.refuse(statement(2, 1))

    def test_auto_vacuum(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(f"PRAGMA auto_vacuum=INCREMENTAL;{TABLE};CREATE INDEX by_key ON tasks(priority)")
        self.refuse(statement(1, 0), "auto-vacuum")

    def test_refusals(self):
        sql = build_insert(self.path)
        for edit in (statement(BASE, BASE+1000), statement(2**63, 1), sql + ",(1,2)",
                     sql + "; DELETE FROM tasks", "INSERT INTO tasks VALUES(1,NULL)",
                     "INSERT INTO tasks(priority,id) VALUES(1,2)", "UPDATE tasks SET priority=1 WHERE id=1"):
            with self.subTest(edit=edit):
                self.refuse(edit)
        # A second allocation may reach an invalid pointer even when
        # the first one looks safe. No journal or database write is legal.
        self.path.unlink()
        sql = build_insert(self.path, 4)
        before = self.path.read_bytes()
        for page in (1, 2, 3, 4, 5, 6, 7, 9, 10):
            with self.subTest(page=page):
                damaged = bytearray(before)
                pack_into(">I", damaged, 5*PAGE+12, page)
                self.path.write_bytes(damaged)
                self.refuse(sql)


if __name__ == "__main__":
    unittest.main()
