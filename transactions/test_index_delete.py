"""Remove one row and its index entry from a closed two-column SQLite queue."""
from contextlib import closing
import json
import sqlite3
from struct import unpack_from
import subprocess
import unittest

import batches
import crash
import test_index_reuse as reuse
import test_index_update as index
import test_update as update

TABLE = "CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL)"
INDEX = 'CREATE INDEX "by priority" ON tasks(priority)'
DELETE = "DELETE FROM tasks WHERE id=2"
DELETE_PAGES = (1, 2, 3)


def build_delete(path, direction="ASC"):
    # Turso's three_rows_with_middle_deleted, with a tied secondary key.
    update.build(path, f'{TABLE}; CREATE INDEX "by priority" ON tasks(priority {direction});'
                 'INSERT INTO tasks VALUES (1,3),(2,3),(3,7);',
                 pragmas="PRAGMA page_size=4096; PRAGMA auto_vacuum=NONE;")
    return DELETE


def build_drain(path, direction="ASC"):
    # Adapt Turso's table and index seek_after_delete_to_empty cases.
    update.build(path, f'{TABLE}; CREATE INDEX "by priority" ON tasks(priority {direction});'
                 'INSERT INTO tasks VALUES(1,10);',
                 pragmas="PRAGMA page_size=4096; PRAGMA auto_vacuum=NONE;")
    return "DELETE FROM tasks WHERE id=1"


def build_refill(path, direction="ASC"):
    # SQLite can leave old bytes outside both content areas. They must
    # disappear on commit and be restored verbatim by rollback.
    sql = build_drain(path, direction)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA secure_delete=OFF")
        db.execute(sql)
        db.commit()
    return "INSERT INTO tasks VALUES(1,11)"


class DeleteCase(update.UpdateCase):
    def scans(self, path):
        with closing(sqlite3.connect(path)) as db:
            rows = index.ordered(db, "NOT INDEXED")
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), rows)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            return rows

    def readers(self, path, expected):
        self.assertEqual(self.scans(path), expected)
        for query, rows in (
            (["--index", "by priority"], expected),
            (["SELECT priority,id FROM tasks NOT INDEXED ORDER BY id"], sorted(expected, key=lambda r: r[1])),
        ):
            out = subprocess.check_output([crash.READER, path, *query], timeout=10)
            self.assertEqual([tuple(json.loads(line)) for line in out.splitlines()], rows)

    def refuse(self, sql=DELETE, reason=None, *, operation="delete"):
        before = self.path.read_bytes()
        run = batches.execute(self.root, "commit", [operation, sql])
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [b"ready"])
        if reason:
            self.assertIn(reason.encode(), run.stderr)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.log.exists())


