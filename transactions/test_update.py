"""Change one value in files that SQLite made, then compare the whole file with SQLite's own UPDATE."""
from contextlib import closing
import json
import random
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import batches
import crash

NOTES = """CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, karma INT, score REAL);
CREATE TABLE notes(id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL, body TEXT NOT NULL,
    done BOOLEAN NOT NULL DEFAULT 0, stars INTEGER, raw BLOB, loose);
CREATE INDEX by_owner ON notes(owner, id);
CREATE VIEW open_notes AS SELECT * FROM notes WHERE NOT done;"""
TABLES = ("users", "notes")
# Modelled on common frameworks, with the constraints that this writer has to notice.
SCRIPTS = [
    """CREATE TABLE posts(id integer PRIMARY KEY AUTOINCREMENT NOT NULL, title varchar DEFAULT '' NOT NULL,
        published bool DEFAULT 0 NOT NULL, views bigint DEFAULT 0, posted datetime(6));
       CREATE INDEX by_posted ON posts(posted);""",
    """CREATE TABLE people(id INTEGER PRIMARY KEY, email TEXT UNIQUE, name TEXT, karma INT);
       CREATE TABLE jobs(id INTEGER PRIMARY KEY, queue TEXT, attempts INT, reserved bigint, payload BLOB);""",
    """CREATE TABLE orders(id INTEGER PRIMARY KEY, state TEXT, total INT, person bigint REFERENCES orders(id));
       CREATE TABLE log(id INTEGER PRIMARY KEY, line TEXT, level INT, at TIMESTAMP);
       CREATE INDEX hot ON log(level) WHERE line > 'a';""",
]


def build(path, script=NOTES, rows=0, pragmas=""):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(pragmas + script)
        for i in range(rows):
            db.execute("INSERT INTO users VALUES (?,?,?,?)", (i * 3 - 50, f"user{i:05}", i * 37 - 4000, i / 4))
            db.execute("INSERT INTO notes(owner,body,done,stars,raw,loose) VALUES (?,?,?,?,?,?)",
                       (i % 9, f"note {i:06} " + "x" * (i % 120), i % 2, i * i * 977 - 10**6, bytes(i % 7), f"l{i % 10}"))
        db.commit()


def rows(path, tables=TABLES):
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        found = [db.execute(f"SELECT rowid,* FROM {t} ORDER BY rowid").fetchall() for t in tables]
        crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], path)
        return found


