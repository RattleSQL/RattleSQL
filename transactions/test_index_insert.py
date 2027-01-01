"""Insert a row through the experimental writer and grow its index in place."""
from contextlib import closing
import json
from random import Random
import sqlite3
from struct import pack_into, unpack_from
import subprocess
import unittest

import batches
import crash
import test_index_reuse as reuse
import test_index_update as index
import test_update as update
from test_split_chain import BASE, PAGE
from test_update_limit import digest

TABLE = "CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER)"
INSERT_PAGES = (1, 4, 5, 6, 7)
BALANCE_PAGES = (1, 2, 3, 4, 5, 6, 7)
THIRD_PAGES = (1, 2, 3, 4, 6, 8)
FOURTH_PAGES = (1, 2, 3, 4, 6, 7, 8, 10)
FOURTH_REUSE = (1, 2, 4, 5, 9, 10, 11)
BOTH_PAGES = (1, 2, 3, 4, 5, 6, 8, 9)
FIRST = 2**49 - 4


def statement(key, priority):
    return f"INSERT INTO tasks VALUES({key},{priority})"


def populate(path, count, direction, *, first=BASE, stride=1):
    # Adapt Turso's padded_index depth test to full-width keys and
    # rowids. With its two-byte slot each full-width entry costs 22 bytes.
    step = 3 if direction == "ASC" else -3
    with closing(sqlite3.connect(path)) as db:
        db.execute(TABLE)
        db.executemany("INSERT INTO tasks VALUES(?,?)", ((first+i*stride, BASE+i*step) for i in range(count)))
        db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
        db.commit()
    return statement(first+count*stride, BASE+30*step+1)


def build_insert(path, free=2, direction="ASC"):
    # One more entry changes the root type without moving it.
    sql = populate(path, 185, direction)
    if free:
        reuse.retire(path, free)
        # Preserve the live pointers but fill unused bytes and retired leaves
        # with stale contents. All of them must come back on rollback.
        data = bytearray(path.read_bytes())
        end = 5*PAGE + 8 + (free-1)*4
        data[end:] = b"\xab" * (len(data) - end)
        path.write_bytes(data)
    return sql


def build_balance(path, free=2, direction="ASC"):
    build_insert(path, free, direction)
    # Insert ahead of a full leaf, tied with the first job in the index.
    return statement(BASE-1, BASE)


def build_third(path, free=0, direction="ASC"):
    # Two table leaves hold 177 full-width rows each. The first index
    # leaf has space for one more entry without a new index page.
    populate(path, 354, direction)
    if free:
        reuse.retire(path, free)
    return statement(BASE-1, BASE)


def build_fourth(path, direction="ASC"):
    # Tie the first priority. The left index child needs a rotation
    # and the new table leaf belongs before the untouched last child.
    populate(path, 531, direction)
    return statement(BASE-1, BASE)


def build_fourth_reuse(path, direction="ASC"):
    # Tie the last priority instead. Page 11 becomes the new right
    # child and page 10 remains an empty freelist trunk.
    populate(path, 531, direction)
    reuse.retire(path, 2)
    return statement(BASE+531, BASE+530*(3 if direction == "ASC" else -3))


def build_both(path, free=0, direction="ASC"):
    # The first four rowids need seven bytes in the table and eight
    # in the index. Page 3 fits exactly 186 rows. Fill the last index
    # slot on the left while adding the final table row on the right.
    populate(path, 370, direction, first=FIRST)
    with closing(sqlite3.connect(path)) as db:
        db.execute(statement(FIRST+370, BASE-1 if direction == "ASC" else BASE+1))
        db.commit()
    if free:
        reuse.retire(path, free)
    return statement(FIRST-1, BASE)


def build_nine(path):
    # Leave no room on the left of either tree. One more tie moves
    # an index divider and takes page 9 from the still-live trunk.
    populate(path, 353, "ASC")
    with closing(sqlite3.connect(path)) as db:
        db.execute(statement(BASE+353, BASE))
        db.commit()
    reuse.retire(path, 2)
    return statement(BASE-1, BASE)


