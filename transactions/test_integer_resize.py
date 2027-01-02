"""Resize a local integer field and its covering key in one commit."""
from contextlib import closing
import sqlite3
from struct import unpack_from
import unittest

import batches
import test_index_insert as insert
import test_index_reuse as reuse
import test_update as update
from test_split_chain import BASE, PAGE

LOW, HIGH = -(2**63), 2**63-1
WIDTH_PAGES = (1, 4, 5, 6, 7)


def build_width(path, free=0, direction="ASC", *, unique=False):
    # Adapt Turso's padded_index. With one zero the root uses 4,084
    # bytes for 186 entries and their slots. Widening it needs 4,092.
    with closing(sqlite3.connect(path)) as db:
        db.execute(insert.TABLE)
        rows = [(BASE, HIGH)] + [(BASE+i, BASE+i) for i in range(1, 185)] + [(BASE+185, 0)]
        db.executemany("INSERT INTO tasks VALUES(?,?)", rows)
        kind = "UNIQUE INDEX" if unique else "INDEX"
        db.execute(f'CREATE {kind} "by priority" ON tasks(priority {direction})')
        db.commit()
    if free:
        reuse.retire(path, free)
    return f"UPDATE tasks SET priority={LOW if unique else HIGH} WHERE id={BASE+185}"


class IndexedResize(insert.InsertCase):
    def test_widen_root(self):
        for free, left, right in ((0, 6, 7), (1, 6, 7), (2, 7, 6), (4, 7, 8)):
            for direction in ("ASC", "DESC"):
                with self.subTest(free=free, direction=direction):
                    self.path.unlink(missing_ok=True)
                    sql = build_width(self.path, free, direction)
                    original = self.scans(self.path)
                    before = self.path.read_bytes()
                    self.assertEqual(unpack_from(">B2xHH", before, 4*PAGE), (10, 186, 384))
                    reference = self.root / "reference.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    label = f"width-{direction}-{free}"
                    folder = update.batches_copy(self.root, label)
                    args = ["update", sql]
                    steps = batches.complete(folder, "commit", args)
                    path = folder / "transfer.db"
                    rows = self.readers(path, reference)
                    self.assertEqual([k for p, k in rows if p == HIGH], [BASE, BASE+185])
                    after = path.read_bytes()
                    pages = (*WIDTH_PAGES, 8) if free == 4 else WIDTH_PAGES
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
                    self.assertEqual(len(after), max(7, 5+free)*PAGE)
                    self.assertEqual(after[:3*PAGE], reference.read_bytes()[:3*PAGE])
                    if free == 4:
                        self.assertEqual(unpack_from(">III", after, 5*PAGE), (0, 1, 9))
                        self.assertEqual(after[8*PAGE:], before[8*PAGE:])
                    self.assertEqual(unpack_from(">B2xH3xI", after, 4*PAGE), (2, 1, right))
                    slot, = unpack_from(">H", after, 4*PAGE+12)
                    self.assertEqual(unpack_from(">I4Bqq", after, 4*PAGE+slot), (left, 19, 3, 6, 6, *rows[93]))
                    reuse.check_cuts(self, label, args, before, after, original, rows, pages, self.scans)
                    for target in (path, reference):
                        with closing(sqlite3.connect(target)) as db:
                            db.execute(insert.statement(-1, HIGH))
                            db.commit()
                    self.assertEqual(len(self.readers(path, reference)), 187)

    def change(self, sql, pages):
        reference = self.root / "reference.db"
        reference.write_bytes(self.sqlite_does(sql))
        steps = batches.complete(self.root, "commit", ["update", sql])
        self.assertEqual(steps[6:-3], [f"write-{n}" for n in pages])
        self.readers(self.path, reference)
        after = self.path.read_bytes()
        self.assertEqual(batches.complete(self.root, "commit", ["update", sql]), ["ready", "unchanged"])
        self.assertEqual(self.path.read_bytes(), after)
        return after

    def test_widen_child(self):
        # The job stays first but the full leaf needs eight more bytes.
        # One slot on the right lets the divider move instead of splitting.
        for direction, sign in (("ASC", 1), ("DESC", -1)):
            for spare in (False, True):
                with self.subTest(direction=direction, spare=spare):
                    self.path.unlink(missing_ok=True)
                    with closing(sqlite3.connect(self.path)) as db:
                        db.execute(insert.TABLE)
                        db.executemany("INSERT INTO tasks VALUES(?,?)",
                                       ((BASE+i, sign*(BASE+i)) for i in range(371)))
                        db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
                        db.execute(insert.statement(BASE+371, 0))
                        if spare:
                            db.execute("DELETE FROM tasks WHERE id=?", (BASE+366,))
                        db.commit()
                    before = self.path.read_bytes()
                    self.assertEqual(unpack_from(">B2xHH", before, 6*PAGE), (10, 186, 384))
                    sql = f"UPDATE tasks SET priority={sign*(BASE-1)} WHERE id={BASE+371}"
                    after = self.change(sql, (1, 5, 6, 7, 8 if spare else 9))
                    counts = [unpack_from(">H", after, i+3)[0] for i in range(6*PAGE, len(after), PAGE)]
                    self.assertEqual(counts, [185, 185] if spare else [93, 185, 92])

    def test_divider_and_crossing(self):
        for direction, sign in (("ASC", 1), ("DESC", -1)):
            with self.subTest(direction=direction):
                self.path.unlink(missing_ok=True)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute(insert.TABLE)
                    db.executemany("INSERT INTO tasks VALUES(?,?)",
                                   ((BASE+i, sign*(BASE+i)*(-1 if i < 185 else 1)) for i in range(219)))
                    db.execute(insert.statement(BASE+219, 0))
                    db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
                    db.commit()
                sql = "UPDATE tasks SET priority={} WHERE id=" + str(BASE+219)
                # The divider stays between the two leaves as its key grows
                # and shrinks. Neither leaf needs to be rewritten.
                for priority in (BASE, 1, -128, 128, -32769, 2**23, -2**31-1, -BASE, 0):
                    self.change(sql.format(priority), (1, 4, 5))
                # Cross the divider twice with changes in both directions.
                query = "UPDATE tasks SET priority={} WHERE id=" + str(BASE+203)
                self.change(query.format(-sign), (1, 4, 6, 7))
                self.change(query.format(sign*(BASE+203)), (1, 4, 6, 7))


