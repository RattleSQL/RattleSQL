"""Split an index using SQLite freelist leaves and trunks. Undo must put back every byte."""
from contextlib import closing
import sqlite3
from struct import pack_into, unpack_from
import unittest

import batches
import crash
import test_index_update as index
import test_update as update

PAGE = 4096
PAGES = (1, 4, 7, 8, 9, 10)
LEAF_PAGES = (*PAGES, 11)


def split(path, direction):
    if direction == "ASC":
        return index.build_split(path)
    _, step = index.indexed_rows(path, direction, index.full_ids(-1))
    return f"UPDATE tasks SET priority={2000 + 30*step} WHERE id=-2"


def retire(path, count, *, reverse=False, survivor=False):
    with closing(sqlite3.connect(path)) as db:
        for i in range(count):
            db.execute(f"CREATE TABLE retired{i}(x)")
        if survivor:
            db.execute("CREATE TABLE survivor(x)")
            db.execute("INSERT INTO survivor VALUES('kept')")
        order = (0, *range(count-1, 0, -1)) if reverse else range(count)
        for i in order:
            db.execute(f"DROP TABLE retired{i}")
        db.commit()


def build_reuse(path, direction="ASC", free=1):
    sql = split(path, direction)
    retire(path, free)
    # Adapt Turso core/storage/btree.rs test_overflow_pages_from_the_freelist_hold_no_bytes_of_an_earlier_page.
    # Model a DROP without secure_delete. Keep the active trunk slots.
    data = path.read_bytes()
    assert unpack_from(">III", data, 28) == (9+free, 10, free)
    assert unpack_from(f">{free+1}I", data, 9*PAGE) == (0, free-1, *range(11, 10+free))
    end = 9*PAGE + 4*(free+1)
    path.write_bytes(data[:end] + b"\xab"*(len(data)-end))
    return sql


def build_leaf(path, direction="ASC"):
    return build_reuse(path, direction, 2)


def journal(case, log, image, before, cut, pages):
    update.check_journal(log, before, pages)
    case.assertEqual(unpack_from(">II", log, 20), (PAGE, PAGE))
    replay = crash.replay(crash.journal_frame(image, log))
    if cut in ("draft", "records"):
        case.assertEqual(replay.returncode, 1)
        case.assertIn(b"magic", replay.stderr)
        case.assertEqual(replay.stdout, b"")
    else:
        case.assertEqual(replay.returncode, 0, replay.stderr)
        case.assertEqual(replay.stdout, before)


def check_cuts(case, label, args, before, after, original, updated, pages, scans):
    writes = {f"write-{n}": slice((n-1)*PAGE, n*PAGE) for n in pages}
    saved = tuple(n for n in pages if n*PAGE <= len(before))
    restores = {f"undo-{n}": slice((n-1)*PAGE, n*PAGE) for n in saved}
    common = ["ready", "locked", "draft", "records", "published", "armed", *writes, "synced"]
    undo = ["recover-locked", "verified", *restores]
    if len(after) > len(before):
        undo.append("undo-size")
    undo.extend(["undo-synced", "undo-delete", "recovered"])
    for mode, suffix, changes in (("commit", ["commit", "durable"], writes), ("rollback", undo, restores)):
        folder = update.batches_copy(case.root, label + "-clean-" + mode)
        db = folder / "transfer.db"
        inode = db.stat().st_ino
        steps = common + suffix
        case.assertEqual(batches.complete(folder, mode, args), steps)
        case.assertFalse((folder / "transfer.db-journal").exists())
        case.assertEqual(db.stat().st_ino, inode)
        target = after if mode == "commit" else before
        case.assertEqual(db.read_bytes(), target)
        # Both modes share the prefix through database sync.
        image = bytearray(before if mode == "commit" else after)
        for cut in steps if mode == "commit" else undo:
            with case.subTest(cut=cut):
                if cut in changes:
                    page = changes[cut]
                    image[page] = target[page]
                if cut == "undo-size":
                    del image[len(before):]
                folder = update.batches_copy(case.root, label + "-" + cut)
                batches.interrupt(folder, mode, args, steps, cut)
                db, log = folder / "transfer.db", folder / "transfer.db-journal"
                case.assertEqual(db.read_bytes(), image)
                if cut in ("ready", "locked", "commit", "durable", "undo-delete", "recovered"):
                    case.assertFalse(log.exists())
                else:
                    journal(case, log.read_bytes(), image, before, cut, saved)
                committed = cut in ("commit", "durable")
                case.assertEqual(scans(db), updated if committed else original)
                case.assertEqual(db.read_bytes(), after if committed else before)


