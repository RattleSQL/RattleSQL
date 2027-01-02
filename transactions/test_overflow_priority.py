"""Change a local priority and keep a job's overflow chain in place."""
from contextlib import closing
import json
import sqlite3
from struct import pack_into, unpack_from
import subprocess

import batches
import crash
import test_index_reuse as reuse
import test_index_update as index
import test_update as update
from test_split_chain import BASE, PAGE

LONG = "manual " + "雪"*3000
WRITES = (1, 6, 9, 10)


def build_overflow(path, direction="ASC"):
    # The first job reuses page 3 for its description, skipping the live
    # labels root at page 4. Tie with the last job across the index divider.
    step = 3 if direction == "ASC" else -3
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=4096;
            PRAGMA auto_vacuum=NONE;
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT NOT NULL);
            CREATE TABLE retired(x);
            CREATE TABLE labels(name TEXT);
            INSERT INTO labels VALUES('do not touch');
            DROP TABLE retired;
        """)
        db.executemany("INSERT INTO tasks VALUES(?,?,?)",
                       ((BASE+i, BASE+i*step, LONG if i == 0 else "") for i in range(300)))
        db.execute(f'CREATE INDEX "by priority" ON tasks(priority {direction})')
        db.commit()
    return f"UPDATE tasks SET priority={BASE+299*step} WHERE id={BASE}"


class OverflowPriority(update.UpdateCase):
    def scans(self, path):
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("SELECT * FROM labels").fetchall(), [("do not touch",)])
            self.assertEqual(index.ordered(db, 'INDEXED BY "by priority"'), index.ordered(db, "NOT INDEXED"))
            return db.execute("SELECT * FROM tasks NOT INDEXED ORDER BY id").fetchall()

    def readers(self, path, reference, order):
        table = "SELECT * FROM tasks NOT INDEXED ORDER BY id"
        keys = ('SELECT priority,id FROM tasks INDEXED BY "by priority" WHERE priority IS NOT NULL '
                f'ORDER BY priority {order},id')
        self.assertEqual(self.scans(path), self.scans(reference))
        with closing(sqlite3.connect(reference)) as db:
            for sql in (table, keys):
                output = subprocess.check_output([crash.READER, path, sql], timeout=10)
                self.assertEqual([tuple(json.loads(row)) for row in output.splitlines()], db.execute(sql).fetchall())

    def test_crossing(self):
        for order in ("ASC", "DESC"):
            with self.subTest(order=order):
                self.path.unlink(missing_ok=True)
                sql = build_overflow(self.path, order)
                before = self.path.read_bytes()
                self.assertEqual(len(before), 10*PAGE)
                self.assertEqual(unpack_from(">I", before, 2*PAGE), (5,))
                self.assertEqual(unpack_from(">I", before, 4*PAGE), (0,))
                original = self.scans(self.path)
                self.assertEqual(original[0], (BASE, BASE, LONG))
                reference = self.root / "reference.db"
                reference.write_bytes(self.sqlite_does(sql))
                updated = self.scans(reference)
                self.assertEqual(updated[0], (BASE, updated[-1][1], LONG))

                folder = update.batches_copy(self.root, order)
                path = folder / "transfer.db"
                args = ["update", sql]
                steps = batches.complete(folder, "commit", args)
                self.assertEqual(steps[6:-3], [f"write-{n}" for n in WRITES])
                after = path.read_bytes()
                # Apart from the counters and index leaves only the eight
                # bytes just before the description can change.
                expected = bytearray(before[PAGE:8*PAGE])
                # The old root can retain a stale copy after a split.
                pos = expected.index(b"manual ", 4*PAGE, 5*PAGE) - 8
                pack_into(">q", expected, pos, updated[0][1])
                self.assertEqual(after[PAGE:8*PAGE], expected)
                self.readers(path, reference, order)
                reuse.check_cuts(self, order, args, before, after, original, updated, WRITES, self.scans)

                # SQLite can replace the description and allocate new
                # overflow pages. Move the job back on the same file.
                for p in (path, reference):
                    with closing(sqlite3.connect(p)) as db:
                        db.execute("UPDATE tasks SET body=? WHERE id=?", (LONG*2, BASE))
                        db.commit()
                self.readers(path, reference, order)
                back = f"UPDATE tasks SET priority={BASE} WHERE id={BASE}"
                batches.complete(folder, "commit", ["update", back])
                with closing(sqlite3.connect(reference)) as db:
                    db.execute(back)
                    db.commit()
                self.readers(path, reference, order)

    def test_wrong_chain(self):
        # Turso test_process_overflow_read_inconsistent_chain_returns_corrupt.
        # In the first two cases every page still belongs to one chain.
        sql = build_overflow(self.path)
        before = self.path.read_bytes()
        for edits in (
            [(2*PAGE, 0), (32, 5), (36, 1), (4*PAGE+4, 0)],  # first link ends early, page 5 becomes free
            [(4*PAGE, 11), (28, 11)],  # extra linked page after the expected end
            [(2*PAGE, 3)], [(2*PAGE, 4)], [(2*PAGE, 11)],  # cycle, live table, past EOF
            [(32, 5), (36, 1), (4*PAGE+4, 0)],  # free trunk aliases the second overflow page
        ):
            with self.subTest(edits=edits):
                image = bytearray(before)
                if (28, 11) in edits:
                    image.extend(bytes(PAGE))
                for at, value in edits:
                    pack_into(">I", image, at, value)
                self.path.write_bytes(image)
                result = batches.execute(self.root, "commit", ["update", sql])
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.splitlines(), [b"ready"])
                self.assertIn(b"cannot verify free page", result.stderr)
                self.assertEqual(self.path.read_bytes(), image)
                self.assertFalse(self.log.exists())

    def test_last_local_byte(self):
        # Two overflow pages hold 8,184 bytes. Shortening the tail by one
        # pushes the last priority byte past the leaf into the first page.
        for tail in (8184, 8183, 8176):
            with self.subTest(tail=tail):
                self.path.unlink(missing_ok=True)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, prefix TEXT, n INTEGER, tail BLOB)")
                    db.execute("INSERT INTO t VALUES(1,?,?,?)", ("p"*600, BASE, b"z"*tail))
                    db.commit()
                sql = f"UPDATE t SET n={-BASE} WHERE id=1"
                if tail < 8184:
                    self.refuse(sql, "overflow")
                    continue
                self.refuse("UPDATE t SET n=1 WHERE id=1", "overflow")
                self.refuse("UPDATE t SET prefix='" + "q"*600 + "' WHERE id=1", "overflow")
                before = self.path.read_bytes()
                at = 2*PAGE - 12
                self.assertEqual(unpack_from(">qI", before, at), (BASE, 3))
                reference = self.sqlite_does(sql)
                batches.complete(self.root, "commit", ["update", sql])
                expected = bytearray(before)
                expected[:PAGE] = reference[:PAGE]
                pack_into(">q", expected, at, -BASE)
                self.assertEqual(self.path.read_bytes(), expected)
                self.assertEqual(update.rows(self.path, ("t",)), [[(1, 1, "p"*600, -BASE, b"z"*tail)]])

    def test_constant_and_dependencies(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY,n INTEGER,tail TEXT)")
            db.execute("INSERT INTO t VALUES(1,0,?)", (LONG,))
            db.commit()
        old = self.path.read_bytes()
        sql = "UPDATE t SET n=1 WHERE id=1"
        batches.complete(self.root, "commit", ["update", sql])
        new = self.path.read_bytes()
        # 0 and 1 have no body. Only their one-byte serial type changes.
        self.assertEqual([(a, b) for a, b in zip(old[PAGE:], new[PAGE:]) if a != b], [(8, 9)])
        self.assertEqual(update.rows(self.path, ("t",)), [[(1, 1, 1, LONG)]])
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE UNIQUE INDEX by_n ON t(n)")
            db.execute("INSERT INTO t VALUES(2,0,NULL)")
            db.commit()
        self.refuse("UPDATE t SET n=0 WHERE id=1", "UNIQUE")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM t WHERE id=2")
        batches.complete(self.root, "commit", ["update", "UPDATE t SET n=0 WHERE id=1"])
        self.assertEqual(update.rows(self.path, ("t",)), [[(1, 1, 0, LONG)]])

    def test_constant_after_overflow(self):
        # A zero-byte integer lives entirely in its header tag, even if
        # a preceding column fills more than two pages.
        for order in ("ASC", "DESC"):
            with self.subTest(order=order):
                self.path.unlink(missing_ok=True)
                with closing(sqlite3.connect(self.path)) as db:
                    db.executescript(f"""
                        CREATE TABLE t(id INTEGER PRIMARY KEY, data BLOB, n INTEGER);
                        CREATE INDEX q ON t(n {order});
                        INSERT INTO t VALUES(1,zeroblob(9000),0),(2,NULL,1);
                    """)
                old = self.path.read_bytes()
                sql = "UPDATE t SET n=1 WHERE id=1"
                batches.complete(self.root, "commit", ["update", sql])
                new = self.path.read_bytes()
                self.assertEqual(new[3*PAGE:], old[3*PAGE:])
                changes = [(a, b) for a, b in zip(old[PAGE:2*PAGE], new[PAGE:2*PAGE]) if a != b]
                self.assertEqual(changes, [(8, 9)])
                self.assertEqual(update.rows(self.path, ("t",)), [[(1, 1, bytes(9000), 1), (2, 2, None, 1)]])
                keys = subprocess.check_output([crash.READER, self.path, "--index", "q"], timeout=10)
                self.assertEqual([json.loads(line) for line in keys.splitlines()], [[1, 1], [1, 2]])
                self.refuse("UPDATE t SET n=2 WHERE id=1", "overflow")

    def test_spilled_header(self):
        columns = ",".join(f"c{i}" for i in range(500))
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(f"CREATE TABLE t(id INTEGER PRIMARY KEY,n INTEGER,tail BLOB,{columns})")
            db.execute("INSERT INTO t(id,n,tail) VALUES(1,2,zeroblob(7700))")
            db.commit()
        self.refuse("UPDATE t SET n=3 WHERE id=1", "header uses overflow")
