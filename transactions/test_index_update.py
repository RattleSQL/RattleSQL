"""Move one integer key in a secondary index belonging to a SQLite table."""
from contextlib import closing
import sqlite3
from struct import unpack_from
import unittest

import batches
import test_update as update

SQL = "UPDATE tasks SET priority = -7 WHERE id = 0"
TABLES = ("tasks", "other")
DDL = """CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority BIGINT, body TEXT);
         CREATE TABLE other(note TEXT);
         INSERT INTO other VALUES('untouched');"""


def build(path, direction="DESC"):
    update.build(path, DDL)
    with closing(sqlite3.connect(path)) as db:
        ids = [-2**63, -1, 0, 1, 2**63-1]
        db.executemany("INSERT INTO tasks VALUES (?,?,?)",
                       [(i, 11 if i == 0 else -7, str(i)) for i in ids] +
                       [(i, i % 8 + 2, "note"*30) for i in range(2, 102)])
        db.execute(f'CREATE INDEX "by priority" ON tasks([priority] COLLATE binary {direction})')
        db.execute("CREATE INDEX by_body ON tasks(body)")
        db.execute("DELETE FROM tasks WHERE id IN (33,45,62,63,79)")
        db.commit()
        return db.execute("SELECT rootpage FROM sqlite_schema WHERE name='by priority'").fetchone()[0]


def ordered(db, hint):
    # Order in the direction of the index, including its ascending rowid tie-break.
    desc = db.execute('PRAGMA index_xinfo("by priority")').fetchone()[3]
    order = "DESC" if desc else "ASC"
    return db.execute(f"SELECT priority,id FROM tasks {hint} ORDER BY priority {order},id").fetchall()


