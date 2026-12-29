"""Redistribute or split a three-leaf window, then let both writers edit it."""
from contextlib import closing
import json
import sqlite3
from struct import unpack_from
import subprocess
import unittest

import batches
import crash
import test_index_update as index
import test_update as update

BASE = 2**60
PAGE = 4096
WRITES = (1, 8, 9, 10, 11, 12, 13)


def build_spare(path, direction="ASC"):
    # The third leaf can take a key, but the fourth separator's donor
    # is outside the first three children and must be written separately.
    _, step = index.indexed_rows(path, direction, range(BASE, BASE+744), priority=BASE)
    with closing(sqlite3.connect(path)) as db:
        db.execute("DELETE FROM tasks WHERE id=?", (BASE+400,))
        db.commit()
    return f"UPDATE tasks SET priority={BASE-409*step} WHERE id={BASE+742}"


class SplitChain(update.UpdateCase):
    def priority(self, n):
        return BASE + (n - 409) * self.step

    def move(self, row, target):
        return f"UPDATE tasks SET priority={self.priority(target)} WHERE id={BASE+row}"

    def layout(self, data, dividers, children, counts):
        root = data[8*PAGE:9*PAGE]
        self.assertEqual(unpack_from(">B2xH", root), (2, len(dividers)))
        self.assertEqual(unpack_from(">I", root, 8), (children[-1],))
        slots = unpack_from(f">{len(dividers)}H", root, 12)
        # Check the four-byte left links and both eight-byte integers.
        for pos, left, row in zip(slots, children, dividers):
            self.assertEqual(unpack_from(">I4Bqq", root, pos),
                             (left, 19, 3, 6, 6, self.priority(row), BASE + row))
        for page, n in zip(children, counts):
            leaf = data[(page-1)*PAGE:page*PAGE]
            self.assertEqual(unpack_from(">B2xH", leaf), (10, n))
            # SQLite can leave a freeblock when promoting a separator.
            offsets = unpack_from(f">{n}H", leaf, 8)
            self.assertEqual({leaf[i] + 1 + 2 for i in offsets}, {22})

    def scans(self, path):
        with closing(sqlite3.connect(path)) as db:
            table = index.ordered(db, "NOT INDEXED")
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), table)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        return table

    def check_split(self, before, path, reference, torn=False):
        after = path.read_bytes()
        self.assertEqual(unpack_from(">I", after, 28), (15,))
        if torn:
            self.assertEqual(len(after), 14*PAGE)
            with self.assertRaisesRegex(sqlite3.DatabaseError, "malformed"):
                self.scans(path)
            return
        self.assertEqual(len(reference), 15*PAGE)
        self.assertEqual(len(after), len(reference))
        # SQLite may repartition all three leaves. Both engines change
        # the same table bytes and agree on every key.
        self.assertEqual(after[:8*PAGE], reference[:8*PAGE])
        copy = self.root / "reference.db"
        copy.write_bytes(reference)
        self.assertEqual(self.scans(path), self.scans(copy))
        self.assertEqual(after[10*PAGE:12*PAGE], before[10*PAGE:12*PAGE])
        self.assertEqual(after[13*PAGE:14*PAGE], before[13*PAGE:])
        self.layout(after, (92, 185, 371, 557, 741), (10, 15, 11, 12, 13, 14), (93, 92, 185, 185, 183, 1))

    def readers(self):
        expected = self.scans(self.path)
        for query in (["--index", "by priority"],
                      [f"SELECT priority,id FROM tasks NOT INDEXED ORDER BY priority {self.direction},id"]):
            output = subprocess.check_output([crash.READER, self.path, *query], timeout=10)
            self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], expected)
        return expected

    def check_spare(self, before, path, reference, torn=False):
        if torn:
            with closing(sqlite3.connect(path)) as db:
                self.assertNotEqual(index.ordered(db, 'INDEXED BY "by priority"'),
                                    index.ordered(db, "NOT INDEXED"))
            return
        after = path.read_bytes()
        self.assertEqual(len(after), 14*PAGE)
        self.assertEqual(after[:8*PAGE], reference[:8*PAGE])
        self.assertEqual(after[13*PAGE:], before[13*PAGE:])
        self.layout(after, (184, 370, 557, 741), (10, 11, 12, 13, 14), (185, 185, 185, 183, 1))
        copy = self.root / "reference.db"
        copy.write_bytes(reference)
        self.assertEqual(self.scans(path), self.scans(copy))

    def undo_spare(self, sql):
        old = self.path.read_bytes()
        partial = bytearray((self.root / self.direction / "transfer.db").read_bytes())
        steps = batches.complete(self.root, "rollback", ["update", sql])
        self.assertEqual(steps[6:14], [*(f"write-{n}" for n in WRITES), "synced"])
        undo = ["recover-locked", "verified", *(f"undo-{n}" for n in WRITES),
                "undo-synced", "undo-delete", "recovered"]
        self.assertEqual(steps[14:], undo)
        self.assertEqual(self.path.read_bytes(), old)
        self.assertFalse(self.log.exists())
        for cut in undo:
            with self.subTest(rollback=cut):
                folder = update.batches_copy(self.root, self.direction + "-" + cut)
                batches.interrupt(folder, "rollback", ["update", sql], steps, cut)
                path, log = folder / "transfer.db", folder / "transfer.db-journal"
                image = path.read_bytes()
                if cut.startswith("undo-") and cut.split("-")[1].isdigit():
                    end = PAGE * int(cut.split("-")[1])
                    partial[end-PAGE:end] = old[end-PAGE:end]
                self.assertEqual(image, partial)
                if cut in undo[:-2]:
                    journal = log.read_bytes()
                    update.check_journal(journal, old, WRITES)
                    replay = crash.replay(crash.journal_frame(image, journal))
                    self.assertEqual(replay.returncode, 0, replay.stderr)
                    self.assertEqual(replay.stdout, old)
                else:
                    self.assertFalse(log.exists())
                self.scans(path)
                self.assertEqual(path.read_bytes(), old)

    def test_spare(self):
        for self.direction in ("ASC", "DESC"):
            with self.subTest(direction=self.direction):
                self.path.unlink(missing_ok=True)
                sql = build_spare(self.path, self.direction)
                self.step = 3 if self.direction == "ASC" else -3
                self.layout(self.path.read_bytes(), (185, 371, 557, 742),
                            (10, 11, 12, 13, 14), (185, 185, 184, 184, 1))
                self.interrupt(self.direction, sql, index.TABLES, self.check_spare,
                               recovered=self.scans, index_pages=5)
                self.undo_spare(sql)

                inode = self.path.stat().st_ino
                steps = batches.complete(self.root, "commit", ["update", sql])
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in WRITES])
                balanced = self.readers()
                # SQLite takes the key back to the donor leaf. RattleSQL
                # can move it to the first leaf again without growing.
                with closing(sqlite3.connect(self.path)) as db:
                    self.assertEqual(db.execute(self.move(742, 605)).rowcount, 1)
                    db.commit()
                middle = self.readers()
                self.assertEqual([k for p, k in middle if p == self.priority(605)], [BASE+605, BASE+742])
                batches.complete(self.root, "commit", ["update", sql])
                self.assertEqual(self.readers(), balanced)
                self.assertEqual(self.path.stat().st_ino, inode)
                self.assertEqual(self.path.stat().st_size, 14*PAGE)

    def test_fourth_separator(self):
        # Turso's balance_non_root takes the first three children for a
        # left edge overflow. After two promotions 556 entries would need
        # to fit in 3 * floor(4088 / 22) = 555 slots. The donor is outside.
        for self.direction in ("ASC", "DESC"):
            with self.subTest(direction=self.direction):
                self.path.unlink(missing_ok=True)
                root, self.step = index.indexed_rows(self.path, self.direction, range(BASE, BASE+744), priority=BASE)
                self.assertEqual(root, 8*PAGE)
                self.layout(self.path.read_bytes(), (185, 371, 557, 742),
                            (10, 11, 12, 13, 14), (185, 185, 185, 184, 1))
                sql = self.move(742, 0)
                self.interrupt(self.direction, sql, index.TABLES, self.check_split, recovered=self.scans, index_pages=4)

                inode = self.path.stat().st_ino
                steps = batches.complete(self.root, "commit", ["update", sql])
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in (1, 8, 9, 10, 13, 15)])
                split = self.readers()
                # SQLite moves row 2 from page 10 to the new page 15,
                # tied with row 120. RattleSQL moves it back on the same inode.
                with closing(sqlite3.connect(self.path)) as db:
                    self.assertEqual(db.execute(self.move(2, 120)).rowcount, 1)
                    db.commit()
                middle = self.readers()
                self.assertEqual([k for p, k in middle if p == self.priority(120)], [BASE+2, BASE+120])
                data = self.path.read_bytes()
                self.assertEqual([unpack_from(">H", data, (n-1)*PAGE+3)[0] for n in (10, 15)], [92, 93])
                steps = batches.complete(self.root, "commit", ["update", self.move(2, 2)])
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in (1, 4, 10, 15)])
                self.assertEqual(self.readers(), split)
                self.assertEqual(self.path.stat().st_ino, inode)
                self.assertEqual(self.path.stat().st_size, 15*PAGE)


if __name__ == "__main__":
    unittest.main()