class LocalResize(update.UpdateCase):
    def test_exact_fit(self):
        for extra in (0, 1):
            self.path.unlink(missing_ok=True)
            update.build(self.path, f"""CREATE TABLE t(id INTEGER PRIMARY KEY, v INTEGER, data BLOB);
                INSERT INTO t VALUES(1,0,zeroblob(3000)),(2,1,zeroblob({1060+extra}));""")
            sql = f"UPDATE t SET v={HIGH} WHERE id=1"
            if extra:
                self.refuse(sql, "split the leaf")
            else:
                self.resize(sql)
                self.assertEqual(unpack_from(">H", self.path.read_bytes(), PAGE+5), (12,))

    def test_payload_boundary(self):
        update.build(self.path, """CREATE TABLE t(id INTEGER PRIMARY KEY, lo BLOB, v INTEGER, hi TEXT);
            INSERT INTO t VALUES(1,zeroblob(100),0,'雪雪雪雪雪雪雪'),(2,zeroblob(9000),7,'kept');""")
        # Widening by one byte also grows the payload length varint.
        for n, prefix in ((2, b"\x81\x00"), (1, b"\x7f"), (LOW, b"\x81\x07")):
            self.resize(f"UPDATE t SET v={n} WHERE id=1")
            leaf = self.path.read_bytes()[PAGE:2*PAGE]
            start, = unpack_from(">H", leaf, 8)
            self.assertTrue(leaf[start:].startswith(prefix))

    def test_refusals(self):
        update.build(self.path, """CREATE TABLE t(id INTEGER PRIMARY KEY, v INTEGER, data BLOB);
            INSERT INTO t VALUES(1,0,zeroblob(4056));""")
        self.refuse(f"UPDATE t SET v={HIGH} WHERE id=1", "overflow")
        self.path.unlink()
        update.build(self.path, "CREATE TABLE t(v INT); INSERT INTO t VALUES(7)")
        # Constants 0 and 1 cannot use a bodyless tag in schema format 3.
        data = bytearray(self.path.read_bytes())
        data[47] = 3
        self.path.write_bytes(data)
        self.refuse("UPDATE t SET v=0 WHERE rowid=1", "schema format 4")


if __name__ == "__main__":
    unittest.main()
