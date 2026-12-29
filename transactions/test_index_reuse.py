"""A split can take one empty freelist trunk. Undo must put back every byte."""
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


def split(path, direction):
    if direction == "ASC":
        return index.build_split(path)
    _, step = index.indexed_rows(path, direction, index.full_ids(-1))
    return f"UPDATE tasks SET priority={2000 + 30*step} WHERE id=-2"


def build_reuse(path, direction="ASC"):
    sql = split(path, direction)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("CREATE TABLE retired(x); DROP TABLE retired;")
    # Adapt Turso core/storage/btree.rs test_overflow_pages_from_the_freelist_hold_no_bytes_of_an_earlier_page.
    # Keep the trunk header and model a DROP without secure_delete. The new
    # leaf has unused space where a stale payload would survive a partial write.
    data = path.read_bytes()
    assert len(data) == 10*PAGE and unpack_from(">III", data, 28) == (10, 10, 1)
    assert data[9*PAGE:9*PAGE+8] == bytes(8)
    path.write_bytes(data[:9*PAGE+8] + b"\xab"*(PAGE-8))
    return sql


class IndexReuse(update.UpdateCase):
    def scans(self, path):
        rows = update.typed(path, index.TABLES)  # includes integrity_check
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), index.ordered(db, "NOT INDEXED"))
        return rows

    def journal(self, log, image, before, cut):
        update.check_journal(log, before, PAGES)
        self.assertEqual(unpack_from(">II", log, 20), (PAGE, PAGE))
        replay = crash.replay(crash.journal_frame(image, log))
        if cut in ("draft", "records"):
            self.assertEqual(replay.returncode, 1)
            self.assertIn(b"magic", replay.stderr)
            self.assertEqual(replay.stdout, b"")
        else:
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertEqual(replay.stdout, before)

    def test_reuse(self):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_reuse(self.path, direction)
                before = self.path.read_bytes()
                args = ["update", sql]
                original = self.scans(self.path)
                reference = self.sqlite_does(sql)
                copy = self.root / "reference.db"
                copy.write_bytes(reference)
                updated = self.scans(copy)
                self.assertNotEqual(original, updated)
                # SQLite can balance the leaves differently. Require its header
                # and table bytes, then the exact same index as a clean append.
                append = self.root / (direction + "-append")
                append.mkdir()
                path = append / "transfer.db"
                self.assertEqual(split(path, direction), sql)
                batches.complete(append, "commit", args)
                after = reference[:6*PAGE] + path.read_bytes()[6*PAGE:]
                self.assertEqual(unpack_from(">III", after, 28), (10, 0, 0))
                self.assertEqual(unpack_from(">BHHHB", after, 9*PAGE), (10, 0, 204, 2466, 0))
                self.assertEqual(after[9*PAGE+416:9*PAGE+2466], bytes(2466-416))
                self.check_cuts(direction, args, before, after, original, updated)

    def check_cuts(self, direction, args, before, after, original, updated):
        writes = {f"write-{n}": slice((n-1)*PAGE, n*PAGE) for n in PAGES}
        restores = {f"undo-{n}": slice((n-1)*PAGE, n*PAGE) for n in PAGES}
        common = ["ready", "locked", "draft", "records", "published", "armed", *writes, "synced"]
        undo = ["recover-locked", "verified", *restores, "undo-synced", "undo-delete", "recovered"]
        for mode, suffix, changes in (("commit", ["commit", "durable"], writes), ("rollback", undo, restores)):
            folder = update.batches_copy(self.root, direction + "-clean-" + mode)
            db = folder / "transfer.db"
            inode = db.stat().st_ino
            steps = common + suffix
            self.assertEqual(batches.complete(folder, mode, args), steps)
            self.assertFalse((folder / "transfer.db-journal").exists())
            self.assertEqual(db.stat().st_ino, inode)
            target = after if mode == "commit" else before
            self.assertEqual(db.read_bytes(), target)
            # Both modes share the prefix through database sync.
            image = bytearray(before if mode == "commit" else after)
            for cut in steps if mode == "commit" else undo:
                with self.subTest(cut=cut):
                    if cut in changes:
                        page = changes[cut]
                        image[page] = target[page]
                    folder = update.batches_copy(self.root, direction + "-" + cut)
                    batches.interrupt(folder, mode, args, steps, cut)
                    db, log = folder / "transfer.db", folder / "transfer.db-journal"
                    self.assertEqual(db.read_bytes(), image)
                    if cut in ("ready", "locked", "commit", "durable", "undo-delete", "recovered"):
                        self.assertFalse(log.exists())
                    else:
                        self.journal(log.read_bytes(), image, before, cut)
                    committed = cut in ("commit", "durable")
                    self.assertEqual(self.scans(db), updated if committed else original)
                    self.assertEqual(db.read_bytes(), after if committed else before)

    def test_trunk_before_live_page(self):
        sql = index.build_split(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("CREATE TABLE retired(x); CREATE TABLE survivor(x); "
                             "INSERT INTO survivor VALUES('kept'); DROP TABLE retired;")
        before = self.path.read_bytes()
        self.assertEqual(unpack_from(">III", before, 28), (11, 10, 1))
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["update", sql])
        after = self.path.read_bytes()
        self.assertEqual(unpack_from(">III", after, 28), (11, 0, 0))
        self.assertEqual(after[10*PAGE:], before[10*PAGE:])
        self.assertEqual(self.scans(self.path), self.scans(reference))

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


if __name__ == "__main__":
    unittest.main()