class InsertCase(update.UpdateCase):
    def scans(self, path):
        with closing(sqlite3.connect(path)) as db:
            table = index.ordered(db, "NOT INDEXED")
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), table)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            return table

    def readers(self, path, reference):
        expected = self.scans(reference)
        self.assertEqual(self.scans(path), expected)
        output = subprocess.check_output([crash.READER, path, "--index", "by priority"], timeout=10)
        self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], expected)
        output = subprocess.check_output([crash.READER, path, "--scan", "tasks"], timeout=10)
        self.assertEqual([json.loads(line) for line in output.splitlines()],
                         sorted([key, None, priority] for priority, key in expected))
        return expected

    def refuse(self, sql, reason=None):
        before = self.path.read_bytes()
        run = batches.execute(self.root, "commit", ["insert", sql])
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [b"ready"])
        if reason:
            self.assertIn(reason.encode(), run.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), before)

    def check_divider(self, data, left, key, total=186, pages=(3, 4)):
        first, last_page = pages
        at = (first-1)*PAGE
        self.assertEqual(unpack_from(">B2xH3xI", data, PAGE), (5, 1, last_page))
        self.assertEqual(unpack_from(">B2xH", data, at), (13, left))
        self.assertEqual(unpack_from(">B2xH", data, (last_page-1)*PAGE), (13, total-left))
        # Unlike the promoted index entry, the divider is a copy. It must
        # still be the last rowid in the left leaf with its original payload.
        slot, = unpack_from(">H", data, PAGE+12)
        self.assertEqual(unpack_from(f">I{len(key)}s", data, PAGE+slot), (first, key))
        last, = unpack_from(">H", data, at+8+2*(left-1))
        self.assertEqual(unpack_from(f">B{len(key)}s", data, at+last), (11, key))