class IndexUpdate(update.UpdateCase):
    def check_scans(self, path, torn=False):
        with closing(sqlite3.connect(path)) as db:
            index = ordered(db, 'INDEXED BY "by priority"')
            table = ordered(db, "NOT INDEXED")
        if torn:
            self.assertNotEqual(index, table)
            return
        self.assertEqual(index, table)

    def check_table(self, before, path, reference):
        copy = self.root / "reference.db"
        copy.write_bytes(reference)
        self.assertEqual(update.typed(path, TABLES), update.typed(copy, TABLES))
        after = path.read_bytes()
        self.assertEqual(len(after), len(before))
        self.assertEqual(after[:4096], reference[:4096])
        pages = [i for i in range(4096, len(before), 4096) if before[i:i+4096] != after[i:i+4096]]
        leaf, = (i for i in pages if before[i] == 13)
        self.assertEqual(after[leaf:leaf+4096], reference[leaf:leaf+4096])
        return after, set(pages) - {leaf}

    def check_index(self, before, path, reference, torn=False):
        self.check_scans(path, torn)
        if torn:
            return
        after, pages = self.check_table(before, path, reference)
        index, = pages
        self.assertEqual(before[index], 10)
        self.assertEqual(after[index:index+8], before[index:index+8])

    def test_interrupt(self):
        build(self.path)
        self.interrupt("index", SQL, TABLES, self.check_index)

    def test_move_through_ties(self):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                build(self.path, direction)
                for value in (-7, 127, -128, 3, 11):
                    sql = f"UPDATE tasks SET PRIORITY={value} WHERE rowid=0"
                    old, reference = self.path.read_bytes(), self.sqlite_does(sql)
                    batches.complete(self.root, "commit", ["update", sql])
                    self.check_index(old, self.path, reference)
                    committed = self.path.read_bytes()
                    self.assertEqual(batches.complete(self.root, "commit", ["update", sql]), ["ready", "unchanged"])
                    self.assertEqual(self.path.read_bytes(), committed)
                    self.assertFalse(self.log.exists())
                before = self.path.read_bytes()
                batches.complete(self.root, "rollback", ["update", SQL])
                self.assertEqual(self.path.read_bytes(), before)
                self.assertFalse(self.log.exists())

    def test_adjacent_fragments(self):
        # SQLite reuses the middle cell twice, first eight to six body
        # bytes, then six to four. The two fragments touch on both pages.
        update.build(self.path, DDL + """
            CREATE INDEX "by priority" ON tasks(priority);
            INSERT INTO tasks VALUES (1,10,NULL),(2,140737488355328,NULL),(3,12,NULL);
            DELETE FROM tasks WHERE id=2;
            INSERT INTO tasks VALUES (2,2147483648,NULL);
            DELETE FROM tasks WHERE id=2;
            INSERT INTO tasks VALUES (2,8388608,NULL);
        """)
        before = self.path.read_bytes()
        sql = "UPDATE tasks SET priority=-8388609 WHERE id=2"
        reference = self.sqlite_does(sql)
        for base in (4096, 3*4096):
            self.assertEqual(before[base+7], 4)
            self.path.write_bytes(before[:base+7] + b"\x03" + before[base+8:])
            self.refuse(sql, "fragment")
        self.path.write_bytes(before)
        batches.complete(self.root, "commit", ["update", sql])
        self.check_index(before, self.path, reference)

    def test_integer_widths(self):
        update.build(self.path, DDL + 'CREATE INDEX "by priority" ON tasks(priority)')
        starts = [0, -128, -32768, -2**23, -2**31, -2**47, -2**63]
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("INSERT INTO tasks VALUES (?,?,'')", enumerate(starts))
            db.commit()
        for key, value in enumerate(starts):
            sql = f"UPDATE tasks SET priority={-value-1 if value else 1} WHERE id={key}"
            old, reference = self.path.read_bytes(), self.sqlite_does(sql)
            batches.complete(self.root, "commit", ["update", sql])
            self.check_index(old, self.path, reference)

    def test_unsupported_indexes(self):
        for clause in ("UNIQUE INDEX ix ON tasks(priority)", "INDEX ix ON tasks(priority,body)",
                       "INDEX ix ON tasks(priority) WHERE id > 0", "INDEX ix ON tasks(abs(priority))",
                       "INDEX ix ON tasks(priority COLLATE NOCASE)",
                       "INDEX ix ON tasks(priority); CREATE INDEX iy ON tasks(priority DESC)"):
            with self.subTest(clause=clause):
                self.path.unlink(missing_ok=True)
                update.build(self.path, DDL + "INSERT INTO tasks VALUES(0,11,''); CREATE " + clause)
                self.refuse(SQL, "index uses")
        self.path.unlink()
        build(self.path)
        self.refuse("UPDATE tasks SET body='hi' WHERE id=0", "index uses")
        self.refuse("UPDATE tasks SET priority=128 WHERE id=0", "different size")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO tasks VALUES (222,'unknown',NULL)")
            db.commit()
            self.refuse(SQL, "non-integer")
            db.executemany("INSERT INTO tasks VALUES (?,5,NULL)", ((i,) for i in range(500, 1500)))
            db.commit()
        self.refuse(SQL, "non-integer")

    def two_levels(self, direction):
        self.path.unlink(missing_ok=True)
        update.build(self.path, DDL)
        with closing(sqlite3.connect(self.path)) as db:
            # Fixed-width cells. Each priority has seven negative and seven positive rowids.
            db.executemany("INSERT INTO tasks VALUES (?,?,NULL)",
                           ((sign * (2**62 + i), 2 + i // 7) for i in range(392) for sign in (-1, 1)))
            db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
            db.commit()
            page, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='by priority'").fetchone()

        data = self.path.read_bytes()
        root = (page - 1) * 4096
        self.assertEqual((data[root], data[root+3:root+5]), (2, b"\x00\x02"))
        # The child pointer precedes a one-byte length, three header bytes, priority and rowid.
        first, second = unpack_from(">HH", data, root + 12)
        left, lo, lower_id = unpack_from(">I4xBq", data, root + first)
        middle, hi, upper_id = unpack_from(">I4xBq", data, root + second)
        right, = unpack_from(">I", data, root + 8)
        self.assertTrue(lower_id < 0 < upper_id)
        self.assertTrue(min(lo, hi) < 30 < max(lo, hi))
        self.assertEqual([data[(n-1)*4096] for n in (left, middle, right)], [10, 10, 10])
        return root, (lo, lower_id), (hi, upper_id)

    def test_two_level_ties(self):
        for direction in ("ASC", "DESC"):
            _, lower, upper = self.two_levels(direction)
            # Both rows start at priority 30. They remain in the middle leaf only
            # because the rowid compares above the first separator and below the second.
            for sign, (priority, promoted) in [(1, lower), (-1, upper)]:
                with self.subTest(direction=direction, priority=priority):
                    rowid = sign * (2**62 + 196)
                    sql = f"UPDATE tasks SET priority={priority} WHERE id={rowid}"
                    self.interrupt(f"{direction}-{priority}", sql, TABLES, self.check_index,
                                   recovered=self.check_scans)
                    # A promoted row cannot cross the other separator.
                    beyond = 100 if priority < 30 else -100
                    self.refuse(f"UPDATE tasks SET priority={beyond} WHERE id={promoted}", "promoted")

    def indexed_rows(self, direction, ids):
        self.path.unlink(missing_ok=True)
        update.build(self.path, DDL)
        step = 3 if direction == "ASC" else -3
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("INSERT INTO tasks VALUES (?,?,NULL)",
                           ((key, 2000 + step * (i-409)) for i, key in enumerate(ids)))
            db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
            db.commit()
            page, = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='by priority'").fetchone()
        self.parent = (page - 1) * 4096
        return step

    def full_leaves(self, direction, sign, spare=False):
        # Adapt Turso's btree-interior-divider-page-size test to two 4 KiB
        # leaves. The separator consumes space only in the parent. Including
        # two-byte slots, 407 ten-byte and two nine-byte entries fill a leaf.
        ids = list(range(1000, 1819))
        ids[:2], ids[-2:] = [-2, -3], [2, 3]
        if spare:
            ids[2 if sign < 0 else -3] = 4
        ids[408:411] = [-1408 * sign, 500 * sign, -1410 * sign]
        step = self.indexed_rows(direction, ids)
        data = self.path.read_bytes()
        self.assertEqual(unpack_from(">B2xH", data, self.parent), (2, 1))
        offset, = unpack_from(">H", data, self.parent + 12)
        self.cell = self.parent + offset
        left, value, key = unpack_from(">I4xhh", data, self.cell)
        right, = unpack_from(">I", data, self.parent + 8)
        self.assertEqual((value, key), (2000, 500 * sign))
        self.leaves = {-1: (left-1)*4096, 1: (right-1)*4096}
        self.neighbors = {-1: (2000-step, ids[408]), 1: (2000+step, ids[410])}
        self.check_space(data, sign if spare else 0)
        return step

    def check_space(self, data, spare):
        for side, base in self.leaves.items():
            kind, free, count, top, fragments = unpack_from(">BHHHB", data, base)
            self.assertEqual((kind, free, count), (10, 0, 409))
            # SQLite can leave the one spare byte inside the cell area.
            self.assertEqual(top - 8 - 2*count + fragments, int(side == spare))

    def balance(self, label, sql, divider, changed, spare=0):
        def check(before, path, reference, torn=False):
            self.check_scans(path, torn)
            if torn:
                return
            after, pages = self.check_table(before, path, reference)
            self.assertEqual(pages, {self.parent} | {self.leaves[side] for side in changed})
            # Keep both links. Repacking may clear the gap between slots
            # and cells. An in-place edit must preserve even those bytes.
            end = self.parent + 14 if changed else self.cell
            self.assertEqual(after[self.parent:end], before[self.parent:end])
            self.assertEqual(after[self.cell:self.cell+8], before[self.cell:self.cell+8])
            self.assertEqual(unpack_from(">hh", after, self.cell + 8), divider)
            self.check_space(after, spare)

        self.interrupt(label, sql, TABLES, check, recovered=self.check_scans, index_pages=1+len(changed))

    def test_promoted_ties(self):
        # Both neighbors have the opposite rowid sign to the promoted key.
        # Matching one priority keeps the row in place. Matching the other
        # exchanges it with that neighbor, even if priorities descend.
        for direction in ("ASC", "DESC"):
            for sign in (-1, 1):
                step = self.full_leaves(direction, sign)
                key = sign * 500
                for side in (-1, 1):
                    with self.subTest(direction=direction, key=key, side=side):
                        value = 2000 + step * side
                        sql = f"UPDATE tasks SET priority={value} WHERE id={key}"
                        label = f"{direction}-{key}-{side}"
                        if side == sign:
                            self.balance(label, sql, self.neighbors[side], [side])
                        else:
                            self.balance(label, sql, (value, key), [])

    def root_cells(self, data):
        self.assertEqual(unpack_from(">B2xH", data, self.parent), (2, 2))
        first, second = unpack_from(">HH", data, self.parent + 12)
        a, b = self.parent + first, self.parent + second
        return data[a:a+5+data[a+4]], data[b:b+5+data[b+4]], data[self.parent+8:self.parent+12]

    def test_resize_separator(self):
        # Swapping one- and two-byte rowids changes the root slot offsets.
        # Only the first record may change. The second retains the middle link.
        for grow in (True, False):
            with self.subTest(grow=grow):
                ids = list(range(1000, 1900))
                ids[:2] = [-2, -3]
                ids[409 if grow else 410] = 5
                self.indexed_rows("ASC", ids)
                before = self.path.read_bytes()
                first, second, right = self.root_cells(before)
                middle = (int.from_bytes(second[:4], "big") - 1) * 4096
                slot, = unpack_from(">H", before, middle + 8)
                cell = middle + slot
                promoted = first[:4] + before[cell:cell+1+before[cell]]
                self.assertEqual(len(promoted) - len(first), 1 if grow else -1)
                sql = f"UPDATE tasks SET priority=2004 WHERE id={ids[409]}"
                reference = self.sqlite_does(sql)
                batches.complete(self.root, "commit", ["update", sql])
                self.check_scans(self.path)
                after, pages = self.check_table(before, self.path, reference)
                self.assertEqual(pages, {self.parent, middle})
                self.assertEqual(self.root_cells(after), (promoted, second, right))

    def test_redistribute(self):
        # The nine-byte entry moves into a full leaf. Its ten-byte neighbor
        # goes up and the old divider comes down. The source needs one byte
        # free for this to work. Moving another entry would overfill it.
        for direction in ("ASC", "DESC"):
            for source in (-1, 1):
                with self.subTest(direction=direction, source=source):
                    step = self.full_leaves(direction, source)
                    sql = f"UPDATE tasks SET priority={2000 - 30*step*source} WHERE id={2*source}"
                    self.refuse(sql, "the index move would split a leaf")
                    self.full_leaves(direction, source, spare=True)
                    divider = self.neighbors[-source]
                    self.balance(f"{direction}-{source}", sql, divider, [-1, 1], spare=-source)

    def test_other_sibling(self):
        # Move nine bytes from the full left leaf into the full middle one.
        # The left leaf falls one byte short of taking the first separator.
        # Only an exchange through the second separator can make room.
        ids = list(range(1000, 1900))
        ids[:2], ids[608:610] = [-2, -3], [2, 3]
        self.indexed_rows("ASC", ids)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO tasks VALUES(5000,2004,NULL)")
            db.commit()
        before = self.path.read_bytes()
        first, second, right = self.root_cells(before)
        self.assertEqual(unpack_from(">I4xhh", first), (8, 2000, 1409))
        self.assertEqual(unpack_from(">I4xhh", second), (9, 3227, 1818))
        self.assertEqual(int.from_bytes(right, "big"), 10)
        self.leaves = {-1: 7*4096, 1: 8*4096}
        self.check_space(before, 0)

        sql = "UPDATE tasks SET priority=2090 WHERE id=-2"
        reference = self.sqlite_does(sql)
        steps = batches.complete(self.root, "commit", ["update", sql])
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in (1, 4, 7, 8, 9, 10)])
        self.check_scans(self.path)
        after, pages = self.check_table(before, self.path, reference)
        self.assertEqual(pages, {self.parent, 7*4096, 8*4096, 9*4096})
        left, new, last = self.root_cells(after)
        self.assertEqual((left, last), (first, right))
        self.assertEqual(unpack_from(">I4xhh", new), (9, 3224, 1817))

    def test_damaged_branch(self):
        root, (priority, _), _ = self.two_levels("ASC")
        sql = f"UPDATE tasks SET priority={priority} WHERE id={2**62 + 196}"
        data = self.path.read_bytes()
        first, = unpack_from(">H", data, root + 12)
        right, = unpack_from(">I", data, root + 8)
        other = (right - 1) * 4096
        cell, = unpack_from(">H", data, other + 8)
        # Both a promoted key and a sibling outside the edit path must agree with the table.
        for offset, reason in [(root + first + 8, "disagrees"), (other + cell + 4, "disagrees"),
                               (root + 7, "fragment"), (other + 7, "fragment")]:
            with self.subTest(offset=offset):
                self.path.write_bytes(data[:offset] + bytes([data[offset] ^ 1]) + data[offset+1:])
                self.refuse(sql, reason)
        # The rightmost child must not alias the root or a previous child.
        left, = unpack_from(">I", data, root + first)
        for child in (root // 4096 + 1, left):
            with self.subTest(child=child):
                self.path.write_bytes(data[:root+8] + child.to_bytes(4, "big") + data[root+12:])
                self.refuse(sql, "invalid index child")

    def test_damaged_index(self):
        at = (build(self.path) - 1) * 4096
        old = self.path.read_bytes()
        self.assertTrue(int.from_bytes(old[at+1:at+3], "big"))
        slot = int.from_bytes(old[at+10:at+12], "big")
        end = at + slot + old[at+slot]
        for pos, data, message in [(at+8, old[at+10:at+12], "disagrees"),
                                   (end, bytes([old[end] ^ 1]), "disagrees"),
                                   (at+1, slot.to_bytes(2, "big"), "leaf"),
                                   (at+7, b"\x3f", "fragment")]:
            with self.subTest(pos=pos):
                self.path.write_bytes(old[:pos] + data + old[pos+len(data):])
                self.refuse(SQL, message)


if __name__ == "__main__":
    unittest.main()
