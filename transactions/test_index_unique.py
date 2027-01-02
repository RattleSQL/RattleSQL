"""An integer UNIQUE key can move or be reused, but cannot belong to two jobs."""
from contextlib import closing
import json
import sqlite3
from struct import unpack_from
import subprocess
import unittest

import batches
import crash
import test_index_delete as delete
import test_index_insert as insert
import test_index_reuse as reuse
import test_integer_resize as resize
import test_update as update
from test_split_chain import BASE, PAGE


def build_unique(path, direction="ASC"):
    # One more full-width value splits the UNIQUE root. Keep MAX occupied
    # to distinguish a refused resize from one that can really commit.
    return resize.build_width(path, direction=direction, unique=True)


class UniqueIndex(delete.DeleteCase):
    def duplicate(self, sql):
        before = self.path.read_bytes()
        with closing(sqlite3.connect(self.path)) as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE constraint failed: tasks.priority"):
                db.execute(sql)
            db.rollback()
        self.assertEqual(self.path.read_bytes(), before)
        self.refuse(sql, "UNIQUE constraint failed", operation=sql.split()[0].lower())

    def test_split_and_reuse(self):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_unique(self.path, direction)
                before = self.path.read_bytes()
                old = self.scans(self.path)
                self.duplicate(sql.replace(str(resize.LOW), str(resize.HIGH)))
                self.assertEqual(self.path.read_bytes(), before)

                reference = self.root / "control.db"
                reference.write_bytes(self.sqlite_does(sql))
                expected = self.scans(reference)
                args = ["update", sql]
                folder = update.batches_copy(self.root, direction)
                batches.complete(folder, "commit", args)
                path = folder / "transfer.db"
                self.readers(path, expected)
                after = path.read_bytes()
                self.assertEqual(unpack_from(">B2xH", after, 4*PAGE), (2, 1))
                reuse.check_cuts(self, direction, args, before, after, old, expected, resize.WIDTH_PAGES, self.scans)

                # A self match may also be the real key promoted to the root.
                self.path.write_bytes(after)
                slot, = unpack_from(">H", after, 4*PAGE+12)
                value, ticket = unpack_from(">qq", after, 4*PAGE+slot+8)
                same = f"UPDATE tasks SET priority={value} WHERE id={ticket}"
                self.assertEqual(batches.complete(self.root, "commit", ["update", same]), ["ready", "unchanged"])
                self.duplicate(insert.statement(1, value))
                self.duplicate(f"UPDATE tasks SET priority={value} WHERE id={BASE}")
                self.assertEqual(self.path.read_bytes(), after)

                # Adapt Turso unique-2.3 and unique-2.4. Once the old owner
                # leaves, another ticket can claim exactly that priority.
                for edit in (f"DELETE FROM tasks WHERE id={ticket}", insert.statement(1, value)):
                    with closing(sqlite3.connect(reference)) as db, db:
                        self.assertEqual(db.execute(edit).rowcount, 1)
                    batches.complete(self.root, "commit", [edit.split()[0].lower(), edit])
                    self.readers(self.path, self.scans(reference))
                for db_path in (reference, self.path):
                    with closing(sqlite3.connect(db_path)) as db, db:
                        db.execute("UPDATE tasks SET priority=0 WHERE id=1")
                self.readers(self.path, self.scans(reference))
                self.duplicate(insert.statement(2, 0))

    def test_autoindex(self):
        # Adapt unique-1.1b through unique-1.9: a second job may not copy
        # the first priority, even though its own rowid is available.
        for declaration in ("UNIQUE", "NOT NULL UNIQUE", "UNIQUE NOT NULL", ", UNIQUE([priority])"):
            with self.subTest(declaration=declaration):
                self.path.unlink(missing_ok=True)
                update.build(self.path, f"""CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INT {declaration});
                    INSERT INTO tasks VALUES(1,2);""")
                self.refuse(insert.statement(1, 3), "duplicate rowid", operation="insert")
                self.duplicate(insert.statement(3, 2))
                control = self.root / "control.db"
                control.write_bytes(self.path.read_bytes())
                for edit in (insert.statement(3, 4), "UPDATE TASKS SET priority=-128 WHERE id=3",
                             "DELETE FROM tasks WHERE id=1", insert.statement(4, 2)):
                    with closing(sqlite3.connect(control)) as db, db:
                        self.assertEqual(db.execute(edit).rowcount, 1)
                        expected = db.execute("SELECT priority,id FROM tasks NOT INDEXED ORDER BY priority").fetchall()
                    batches.complete(self.root, "commit", [edit.split()[0].lower(), edit])
                    self.assertEqual(update.typed(self.path, ("tasks",)), update.typed(control, ("tasks",)))
                    name = "sqlite_autoindex_tasks_1"
                    output = subprocess.check_output([crash.READER, self.path, "--index", name], timeout=10)
                    self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], expected)
                self.duplicate("UPDATE tasks SET priority=2 WHERE id=3")

    def test_other_autoindexes(self):
        for definition in ("UNIQUE ON CONFLICT REPLACE", "UNIQUE ON CONFLICT IGNORE", "COLLATE NOCASE UNIQUE",
                           ", UNIQUE(id)", ", UNIQUE(priority,id)", ", UNIQUE(priority DESC)"):
            with self.subTest(definition=definition):
                self.path.unlink(missing_ok=True)
                update.build(self.path, f"""CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INT {definition});
                    INSERT INTO tasks VALUES(1,2);""")
                for sql in (insert.statement(3, 4), "UPDATE tasks SET priority=5 WHERE id=1",
                            "DELETE FROM tasks WHERE id=1"):
                    self.refuse(sql, operation=sql.split()[0].lower())

    def test_non_integer(self):
        # SQLite accepts multiple NULLs. This writer only validates integer keys.
        update.build(self.path, f"""{insert.TABLE};
            CREATE UNIQUE INDEX ix ON tasks(priority);
            INSERT INTO tasks VALUES(1,2),(2,NULL),(3,NULL);""")
        self.refuse("UPDATE tasks SET priority=5 WHERE id=1", "non-integer", operation="update")
        self.refuse(insert.statement(4, 4), "non-integer", operation="insert")

    def test_corrupt_duplicate(self):
        # The index can match every (priority, rowid) pair while violating
        # UNIQUE across different rowids. Refuse even unrelated edits.
        update.build(self.path, f"""{insert.TABLE};
            CREATE INDEX ix ON tasks(priority);
            INSERT INTO tasks VALUES(1,2),(2,2),(3,3);
            PRAGMA writable_schema=ON;
            UPDATE sqlite_schema SET sql='CREATE UNIQUE INDEX ix ON tasks(priority)' WHERE name='ix';
            PRAGMA writable_schema=OFF;""")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertNotEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        for sql in (insert.statement(4, 4), "UPDATE tasks SET priority=5 WHERE id=3", delete.DELETE):
            self.refuse(sql, "UNIQUE", operation=sql.split()[0].lower())

    def test_incoming_reference(self):
        update.build(self.path, f"""{insert.TABLE};
            CREATE UNIQUE INDEX ix ON tasks(priority);
            INSERT INTO tasks VALUES(1,2);
            CREATE TABLE child(p INTEGER REFERENCES tasks(priority) ON UPDATE CASCADE);
            INSERT INTO child VALUES(2);""")
        self.refuse("UPDATE tasks SET priority=3 WHERE id=1", "foreign key", operation="update")


if __name__ == "__main__":
    unittest.main()
