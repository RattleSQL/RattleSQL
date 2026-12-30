"""Move the sole key out of a leaf, reducing the index height when possible."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from struct import pack_into, unpack_from
import subprocess
import sys
import unittest

import batches
import crash
import test_index_reuse as free
import test_index_update as index
import test_update as update
from test_split_chain import BASE, PAGE

MERGE_PAGES = (1, 8, 9, 10, 13, 14)
COLLAPSE_PAGES = (1, 5, 6, 7, 8)
EIGHT_PAGES = (1, 8, 9, 10, 11, 12, 13, 14)
REMOTE_PAGES = (1, 9, 10, 11, 15, 16, 17, 18)
MISS_PAGES = (*MERGE_PAGES, 15, 16)
DONOR_PAGES = (1, 9, 10, 11, 12, 13, 14, 15)


def move(direction, row, target):
    step = 3 if direction == "ASC" else -3
    return f"UPDATE tasks SET priority={BASE+(target-409)*step} WHERE id={BASE+row}"


def build(path, direction, count, delete=None, target=30):
    # Adapt Turso test_delete_balancing to a full-width index. SQLite
    # promotes the next-to-last key, leaving a one-entry rightmost child.
    index.indexed_rows(path, direction, range(BASE, BASE+count), priority=BASE)
    if delete is not None:
        with closing(sqlite3.connect(path)) as db:
            db.execute("DELETE FROM tasks WHERE id=?", (BASE+delete,))
            db.commit()
    return move(direction, count-1, target)


def build_merge(path, direction="ASC"):
    return build(path, direction, 744, delete=40)


def build_collapse(path, direction="ASC"):
    return build(path, direction, 186, delete=40)


def fill_neighbor(path, direction, count):
    # Fill the penultimate leaf without disturbing the single last key.
    step = 3 if direction == "ASC" else -3
    with closing(sqlite3.connect(path)) as db:
        db.execute("INSERT INTO tasks VALUES(?,?,NULL)", (BASE+count+6, BASE+(count-94-409)*step))
        db.commit()
    free.retire(path, 2)


def build_eight(path, direction="ASC"):
    sql = build(path, direction, 744)
    fill_neighbor(path, direction, 744)
    return sql


def build_remote(path, direction="ASC"):
    sql = build(path, direction, 930)
    fill_neighbor(path, direction, 930)
    return sql


class Singleton(update.UpdateCase):
    def scans(self, path):
        with closing(sqlite3.connect(path)) as db:
            rows = index.ordered(db, "NOT INDEXED")
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), rows)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        return rows

    def read_index(self):
        output = subprocess.check_output([crash.READER, self.path, "--index", "by priority"], timeout=10)
        return [tuple(json.loads(line)) for line in output.splitlines()]

    def tree(self, root, children, counts):
        # A separator is an index record. Check each demoted or promoted
        # row against the sorted table as well as the parent child links.
        data = self.path.read_bytes()
        rows = self.scans(self.path)
        page = (root-1)*PAGE
        if not children:
            self.assertEqual(unpack_from(">B2xH", data, page), (10, len(rows)))
            return
        self.assertEqual(unpack_from(">B2xH", data, page), (2, len(children)-1))
        self.assertEqual(unpack_from(">I", data, page+8), (children[-1],))
        leaves = []
        position = 0
        for i, child in enumerate(children):
            count = counts[i]
            self.assertEqual(unpack_from(">B2xH", data, (child-1)*PAGE), (10, count))
            leaves.append([child, count])
            position += count
            if i < len(children)-1:
                slot, = unpack_from(">H", data, page+12+i*2)
                if rows[position][1] == 1 << 25:
                    # The four-byte rowid promoted at the exact-fit boundary.
                    self.assertEqual(unpack_from(">I4Bqi", data, page+slot),
                                     (child, 15, 3, 6, 4, *rows[position]))
                else:
                    self.assertEqual(unpack_from(">I4Bqq", data, page+slot),
                                     (child, 19, 3, 6, 6, *rows[position]))
                position += 1
        self.assertEqual(position, len(rows))
        pages, free_head, _ = unpack_from(">III", data, 28)
        return dict(pages=pages, root=root, leaves=leaves, free=free_head)

    def edit(self, label, sql, pages, root=9, cuts=True):
        before = self.path.read_bytes()
        inode = self.path.stat().st_ino
        original = self.scans(self.path)
        reference = self.sqlite_does(sql)
        copy = self.root / "expected.db"
        copy.write_bytes(reference)
        updated = self.scans(copy)
        self.assertNotEqual(updated, original)

        args = ["update", sql]
        folder = update.batches_copy(self.root, label + "-candidate")
        steps = batches.complete(folder, "commit", args)
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
        after = (folder / "transfer.db").read_bytes()
        self.assertEqual(len(after), len(before))
        # Only the free count can differ in these two inputs. The
        # one-byte miss costs us a page. The outside donor saves one.
        expected = bytearray(reference[:(root-1)*PAGE])
        if pages == MISS_PAGES:
            self.assertEqual(unpack_from(">II", expected, 32), (15, 2))
            expected[36:40] = (1).to_bytes(4, "big")
        if pages == DONOR_PAGES:
            self.assertEqual(unpack_from(">II", expected, 32), (17, 1))
            expected[36:40] = (2).to_bytes(4, "big")
        self.assertEqual(after[:(root-1)*PAGE], expected)
        for n in range(1, len(before)//PAGE + 1):
            section = slice((n-1)*PAGE, n*PAGE)
            self.assertEqual(before[section] != after[section], n in pages)
        if cuts:
            free.check_cuts(self, label, args, before, after, original, updated, pages, self.scans)
        self.assertEqual(batches.complete(self.root, "commit", args), steps)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.stat().st_ino, inode)
        self.assertEqual(self.path.read_bytes(), after)
        self.assertEqual(self.scans(self.path), updated)
        self.assertEqual(self.read_index(), updated)
        return after

    def test_adjacent(self):
        for direction in ("ASC", "DESC"):
            for delete in (None, 600):
                with self.subTest(direction=direction, delete=delete):
                    self.path.unlink(missing_ok=True)
                    sql = build(self.path, direction, 744, delete=delete, target=605)
                    self.tree(9, (10, 11, 12, 13, 14), (185, 185, 185, 184 if delete is None else 183, 1))
                    data = self.edit(f"adjacent-{direction}-{delete}", sql, (1, 8, 9, 13, 14))
                    if delete is None:
                        # 186 entries cannot fit. The old separator
                        # descends to refill the last leaf instead.
                        self.assertEqual(unpack_from(">III", data, 28), (14, 0, 0))
                        self.tree(9, (10, 11, 12, 13, 14), (185, 185, 185, 184, 1))
                        self.assertEqual(self.scans(self.path)[-1][1], BASE+742)
                    else:
                        # Now all 185 records fit, including the old divider.
                        self.assertEqual(unpack_from(">III", data, 28), (14, 14, 1))
                        self.tree(9, (10, 11, 12, 13), (185,)*4)

    def test_merge_and_split(self):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_merge(self.path, direction)
                before = self.tree(9, (10, 11, 12, 13, 14), (184, 185, 185, 184, 1))
                data = self.edit("merge-"+direction, sql, MERGE_PAGES)
                self.assertEqual(unpack_from(">III", data, 28), (14, 14, 1))
                self.assertEqual(data[-PAGE:], bytes(PAGE))
                merge = self.tree(9, (10, 11, 12, 13), (185,)*4)
                # The next move arrives at the now-full first leaf.
                # Page 14 returns to the tree, this time after page 10.
                sql = move(direction, 605, 20)
                data = self.edit("split-"+direction, sql, (1, 7, 9, 10, 13, 14))
                self.assertEqual(unpack_from(">III", data, 28), (14, 0, 0))
                split = self.tree(9, (10, 14, 11, 12, 13), (93, 92, 185, 185, 184))
                replay = dict(before=before, merge=merge, split=split)
                if direction == "ASC":
                    ascending = replay
                else:
                    self.assertEqual(replay, ascending)
        if RECORD:
            print(json.dumps(replay, indent=2))
        else:
            self.assertEqual(replay, json.loads((Path(__file__).parents[1] / "site/reuse.json").read_text()))

    def test_recycle_during_move(self):
        # Keep all 744 rows. The same move now needs the vacated page
        # immediately, before a freelist would ever reach disk.
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build(self.path, direction, 744)
                self.tree(9, (10, 11, 12, 13, 14), (185, 185, 185, 184, 1))
                data = self.edit(direction, sql, MERGE_PAGES)
                self.assertEqual(unpack_from(">III", data, 28), (14, 0, 0))
                self.tree(9, (10, 14, 11, 12, 13), (93, 92, 185, 185, 185))

    def test_full_neighbor(self):
        # Repeat the divider rotation in Turso balance_non_root across
        # four boundaries. Page 14 takes the last displaced divider.
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_eight(self.path, direction)
                self.tree(9, (10, 11, 12, 13, 14), (185, 185, 185, 185, 1))
                data = self.edit(direction, sql, EIGHT_PAGES)
                self.assertEqual(unpack_from(">III", data, 28), (16, 15, 2))
                self.assertEqual(unpack_from(">III", data, 14*PAGE), (0, 1, 16))
                self.tree(9, (10, 11, 12, 13, 14), (185, 185, 185, 185, 1))
                self.assertEqual(self.scans(self.path)[-1][1], BASE+742)

    def test_partial_chain(self):
        # The leftmost child and its separator precede this four-leaf run.
        build_eight(self.path)
        data = self.edit("middle", move("ASC", 743, 230), (1, 8, 9, 11, 12, 13, 14))
        self.assertEqual(unpack_from(">III", data, 28), (16, 15, 2))
        self.tree(9, (10, 11, 12, 13, 14), (185, 185, 185, 185, 1))

    def test_remote_split(self):
        # Six leaves would exceed the eight-write budget. Repair and
        # split separately, consuming the listed leaf as SQLite does.
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_remote(self.path, direction)
                self.tree(10, (11, 12, 13, 14, 15, 16), (185, 185, 185, 185, 185, 1))
                data = self.edit(direction, sql, REMOTE_PAGES, root=10)
                self.assertEqual(unpack_from(">III", data, 28), (18, 17, 1))
                self.assertEqual(unpack_from(">II", data, 16*PAGE), (0, 0))
                self.tree(10, (11, 18, 12, 13, 14, 15, 16), (93, 92, 185, 185, 185, 184, 1))

    def test_chain_budget(self):
        # The second leaf would trade a four-byte rowid for an eight-byte
        # rowid. Widening a different rowid costs exactly the last byte.
        for direction in ("ASC", "DESC"):
            for extra in (0, 1):
                with self.subTest(direction=direction, extra=extra):
                    self.path.unlink(missing_ok=True)
                    ids = list(range(BASE, BASE+746))
                    ids[186:190] = (0, -1, 1 << 24, 128 if extra else 2)
                    ids[372] = 1 << 25
                    index.indexed_rows(self.path, direction, ids, priority=BASE)
                    fill_neighbor(self.path, direction, 746)
                    self.tree(9, (10, 11, 12, 13, 14), (185, 187, 185, 185, 1))
                    page = self.path.read_bytes()[10*PAGE:11*PAGE]
                    slots = unpack_from(">187H", page, 8)
                    # One length byte and two slot bytes per record.
                    self.assertEqual(sum(page[i]+3 for i in slots) + 4, 4088+extra)
                    sql = move(direction, 745, 30)
                    pages = MISS_PAGES if extra else EIGHT_PAGES
                    data = self.edit(f"fit-{direction}-{extra}", sql, pages, cuts=False)
                    self.assertEqual(unpack_from(">III", data, 28), (16, 15, 2-extra))
                    if extra:
                        self.tree(9, (10, 16, 11, 12, 13, 14), (93, 92, 187, 185, 184, 1))
                    else:
                        self.tree(9, (10, 11, 12, 13, 14), (185, 187, 185, 185, 1))
                        self.assertEqual(unpack_from(">H", data, 10*PAGE+5), (8+187*2,))

    def test_chain_parent(self):
        # As in test_root_budget, each 228th row rises into the root.
        # SQLite shifts the last divider left to keep a single final key.
        # All four replacement dividers need one more byte for the rowid.
        def occupied(data):
            root = data[239*PAGE:240*PAGE]
            self.assertEqual(unpack_from(">B2xH", root), (2, 185))
            slots = unpack_from(">185H", root, 12)
            return sum(root[i+4] + 7 for i in slots)  # link, length and slot

        for miss in (0, 1):
            with self.subTest(miss=miss):
                self.path.unlink(missing_ok=True)
                n = 228*185
                widths = {i*228-1: 3 for i in (182, 183, 184)}
                widths[n-2] = 3
                # Widen untouched separators by 14 or 15 bytes in total.
                prefix = (8, 8, 8, 8, 3) if miss else (8, 8, 8, 6, 4)
                widths.update({i*228-1: w for i, w in enumerate(prefix, 1)})

                def key(i):
                    return (1 << (8*widths.get(i, 4)-2)) + i

                index.indexed_rows(self.path, "ASC", map(key, range(n)), priority=BASE)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("INSERT INTO tasks VALUES(?,?,NULL)", (key(n), BASE+3*(n-100-409)))
                    db.commit()
                before = self.path.read_bytes()
                self.assertEqual(len(before), 426*PAGE)
                self.assertEqual(occupied(before), 4080+miss)
                sql = f"UPDATE tasks SET priority={BASE+3*(n-800-409)} WHERE id={key(n-1)}"
                if miss:
                    self.refuse(sql, "the index move would split the root")
                    continue
                reference = self.root / "sqlite.db"
                reference.write_bytes(self.sqlite_does(sql))
                self.assertEqual(reference.stat().st_size, 429*PAGE)
                steps = batches.complete(self.root, "commit", ["update", sql])
                pages = (1, 239, 240, 422, 423, 424, 425, 426)
                self.assertEqual(steps[6:-3], [f"write-{p}" for p in pages])
                after = self.path.read_bytes()
                self.assertEqual(len(after), len(before))
                self.assertEqual(occupied(after), 4084)
                self.assertEqual(self.scans(self.path), self.scans(reference))

    def test_outside_donor(self):
        # Move the fifth separator. Its one-key donor must be promoted
        # outside the four dividers that change in the rotation.
        build_remote(self.path)
        for i in range(744, 928):
            batches.complete(self.root, "commit", ["update", move("ASC", i, 1000+i)])
        self.tree(10, (11, 12, 13, 14, 15, 16), (185, 185, 185, 185, 1, 185))
        data = self.edit("outside", move("ASC", 928, 30), DONOR_PAGES, root=10)
        self.assertEqual(unpack_from(">III", data, 28), (18, 17, 2))
        self.tree(10, (11, 12, 13, 14, 15, 16), (185, 185, 185, 185, 1, 185))

    def test_reverse_chain(self):
        # Start with the singleton on the left. Moving the first
        # separator leaves its donor page byte-identical.
        build_eight(self.path, "DESC")
        for i in range(184):
            batches.complete(self.root, "commit", ["update", move("DESC", i, 800+i)])
        self.tree(9, (10, 11, 12, 13, 14), (1, 185, 185, 185, 185))
        data = self.edit("reverse", move("DESC", 185, 860), (1, 5, 9, 11, 12, 13, 14))
        self.assertEqual(unpack_from(">III", data, 28), (16, 15, 2))
        self.tree(9, (10, 11, 12, 13, 14), (1, 185, 185, 185, 185))

    def test_leftmost_donor(self):
        # Fill the sparse rightmost leaf from the left. Now its old
        # sibling link must shift when the first two children merge.
        build(self.path, "DESC", 558, delete=200)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO tasks VALUES(?,?,NULL)", (BASE+750, BASE+27))
            db.commit()
        for i in range(184):
            batches.complete(self.root, "commit", ["update", move("DESC", i, 600+i)])
        self.tree(8, (9, 10, 11, 12), (1, 184, 185, 185))
        # Moving the first root separator makes its one-key predecessor
        # supply the replacement. It must be demoted into page 9 exactly
        # once when page 10 is taken for the rightmost split.
        sql = move("DESC", 185, 630)
        data = self.edit("left", sql, (1, 5, 8, 9, 10, 12), root=8)
        self.assertEqual(unpack_from(">III", data, 28), (12, 0, 0))
        self.tree(8, (9, 11, 12, 10), (185, 185, 93, 92))

    def test_collapse(self):
        # Turso's balance-shallower copies the only remaining child
        # into the root. Require both old children on the freelist.
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_collapse(self.path, direction)
                self.tree(6, (7, 8), (183, 1))
                data = self.edit(direction, sql, COLLAPSE_PAGES, root=6)
                self.assertEqual(unpack_from(">III", data, 28), (8, 7, 2))
                self.assertEqual(unpack_from(">III", data, 6*PAGE), (0, 1, 8))
                self.assertEqual(data[6*PAGE+12:], bytes(2*PAGE-12))
                self.tree(6, (), ())
                # SQLite grows back to two levels and consumes both pages.
                inode = self.path.stat().st_ino
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("INSERT INTO tasks VALUES(?,?,NULL)", (BASE+186, BASE+400))
                    db.commit()
                self.assertEqual(self.path.stat().st_ino, inode)
                data = self.path.read_bytes()
                self.assertEqual(unpack_from(">III", data, 28), (8, 0, 0))
                self.assertEqual(data[5*PAGE], 2)
                rows = self.scans(self.path)
                self.assertEqual(len(rows), 186)
                self.assertEqual(self.read_index(), rows)

    def test_existing_trunk(self):
        sql = build_merge(self.path)
        free.retire(self.path, 1)
        data = self.edit("existing", sql, (*MERGE_PAGES, 15))
        self.assertEqual(unpack_from(">III", data, 28), (15, 15, 2))
        self.assertEqual(unpack_from(">III", data, 14*PAGE), (0, 1, 14))
        self.assertEqual(data[13*PAGE:14*PAGE], bytes(PAGE))
        self.tree(9, (10, 11, 12, 13), (185,)*4)

    def test_full_trunk(self):
        # SQLite leaves six slots unused in a 4 KiB trunk. Check both
        # sides of its writer limit, independently of the reader limit.
        for leaves in (1015, 1016):
            with self.subTest(leaves=leaves):
                self.path.unlink(missing_ok=True)
                sql = build_collapse(self.path)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("CREATE TABLE filler(x)")
                    db.execute("INSERT INTO filler VALUES(zeroblob(?))", (4092*leaves,))
                    db.execute("DROP TABLE filler")
                    db.commit()
                before = self.path.read_bytes()
                self.assertEqual(unpack_from(">II", before, 32), (10, leaves+1))
                self.assertEqual(unpack_from(">II", before, 9*PAGE), (0, leaves))
                pages = (*COLLAPSE_PAGES, 10) if leaves == 1015 else COLLAPSE_PAGES
                data = self.edit(str(leaves), sql, pages, root=6, cuts=False)
                if leaves == 1015:
                    # The first child takes the last slot. The second
                    # must start a trunk pointing back to that full page.
                    self.assertEqual(unpack_from(">II", data, 32), (8, 1018))
                    self.assertEqual(unpack_from(">II", data, 7*PAGE), (10, 0))
                    self.assertEqual(unpack_from(">II", data, 9*PAGE), (0, 1016))
                    self.assertEqual(unpack_from(">I", data, 10*PAGE-28), (7,))
                else:
                    self.assertEqual(unpack_from(">II", data, 32), (7, 1019))
                    self.assertEqual(unpack_from(">III", data, 6*PAGE), (10, 1, 8))

    def test_already_free(self):
        sql = build_merge(self.path)
        free.retire(self.path, 1)
        # Pretend the live page about to be retired was already free.
        damaged = bytearray(self.path.read_bytes())
        pack_into(">I", damaged, 36, 2)
        pack_into(">II", damaged, 14*PAGE+4, 1, 14)
        self.path.write_bytes(damaged)
        result = batches.execute(self.root, "commit", ["update", sql])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.splitlines(), [b"ready"])
        self.assertIn(b"invalid freelist trunk", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), damaged)


RECORD = __name__ == "__main__" and sys.argv[1:] == ["--record"]
if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "Singleton.test_merge_and_split"] if RECORD else None)
