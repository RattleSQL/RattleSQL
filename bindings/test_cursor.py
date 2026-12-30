"""Compare buffered read-only cursors with Python's sqlite3 on closed fixtures."""
from contextlib import closing
from pathlib import Path
import sqlite3
import os
import weakref
import tempfile
import unittest

import rattlesql

SQL = "SELECT id, name, payload FROM moons ORDER BY id"
ROWS = [(-1, "Io", None), (0, "雪", b""), (2, "a\0b", b"ab"), (128, "Titan", bytes(8192))]


class Cursors(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "moons.db"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("PRAGMA page_size=512; CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT, payload BLOB);")
            db.executemany("INSERT INTO moons VALUES (?,?,?)", ROWS)
            db.commit()
        self.image = self.path.read_bytes()

    def sources(self):
        for factory, source in ((rattlesql.connect, self.path), (rattlesql.connect_image, self.image)):
            db = factory(source)
            self.addCleanup(db.close)
            yield db

    def test_description_and_incremental_fetch(self):
        def use(db):
            cur = db.cursor()
            result = [cur.description, cur.fetchone(), cur.fetchmany(), cur.fetchall(), cur.arraysize]
            self.assertIs(cur.execute(SQL), cur)
            self.assertIs(cur.connection, db)
            result.extend([cur.rowcount, cur.description, cur.fetchone()])
            cur.arraysize = 2
            result.extend([cur.fetchmany(), cur.fetchmany(3), cur.fetchall(), cur.fetchone()])
            cur.execute("SELECT name FROM moons WHERE id=?", [99])
            result.extend([cur.description, cur.fetchall()])
            cur.execute("SELECT count(*) FROM moons")
            result.extend([cur.description, cur.fetchall()])
            return result

        with closing(sqlite3.connect(self.path)) as reference:
            expected = use(reference)
        for db in self.sources():
            self.assertEqual(use(db), expected)

    def test_independent_cursors_and_reuse(self):
        for db in self.sources():
            first = db.execute(SQL)
            self.assertEqual(next(first), ROWS[0])
            second = db.execute(SQL + " LIMIT ?", (2,))
            self.assertEqual(second.fetchone(), ROWS[0])
            self.assertEqual(list(first), ROWS[1:])
            self.assertEqual(second.fetchall(), ROWS[1:2])
            second.execute(SQL)
            second.execute(SQL + " LIMIT 1")
            self.assertEqual(second.fetchall(), ROWS[:1])
            self.assertEqual(list(second), [])

    def test_close_releases_buffer_and_invalidates_dependents(self):
        for db in self.sources():
            cur = db.execute(SQL)
            cur.close()
            cur.close()
            with self.assertRaises(rattlesql.ProgrammingError):
                cur.execute(SQL)
            cur = db.execute(SQL)
            db.close()
            db.close()
            for method in (db.cursor, cur.fetchone, cur.fetchmany, cur.fetchall, lambda: next(cur)):
                with self.assertRaises(rattlesql.ProgrammingError):
                    method()

    def test_positional_slots_do_not_bind_mapping_keys(self):
        for db in self.sources():
            with self.assertRaises(rattlesql.ProgrammingError):
                db.execute("SELECT ?", {"x": 3})
            self.assertEqual(db.execute("SELECT ?", (rattlesql.Binary(b"ab"),)).fetchone(), (b"ab",))

    def test_failure_discards_results(self):
        for db in self.sources():
            cur = db.cursor()
            for sql, args in [("DELETE FROM moons", ()), (SQL, [1]), (SQL + " LIMIT ?", []),
                              (SQL + " LIMIT ?", [1.5]), (SQL + " LIMIT ?", [2**63])]:
                cur.execute(SQL)
                with self.assertRaises(rattlesql.Error):
                    cur.execute(sql, args)
                self.assertIsNone(cur.description)
                self.assertEqual(cur.fetchall(), [])
                self.assertEqual(cur.execute(SQL).fetchone(), ROWS[0])
        self.assertEqual(self.image, self.path.read_bytes())

    def test_invalid_sources(self):
        path = self.path.with_name("absent.db")
        with self.assertRaises(rattlesql.OperationalError):
            rattlesql.connect(path)
        self.assertFalse(path.exists())
        with self.assertRaises(rattlesql.OperationalError):
            rattlesql.connect_image(b"")
        with self.assertRaises(TypeError):
            rattlesql.connect_image(bytearray(self.image))

    def test_resource_cleanup(self):
        for db in self.sources():
            baseline = set(os.listdir("/proc/self/fd"))
            for _ in range(40):
                cur = db.execute(SQL)
                cur.fetchone()
                ref = weakref.ref(cur)
                del cur
                self.assertIsNone(ref(), "connection retained an abandoned cursor")
                with self.assertRaises(rattlesql.Error):
                    db.execute("SELECT missing FROM moons")
            self.assertEqual(set(os.listdir("/proc/self/fd")), baseline)

    def test_fetch_boundaries(self):
        for db in self.sources():
            cur = db.execute(SQL)
            for bad in (-1, 1.5):
                with self.assertRaises(rattlesql.ProgrammingError):
                    cur.fetchmany(bad)
            self.assertEqual(cur.fetchmany(0), ROWS)
            self.assertEqual(cur.fetchmany(2**40), [])

    def test_snapshot_replacement_between_statements(self):
        staged = self.path.with_name("next.db")
        staged.write_bytes(self.image)
        with closing(sqlite3.connect(staged)) as ref:
            ref.execute("UPDATE moons SET name=?, payload=? WHERE id=0", ("Sun", b"new"))
            ref.commit()
            updated = ref.execute(SQL).fetchall()
        self.assertNotEqual(updated[1], ROWS[1])

        with closing(rattlesql.connect(self.path)) as db, closing(rattlesql.connect_image(self.image)) as saved:
            buffered = db.execute(SQL)
            self.assertEqual(buffered.fetchone(), ROWS[0])
            staged.replace(self.path)
            fresh = db.execute(SQL)
            self.assertEqual(fresh.fetchall(), updated)
            self.assertEqual(buffered.fetchall(), ROWS[1:])
            self.assertEqual(saved.execute(SQL).fetchall(), ROWS)

            fresh.execute(SQL)
            self.path.rename(staged)
            with self.assertRaises(rattlesql.OperationalError) as error:
                fresh.execute(SQL)
            self.assertEqual(error.exception.code, "RSQL_OPEN")
            self.assertIsNone(fresh.description)
            self.assertEqual(fresh.fetchall(), [])
            self.assertFalse(self.path.exists())
            staged.replace(self.path)
            self.assertEqual(fresh.execute(SQL).fetchall(), updated)

    def test_schema_refresh_preserves_buffered_description(self):
        staged = self.path.with_name("renamed.db")
        staged.write_bytes(self.image)
        star = "SELECT * FROM moons ORDER BY id"
        with closing(sqlite3.connect(staged)) as ref:
            ref.execute("ALTER TABLE moons RENAME COLUMN name TO label")
            result = ref.execute(star)
            renamed = result.description
            self.assertEqual(result.fetchall(), ROWS)

        with closing(rattlesql.connect(self.path)) as db:
            buffered = db.execute(star)
            original = buffered.description
            self.assertNotEqual(original, renamed)
            current = db.execute(SQL)
            staged.replace(self.path)
            with self.assertRaises(rattlesql.OperationalError) as error:
                current.execute(SQL)
            self.assertEqual(error.exception.code, "RSQL_SQL")
            self.assertIsNone(current.description)
            self.assertEqual(current.fetchall(), [])
            self.assertEqual(current.execute(star).description, renamed)
            self.assertEqual(current.fetchall(), ROWS)
            self.assertEqual(buffered.description, original)
            self.assertEqual(buffered.fetchall(), ROWS)
            staged.write_bytes(self.image)
            staged.replace(self.path)
            self.assertEqual(current.execute(SQL).description, original)
            self.assertEqual(current.fetchall(), ROWS)

    def test_retry_after_closed_wal_replacement(self):
        rejected = self.path.with_name("wal.db")
        rejected.write_bytes(self.image)
        with closing(sqlite3.connect(rejected)) as ref:
            self.assertEqual(ref.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            ref.execute("UPDATE moons SET name='Europa' WHERE id=0")
            ref.commit()
            updated = ref.execute(SQL).fetchall()
            with closing(sqlite3.connect(self.path.with_name("good.db"))) as backup:
                ref.backup(backup)
                self.assertEqual(backup.execute("PRAGMA journal_mode=DELETE").fetchone(), ("delete",))
        self.assertNotEqual(updated[1], ROWS[1])
        wal_bytes = rejected.read_bytes()
        self.assertEqual(wal_bytes[18:20], b"\x02\x02")
        with closing(rattlesql.connect(self.path)) as db:
            buffered = db.execute(SQL)
            retry = db.execute(SQL)
            self.assertEqual(buffered.fetchone(), ROWS[0])
            rejected.replace(self.path)
            with self.assertRaisesRegex(rattlesql.OperationalError, "rollback journal mode") as error:
                retry.execute(SQL)
            self.assertEqual(error.exception.code, "RSQL_OPEN")
            self.assertIsNone(retry.description)
            self.assertEqual(retry.fetchall(), [])
            self.assertEqual(self.path.read_bytes(), wal_bytes)
            self.assertEqual(buffered.fetchone(), ROWS[1])
            self.path.with_name("good.db").replace(self.path)
            self.assertEqual(retry.execute(SQL).fetchall(), updated)
            self.assertEqual(buffered.fetchall(), ROWS[2:])

    def test_recheck_each_statement(self):
        with closing(rattlesql.connect(self.path)) as db:
            self.assertEqual(db.execute(SQL).fetchall(), ROWS)
            sidecar = Path(str(self.path) + "-journal")
            sidecar.write_bytes(b"pending")
            with self.assertRaisesRegex(rattlesql.OperationalError, "journal or WAL"):
                db.execute(SQL)
            self.assertEqual(sidecar.read_bytes(), b"pending")
        with closing(rattlesql.connect_image(self.image)) as snapshot:
            self.assertEqual(snapshot.execute(SQL).fetchall(), ROWS)
