"""Check page ownership before a split in a file with several live trees."""
from contextlib import closing
import sqlite3
from struct import pack_into, unpack_from
import unittest

import batches
import test_index_reuse as reuse
import test_index_update as index
import test_update as update

PAGE = 4096
WRITES = (1, 4, 7, 8, 9, 35, 36)
VALUES = [(n, bytes([n+180])*9000) for n in range(1, 10)]


def build_mixed(path):
    sql = index.build_split(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE other SET note=?", (b"Z"*9000,))
        db.execute("CREATE VIEW notes AS SELECT '" + "q"*9000 + "' AS note")
        db.execute("CREATE TRIGGER unrelated AFTER UPDATE OF note ON other BEGIN SELECT 1; END")
        db.execute("CREATE TABLE wr(key INTEGER PRIMARY KEY, value BLOB) WITHOUT ROWID")
        db.executemany("INSERT INTO wr VALUES (?,?)", VALUES)
        db.commit()
    reuse.retire(path, 2)
    return sql


class Ownership(update.UpdateCase):
    def setUp(self):
        super().setUp()
        self.sql = build_mixed(self.path)
        self.before = self.path.read_bytes()
        self.assertEqual(unpack_from(">III", self.before, 28), (36, 35, 2))
        # Two overflow pages per value. Page 3 holds the live rowid
        # table, page 1 the view's SQL and page 14 the WITHOUT ROWID root.
        self.assertEqual(self.before[13*PAGE], 2)
        for first, byte in ((10, b"Z"), (12, b"q"), (15, VALUES[0][1][:1]), (23, VALUES[4][1][:1])):
            self.assertEqual(unpack_from(">I", self.before, (first-1)*PAGE), (first+1,))
            self.assertEqual(self.before[first*PAGE:first*PAGE+20], bytes(4) + byte*16)

    def scans(self, path):
        rows = update.typed(path, index.TABLES)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), index.ordered(db, "NOT INDEXED"))
            self.assertEqual(db.execute("SELECT note FROM notes").fetchall(), [("q"*9000,)])
            self.assertEqual(db.execute("SELECT * FROM wr ORDER BY key").fetchall(), VALUES)
            self.assertEqual(db.execute("SELECT note FROM other").fetchone(), (b"Z"*9000,))
        return rows

    def test_mixed(self):
        original = self.scans(self.path)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(self.sql))
        updated = self.scans(reference)
        self.assertNotEqual(original, updated)
        whole = update.batches_copy(self.root, "clean")
        args = ["update", self.sql]
        batches.complete(whole, "commit", args)
        path = whole / "transfer.db"
        self.assertEqual(self.scans(path), updated)
        after = path.read_bytes()
        self.assertEqual(unpack_from(">III", after, 28), (36, 35, 1))
        self.assertEqual(after[9*PAGE:34*PAGE], self.before[9*PAGE:34*PAGE])
        self.assertEqual(after[:6*PAGE], reference.read_bytes()[:6*PAGE])
        reuse.check_cuts(self, "mixed", args, self.before, after, original, updated, WRITES, self.scans)

    def damaged(self, changes):
        data = bytearray(self.before)
        for offset, value in changes:
            pack_into(">I", data, offset, value)
        self.path.write_bytes(data)
        result = batches.execute(self.root, "commit", ["update", self.sql])
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [b"ready"])
        self.assertIn(b"cannot verify free page", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), data)

    def test_wrong_length(self):
        # Turso test_process_overflow_read_inconsistent_chain_returns_corrupt.
        # Keep every page accounted for. A traversal checking only duplicate
        # links or orphan pages would miss both the early and late terminator.
        trunk = 34*PAGE
        for first in (10, 15, 23):
            with self.subTest(first=first):
                # The missing second page goes on the freelist.
                self.damaged([((first-1)*PAGE, 0), (36, 3), (trunk+4, 2), (trunk+12, first+1)])
                # Take page 36 off the freelist and link it as a third page.
                self.damaged([(first*PAGE, 36), (35*PAGE, 0), (36, 1), (trunk+4, 0)])

    def test_aliases(self):
        # Keep a real free leaf at slot zero. A later slot claims a live
        # table, schema, index child or overflow page in the same file.
        for page in (3, 10, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26):
            with self.subTest(page=page):
                self.damaged([(36, 3), (34*PAGE+4, 2), (34*PAGE+12, page)])
        for target in (1, 10, 16, 35, 36, 37):
            with self.subTest(target=target):
                self.damaged([(9*PAGE, target)])


class SecondaryIndex(update.UpdateCase):
    def test_overflow_from_index_divider(self):
        sql = index.build_split(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE labels(k BLOB)")
            db.executemany("INSERT INTO labels VALUES(?)", [(blob,) for _, blob in VALUES])
            db.execute("CREATE UNIQUE INDEX wide ON labels(k)")
            db.commit()
            root, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='wide'").fetchone()
        reuse.retire(self.path, 1)
        old = self.path.read_bytes()
        head, = unpack_from(">I", old, 32)
        base = (root-1)*PAGE
        self.assertEqual(old[base], 2)
        # Each 9,000-byte BLOB spills onto two pages. An interior
        # record starts with its child link and a two-byte size varint.
        slot, = unpack_from(">H", old, base+12)
        at = base + slot + 4
        size = ((old[at] & 127) << 7) + old[at+1]
        self.assertIn(size, (9005, 9006))
        pointer = at + 2 + size - 2*(PAGE-4)
        first, = unpack_from(">I", old, pointer)
        second, = unpack_from(">I", old, (first-1)*PAGE)
        self.assertEqual(unpack_from(">I", old, (second-1)*PAGE), (0,))
        # Turso's short-chain regression, plus loops, aliases and an extra tail.
        for address, value in ((pointer, head), (pointer, root), ((first-1)*PAGE, first),
                               ((first-1)*PAGE, 0), ((second-1)*PAGE, head)):
            with self.subTest(address=address, value=value):
                bad = bytearray(old)
                pack_into(">I", bad, address, value)
                self.path.write_bytes(bad)
                self.refuse(sql, "cannot verify free page")
        self.path.write_bytes(old)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["update", sql])
        after = self.path.read_bytes()
        self.assertEqual(after[9*PAGE:(head-1)*PAGE], old[9*PAGE:(head-1)*PAGE])
        self.assertEqual(after[32:40], bytes(8))
        self.assertEqual(update.typed(self.path, (*index.TABLES, "labels")),
                         update.typed(reference, (*index.TABLES, "labels")))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT k FROM labels INDEXED BY wide ORDER BY k").fetchall(),
                             [(blob,) for _, blob in VALUES])


if __name__ == "__main__":
    unittest.main()
