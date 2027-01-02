"""Finish a job, return its overflow pages and let SQLite fill them again."""
from contextlib import closing
import json
import sqlite3
from struct import pack_into, unpack_from
import subprocess

import batches
import crash
import test_index_delete as delete
import test_index_reuse as reuse
import test_index_update as index
import test_overflow_priority as jobs
import test_update as update
from test_split_chain import BASE, PAGE

FINISH = f"DELETE FROM tasks WHERE id={BASE}"
WRITES = (1, 3, 4, 5, 6, 9)
TABLE = "SELECT * FROM tasks NOT INDEXED ORDER BY id"
SCHEMA = 'CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INT, body TEXT);' + delete.INDEX


def build_finish(path, direction="ASC"):
    # Turso test_clear_overflow_pages. Keep the original two-page
    # description. The intervening labels page becomes the free trunk.
    jobs.build_overflow(path, direction)
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TABLE labels")
    return FINISH


class DescriptionCase(delete.DeleteCase):
    def scans(self, path):
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), index.ordered(db, "NOT INDEXED"))
            return db.execute(TABLE).fetchall()

    def readers(self, path, reference):
        self.assertEqual(self.scans(path), self.scans(reference))
        with closing(sqlite3.connect(reference)) as db:
            for query, rows in (([TABLE], db.execute(TABLE).fetchall()),
                                (["--index", "by priority"], index.ordered(db, "NOT INDEXED"))):
                output = subprocess.check_output([crash.READER, path, *query], timeout=10)
                self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], rows)


