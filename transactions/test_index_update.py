"""Move one integer key in a secondary index belonging to a SQLite table."""
from contextlib import closing
import sqlite3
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
    return db.execute(f"SELECT priority,id FROM tasks {hint} ORDER BY priority DESC,id").fetchall()


class IndexUpdate(update.UpdateCase):
    def check_index(self, before, path, reference, torn=False):
        with closing(sqlite3.connect(path)) as db:
            index = ordered(db, 'INDEXED BY "by priority"')
            table = ordered(db, "NOT INDEXED")
        if torn:
            self.assertNotEqual(index, table)
            return
        self.assertEqual(index, table)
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
        self.refuse(SQL, "index leaf")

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