class IndexReuse(update.UpdateCase):
    def scans(self, path):
        rows = update.typed(path, index.TABLES)  # includes integrity_check
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), index.ordered(db, "NOT INDEXED"))
        return rows

    def test_reuse(self):
        self.reuse(build_reuse, PAGES)

    def test_leaf(self):
        self.reuse(build_leaf, LEAF_PAGES)

    def reuse(self, build, pages):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build(self.path, direction)
                before = self.path.read_bytes()
                args = ["update", sql]
                original = self.scans(self.path)
                reference = self.sqlite_does(sql)
                copy = self.root / "reference.db"
                copy.write_bytes(reference)
                updated = self.scans(copy)
                self.assertNotEqual(original, updated)
                # SQLite can balance the leaves differently. Require its
                # header, table and trunk bytes, then the same index as an
                # append, redirecting the last link to the reused page.
                append = self.root / (direction + "-append")
                append.mkdir()
                path = append / "transfer.db"
                self.assertEqual(split(path, direction), sql)
                batches.complete(append, "commit", args)
                index_bytes = path.read_bytes()[6*PAGE:]
                last = pages[-1]
                after = bytearray(reference)
                after[6*PAGE:9*PAGE] = index_bytes[:3*PAGE]
                after[-PAGE:] = index_bytes[3*PAGE:]
                pack_into(">I", after, 6*PAGE+8, last)
                self.assertEqual(unpack_from(">III", after, 28), (last, 10, 1) if last == 11 else (10, 0, 0))
                self.assertEqual(unpack_from(">BHHHB", after, -PAGE), (10, 0, 204, 2466, 0))
                self.assertEqual(after[-PAGE+416:-PAGE+2466], bytes(2466-416))
                check_cuts(self, direction, args, before, after, original, updated, pages, self.scans)

    def test_free_page_before_live_page(self):
        for free in (1, 2):
            with self.subTest(free=free):
                self.path.unlink(missing_ok=True)
                sql = index.build_split(self.path)
                retire(self.path, free, survivor=True)
                before = self.path.read_bytes()
                self.assertEqual(unpack_from(">III", before, 28), (10+free, 10, free))
                reference = self.root / "reference.db"
                reference.write_bytes(self.sqlite_does(sql))
                batches.complete(self.root, "commit", ["update", sql])
                after = self.path.read_bytes()
                self.assertEqual(unpack_from(">III", after, 28), (10+free, 10 if free == 2 else 0, free-1))
                self.assertEqual(after[-PAGE:], before[-PAGE:])
                self.assertEqual(self.scans(self.path), self.scans(reference))

    def test_consecutive_splits(self):
        # Repeat the full-width groups from test_fourth_separator. Each
        # move targets three full neighbors and takes a separate donor.
        # SQLite picks a nearby page. Turso takes slot zero, shifting
        # the remaining leaf pointers left until only the trunk remains.
        for free, direction in ((2, "ASC"), (4, "DESC")):
            with self.subTest(free=free, direction=direction):
                self.path.unlink(missing_ok=True)
                base = 2**60
                _, step = index.indexed_rows(self.path, direction, range(base, base+744*free), priority=base)
                retire(self.path, free, reverse=True)
                inode = self.path.stat().st_ino
                before = self.path.read_bytes()
                count, trunk, n = unpack_from(">III", before, 28)
                self.assertEqual((count, trunk, n), (24, 23, 2) if free == 2 else (43, 40, 4))
                reference = self.root / "reference.db"
                reference.write_bytes(before)
                for i in range(free):
                    # Insert at the left edge of the first group, then
                    # in the middle of the second leaf of each later group.
                    target = i*744 + (230 if i else 0)
                    sql = f"UPDATE tasks SET priority={base+(target-409)*step} WHERE id={base+i*744+742}"
                    with closing(sqlite3.connect(reference)) as db:
                        self.assertEqual(db.execute(sql).rowcount, 1)
                        db.commit()
                    batches.complete(self.root, "commit", ["update", sql])
                    self.assertEqual(self.path.stat().st_ino, inode)
                    self.assertEqual(self.scans(self.path), self.scans(reference))
                    left = free-1-i
                    expected = (count, trunk if left else 0, left)
                    after, other = self.path.read_bytes(), reference.read_bytes()
                    for data in (after, other):
                        self.assertEqual(len(data), len(before))
                        self.assertEqual(unpack_from(">III", data, 28), expected)
                    if left:
                        at = (trunk-1)*PAGE
                        self.assertEqual(unpack_from(f">{left+1}I", after, at),
                                         (0, left-1, *range(count-i-1, trunk, -1)))
                    for data, page in ((after, count-i), (other, trunk+i+1 if left else trunk)):
                        self.assertEqual(data[(page-1)*PAGE], 10)  # new index leaf

    def test_trunk_capacity(self):
        sql = index.build_split(self.path)
        # SQLite fills all but six slots of each trunk. Force a second
        # trunk, then check the same pages at the physical slot limit.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE other SET note=zeroblob(?)", (1023*4092,))
            db.execute("UPDATE other SET note='untouched'")
            db.commit()
        data = bytearray(self.path.read_bytes())
        self.assertEqual(unpack_from(">III", data, 28), (1032, 1027, 1023))
        self.assertEqual(unpack_from(">II", data, 1026*PAGE), (10, 5))
        self.assertEqual(unpack_from(">II", data, 9*PAGE), (0, 1016))
        for single in (False, True):
            with self.subTest(single=single):
                if single:
                    # All 1,022 slots fit, including the final four bytes.
                    pack_into(">I", data, 32, 10)
                    pack_into(">1024I", data, 9*PAGE, 0, 1022, *range(11, 1033))
                self.path.write_bytes(data)
                self.scans(self.path)
                reference = self.root / "reference.db"
                reference.write_bytes(self.sqlite_does(sql))
                batches.complete(self.root, "commit", ["update", sql])
                after = self.path.read_bytes()
                self.assertEqual(self.scans(self.path), self.scans(reference))
                trunk = 10 if single else 1027
                self.assertEqual(unpack_from(">III", after, 28), (1032, trunk, 1022))
                at, left = (trunk-1)*PAGE, 1021 if single else 4
                self.assertEqual(unpack_from(f">{left+2}I", after, at),
                                 (0 if single else 10, left, *range(trunk+2, trunk+left+2)))
                # The former last slot and the rest of the page are untouched.
                unused = at+8+4*left
                self.assertEqual(after[unused:at+PAGE], data[unused:at+PAGE])
                self.assertEqual(after[trunk*PAGE], 10)
                if not single:
                    self.assertEqual(after[9*PAGE:1026*PAGE], data[9*PAGE:1026*PAGE])
        # Keep the total high enough that count < free is insufficient.
        pack_into(">I", data, 36, 1024)
        pack_into(">I", data, 9*PAGE+4, 1023)
        self.path.write_bytes(data)
        self.refused(sql, "invalid freelist trunk")

    def refused(self, sql, reason):
        before = self.path.read_bytes()
        result = batches.execute(self.root, "commit", ["update", sql])
        self.assertEqual(result.returncode, 1)
        self.assertIn(reason, result.stderr.decode())
        self.assertEqual(result.stdout.splitlines(), [b"ready"])
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), before)

    def test_bad_trunk(self):
        sql = build_reuse(self.path)
        before = self.path.read_bytes()
        for offset, value in ((32, 0), (32, 1), (32, 3), (32, 11), (36, 0), (9*PAGE, 10), (9*PAGE+4, 1)):
            with self.subTest(offset=offset, value=value):
                damaged = bytearray(before)
                pack_into(">I", damaged, offset, value)
                self.path.write_bytes(damaged)
                self.refused(sql, "invalid freelist trunk")

    def test_links(self):
        sql = build_reuse(self.path, free=4)
        data = bytearray(self.path.read_bytes())
        # 10 -> 12, with one leaf each. A bad tail blocks use of 11.
        head, tail = 9*PAGE, 11*PAGE
        pack_into(">III", data, head, 12, 1, 11)
        pack_into(">III", data, tail, 0, 1, 13)
        self.path.write_bytes(data)
        self.scans(self.path)
        # The last case points into the live table tree.
        for offset, value in ((36, 3), (36, 5), (head, 11), (head, 14), (head+8, 10),
                              (head+8, 0), (head+8, 1), (head+8, 14), (head+8, 7), (head+8, 8),
                              (tail, 10), (tail+8, 11), (tail+8, 12), (tail+4, 0xffffffff), (tail+8, 4)):
            with self.subTest(offset=offset, value=value):
                damaged = data.copy()
                pack_into(">I", damaged, offset, value)
                self.path.write_bytes(damaged)
                self.refused(sql, "cannot verify free page" if (offset, value) == (tail+8, 4)
                             else "invalid freelist trunk")
        # An empty head moves the next trunk pointer into the database header.
        pack_into(">II", data, head, 11, 0)
        pack_into(">IIII", data, 10*PAGE, 0, 2, 12, 13)
        self.path.write_bytes(data)
        self.scans(self.path)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["update", sql])
        after = self.path.read_bytes()
        self.assertEqual(unpack_from(">III", after, 28), (13, 11, 3))
        self.assertEqual(after[10*PAGE:], data[10*PAGE:])
        self.assertEqual(self.scans(self.path), self.scans(reference))

    def test_live_overflow(self):
        sql = index.build_split(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE other SET note=zeroblob(5000)")
            db.commit()
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        # The final overflow page has no successor. Its first four payload
        # bytes are zero too, so the first eight bytes look like an empty trunk.
        data = bytearray(self.path.read_bytes())
        self.assertEqual(unpack_from(">III", data, 28), (10, 0, 0))
        self.assertEqual(data[9*PAGE:9*PAGE+8], bytes(8))
        pack_into(">II", data, 32, 10, 1)
        self.path.write_bytes(data)
        self.refused(sql, "cannot verify free page")
        # The same page is still live when listed as a leaf of a real trunk.
        pack_into(">II", data, 32, 0, 0)
        self.path.write_bytes(data)
        retire(self.path, 1)
        data = bytearray(self.path.read_bytes())
        self.assertEqual(unpack_from(">III", data, 28), (11, 11, 1))
        pack_into(">I", data, 36, 2)
        pack_into(">II", data, 10*PAGE+4, 1, 10)
        self.path.write_bytes(data)
        self.refused(sql, "cannot verify free page")


if __name__ == "__main__":
    unittest.main()