class IndexedDelete(DeleteCase):
    def test_middle(self):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_delete(self.path, direction)
                original = self.scans(self.path)
                before = self.path.read_bytes()
                reference = self.root / "control.db"
                reference.write_bytes(self.sqlite_does(sql))
                expected = self.scans(reference)
                self.assertEqual(expected, [(3, 1), (7, 3)] if direction == "ASC" else [(7, 3), (3, 1)])

                folder = update.batches_copy(self.root, direction)
                args = ["delete", sql]
                batches.complete(folder, "commit", args)
                path = folder / "transfer.db"
                self.assertEqual(self.scans(path), expected)
                output = subprocess.check_output([crash.READER, path, "--index", "by priority"], timeout=10)
                self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], expected)
                after = path.read_bytes()
                self.assertEqual(after[:4096], reference.read_bytes()[:4096])
                self.assertEqual(len(after), 3*4096)
                for page, kind in ((2, 13), (3, 10)):
                    # Repacked roots have two slots and no freeblocks or fragments.
                    at = (page-1)*4096
                    self.assertEqual(unpack_from(">BHH2xB", after, at), (kind, 0, 2, 0))
                reuse.check_cuts(self, direction, args, before, after, original, expected, DELETE_PAGES, self.scans)

    def test_signed_ids(self):
        update.build(self.path, f"{TABLE};{INDEX};")
        ids = [-(2**63), -1, 0, 1, 2**63-1]
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("INSERT INTO tasks VALUES (?,?)", zip(ids, reversed(ids)))
            db.commit()
        reference = self.root / "control.db"
        for key in (ids[-1], ids[0], 0, -1):
            sql = f'DELETE FROM "tasks" WHERE "id"={key};'
            reference.write_bytes(self.sqlite_does(sql))
            batches.complete(self.root, "commit", ["delete", sql])
            self.assertEqual(self.scans(self.path), self.scans(reference))
        self.assertEqual(self.scans(self.path), [(-1, 1)])
        sql = "DELETE FROM tasks WHERE id=1"
        batches.complete(self.root, "commit", ["delete", sql])
        self.assertEqual(self.scans(self.path), [])
        self.refuse(sql, "no such row")

    def test_drain_and_refill(self):
        for direction in ("ASC", "DESC"):
            for build, old, new in ((build_drain, [(10, 1)], []), (build_refill, [], [(11, 1)])):
                with self.subTest(build=build.__name__, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build(self.path, direction)
                    self.assertEqual(self.scans(self.path), old)
                    before = self.path.read_bytes()
                    reference = self.root / "control.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    self.assertEqual(self.scans(reference), new)
                    args = [sql.split()[0].lower(), sql]
                    label = args[0] + direction
                    folder = update.batches_copy(self.root, label)
                    path = folder / "transfer.db"
                    batches.complete(folder, "commit", args)
                    self.assertEqual(self.scans(path), new)
                    for query, expected in (
                        (["SELECT priority,id FROM tasks WHERE id=1"], new),
                        (['SELECT priority,id FROM tasks INDEXED BY "by priority" WHERE priority=10'], []),
                        (["--index", "by priority"], new),
                    ):
                        output = subprocess.check_output([crash.READER, path, *query], timeout=10)
                        self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], expected)
                    after = path.read_bytes()
                    self.assertEqual(after[:4096], reference.read_bytes()[:4096])
                    self.assertEqual(len(after), 3*4096)
                    if not new:
                        for offset, kind in ((4096, 13), (8192, 10)):
                            self.assertEqual(unpack_from(">BHHHB", after, offset), (kind, 0, 0, 4096, 0))
                            self.assertEqual(after[offset+8:offset+4096], bytes(4088))
                    reuse.check_cuts(self, label, args, before, after, old, new, DELETE_PAGES, self.scans)

    def test_damaged_roots(self):
        for build in (build_drain, build_refill):
            self.path.unlink(missing_ok=True)
            sql = build(self.path)
            original = self.path.read_bytes()
            for root in (4096, 8192):
                for start, value in ((1, b"\x0f\xff"), (5, b"\x10\x01"), (7, b"\x01")):
                    with self.subTest(build=build.__name__, root=root, offset=start):
                        # A truncated freeblock, impossible content area or a phantom fragment.
                        image = bytearray(original)
                        image[root+start:root+start+len(value)] = value
                        self.path.write_bytes(image)
                        self.refuse(sql, operation=sql.split()[0].lower())

    def test_stale_before_lock(self):
        sql = build_delete(self.path)
        with crash.child(self.root, "commit", "delete", sql) as process:
            crash.step(process, "ready")
            with closing(sqlite3.connect(self.path)) as db:
                db.execute("UPDATE tasks SET priority=5 WHERE id=2")
                db.commit()
            before = self.path.read_bytes()
            out, err = process.communicate(input=b"+", timeout=10)
            self.assertEqual((process.returncode, out), (1, b""))
            self.assertIn(b"change counter changed", err)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_request(self):
        build_delete(self.path)
        self.refuse("DELETE FROM tasks WHERE id=4", "no such row")
        for sql in ("DELETE FROM tasks", "DELETE FROM tasks WHERE priority=3", "DELETE FROM tasks WHERE rowid=2",
                    "DELETE FROM tasks WHERE id=9223372036854775808",
                    DELETE + " OR id=3", DELETE + " RETURNING *", DELETE + "; DELETE FROM tasks",
                    "UPDATE tasks SET priority=7 WHERE id=2", "INSERT INTO tasks VALUES(4,7)"):
            with self.subTest(sql=sql):
                self.refuse(sql)

    def test_dependencies(self):
        for ddl, indexes in (
            (TABLE, ""),
            (TABLE, INDEX.replace("CREATE INDEX", "CREATE UNIQUE INDEX")),
            (TABLE, INDEX + " WHERE priority>0"),
            (TABLE, INDEX + ";CREATE INDEX extra ON tasks(id)"),
            (TABLE, INDEX + ";CREATE TRIGGER t AFTER DELETE ON tasks BEGIN SELECT 1; END"),
            (TABLE, INDEX + ";CREATE TABLE other(x)"),
            (TABLE.replace("PRIMARY KEY", "PRIMARY KEY AUTOINCREMENT"), INDEX),
            (TABLE.replace("priority INTEGER", "priority REAL"), INDEX),
            (TABLE[:-1] + " CHECK(priority>0))", INDEX),
            (TABLE[:-1] + " REFERENCES tasks(id))", INDEX),
            ("PRAGMA auto_vacuum=INCREMENTAL;" + TABLE, INDEX),
        ):
            with self.subTest(ddl=ddl, indexes=indexes):
                self.path.unlink(missing_ok=True)
                update.build(self.path, f"{ddl};{indexes};INSERT INTO tasks VALUES(1,1),(2,2)")
                self.refuse()

    def test_incoming_foreign_key(self):
        build_delete(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""PRAGMA foreign_keys=ON;
                CREATE TABLE child(job REFERENCES tasks(id) ON DELETE CASCADE);
                INSERT INTO child VALUES(2);""")
            db.execute(DELETE)
            self.assertEqual(db.execute("SELECT * FROM child").fetchall(), [])
            db.rollback()
            self.assertEqual(db.execute("SELECT * FROM child").fetchall(), [(2,)])
        self.refuse()

    def test_table_children(self):
        # The table splits before its index for full-width keys and rowids.
        update.build(self.path, f"{TABLE};{INDEX};INSERT INTO tasks VALUES(2,2)")
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("INSERT INTO tasks VALUES(?,?)", ((2**60+i, 2**60+i) for i in range(178)))
            db.commit()
        data = self.path.read_bytes()
        self.assertEqual((data[4096], data[8192]), (5, 10))
        self.check_one_split()

    def test_index_children(self):
        # Trimming a rowid suffix empties the second table leaf. The two
        # priority groups each retain enough entries to keep the index tall.
        update.build(self.path, f"{TABLE};{INDEX};")
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("INSERT INTO tasks VALUES(?,?)", ((i, i%2) for i in range(1, 701)))
            db.execute("DELETE FROM tasks WHERE id>420")
            db.commit()
        data = self.path.read_bytes()
        self.assertEqual((data[4096], data[8192]), (13, 2))
        self.check_one_split()

    def check_one_split(self):
        reference = self.root / "control.db"
        reference.write_bytes(self.sqlite_does(DELETE))
        steps = batches.complete(self.root, "commit", ["delete", DELETE])
        self.assertEqual(len(steps), 12)
        self.assertEqual(self.scans(self.path), self.scans(reference))
        self.refuse(reason="no such row")

    def test_check_both_leaves(self):
        build_delete(self.path)
        before = self.path.read_bytes()
        for root in (4096, 8192):
            with self.subTest(root=root):
                # Give two slots the same cell. No write may repair a damaged tree.
                data = bytearray(before)
                data[root+10:root+12] = data[root+8:root+10]
                self.path.write_bytes(data)
                self.refuse()
        self.path.write_bytes(before)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE tasks SET priority='high' WHERE id=3")
            db.commit()
        self.refuse()


if __name__ == "__main__":
    unittest.main()