class IndexedInsert(InsertCase):
    def test_split(self):
        # Grow by two, grow by one, consume the trunk, or keep it with a
        # third free leaf untouched. Each index direction uses the same IDs.
        for free in (0, 1, 2, 4):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build_insert(self.path, free, direction)
                    path, reference = self.split(f"{direction}-{free}", sql, free, INSERT_PAGES)
                    after = path.read_bytes()
                    # The root and first leaf stay untouched on a rightmost insert.
                    self.assertEqual(after[:4*PAGE], reference.read_bytes()[:4*PAGE])
                    self.assertEqual(after[PAGE:3*PAGE], self.path.read_bytes()[PAGE:3*PAGE])

    def split(self, label, sql, free, pages):
        before = self.path.read_bytes()
        original = self.scans(self.path)
        self.assertEqual(unpack_from(">III", before, 28), (5+free, 6 if free else 0, free))
        self.assertEqual(unpack_from(">B2xH", before, 4*PAGE), (10, 185))
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))

        folder = update.batches_copy(self.root, label + "-insert")
        args = ["insert", sql]
        steps = batches.complete(folder, "commit", args)
        path = folder / "transfer.db"
        rows = self.readers(path, reference)
        self.assertEqual(len(rows), 186)
        after = path.read_bytes()
        if free == 4:
            pages = (*pages, 8)
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
        self.assertEqual(len(after), max(7, 5+free)*PAGE)
        self.assertEqual(after[:PAGE], reference.read_bytes()[:PAGE])
        if free == 4:
            self.assertEqual(unpack_from(">III", after, 5*PAGE), (0, 1, 9))
            self.assertEqual(after[8*PAGE:], before[8*PAGE:])

        # The promoted record keeps its rowid. Turso takes the first
        # available page, so the left link can exceed the right one.
        left, right = {0: (6, 7), 1: (6, 7), 2: (7, 6), 4: (7, 8)}[free]
        root = 4*PAGE
        self.assertEqual(unpack_from(">B2xH3xI", after, root), (2, 1, right))
        slot, = unpack_from(">H", after, root+12)
        self.assertEqual(unpack_from(">I4Bqq", after, root+slot), (left, 19, 3, 6, 6, *rows[93]))
        for child, count in ((left, 93), (right, 92)):
            base = (child-1)*PAGE
            self.assertEqual(unpack_from(">B2xH", after, base), (10, count))
            self.assertEqual(after[base+8+2*count:base+PAGE-20*count], bytes(PAGE-8-22*count))

        reuse.check_cuts(self, label, args, before, after, original, rows, pages, self.scans)
        return path, reference

    def test_two_trunks(self):
        # Each child comes from an empty trunk. The second allocation
        # must follow the link from the first trunk before overwriting it.
        sql = build_insert(self.path)
        data = bytearray(self.path.read_bytes())
        pack_into(">II", data, 5*PAGE, 7, 0)
        pack_into(">II", data, 6*PAGE, 0, 0)
        self.path.write_bytes(data)
        self.scans(self.path)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["insert", sql])
        self.readers(self.path, reference)
        self.assertEqual(unpack_from(">III", self.path.read_bytes(), 28), (7, 0, 0))

    def test_full_child(self):
        # Full-width keys fill the first one, two or three leaves.
        # Charge every demoted separator even without a donor record.
        for count, free, pages in (
            (372, 2, (1, 5, 6, 7, 8)),
            (558, 2, (1, 6, 7, 8, 9, 10)),
            (744, 0, (1, 7, 8, 9, 14)),
            (744, 2, (1, 7, 8, 9, 14, 15)),
        ):
            for direction in ("ASC", "DESC"):
                with self.subTest(count=count, free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = populate(self.path, count, direction)
                    reuse.retire(self.path, free)
                    before = self.path.read_bytes()
                    reference = self.root / "reference.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    steps = batches.complete(self.root, "commit", ["insert", sql])
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
                    after = self.path.read_bytes()
                    self.assertEqual(len(after), len(before) + (PAGE if not free else 0))
                    self.assertEqual(after[28:40], reference.read_bytes()[28:40])
                    self.readers(self.path, reference)

    def alternate(self, edits):
        copy = self.root / "reference.db"
        copy.write_bytes(self.path.read_bytes())
        inode = self.path.stat().st_ino
        for sql, native in edits:
            with closing(sqlite3.connect(copy)) as db:
                db.execute(sql)
                db.commit()
            if native:
                batches.complete(self.root, "commit", ["insert", sql])
            else:
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute(sql)
                    db.commit()
            self.assertEqual(self.path.stat().st_ino, inode)
            self.assertFalse(self.log.exists())
            self.readers(self.path, copy)

    def test_take_turns(self):
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                sql = build_insert(self.path, direction=direction)
                # Insert repeated keys on opposite sides of a promoted
                # separator, then at both signed limits.
                values = (BASE, BASE, BASE-2, BASE+600, BASE+600, -(2**63), 2**63-1, 2**63-1)
                edits = [sql] + [statement(BASE+i, key) for i, key in enumerate(values, 186)]
                self.alternate((edit, i % 2 == 0) for i, edit in enumerate(edits))

    def test_refill(self):
        # Refill gaps from 60 deletions per tree, leaving SQLite to
        # perform every third insert. New keys can land in any leaf.
        rng = Random(10611)
        for direction in ("ASC", "DESC"):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                populate(self.path, 744, direction)
                ids = [BASE+i for i in rng.sample(range(710), 60)]
                with closing(sqlite3.connect(self.path)) as db:
                    db.executemany("DELETE FROM tasks WHERE id=?", ((i,) for i in ids))
                    db.commit()
                edits = []
                for i, key in enumerate(ids):
                    priority = rng.choice([0, 1, -1, 2**63-1, -(2**63), BASE+rng.randrange(-2000, 2000)])
                    edits.append((statement(key, priority), i % 3 != 2))
                self.alternate(edits)

    def test_last_two_pages(self):
        # Use overflow in an unrelated tree to put the second append
        # exactly at the 64 MiB limit, then one page beyond it.
        for pages in (16382, 16383):
            with self.subTest(pages=pages):
                self.path.unlink(missing_ok=True)
                sql = build_insert(self.path, 0)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("CREATE TABLE other(x BLOB)")
                    count, = db.execute("PRAGMA page_count").fetchone()
                    db.execute("INSERT INTO other VALUES(zeroblob(?))", ((pages-count)*(PAGE-4),))
                    db.commit()
                    self.assertEqual(db.execute("PRAGMA page_count").fetchone(), (pages,))
                before = digest(self.path)
                run = subprocess.run([crash.WRITER, "commit", "insert", sql], cwd=self.root,
                                     input=b"+"*14, timeout=45, capture_output=True)
                self.assertFalse(self.log.exists())
                if pages == 16383:
                    self.assertEqual(run.returncode, 1)
                    self.assertEqual(run.stdout.splitlines(), [b"ready"])
                    self.assertIn(b"invalid transaction image length", run.stderr)
                    self.assertEqual(digest(self.path), before)
                else:
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(run.stdout.splitlines()[9:11], [b"write-16383", b"write-16384"])
                    self.assertEqual(self.path.stat().st_size, 64*1024**2)
                    self.assertIn((BASE+91, BASE+185), self.scans(self.path))

    def test_signed_ids(self):
        # Start with an empty index. Insert at either end and in the middle.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(TABLE)
            db.execute('CREATE INDEX "by priority" ON tasks(priority DESC)')
        for key, value in [(0, 1), (2**63-1, 0), (-(2**63), 1), (-1, -1), (1, -1)]:
            sql = f"INSERT INTO tasks(id,priority) VALUES({key},{value})"
            reference = self.root / "reference.db"
            reference.write_bytes(self.sqlite_does(sql))
            batches.complete(self.root, "commit", ["insert", sql])
            self.readers(self.path, reference)
            self.refuse(sql, "duplicate rowid")

    def test_full_table_leaf(self):
        # The first leaf has 17 free bytes. The new cell and slot need 23.
        for free in (0, 1, 2, 4):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build_balance(self.path, free, direction)
                    before = self.path.read_bytes()
                    self.assertEqual(unpack_from(">HHH", before, 2*PAGE+1), (0, 177, 8+177*2+17))
                    self.assertEqual(unpack_from(">H", before, 3*PAGE+3), (8,))
                    path, reference = self.split(f"{direction}-{free}", sql, free, BALANCE_PAGES)
                    # BASE+91 encoded as a nine-byte SQLite varint.
                    for data in (reference.read_bytes(), path.read_bytes()):
                        self.check_divider(data, 93, b"\x88" + b"\x80"*7 + bytes([91]))
                    self.sqlite_continue(path, reference)

    def test_divider_width(self):
        # Crossing 2**56 shortens the old separator by one byte. With
        # negative rowids the index still fits in its original root.
        for first, left, key, root in (
            (2**56-100, 95, b"\xff"*7 + b"\x79", (2, 1)),  # 2**56-7
            (-180, 93, b"\xff"*8 + b"\xa7", (10, 186)),  # -89
        ):
            with self.subTest(first=first):
                self.path.unlink(missing_ok=True)
                populate(self.path, 185, "ASC", first=first)
                sql = statement(first-1, BASE)
                reference = self.root / "reference.db"
                reference.write_bytes(self.sqlite_does(sql))
                batches.complete(self.root, "commit", ["insert", sql])
                self.readers(self.path, reference)
                data = self.path.read_bytes()
                self.assertEqual(unpack_from(">B2xH", data, 4*PAGE), root)
                self.check_divider(data, left, key)

    def sqlite_continue(self, path, reference):
        # SQLite appends a third tied job, then refills the slots immediately
        # on either side of the new table divider with different priorities.
        inode = path.stat().st_ino
        for target in (path, reference):
            with closing(sqlite3.connect(target)) as db:
                db.execute(statement(BASE+185, BASE))
                db.commit()
        self.assertEqual(len(self.readers(path, reference)), 187)
        for target in (path, reference):
            with closing(sqlite3.connect(target)) as db:
                for key in (BASE+91, BASE+92):
                    self.assertEqual(db.execute("DELETE FROM tasks WHERE id=?", (key,)).rowcount, 1)
                    db.execute(statement(key, -key))
                db.commit()
        self.assertEqual(len(self.readers(path, reference)), 187)
        self.assertEqual(path.stat().st_ino, inode)

    def test_full_right_leaf(self):
        # Deleting the left maximum leaves its old key as an inclusive
        # upper bound. A rightmost insert must move one row to that slot.
        populate(self.path, 354, "ASC")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DELETE FROM tasks WHERE id=?", (BASE+176,))
            db.commit()
        before = self.path.read_bytes()
        self.assertEqual(unpack_from(">B2xH", before, 2*PAGE), (13, 176))
        self.assertEqual(unpack_from(">B2xH", before, 3*PAGE), (13, 177))
        slot, = unpack_from(">H", before, PAGE+12)
        self.assertEqual(unpack_from(">I9s", before, PAGE+slot), (3, b"\x88" + b"\x80"*7 + bytes([176])))
        sql = statement(BASE+354, BASE)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["insert", sql])
        self.readers(self.path, reference)
        self.check_divider(self.path.read_bytes(), 177, b"\x88" + b"\x80"*7 + bytes([177]), total=354)
        # SQLite can still insert at the former boundary and add a third leaf.
        for target in (self.path, reference):
            with closing(sqlite3.connect(target)) as db:
                db.execute(statement(BASE+176, BASE))
                db.commit()
        self.assertEqual(len(self.readers(self.path, reference)), 355)
        self.assertEqual(unpack_from(">B2xH", self.path.read_bytes(), PAGE), (5, 2))

    def test_damaged_neighbor(self):
        sql = build_balance(self.path)
        original = self.path.read_bytes()
        # A phantom fragmented byte on the root or right sibling,
        # or a cell area that overlaps the root's cell pointer array.
        for offset, fmt, value, reason in (
            (PAGE+7, ">B", 1, "invalid fragment count"),
            (3*PAGE+7, ">B", 1, "invalid fragment count"),
            (PAGE+5, ">H", 13, "invalid table root"),
        ):
            with self.subTest(offset=offset):
                data = bytearray(original)
                pack_into(fmt, data, offset, value)
                self.path.write_bytes(data)
                self.refuse(sql, reason)

    def check_leaves(self, image, pages, first, rows):
        # As in Turso's table balance, each divider copies the last
        # rowid in the left child. The corresponding row stays there.
        dividers = len(pages)-1
        self.assertEqual(unpack_from(">B2xH3xI", image, PAGE), (5, dividers, pages[-1]))
        slots = unpack_from(f">{dividers}H", image, PAGE+12)
        total = 0
        for i, page in enumerate(pages):
            at = (page-1)*PAGE
            kind, count = unpack_from(">B2xH", image, at)
            self.assertEqual(kind, 13)
            self.assertGreater(count, 0)
            self.assertLessEqual(8+23*count, PAGE)
            total += count
            # All rowids here take nine bytes, including negative ones.
            high = first+total-1
            key = bytes(128 | ((high >> shift) & 127) for shift in range(57, 7, -7)) + bytes([high & 255])
            last, = unpack_from(">H", image, at+8+2*(count-1))
            self.assertEqual(unpack_from(">B9s", image, at+last), (11, key))
            if i < dividers:
                self.assertEqual(unpack_from(">I9s", image, PAGE+slots[i]), (page, key))
        self.assertEqual(total, rows)

    def test_both_table_leaves_full(self):
        for free in (0, 1, 2):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build_third(self.path, free, direction)
                    before = self.path.read_bytes()
                    for at in (2*PAGE, 3*PAGE):
                        self.assertEqual(unpack_from(">B2xH", before, at), (13, 177))
                    original = self.scans(self.path)
                    reference = self.root / "reference.db"
                    reference.write_bytes(self.sqlite_does(sql))

                    label = f"third-{direction}-{free}"
                    folder = update.batches_copy(self.root, label)
                    args = ["insert", sql]
                    steps = batches.complete(folder, "commit", args)
                    path = folder / "transfer.db"
                    after = path.read_bytes()
                    pages = (*THIRD_PAGES, 9) if free == 2 else THIRD_PAGES
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
                    self.assertEqual(len(after), len(before) + (0 if free else PAGE))
                    self.assertEqual(after[:PAGE], reference.read_bytes()[:PAGE])
                    if free == 2:
                        # Consume page 9 but retain the empty trunk.
                        self.assertEqual(unpack_from(">II", after, 7*PAGE), (0, 0))
                    for image in (after, reference.read_bytes()):
                        self.check_leaves(image, (3, 4, pages[-1]), BASE-1, 355)
                    rows = self.readers(path, reference)
                    reuse.check_cuts(self, label, args, before, after, original, rows, pages, self.scans)
                    # SQLite must reach the new right child on its next insert.
                    for target in (path, reference):
                        with closing(sqlite3.connect(target)) as db:
                            db.execute(statement(BASE+354, BASE))
                            db.commit()
                    self.assertEqual(len(self.readers(path, reference)), 356)

    def test_both_trees_grow(self):
        for free, index_page, table_page in ((0, 8, 9), (1, 8, 9), (2, 9, 8), (3, 9, 10)):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build_both(self.path, free, direction)
                    before = self.path.read_bytes()
                    original = self.scans(self.path)
                    self.assertEqual([unpack_from(">H", before, n*PAGE+3)[0] for n in (2, 3, 5, 6)],
                                     [186, 185, 185, 185])
                    reference = self.root / "reference.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    label = f"both-{direction}-{free}"
                    folder = update.batches_copy(self.root, label)
                    args = ["insert", sql]
                    steps = batches.complete(folder, "commit", args)
                    path = folder / "transfer.db"
                    after = path.read_bytes()
                    pages = (*BOTH_PAGES, 10) if free == 3 else BOTH_PAGES
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
                    self.assertEqual(len(after), len(before) + max(0, 2-free)*PAGE)
                    self.assertEqual(unpack_from(">B2xH3xI", after, PAGE), (5, 2, table_page))
                    self.assertEqual(after[(index_page-1)*PAGE], 10)
                    self.assertEqual(unpack_from(">II", after, 32), (8, 1) if free == 3 else (0, 0))
                    self.assertEqual(before[6*PAGE:7*PAGE], after[6*PAGE:7*PAGE])
                    rows = self.readers(path, reference)
                    reuse.check_cuts(self, label, args, before, after, original, rows, pages, self.scans)
                    for target in (path, reference):
                        with closing(sqlite3.connect(target)) as db:
                            db.execute(statement(FIRST+371, BASE))
                            db.commit()
                    self.assertEqual(len(self.readers(path, reference)), 373)

    def test_negative_table_dividers(self):
        # Append to the full right child. Both divider rowids are negative.
        sql = populate(self.path, 354, "DESC", first=-BASE)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        batches.complete(self.root, "commit", ["insert", sql])
        self.check_leaves(self.path.read_bytes(), (3, 4, 8), -BASE, 355)
        self.readers(self.path, reference)

    def test_table_growth_limits(self):
        sql = build_third(self.path, free=2)
        before = self.path.read_bytes()
        # The free leaf must not alias a table page, index page or trunk.
        for page in range(2, 9):
            with self.subTest(page=page):
                damaged = bytearray(before)
                pack_into(">I", damaged, 7*PAGE+8, page)
                self.path.write_bytes(damaged)
                self.refuse(sql)

    def test_fourth_table_leaf(self):
        for build, pages, children, first, untouched in (
            (build_fourth, FOURTH_PAGES, (3, 4, 10, 5), BASE-1, 5),
            (build_fourth_reuse, FOURTH_REUSE, (3, 4, 5, 11), BASE, 3),
        ):
            for direction in ("ASC", "DESC"):
                with self.subTest(build=build.__name__, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build(self.path, direction)
                    before = self.path.read_bytes()
                    self.check_leaves(before, (3, 4, 5), BASE, 531)
                    original = self.scans(self.path)
                    reference = self.root / "reference.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    label = f"{build.__name__}-{direction}"
                    folder = update.batches_copy(self.root, label)
                    args = ["insert", sql]
                    steps = batches.complete(folder, "commit", args)
                    path = folder / "transfer.db"
                    after = path.read_bytes()
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
                    self.assertEqual(len(after), max(children)*PAGE)
                    self.assertEqual(after[:PAGE], reference.read_bytes()[:PAGE])
                    if build is build_fourth_reuse:
                        self.assertEqual(unpack_from(">II", after, 9*PAGE), (0, 0))
                    leaf = slice((untouched-1)*PAGE, untouched*PAGE)
                    self.assertEqual(after[leaf], before[leaf])
                    self.check_leaves(after, children, first, 532)
                    rows = self.readers(path, reference)
                    reuse.check_cuts(self, label, args, before, after, original, rows, pages, self.scans)

    def test_fill_four_table_leaves(self):
        # Reserve odd tickets so the next split can start in the middle.
        # Alternate ends until all four leaves have only 17 bytes left.
        populate(self.path, 531, "ASC", stride=2)
        tickets = [BASE-1]
        for i in range(88):
            tickets.extend((BASE+1061+i, BASE-2-i))
        self.alternate((statement(ticket, BASE), True) for ticket in tickets)
        full = self.path.read_bytes()
        self.assertEqual(unpack_from(">B2xH3xI", full, PAGE), (5, 3, 5))
        for page in (3, 4, 10, 5):
            self.assertEqual(unpack_from(">B2xH", full, (page-1)*PAGE), (13, 177))
        for ticket in (tickets[0], tickets[-1], tickets[-2], BASE+350):
            self.refuse(statement(ticket, -1), "duplicate rowid")

        # SQLite removes the first leaf's maximum, leaving a stale but
        # valid upper bound. Split the middle pair, then reuse that ticket.
        self.alternate([(f"DELETE FROM tasks WHERE id={BASE+174}", False)])
        before = self.path.read_bytes()
        self.alternate([(statement(BASE+351, BASE), True)])
        after = self.path.read_bytes()
        self.assertEqual(unpack_from(">B2xH3xI", after, PAGE), (5, 4, 5))
        for image in (before, after):
            slot, = unpack_from(">H", image, PAGE+12)
            self.assertEqual(unpack_from(">I9s", image, PAGE+slot), (3, b"\x88" + b"\x80"*7 + b"\xae"))
        for page in (3, 5):
            leaf = slice((page-1)*PAGE, page*PAGE)
            self.assertEqual(after[leaf], before[leaf])
        self.alternate([(statement(BASE+174, BASE), True)])
        self.assertEqual(len(self.scans(self.path)), 709)

    def test_refill_slot(self):
        build_insert(self.path)
        # Deleting an interior row gives the table and the index exactly
        # one reusable slot each, without freeing a whole page.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DELETE FROM tasks WHERE id=?", (BASE+25,))
            db.commit()
        edit = statement(BASE+25, BASE+3)
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(edit))
        steps = batches.complete(self.root, "commit", ["insert", edit])
        self.assertEqual(steps[6:-3], ["write-1", "write-3", "write-5"])
        self.readers(self.path, reference)
        self.assertEqual(unpack_from(">III", self.path.read_bytes(), 28), (7, 6, 2))

    def test_dependencies(self):
        ordinary = "CREATE INDEX by_key ON tasks(priority)"
        for ddl, indexes in (
            (TABLE, "CREATE UNIQUE INDEX by_key ON tasks(priority)"),
            (TABLE, ordinary + " WHERE priority>0"),
            (TABLE, ordinary + ";CREATE INDEX extra ON tasks(id)"),
            (TABLE, ordinary + ";CREATE TRIGGER t AFTER INSERT ON tasks BEGIN SELECT 1; END"),
            (TABLE.replace("PRIMARY KEY", "PRIMARY KEY AUTOINCREMENT"), ordinary),
            (TABLE.replace("priority INTEGER", "priority REAL"), ordinary),
            (TABLE[:-1] + " CHECK(priority>0))", ordinary),
            (TABLE[:-1] + " REFERENCES tasks(id))", ordinary),
        ):
            with self.subTest(ddl=ddl, indexes=indexes):
                self.path.unlink(missing_ok=True)
                with closing(sqlite3.connect(self.path)) as db:
                    db.executescript(f"{ddl};{indexes};INSERT INTO tasks VALUES(1,1)")
                self.refuse(statement(2, 1))

    def test_auto_vacuum(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(f"PRAGMA auto_vacuum=INCREMENTAL;{TABLE};CREATE INDEX by_key ON tasks(priority)")
        self.refuse(statement(1, 0), "auto-vacuum")

    def test_refusals(self):
        sql = build_insert(self.path)
        for edit in (statement(BASE, BASE+1000), statement(2**63, 1), sql + ",(1,2)",
                     sql + "; DELETE FROM tasks", "INSERT INTO tasks VALUES(1,NULL)",
                     "INSERT INTO tasks(priority,id) VALUES(1,2)", "UPDATE tasks SET priority=1 WHERE id=1"):
            with self.subTest(edit=edit):
                self.refuse(edit)
        # A second allocation may reach an invalid pointer even when
        # the first one looks safe. No journal or database write is legal.
        self.path.unlink()
        sql = build_insert(self.path, 4)
        before = self.path.read_bytes()
        for page in (1, 2, 3, 4, 5, 6, 7, 9, 10):
            with self.subTest(page=page):
                damaged = bytearray(before)
                pack_into(">I", damaged, 5*PAGE+12, page)
                self.path.write_bytes(damaged)
                self.refuse(sql)


if __name__ == "__main__":
    unittest.main()