class Update(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-update-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "transfer.db"
        self.log = self.root / "transfer.db-journal"

    def sqlite_does(self, sql):
        """The same statement in SQLite, on a copy of the current file."""
        copy = self.root / "reference.db"
        shutil.copyfile(self.path, copy)
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(db.execute(sql).rowcount, 1, sql)
            db.commit()
        data = copy.read_bytes()
        copy.unlink()
        return data

    def commit(self, sql):
        expected = self.sqlite_does(sql)
        inode = self.path.stat().st_ino
        batches.complete(self.root, "commit", ["update", sql])
        self.assertFalse(self.log.exists())
        self.assertEqual(self.path.stat().st_ino, inode)
        self.assertEqual(self.path.read_bytes(), expected, sql)

    def refuse(self, sql, reason):
        before = self.path.read_bytes()
        result = batches.execute(self.root, "commit", ["update", sql])
        self.assertEqual(result.returncode, 1, (sql, result.stdout))
        self.assertIn(reason, result.stderr.decode() if isinstance(result.stderr, bytes) else result.stderr, sql)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.log.exists())

    def test_same_bytes_as_sqlite(self):
        build(self.path, rows=3000)
        for sql in ("UPDATE notes SET done = 0 WHERE id = 2", "update NOTES set DONE=1 where ROWID=2;",
                    "UPDATE notes SET body = 'note 000000 ' WHERE id = 1",
                    "UPDATE \"notes\" SET [body] = 'it''s 000001 x' WHERE `id` = 2",
                    "UPDATE users SET name = 'Ada 雪 !' WHERE id = -50", "UPDATE users SET karma = -3999 WHERE oid = -50",
                    "UPDATE notes SET loose = 'zz' WHERE id = 3000", "UPDATE notes SET stars = 8000000 WHERE id = 3000"):
            with self.subTest(sql=sql):
                if "it''s" in sql:
                    size = len("note 000001 x")
                    self.assertEqual(size, len("it's 000001 x"))
                if "stars" in sql:
                    # Pick a value of the size that the row already has.
                    old = rows(self.path)[1][-1][5]
                    sql = f"UPDATE notes SET stars = {old - 1} WHERE id = 3000"
                self.commit(sql)
        before = rows(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DELETE FROM notes WHERE id % 3 = 0")
            db.execute("INSERT INTO users(name) VALUES ('after')")
            db.commit()
        self.assertEqual(len(rows(self.path)[0]), len(before[0]) + 1)

    def test_the_same_value_writes_nothing(self):
        build(self.path, rows=20)
        before = self.path.read_bytes()
        sql = "UPDATE notes SET body = 'note 000000 ' WHERE id = 1"
        self.assertEqual(self.sqlite_does(sql), before)
        self.assertEqual(batches.complete(self.root, "commit", ["update", sql]), ["ready", "unchanged"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_random_values_match_sqlite(self):
        build(self.path, rows=700)
        rng = random.Random(4)
        ranges = [(2, 127), (128, 2**15 - 1), (2**15, 2**23 - 1), (2**23, 2**31 - 1), (2**31, 2**47 - 1), (2**47, 2**63 - 1)]
        with closing(sqlite3.connect(self.path)) as db:
            for i, (low, high) in enumerate(ranges * 10):
                n = rng.randint(low, high)
                db.execute("UPDATE notes SET stars=? WHERE id=?", (rng.choice((n, -n - 1)), i + 1))
            db.commit()
        for i, (low, high) in enumerate(ranges * 10):
            n = rng.choice((low, high, rng.randint(low, high)))
            # Two's complement. Each width reaches one further below zero than above it.
            n = rng.choice((n, -n - 1))
            self.commit(f"UPDATE notes SET stars = {n} WHERE id = {i + 1}")
        for _ in range(60):
            key = rng.randint(1, 700)
            old = dict((r[0], r[3]) for r in rows(self.path)[1])[key]
            text = "".join(rng.choice("abcXYZ 09'%_\t\n") for _ in old)
            quoted = text.replace("'", "''")
            self.commit(f"UPDATE notes SET body = '{quoted}' WHERE id = {key}")

    def test_random_updates_on_application_tables(self):
        """Either every byte matches SQLite, or nothing is touched. No third outcome."""
        rng = random.Random(11)
        values = ["0", "1", "2", "-1", "127", "128", "300", "70000", "'a'", "'v1'", "'zz'", "'{}'", "'12'", "''",
                  "'2026-12-28 21:00:00'"]
        changed = refused = 0
        for script in SCRIPTS:
            self.path.unlink(missing_ok=True)
            build(self.path, script)
            with closing(sqlite3.connect(self.path)) as db:
                tables = [name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"
                                                       " AND name NOT LIKE 'sqlite_%'")]
                columns = {name: [c[1:3] for c in db.execute(f"PRAGMA table_info({name})")] for name in tables}
                for name, cols in columns.items():
                    for key in range(1, 41):
                        row = [key] + [rng.choice((0, 1, 7, 40, 300, 70000)) if kind in ("bool", "bigint", "INT") else
                                       f"e{key}" if column == "email" else
                                       rng.choice(("a", "v1", "it", "2026-12-28 20:00:00")) for column, kind in cols[1:]]
                        db.execute(f"INSERT INTO {name} VALUES ({','.join('?' * len(row))})", row)
                db.commit()
            for _ in range(150):
                name = rng.choice(tables)
                column = rng.choice(columns[name])[0]
                key, value = rng.randint(1, 42), rng.choice(values)
                before = self.path.read_bytes()
                if rng.random() < .6 and key <= 40:
                    # Mostly the kind of edit an application makes, near the size that is there.
                    with closing(sqlite3.connect(self.path)) as db:
                        old, = db.execute(f"SELECT {column} FROM {name} WHERE rowid = ?", (key,)).fetchone()
                    value = str(1 - old if old in (0, 1) else old + rng.choice((-1, 1, 3))) if isinstance(old, int) \
                        else f"'{old[::-1].upper()}'" if isinstance(old, str) else value
                sql = f"UPDATE {name} SET {column} = {value} WHERE rowid = {key}"
                if batches.execute(self.root, "commit", ["update", sql]).returncode:
                    self.assertEqual(self.path.read_bytes(), before, sql)
                    refused += 1
                    continue
                ours = self.path.read_bytes()
                self.path.write_bytes(before)
                self.assertEqual(self.sqlite_does(sql), ours, sql)
                self.path.write_bytes(ours)
                changed += 1
            self.assertFalse(self.log.exists())
            with closing(sqlite3.connect(self.path)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertGreater(min(changed, refused), 50)

    def test_kill_at_every_step(self):
        build(self.path, rows=900)
        sql = "UPDATE notes SET body = 'NOTE 000700 " + "y" * (700 % 120) + "' WHERE id = 701"
        old, new = self.path.read_bytes(), self.sqlite_does(sql)
        steps = batches.complete(batches_copy(self.root, "whole"), "commit", ["update", sql])
        self.assertEqual(steps[:6], ["ready", "locked", "draft", "records", "published", "armed"])
        self.assertEqual(steps[-3:], ["synced", "commit", "durable"])
        self.assertEqual(len(steps), 11)
        states = set()
        for cut in steps:
            with self.subTest(cut=cut):
                folder = batches_copy(self.root, "kill-" + cut)
                with crash.child(folder, "commit", "update", sql) as process:
                    for step in steps:
                        crash.step(process, step)
                        if step == cut:
                            crash.kill(process)
                            break
                        crash.resume(process)
                # Capture the pair before SQLite opens it and removes the journal.
                # The pipe gets neither the UPDATE nor the original database.
                if cut in steps[2:-2]:
                    image = (folder / "transfer.db").read_bytes()
                    log = (folder / "transfer.db-journal").read_bytes()
                    replay = crash.replay(crash.journal_frame(image, log))
                    if cut in ("draft", "records"):
                        self.assertEqual(image, old)
                        self.assertEqual(replay.returncode, 1)
                        self.assertIn(b"magic", replay.stderr)
                        self.assertEqual(replay.stdout, b"")
                    else:
                        self.assertEqual(replay.returncode, 0, replay.stderr)
                        self.assertTrue(replay.stdout == old, cut)
                found = rows(folder / "transfer.db")
                data = (folder / "transfer.db").read_bytes()
                wanted = new if cut in ("commit", "durable") else old
                self.assertEqual(data, wanted)
                states.add(json.dumps(found, default=list) == json.dumps(rows(self.path), default=list))
        self.assertEqual(states, {True, False})

    def test_rollback_restores_the_file(self):
        build(self.path, rows=50)
        before = self.path.read_bytes()
        batches.complete(self.root, "rollback", ["update", "UPDATE notes SET done = 1 WHERE id = 1"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_reader_wins(self):
        build(self.path, rows=50)
        # A separate process, because closing any handle here would drop its POSIX lock.
        reader = [sys.executable, "-c", crash.SQLITE_CHILD + """
db = sqlite3.connect('transfer.db', timeout=0)
db.execute('BEGIN')
first = db.execute('SELECT done FROM notes WHERE id = 1').fetchall()
pause('reading')
assert db.execute('SELECT done FROM notes WHERE id = 1').fetchall() == first
"""]
        sql = "UPDATE notes SET done = 1 WHERE id = 1"
        with subprocess.Popen(reader, cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            crash.step(process, "reading")
            result = batches.execute(self.root, "commit", ["update", sql])
            self.assertEqual((result.returncode, result.stdout), (1, b"ready\n"))
            self.assertIn(b"database busy", result.stderr)
            self.assertFalse(self.log.exists())
            crash.resume(process)
            self.assertEqual(process.wait(timeout=10), 0)
        self.commit(sql)

    def test_refusals(self):
        build(self.path, rows=60)
        for sql, reason in [
            ("UPDATE notes SET owner = 3 WHERE id = 1", "an index uses this column"),
            ("UPDATE notes SET id = 3 WHERE id = 1", "an index uses this column"),
            ("UPDATE users SET id = 3 WHERE id = -50", "move the row"),
            ("UPDATE notes SET body = 'longer than before' WHERE id = 1", "different size"),
            ("UPDATE notes SET stars = 5 WHERE id = 60", "different size"),
            ("UPDATE notes SET done = 2 WHERE id = 1", "different size"),
            ("UPDATE users SET karma = 1 WHERE id = -50", "different size"),
            ("UPDATE users SET karma = 0 WHERE id = -50", "different size"),
            ("UPDATE notes SET body = 5 WHERE id = 1", "different type"),
            ("UPDATE notes SET stars = 'abc' WHERE id = 60", "different type"),
            ("UPDATE users SET score = 1 WHERE id = -50", "change type"),
            ("UPDATE notes SET raw = 'ab' WHERE id = 3", "different type"),
            ("UPDATE notes SET done = 1 WHERE id = 999", "no such row"),
            ("UPDATE notes SET done = 1 WHERE owner = 1", "WHERE needs"),
            ("UPDATE notes SET done = 1 WHERE nope = 1", "unknown column"),
            ("UPDATE notes SET nope = 1 WHERE id = 1", "unknown column"),
            ("UPDATE open_notes SET done = 1 WHERE id = 1", "unknown table"),
            ("UPDATE sqlite_schema SET name = 'x' WHERE rowid = 1", "system table"),
            ("UPDATE notes SET done = 1", "unsupported SQL"),
            ("UPDATE notes SET done = 1 WHERE id = 1; DROP TABLE notes", "trailing"),
            ("UPDATE notes SET done = 1, stars = 2 WHERE id = 1", "unsupported SQL"),
            ("UPDATE notes SET stars = 1.5 WHERE id = 1", "unsupported SQL"),
            ("DELETE FROM notes WHERE id = 1", "unsupported SQL"),
        ]:
            with self.subTest(sql=sql):
                self.refuse(sql, reason)

    def test_refuses_what_else_depends_on_the_row(self):
        item = "UPDATE t SET v = 'b' WHERE id = 1"
        for script, reason in [
            ("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT CHECK(length(v) = 1))", "CHECK"),
            ("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT UNIQUE)", "UNIQUE"),
            ("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT); CREATE INDEX i ON t(upper(\"V\"))", "index uses"),
            ("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT, w); CREATE INDEX i ON t(w) WHERE v > 'a'", "index uses"),
            ("CREATE TABLE p(k TEXT PRIMARY KEY); CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT REFERENCES p)", "foreign key"),
            ("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT); CREATE TABLE log(x);"
             "CREATE TRIGGER tr AFTER UPDATE ON t BEGIN INSERT INTO log VALUES (1); END", "trigger"),
            ("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT) WITHOUT ROWID", "WITHOUT ROWID"),
            ("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT, g AS (v || '!'))", ""),
        ]:
            with self.subTest(script=script):
                self.path.unlink(missing_ok=True)
                build(self.path, script)
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute("INSERT INTO t(id, v) VALUES (1, 'a')")
                    db.commit()
                self.refuse(item, reason)

    def test_refuses_other_files(self):
        for pragmas, reason in [("PRAGMA page_size=8192;", "4096-byte pages"), ("PRAGMA journal_mode=WAL;", ""),
                                ("PRAGMA encoding='UTF-16le';", "")]:
            with self.subTest(pragmas=pragmas):
                self.path.unlink(missing_ok=True)
                build(self.path, rows=5, pragmas=pragmas)
                self.refuse("UPDATE notes SET done = 1 WHERE id = 1", reason)
        self.path.unlink()
        build(self.path, rows=5)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE notes SET body = ? WHERE id = 1", ("z" * 9000,))
            db.execute("ALTER TABLE notes ADD COLUMN late TEXT DEFAULT 'a'")
            db.commit()
        self.refuse("UPDATE notes SET done = 1 WHERE id = 1", "overflow")
        self.refuse("UPDATE notes SET late = 'b' WHERE id = 2", "before this column existed")


def batches_copy(root, name):
    folder = root / name
    folder.mkdir()
    shutil.copyfile(root / "transfer.db", folder / "transfer.db")
    return folder


if __name__ == "__main__":
    unittest.main()
