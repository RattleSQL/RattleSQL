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

    def check_index(self, before, path, reference, torn=False):
        self.check_scans(path, torn)
        if torn:
            return
        copy = self.root / "reference.db"
        copy.write_bytes(reference)
        self.assertEqual(update.typed(path, TABLES), update.typed(copy, TABLES))
        after = path.read_bytes()
        self.assertEqual(len(after), len(before))
        self.assertEqual(after[:4096], reference[:4096])
        pages = [i for i in range(4096, len(before), 4096) if before[i:i+4096] != after[i:i+4096]]
        self.assertEqual(sorted(before[i] for i in pages), [10, 13])
        leaf, = (i for i in pages if before[i] == 13)
        self.assertEqual(after[leaf:leaf+4096], reference[leaf:leaf+4096])
        index, = (i for i in pages if before[i] == 10)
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
                    self.refuse(f"UPDATE tasks SET priority=30 WHERE id={promoted}", "promoted")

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