class DeleteOverflow(DescriptionCase):
    def test_finish_and_reuse(self):
        for order in ("ASC", "DESC"):
            with self.subTest(order=order):
                self.path.unlink(missing_ok=True)
                sql = build_finish(self.path, order)
                original = self.scans(self.path)
                self.assertEqual(original[0], (BASE, BASE, jobs.LONG))
                before = self.path.read_bytes()
                self.assertEqual(unpack_from(">III", before, 28), (10, 4, 1))
                self.assertEqual(unpack_from(">I", before, 2*PAGE), (5,))
                reference = self.root / "control.db"
                reference.write_bytes(self.sqlite_does(sql))
                updated = self.scans(reference)
                self.assertEqual(updated, original[1:])

                folder = update.batches_copy(self.root, order)
                path = folder / "transfer.db"
                args = ["delete", sql]
                steps = batches.complete(folder, "commit", args)
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in WRITES])
                self.readers(path, reference)
                after = path.read_bytes()
                self.assertEqual(unpack_from(">III", after, 28), (10, 4, 3))
                self.assertEqual(unpack_from(">IIII", after, 3*PAGE), (0, 2, 3, 5))
                for n in (3, 5):
                    self.assertEqual(after[(n-1)*PAGE:n*PAGE], bytes(PAGE))
                reuse.check_cuts(self, order, args, before, after, original, updated, WRITES, self.scans)

                # Refill the file recovered after journal unlink. Only the
                # two returned pages may be consumed, leaving the old trunk.
                folder = self.root / (order + "-commit")
                path = folder / "transfer.db"
                for p in (path, reference):
                    with closing(sqlite3.connect(p)) as db, db:
                        db.execute("INSERT INTO tasks VALUES(?,?,?)", (BASE, BASE, jobs.LONG[::-1]))
                self.readers(path, reference)
                refilled = path.read_bytes()
                self.assertEqual(len(refilled), len(before))
                self.assertEqual(unpack_from(">III", refilled, 28), (10, 4, 1))
                self.assertEqual(unpack_from(">II", refilled, 3*PAGE), (0, 0))
                batches.complete(folder, "commit", args)
                self.assertEqual(self.scans(path), updated)

    def test_bad_chain(self):
        sql = build_finish(self.path)
        before = self.path.read_bytes()
        for page, link in ((3, 0), (3, 3), (3, 4), (3, 9), (3, 11), (5, 3)):
            with self.subTest(page=page, link=link):
                image = bytearray(before)
                pack_into(">I", image, (page-1)*PAGE, link)
                self.path.write_bytes(image)
                self.refuse(sql, "cannot verify free page")

    def test_combined_release(self):
        # One job per leaf. Return both leaves and the first three-page
        # chain together. Page 7 still belongs to the other job in the tie.
        update.build(self.path, SCHEMA)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT INTO tasks VALUES(?,1,?)", [(1, "one"*5200), (2, "two"*2450)])
        before = self.path.read_bytes()
        sql = "DELETE FROM tasks WHERE id=1"
        reference = self.root / "control.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["delete", sql])
        self.readers(self.path, reference)
        after = self.path.read_bytes()
        self.assertEqual(unpack_from(">III", after, 28), (9, 4, 5))
        self.assertEqual(unpack_from(">6I", after, 3*PAGE), (0, 4, 5, 6, 8, 9))
        self.assertEqual(after[6*PAGE:7*PAGE], before[6*PAGE:7*PAGE])
        self.refuse(sql, "no such row")

    def test_zero_tail(self):
        # A final zero page already looks like a cleared leaf or empty
        # trunk. Add it to the free count without a redundant journal entry.
        for size, pages in ((5000, 4), (9000, 5)):
            with self.subTest(size=size):
                self.path.unlink(missing_ok=True)
                update.build(self.path, SCHEMA)
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.executemany("INSERT INTO tasks VALUES(?,?,?)", [(1, 0, "\0"*size), (2, 1, None)])
                before = self.path.read_bytes()
                self.assertEqual(before[-PAGE:], bytes(PAGE))
                steps = batches.complete(self.root, "commit", ["delete", "DELETE FROM tasks WHERE id=1"])
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in range(1, pages)])
                self.assertEqual(unpack_from(">III", self.path.read_bytes(), 28), (pages, 4, pages-3))
                self.assertEqual(self.scans(self.path), [(2, 1, None)])

    def test_full_journal(self):
        # The largest DELETE saves every page. One nonzero byte at the
        # end makes even the final overflow page differ from a cleared leaf.
        pages = 16384
        update.build(self.path, SCHEMA)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO tasks VALUES(2,1,CAST(zeroblob(?) || 'x' AS TEXT))",
                       ((pages-3)*(PAGE-4)+500,))
        self.assertEqual(self.path.stat().st_size, pages*PAGE)
        before = self.path.read_bytes()
        steps = ["ready", "locked", "draft", "records", "published", "armed",
                 *(f"write-{n}" for n in range(1, pages+1)), "synced"]
        batches.interrupt(self.root, "commit", ["delete", delete.DELETE], steps, "synced")
        log = self.log.read_bytes()
        self.assertEqual(len(log), PAGE + pages*(PAGE+8))
        replay = crash.replay(crash.journal_frame(self.path.read_bytes(), log))
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertTrue(replay.stdout == before, "full journal did not restore every page")
        # The extra allowance is only for a complete single segment.
        # A header counting one fewer record leaves unexpected bytes.
        shortened = bytearray(log)
        pack_into(">I", shortened, 8, pages-1)
        refused = crash.replay(crash.journal_frame(b"", shortened))
        self.assertEqual((refused.returncode, refused.stdout), (1, b""))
        self.assertIn(b"unsupported SQLite journal length", refused.stderr)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("SELECT priority,id FROM tasks").fetchall(), [(1, 2)])
        self.assertTrue(self.path.read_bytes() == before, "SQLite recovery changed the original bytes")

    def test_shape(self):
        jobs.build_overflow(self.path)
        self.refuse(FINISH)  # Extra tables can reference the queue.
        self.path.unlink()
        update.build(self.path, SCHEMA + "; INSERT INTO tasks VALUES(1,1,X'00'),(2,2,'ok')")
        self.refuse(delete.DELETE, "expected a text description")
