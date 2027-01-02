"""Use the checkout's separate transaction process. Keep the SDK read-only."""
from contextlib import closing
from pathlib import Path
import sqlite3
from struct import unpack_from
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import batches
import experimental
import sequence
import test_delete_merge
import test_delete_overflow
import test_delete_tree
import test_index_cross
import test_index_delete
import test_index_insert
import test_insert_overflow
import test_integer_resize
import test_singleton
import rattlesql
from update_demo import BACK, MOVE, READS, build, build_queue, check, counter, next_job


class ExperimentalUpdate(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-experimental-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "transfer.db"
        self.log = self.path.with_name("transfer.db-journal")
        self.reference = self.path.with_name("control.db")
        build(self.path)
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)

    def change(self, sql=MOVE):
        return experimental.update(self.path, sql, expected_counter=self.token, experimental=True)

    def test_explicit_switch(self):
        with self.assertRaises(experimental.Refused):
            experimental.update(self.path, MOVE, expected_counter=self.token)
        for sql in ("DROP TABLE tasks", "UPDATE tasks SET priority=1.5 WHERE id=1", MOVE+";"+BACK):
            with self.assertRaises(experimental.Refused):
                self.change(sql)
        with closing(rattlesql.connect(self.path)) as db:
            with self.assertRaises(rattlesql.OperationalError):
                db.execute(MOVE)
        self.assertEqual(self.path.read_bytes(), self.old)
        self.assertFalse(self.log.exists())

    def test_priority_widths(self):
        for priority in (999, 0, 2**63-1, 1, -2**63, 3, 7):
            sql = f"UPDATE tasks SET priority={priority} WHERE id=1"
            self.assertTrue(self.change(sql))
            with self.assertRaises(experimental.Stale):
                self.change(sql)
            self.token += 1
            self.assertFalse(self.change(sql))
            self.assertEqual(counter(self.path), self.token)
            with closing(sqlite3.connect(self.reference)) as db:
                db.execute(sql)
                db.commit()
            check(self.path, self.reference)

    def test_wider_priority_splits_index(self):
        self.path.unlink()
        sql = test_integer_resize.build_width(self.path)
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)
        reads = [(f"SELECT priority,id FROM tasks {hint} WHERE priority IS NOT NULL ORDER BY priority,id", ())
                 for hint in ("NOT INDEXED", 'INDEXED BY "by priority"')]
        self.check_stops(14, sql, reads)

    def test_launch_failures(self):
        with self.assertRaisesRegex(experimental.Refused, "UTF-8"):
            self.change("UPDATE tasks SET body='\udcc3\udca9' WHERE id=1")
        with patch.object(experimental, "WRITER", self.path.parent / "missing"):
            with self.assertRaisesRegex(experimental.Refused, "start"):
                self.change()
        for reason in (subprocess.TimeoutExpired("writer", 30), OSError("pipe")):
            with patch.object(subprocess, "run", side_effect=reason):
                with self.assertRaises(experimental.OutcomeUnknown):
                    self.change()
        self.assertEqual(self.path.read_bytes(), self.old)
        self.assertFalse(self.log.exists())

    def test_file_scope(self):
        for path, token in ((self.reference, self.token), (self.path, True), (self.path, 2**32-1)):
            with self.assertRaises(experimental.Refused):
                experimental.update(path, MOVE, expected_counter=token, experimental=True)
        self.path.parent.chmod(0o755)
        with self.assertRaisesRegex(experimental.Refused, "private"):
            self.change()
        self.path.parent.chmod(0o700)
        self.path.unlink()
        with self.assertRaises(experimental.Refused):
            self.change()
        self.assertFalse(self.path.exists())
        self.path.symlink_to(self.reference)
        with self.assertRaises(experimental.Refused):
            self.change()
        self.assertEqual(self.reference.read_bytes(), self.old)

    def test_busy_retry_stale(self):
        check(self.path, self.reference)
        with closing(sqlite3.connect(self.path, timeout=0)) as db:
            for command in ("BEGIN", "BEGIN IMMEDIATE"):
                db.execute(command)
                db.execute("SELECT * FROM tasks").fetchall()
                for _ in range(2):
                    with self.assertRaises(experimental.Busy):
                        self.change()
                db.rollback()
        self.assertFalse(self.change(BACK))
        self.assertEqual(self.path.read_bytes(), self.old)
        self.assertTrue(self.change())
        with self.assertRaises(experimental.Stale):
            self.change(BACK)
        with closing(sqlite3.connect(self.reference)) as db:
            db.execute(MOVE)
            db.commit()
        check(self.path, self.reference)

    def test_every_stop(self):
        self.check_stops(12)

    def test_cross_leaf(self):
        self.path.unlink()
        test_index_cross.build(self.path, "DESC")
        self.check_move(13)

    def test_redistribution(self):
        self.path.unlink()
        # The first leaf has only six of the seven bytes needed. Its
        # sibling takes a key, and the source is a third, distinct leaf.
        test_index_cross.build(self.path, free=False)
        self.check_move(15)

    def test_three_leaves(self):
        self.check_window(1400)

    def test_seven_writes(self):
        self.check_window(1699)

    def test_eight_writes(self):
        self.path.unlink()
        sql = test_singleton.build_eight(self.path)
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)
        reads = [("SELECT priority FROM tasks WHERE id=?", (test_singleton.BASE+743,)),
                 ('SELECT priority,id FROM tasks INDEXED BY "by priority" WHERE priority=? ORDER BY priority,id',
                  (test_singleton.BASE - 379*3,)),
                 ("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ())]
        self.check_stops(17, sql, reads)
        self.path.write_bytes(self.old)
        self.assertTrue(self.change(sql))
        self.token += 1
        self.assertFalse(self.change(sql))
        with closing(sqlite3.connect(self.reference)) as db:
            db.execute(sql)
            db.commit()
        check(self.path, self.reference, reads)

    def test_delete_and_retry(self):
        self.check_delete(test_index_delete.build_delete, 12)

    def test_delete_description(self):
        self.check_delete(test_delete_overflow.build_finish, 15)

    def test_delete_across_trunks(self):
        # A single description fills the 1,016 leaf slots of its new
        # trunk. The last page becomes a second trunk. The preview must
        # acknowledge every write without opening the file in the parent.
        self.path.unlink()
        body = "z" * (4092*1018 + 500)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(test_delete_overflow.SCHEMA)
            db.execute("INSERT INTO tasks VALUES(2,1,?)", (body,))
        before = self.path.read_bytes()
        self.assertEqual(len(before), 1021*4096)
        token = counter(self.path)
        self.assertTrue(experimental.delete(self.path, test_index_delete.DELETE,
                                            expected_counter=token, experimental=True))
        after = self.path.read_bytes()
        self.assertEqual(unpack_from(">III", after, 28), (1021, 1021, 1018))
        self.assertEqual(unpack_from(">II", after, 1020*4096), (4, 0))
        self.assertEqual(unpack_from(">II", after, 3*4096), (0, 1016))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("SELECT * FROM tasks").fetchall(), [])
            db.execute("INSERT INTO tasks VALUES(2,1,?)", (body,))
            db.commit()
            self.assertEqual(db.execute("PRAGMA freelist_count").fetchone(), (0,))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertEqual(self.path.stat().st_size, len(before))
        self.assertEqual(rattlesql.query(self.path, "SELECT * FROM tasks"), [(2, 1, body)])

    def test_delete_tied_divider(self):
        self.check_delete(test_delete_tree.build_divider, 13)

    def test_collapse_two_roots(self):
        self.check_delete(test_delete_merge.build_trunk, 17)
        # Put the removed job back. The same file has room for the
        # four children and the two pages free before the delete.
        before = self.path.read_bytes()
        sql = test_index_insert.statement((1 << 49) + 185, test_index_insert.BASE + 3*185)
        self.assertTrue(experimental.insert(self.path, sql, expected_counter=counter(self.path), experimental=True))
        with closing(sqlite3.connect(self.reference)) as db:
            db.execute(sql)
            db.commit()
        after = self.path.read_bytes()
        self.assertEqual(len(after), len(before))
        self.assertEqual(unpack_from(">II", before, 32), (8, 6))
        self.assertEqual(unpack_from(">II", after, 32), (8, 2))
        check(self.path, self.reference, [
            ("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ()),
            ('SELECT priority,id FROM tasks INDEXED BY "by priority" WHERE priority IS NOT NULL ORDER BY priority,id', ()),
        ])

    def check_delete(self, fixture, stops):
        self.path.unlink()
        sql = fixture(self.path)
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)
        reads = [(f"SELECT priority,id FROM tasks {hint} WHERE priority IS NOT NULL ORDER BY priority,id", ())
                 for hint in ("NOT INDEXED", 'INDEXED BY "by priority"')]
        reads.append(("SELECT * FROM tasks NOT INDEXED ORDER BY id", ()))
        self.check_stops(stops, sql, reads, operation="delete")
        self.path.write_bytes(self.old)

        def remove(token):
            return experimental.delete(self.path, sql, expected_counter=token, experimental=True)

        with self.assertRaises(experimental.Refused):
            experimental.delete(self.path, sql, expected_counter=self.token)
        with self.assertRaises(experimental.Refused):
            self.change(sql)
        with self.assertRaises(experimental.Refused):
            experimental.insert(self.path, sql, expected_counter=self.token, experimental=True)
        with self.assertRaises(rattlesql.OperationalError):
            rattlesql.query(self.path, sql)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN")
            db.execute("SELECT * FROM tasks").fetchall()
            for _ in range(2):
                with self.assertRaises(experimental.Busy):
                    remove(self.token)
            db.rollback()
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), self.old)
        self.assertTrue(remove(self.token))
        with closing(sqlite3.connect(self.reference)) as db:
            db.execute(sql)
            db.commit()
        check(self.path, self.reference, reads)
        after = self.path.read_bytes()
        self.assertEqual(counter(self.path), self.token+1)
        with self.assertRaises(experimental.Stale):
            remove(self.token)
        with self.assertRaises(experimental.Refused):
            remove(self.token+1)
        self.assertEqual(self.path.read_bytes(), after)
        self.assertFalse(self.log.exists())

    def test_drain(self):
        self.check_empty_boundary(test_index_delete.build_drain, "delete")

    def test_refill(self):
        self.check_empty_boundary(test_index_delete.build_refill, "insert")

    def check_empty_boundary(self, build, operation):
        self.path.unlink()
        sql = build(self.path, "DESC")
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)
        reads = [("SELECT priority FROM tasks WHERE id=?", (1,)),
                 ("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ()),
                 ('SELECT priority,id FROM tasks INDEXED BY "by priority" '
                  'WHERE priority IS NOT NULL ORDER BY priority DESC,id', ())]
        self.check_stops(12, sql, reads, operation=operation)

    def empty_queue(self):
        self.path.unlink()
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""PRAGMA page_size=4096;
                PRAGMA auto_vacuum=NONE;
                CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL);
                CREATE INDEX queue ON tasks(priority);""")

    def one_job(self):
        self.empty_queue()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO tasks VALUES (1,10)")
            db.commit()
        token, job = next_job(self.path)
        self.assertEqual(job, (10, 1))
        return token, f"DELETE FROM tasks WHERE id={job[1]}"

    def test_reused_id(self):
        # A consumer selected a job before another writer drained the
        # queue. The same id now resolves to a different job.
        token, sql = self.one_job()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(sql)
            db.commit()
        empty, job = next_job(self.path)
        self.assertEqual((empty, job), (token + 1, None))
        add = "INSERT INTO tasks VALUES(1,11)"
        self.assertTrue(experimental.insert(self.path, add, expected_counter=empty, experimental=True))
        before = self.path.read_bytes()
        with self.assertRaises(experimental.Stale):
            experimental.delete(self.path, sql, expected_counter=token, experimental=True)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), before)
        current, job = next_job(self.path)
        self.assertEqual((current, job), (token + 2, (11, 1)))
        self.assertTrue(experimental.delete(self.path, sql, expected_counter=current, experimental=True))
        self.assertEqual(next_job(self.path), (token + 3, None))

    def test_lost_drain(self):
        # Same request, two lost replies. SQLite rolls back the torn
        # edit, then reuses the same id and priority after the commit.
        token, sql = self.one_job()
        old = self.path.read_bytes()

        def remove():
            return experimental.delete(self.path, sql, expected_counter=token, experimental=True)

        self.disconnect(7, b"write-2", remove)
        self.assertTrue(self.log.exists())
        with self.assertRaises(rattlesql.OperationalError):
            next_job(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(next_job(self.path), (token, (10, 1)))
        self.disconnect(10, b"commit", remove)
        self.assertFalse(self.log.exists())
        self.assertEqual(next_job(self.path), (token + 1, None))
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO tasks VALUES(1,10)")
            db.commit()
        self.assertEqual(next_job(self.path), (token + 2, (10, 1)))
        replaced = self.path.read_bytes()
        with self.assertRaises(experimental.Stale):
            remove()
        self.assertEqual(self.path.read_bytes(), replaced)
        self.assertFalse(self.log.exists())

    def test_grow_from_empty(self):
        # Adapt Turso's padded_index to full-width jobs with tied priorities.
        # SQLite creates the schema. Every split comes from a native insert.
        self.empty_queue()
        self.reference.write_bytes(self.path.read_bytes())
        base = test_index_insert.BASE
        token = counter(self.path)
        inode = self.path.stat().st_ino
        reads = [("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ()),
                 ("SELECT priority,id FROM tasks INDEXED BY queue WHERE priority IS NOT NULL ORDER BY priority,id", ())]

        def reopen(edits, table_children, index_children, first):
            self.assertFalse(self.log.exists())
            self.assertEqual(self.path.stat().st_ino, inode)
            image = self.path.read_bytes()
            self.assertEqual(len(image), (3 + table_children + index_children) * 4096)
            # Pages 2 and 3 stay the roots. Each interior root holds
            # one fewer divider than it has children.
            self.assertEqual(unpack_from(">B2xH", image, 4096),
                             (5, table_children-1) if table_children else (13, edits))
            self.assertEqual(unpack_from(">B2xH", image, 8192),
                             (2, index_children-1) if index_children else (10, edits))
            check(self.path, self.reference, reads)
            self.assertEqual(next_job(self.path), (token + edits, first))

        reopen(0, 0, 0, None)
        start = 0
        for count, table, index in ((177, 0, 0), (178, 2, 0), (185, 2, 0),
                                    (186, 2, 2), (354, 2, 2), (355, 3, 2),
                                    (371, 3, 2), (372, 3, 3)):
            with closing(sqlite3.connect(self.reference)) as db:
                for i in range(start, count):
                    sql = test_index_insert.statement(base + i, base + i % 17)
                    self.assertTrue(experimental.insert(self.path, sql, expected_counter=token+i, experimental=True))
                    db.execute(sql)
                db.commit()
            reopen(count, table, index, (base, base))
            start = count

        # SQLite puts a new job first in a tie. RattleSQL moves it back
        # across both index dividers on the same nine pages.
        for path in (self.path, self.reference):
            with closing(sqlite3.connect(path)) as db:
                db.execute(test_index_insert.statement(base-1, base))
                db.commit()
        reopen(373, 3, 3, (base, base-1))
        sql = f"UPDATE tasks SET priority={base+16} WHERE id={base-1}"
        self.assertTrue(experimental.update(self.path, sql, expected_counter=token+373, experimental=True))
        with closing(sqlite3.connect(self.reference)) as db:
            db.execute(sql)
            db.commit()
        reopen(374, 3, 3, (base, base))

    def test_insert_long_description(self):
        # Twelve overflow pages exceed the old fixed allowance of
        # nineteen stops. Include the final character in the SDK read.
        self.path.unlink()
        test_insert_overflow.build_append(self.path)
        body = "worker's " + "雪"*16533 + "🧰"
        sql = test_insert_overflow.statement(body)
        reads = [("SELECT * FROM tasks NOT INDEXED ORDER BY id", ()),
                 ('SELECT priority,id FROM tasks INDEXED BY "by priority" '
                  'WHERE priority IS NOT NULL ORDER BY priority,id', ())]
        self.check_insert(sql, reads, 24)
        self.assertEqual(self.path.stat().st_size, 15*4096)

    def test_insert_and_split(self):
        self.path.unlink()
        sql = test_index_insert.build_insert(self.path, free=1, direction="DESC")
        reads = [("SELECT id,priority FROM tasks WHERE id=?", (test_index_insert.BASE+185,)),
                 ('SELECT priority,id FROM tasks INDEXED BY "by priority" WHERE priority=? ORDER BY priority,id',
                  (test_index_insert.BASE-91,)),
                 ("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ())]
        self.check_insert(sql, reads, 14)

    def test_full_table_leaf(self):
        self.path.unlink()
        # Both table children and their root change. The freelist trunk
        # survives the index split, using eight page acknowledgements.
        sql = test_index_insert.build_balance(self.path, free=4)
        base = test_index_insert.BASE
        reads = [("SELECT id,priority FROM tasks WHERE id=?", (base-1,)),
                 ("SELECT id,priority FROM tasks WHERE id BETWEEN ? AND ? ORDER BY id", (base+91, base+92)),
                 ('SELECT priority,id FROM tasks INDEXED BY "by priority" '
                  'WHERE priority IS NOT NULL ORDER BY priority,id', ()),
                 ("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ())]
        self.check_insert(sql, reads, 17)

    def test_nine_writes(self):
        self.path.unlink()
        sql = test_index_insert.build_nine(self.path)
        reads = [("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ()),
                 ('SELECT priority,id FROM tasks INDEXED BY "by priority" '
                  'WHERE priority IS NOT NULL ORDER BY priority,id', ())]
        self.check_insert(sql, reads, 18)

    def test_both_table_leaves_full(self):
        root = self.path.parent
        base = test_index_insert.BASE
        for free in (0, 1, 2):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    folder = root / f"{free}-{direction}"
                    folder.mkdir(mode=0o700)
                    self.path = folder / "transfer.db"
                    self.log = folder / "transfer.db-journal"
                    self.reference = folder / "control.db"
                    sql = test_index_insert.build_third(self.path, free, direction)
                    reads = [("SELECT id,priority FROM tasks WHERE id=?", (base-1,)),
                             ("SELECT id,priority FROM tasks NOT INDEXED ORDER BY id", ()),
                             ('SELECT priority,id FROM tasks INDEXED BY "by priority" '
                              f'WHERE priority IS NOT NULL ORDER BY priority {direction},id', ())]
                    self.check_insert(sql, reads, 16 if free == 2 else 15)
                    self.assertEqual(self.path.stat().st_size, len(self.old) + (0 if free else 4096))
                    for path in (self.path, self.reference):
                        with closing(sqlite3.connect(path)) as db:
                            self.assertEqual(db.execute("PRAGMA freelist_count").fetchone(), (max(0, free-1),))
                            db.execute(test_index_insert.statement(base+354, base))
                            db.commit()
                    check(self.path, self.reference, reads)

    def check_insert(self, sql, reads, stops):
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)
        self.check_stops(stops, sql, reads, operation="insert")
        self.path.write_bytes(self.old)
        with self.assertRaises(experimental.Refused):
            experimental.insert(self.path, sql, expected_counter=self.token)
        with self.assertRaises(experimental.Refused):
            self.change(sql)
        with closing(rattlesql.connect(self.path)) as db:
            with self.assertRaises(rattlesql.OperationalError):
                db.execute(sql)
        self.assertEqual(self.path.read_bytes(), self.old)
        self.assertTrue(experimental.insert(self.path, sql, expected_counter=self.token, experimental=True))
        with closing(sqlite3.connect(self.reference)) as db:
            db.execute(sql)
            db.commit()
        check(self.path, self.reference, reads)
        after = self.path.read_bytes()
        with self.assertRaises(experimental.Stale):
            experimental.insert(self.path, sql, expected_counter=self.token, experimental=True)
        with self.assertRaisesRegex(experimental.Refused, "duplicate rowid"):
            experimental.insert(self.path, sql, expected_counter=self.token+1, experimental=True)
        self.assertEqual(self.path.read_bytes(), after)
        self.assertFalse(self.log.exists())

    def test_split(self):
        self.check_window(1700)

    def check_window(self, jobs):
        self.path.unlink()
        _, sql, reads, writes = build_queue(self.path, jobs)
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)
        self.check_stops(len(writes) + 9, sql, reads)

        self.path.write_bytes(self.old)
        self.assertTrue(self.change(sql))
        self.assertEqual(self.path.stat().st_size, len(self.old) + (4096 if jobs == 1700 else 0))
        with self.assertRaises(experimental.Stale):
            self.change(sql)
        self.token += 1
        self.assertFalse(self.change(sql))
        with closing(sqlite3.connect(self.reference)) as db:
            db.execute(sql)
            db.commit()
        check(self.path, self.reference, reads)

    def check_move(self, stops):
        self.old = self.path.read_bytes()
        self.reference.write_bytes(self.old)
        self.token = counter(self.path)
        self.check_stops(stops)

        # Send the actual acknowledgement budget, then reverse the move
        # on the repacked leaves without recreating the database.
        self.path.write_bytes(self.old)
        for sql in (MOVE, BACK):
            self.assertTrue(self.change(sql))
            with self.assertRaises(experimental.Stale):
                self.change(sql)
            self.token += 1
            self.assertEqual(counter(self.path), self.token)
            with closing(sqlite3.connect(self.reference)) as db:
                db.execute(sql)
                db.commit()
            check(self.path, self.reference)
            self.assertFalse(self.change(sql))
            self.assertFalse(self.log.exists())

    def check_stops(self, count, sql=MOVE, reads=READS, operation="update"):
        # The same command, token, schema, reads and parameters as the call.
        args = [operation, str(self.token), sql]
        folder = self.path.parent
        steps = batches.complete(folder, "commit", args)
        self.assertEqual(len(steps), count)
        committed = self.path.read_bytes()
        self.assertNotEqual(committed, self.old)
        after = folder / "after.db"
        after.write_bytes(self.old)
        with closing(sqlite3.connect(after)) as db:
            db.execute(sql)
            db.commit()
        for step in steps:
            with self.subTest(step=step):
                case = folder / step
                case.mkdir()
                path = case / self.path.name
                path.write_bytes(self.old)
                sequence.stop(case, "commit", args, step)
                saved = step in ("commit", "durable")
                # A read can leave a cold journal beside an intact database.
                # Even then the path reader must refuse it. Keep the pair and
                # compare the closed backup independently.
                snapshot = case / "snapshot.db"
                with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(snapshot)) as copy:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    db.backup(copy)
                self.assertEqual(path.read_bytes(), committed if saved else self.old)
                if (case / self.log.name).exists():
                    self.assertIn(step, ("draft", "records"))
                    with self.assertRaises(rattlesql.OperationalError):
                        rattlesql.query(path, "SELECT * FROM tasks")
                    path = snapshot
                check(path, after if saved else self.reference, reads)

    def disconnect(self, count, last_step, edit):
        real_run = subprocess.run

        def stop(*args, **kwargs):
            kwargs["input"] = b"+" * count
            result = real_run(*args, **kwargs)
            self.assertEqual(result.stdout.splitlines()[-1], last_step)
            return result

        with patch.object(subprocess, "run", stop), self.assertRaises(experimental.OutcomeUnknown):
            edit()

    def test_disconnect(self):
        # Stop acknowledging after the table write or after journal removal.
        for count, last_step in ((7, b"write-2"), (10, b"commit")):
            self.disconnect(count, last_step, self.change)
            if count == 7:
                self.assertTrue(self.log.exists())
                with self.assertRaises(experimental.Refused):
                    self.change()
                with self.assertRaises(rattlesql.OperationalError):
                    rattlesql.query(self.path, "SELECT * FROM tasks")
                self.assertTrue(self.log.exists())
            else:
                self.assertFalse(self.log.exists())
                with closing(sqlite3.connect(self.reference)) as db:
                    db.execute(MOVE)
                    db.commit()
            check(self.path, self.reference)
