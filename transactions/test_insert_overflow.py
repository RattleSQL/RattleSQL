"""Enqueue a description on new pages or on the chain from a completed job."""
from contextlib import closing
import sqlite3
from struct import unpack_from

import batches
import test_delete_overflow as finish
import test_index_insert as insert
import test_index_reuse as reuse
import test_index_update as index
import test_update as update
from test_split_chain import BASE, PAGE

# The local prefix and the first overflow page both end inside a UTF-8 character.
BODY = "worker's " + "雪"*2999 + "🧰"
APPEND = (1, 2, 3, 4, 5)
REUSE = (1, 3, 4, 5, 6, 9)
TABLE = "CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT NOT NULL)"


def contents(db, hint):
    # A good covering index alone cannot tell us if the body survived.
    return index.ordered(db, hint), db.execute(finish.TABLE).fetchall()


def statement(body=BODY, ticket=BASE, priority=BASE):
    quoted = "'" + body.replace("'", "''") + "'" if body is not None else "NULL"
    return f"INSERT INTO tasks VALUES({ticket},{priority},{quoted})"


def build_append(path, direction="ASC"):
    update.build(path, f'{TABLE}; CREATE INDEX "by priority" ON tasks(priority {direction});'
                 "INSERT INTO tasks VALUES(1,1,'keep')")
    return statement()


def build_reuse(path, direction="ASC"):
    # Return pages 3 and 5 to trunk 4 using the same writer as the next job.
    sql = finish.build_finish(path, direction)
    batches.complete(path.parent, "commit", ["delete", sql])
    return statement()


