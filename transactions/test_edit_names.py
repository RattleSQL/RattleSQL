"""SQLite can read a bare name as a literal even when a quoted column has that name."""
from contextlib import closing
import sqlite3
import unittest

import batches
import test_update as update


class EditNames(update.UpdateCase):
    def build(self, key):
        self.path.unlink(missing_ok=True)
        update.build(self.path, f'''
            CREATE TABLE "select"("{key}" INTEGER PRIMARY KEY, "from" INTEGER NOT NULL);
            CREATE INDEX queue ON "select"("from");
            INSERT INTO "select" VALUES(1,3),(2,3),(3,7);
        ''')

    def reject(self, sql, *, syntax=False):
        before = self.path.read_bytes()
        with closing(sqlite3.connect(self.path)) as db:
            if syntax:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute(sql)
            else:
                self.assertEqual(db.execute(sql).rowcount, 0)
        run = batches.execute(self.root, "commit", [sql.split()[0].lower(), sql])
        self.assertEqual(run.returncode, 1, sql)
        self.assertEqual(run.stdout.splitlines(), [b"ready"])
        self.assertIn(b"quote this identifier", run.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.read_bytes(), before)

    def compare(self, key):
        control = self.root / "control.db"
        for sql in (f'INSERT INTO "select"({key},[from]) VALUES(4,5)',
                    f'UPDATE [select] SET `from`=5 WHERE {key}=2',
                    f'DELETE FROM `select` WHERE {key}=2'):
            control.write_bytes(self.sqlite_does(sql))
            batches.complete(self.root, "commit", [sql.split()[0].lower(), sql])
            self.assertEqual(update.typed(self.path, ('"select"',)), update.typed(control, ('"select"',)))

    def test_bare_predicate(self):
        # SQLite skips a leading BOM on a bare token. Preserve it in quotes.
        constants = ("NuLL", "current_date", "CURRENT_TIME", "Current_Timestamp", "\ufeffNULL")
        for key in (*constants, "select", "cast", "raise"):
            for sql in (f'UPDATE "select" SET "from"=5 WHERE {key}=2', f'DELETE FROM "select" WHERE {key}=2'):
                with self.subTest(sql=sql):
                    self.build(key)
                    self.reject(sql, syntax=key not in constants)
            with self.subTest(quoted=key):
                self.build(key)
                self.compare(f'"{key}"')

    def test_stored_byte_order_mark(self):
        # SQLite skips the first mark but preserves the quoted one. Mixing
        # up these slots changes the indexed column without updating queue.
        mark = "\ufeff"
        update.build(self.path, f'CREATE TABLE t(id INTEGER PRIMARY KEY, {mark}p INTEGER, "{mark}p" INTEGER);'
                                'CREATE INDEX queue ON t(p); INSERT INTO t VALUES(1,4,5);')
        for new in (7, 777):
            with self.subTest(new=new):
                sql = f'UPDATE t SET "{mark}p"={new} WHERE id=1'
                control = self.root / "sqlite.db"
                control.write_bytes(self.sqlite_does(sql))
                self.assertEqual(update.rows(control, ("t",)), [[(1, 1, 4, new)]])
                self.refuse(sql, "quote this identifier")
        self.assertEqual(update.rows(self.path, ("t",)), [[(1, 1, 4, 5)]])

    def test_reserved_names(self):
        for sql in ("DELETE FROM select WHERE id=2", 'UPDATE "select" SET from=5 WHERE id=2',
                    'UPDATE select SET "from"=5 WHERE id=2', 'INSERT INTO select VALUES(4,5)',
                    'INSERT INTO "select"(id,from) VALUES(4,5)', 'INSERT INTO "select"(NULL,"from") VALUES(4,5)'):
            with self.subTest(sql=sql):
                self.build("NULL" if "NULL" in sql else "id")
                self.reject(sql, syntax=True)

    def test_bare_identifiers(self):
        # A column takes precedence over the Boolean literals.
        for key in ("true", "FALSE", "key", "null_id", "current_time2", "selected"):
            with self.subTest(key=key):
                self.build(key)
                self.compare(key)


if __name__ == "__main__":
    unittest.main()