class InsertOverflow(insert.InsertCase):
    scans = finish.DeleteOverflow.scans
    readers = finish.DeleteOverflow.readers

    def test_enqueue(self):
        for build, writes, chain, header in (
            (build_append, APPEND, (4, 5), (5, 0, 0)),
            (build_reuse, REUSE, (3, 5), (10, 4, 1)),
        ):
            for order in ("ASC", "DESC"):
                with self.subTest(build=build.__name__, order=order):
                    self.path.unlink(missing_ok=True)
                    sql = build(self.path, order)
                    before = self.path.read_bytes()
                    original = self.scans(self.path)
                    reference = self.root / "control.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    updated = self.scans(reference)
                    self.assertEqual(updated, sorted([*original, (BASE, BASE, BODY)]))
                    args = ["insert", sql]
                    label = f"{build.__name__}-{order}"
                    folder = update.batches_copy(self.root, label)
                    steps = batches.complete(folder, "commit", args)
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in writes])
                    path = folder / "transfer.db"
                    self.readers(path, reference)
                    after = path.read_bytes()
                    self.assertEqual(len(after), header[0]*PAGE)
                    self.assertEqual(unpack_from(">III", after, 28), header)
                    tail = BODY.encode()[-2*(PAGE-4):]
                    for page, link in zip(chain, (chain[1], 0)):
                        start = (page-1)*PAGE
                        self.assertEqual(unpack_from(">I", after, start), (link,))
                        self.assertEqual(after[start+4:start+PAGE], tail[:PAGE-4])
                        tail = tail[PAGE-4:]
                    reuse.check_cuts(self, label, args, before, after, original, updated, writes, self.scans)

    def test_storage_boundaries(self):
        # Adapt Turso's payload_overflows thresholds to a 4 KiB leaf.
        # The priority needs eight bytes. At length 4,048 the header uses
        # five more, making this the last 4,061-byte local record.
        for size, pages in (
            (0, 3), (57, 3), (58, 3), (114, 3), (115, 3),  # serial type and payload varints
            (4048, 3), (4049, 4), (4568, 4), (4569, 4),
            (8140, 4), (8141, 5), (8185, 5), (8186, 5),
        ):
            with self.subTest(size=size):
                self.path.unlink(missing_ok=True)
                update.build(self.path, finish.SCHEMA)
                sql = statement("z"*size)
                expected = self.sqlite_does(sql)
                self.assertEqual(len(expected), pages*PAGE)
                batches.complete(self.root, "commit", ["insert", sql])
                self.assertEqual(self.path.read_bytes(), expected)
                self.refuse(statement("different"), "duplicate rowid")

    def test_literals(self):
        update.build(self.path, finish.SCHEMA)
        for ticket, priority, body in ((0, 0, None), (-2**63, 1, ""), (2**63-1, -1, "'; -- ☃\n''")):
            sql = statement(body, ticket, priority).replace("tasks VALUES", "tasks(id,priority,body) VALUES")
            reference = self.root / "control.db"
            reference.write_bytes(self.sqlite_does(sql))
            batches.complete(self.root, "commit", ["insert", sql])
            self.readers(self.path, reference)
        self.path.unlink()
        build_append(self.path)
        self.refuse(statement(None), "NOT NULL")
        self.refuse(statement(ticket=1), "duplicate rowid")
        for value in ("42", "X'AB'", "'body' || 'extra'", "'ok'),(2,3,'other'", "'unterminated"):
            self.refuse(f"INSERT INTO tasks VALUES(2,2,{value})")

    def test_unique_priority(self):
        update.build(self.path, f'{TABLE}; CREATE UNIQUE INDEX "by priority" ON tasks(priority);'
                     "INSERT INTO tasks VALUES(1,1,'keep')")
        sql = statement(priority=1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.sqlite_does(sql)
        self.refuse(sql, "UNIQUE")
        reference = self.root / "control.db"
        reference.write_bytes(self.sqlite_does(statement()))
        batches.complete(self.root, "commit", ["insert", statement()])
        self.readers(self.path, reference)

    def test_split_both_roots_with_overflow(self):
        # Seven-byte table rowids still need eight-byte index integers.
        # Each tree has room for 185 slots of 22 bytes, including the
        # empty description tag. The new job needs six distinct pages.
        first = 2**48
        for free, allocation in (
            (0, (4, 5, 6, 7, 8, 9)), (3, (5, 6, 4, 7, 8, 9)),
            (6, (5, 6, 7, 8, 9, 4)), (8, (5, 6, 7, 8, 9, 10)),
        ):
            with self.subTest(free=free):
                self.path.unlink(missing_ok=True)
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute(TABLE)
                    db.executemany("INSERT INTO tasks VALUES(?,?,?)", ((first+i, BASE+i, "") for i in range(185)))
                    db.execute('CREATE INDEX "by priority" ON tasks(priority DESC)')
                reuse.retire(self.path, free)
                before = self.path.read_bytes()
                self.assertEqual(unpack_from(">B2xH", before, PAGE), (13, 185))
                self.assertEqual(unpack_from(">B2xH", before, 2*PAGE), (10, 185))
                sql = statement(ticket=first+185)
                reference = self.root / "control.db"
                reference.write_bytes(self.sqlite_does(sql))
                label = f"together-{free}"
                folder = update.batches_copy(self.root, label)
                path = folder / "transfer.db"
                args = ["insert", sql]
                steps = batches.complete(folder, "commit", args)
                writes = tuple(range(1, max(allocation)+1))
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in writes])
                self.readers(path, reference)
                after = path.read_bytes()
                self.assertEqual(len(after), max(9, 3+free)*PAGE)
                self.assertEqual(unpack_from(">II", after, 32), (4, 2) if free == 8 else (0, 0))
                if free == 8:
                    self.assertEqual(after[10*PAGE:], before[10*PAGE:])
                left, right, low, high, start, end = allocation
                for root, tag, a, b in ((3, 2, left, right), (2, 5, low, high)):
                    at = (root-1)*PAGE
                    self.assertEqual(unpack_from(">B2xH3xI", after, at), (tag, 1, b))
                    slot, = unpack_from(">H", after, at+12)
                    self.assertEqual(unpack_from(">I", after, at+slot), (a,))
                self.assertEqual(unpack_from(">I", after, (start-1)*PAGE), (end,))
                self.assertEqual(unpack_from(">I", after, (end-1)*PAGE), (0,))
                reuse.check_cuts(self, label, args, before, after, self.scans(self.path),
                                 self.scans(reference), writes, self.scans)

    def test_split_between_long_jobs(self):
        # Neither neighbor has room for the local prefix. The right
        # job moves to a new leaf but must still reach its own page 5.
        update.build(self.path, finish.SCHEMA)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT INTO tasks VALUES(?,1,?)", [(1, "a"*7400), (3, "b"*7400)])
        before = self.path.read_bytes()
        sql = statement(ticket=2, priority=1)
        reference = self.root / "control.db"
        reference.write_bytes(self.sqlite_does(sql))
        steps = batches.complete(self.root, "commit", ["insert", sql])
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in (1, 2, 3, 7, 8, 9, 10)])
        self.readers(self.path, reference)
        after = self.path.read_bytes()
        self.assertEqual(after[3*PAGE:6*PAGE], before[3*PAGE:6*PAGE])
        for page, link in ((6, 4), (7, 9), (8, 5)):
            self.assertEqual(unpack_from(">I", after, page*PAGE-4), (link,))
        for path in (self.path, reference):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE tasks SET body='done' WHERE id=2")
        self.readers(self.path, reference)

    def test_recycled_suffix(self):
        # Turso's stale payload regression. Only 3,573 bytes of the last
        # free leaf will hold text. Clear the previous occupant's suffix.
        build_reuse(self.path)
        old = bytearray(self.path.read_bytes())
        old[4*PAGE:5*PAGE] = b"\xab"*PAGE
        self.path.write_bytes(old)
        sql = statement("z"*8141)
        reference = self.root / "control.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "rollback", ["insert", sql])
        self.assertEqual(self.path.read_bytes(), old)
        batches.complete(self.root, "commit", ["insert", sql])
        self.readers(self.path, reference)
        leaf = self.path.read_bytes()[4*PAGE:5*PAGE]
        self.assertEqual(leaf, bytes(4) + b"z"*3573 + bytes(519))

    def test_wrong_tail(self):
        # A valid UTF-8 substitution survives both integrity_check and
        # a covering scan. Recovery checks must read the description.
        sql = build_append(self.path)
        batches.complete(self.root, "commit", ["insert", sql])
        copy = self.root / "detached.db"
        image = self.path.read_bytes()
        self.assertEqual(image[-4:], "🧰".encode())
        copy.write_bytes(image[:-4] + "🧱".encode())
        with closing(sqlite3.connect(self.path)) as db:
            expected_keys, expected_rows = contents(db, "NOT INDEXED")
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            keys, rows = contents(db, 'INDEXED BY "by priority"')
        self.assertEqual(keys, expected_keys)
        self.assertNotEqual(rows, expected_rows)
