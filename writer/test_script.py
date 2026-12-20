"""Compare a complete CREATE/INSERT script with SQLite on disposable images."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

from test_writer import READER, WRITER


class Scripts(unittest.TestCase):
    def compare(self, script, table="moons", key="id", value="name"):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "script.db"
            image = subprocess.check_output([WRITER, "--sql", script], timeout=15)
            path.write_bytes(image)

            def quote(s):
                return '"' + s.replace('"', '""') + '"'

            name = quote(table)
            select = f"SELECT * FROM {name} ORDER BY {quote(key)}"
            with closing(sqlite3.connect(":memory:")) as oracle:
                oracle.executescript(script)
                expected = oracle.execute(select).fetchall()
                columns = oracle.execute(f"PRAGMA table_info({name})").fetchall()
            for edited in (False, True):
                with closing(sqlite3.connect(path)) as db:
                    if edited:
                        db.execute(f"INSERT INTO {name} VALUES(108001,?)", ["Rhea"])
                        db.commit()
                        expected = sorted([*expected, (108001, "Rhea")])
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    self.assertEqual(db.execute("SELECT name, rootpage FROM sqlite_schema").fetchall(), [(table, 2)])
                    self.assertEqual(db.execute(f"PRAGMA table_info({name})").fetchall(), columns)
                    self.assertEqual(db.execute(select).fetchall(), expected)
                    self.assertEqual([c[1] for c in columns], [key, value])
                raw = subprocess.check_output([READER, path, select], text=True, timeout=15)
                self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], expected)

    def test_script(self):
        self.compare("CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT)")
        self.compare("""create table moons(id integer primary key, name text);
            INSERT INTO Moons VALUES (128,'Titan'),(-9223372036854775808,'Io'),(0,NULL);
            insert into moons (ID,name) values (9223372036854775807,'雪'),(-1,''),(42,'O''Brien; (?)')""")
        self.compare('''CREATE TABLE "select"("key" INTEGER PRIMARY KEY, "a""b" TEXT);
                     INSERT INTO "select" VALUES (2,NULL),(1,'☽');''', 'select', 'key', 'a"b')
        self.compare('''CREATE TABLE "t); DROP TABLE t; --"([n] INTEGER PRIMARY KEY, "p.q" TEXT);
                     INSERT INTO "t); DROP TABLE t; --" VALUES (+1,'a; b')''',
                     "t); DROP TABLE t; --", "n", "p.q")
        self.compare("CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT); INSERT INTO moons VALUES " +
                     ",".join(f"({n},'{'z' * (9500 if n == 0 else 50)}')" for n in range(599, -1, -1)))

    def test_reject_before_output(self):
        create = "CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT);"
        for script in [
            "", "SELECT 1", "CREATE TABLE moons(id INTEGER, name TEXT)",
            'CREATE TABLE "SQLITE_stats"(id INTEGER PRIMARY KEY, name TEXT)',
            "CREATE TABLE select(id INTEGER PRIMARY KEY, name TEXT)",
            'CREATE TABLE ""(id INTEGER PRIMARY KEY, name TEXT)',
            "CREATE TABLE " + "x"*129 + "(id INTEGER PRIMARY KEY, name TEXT)",
            "CREATE TABLE sqlite_data(id INTEGER PRIMARY KEY, name TEXT)",
            "CREATE TABLE moons(id INTEGER PRIMARY KEY, ID TEXT)",
            "CREATE TABLE moons(id INTEGER PRIMARY KEY, name BLOB)",
            "CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT) WITHOUT ROWID",
            create + "INSERT INTO other VALUES(0,'x')",
            create + "INSERT INTO moons VALUES(0,'x'),(0,NULL)",
            create + "INSERT INTO moons(name,id) VALUES(0,'x')",
            create + "INSERT INTO moons VALUES(1,'ok'); DELETE FROM moons",
            create + "INSERT INTO moons VALUES(1,'ok'); INSERT INTO moons VALUES(1,'x')",
            create + "INSERT INTO moons VALUES(9223372036854775808,'x')",
            create + "INSERT INTO moons VALUES(NULL,'x')",
            create + "INSERT INTO moons VALUES(1,2)",
            create + "INSERT INTO moons VALUES(1,'unterminated)",
            create + "INSERT INTO moons VALUES(1,'x'),",
        ]:
            with self.subTest(script=script[:90]):
                p = subprocess.run([WRITER, "--sql", script], capture_output=True, timeout=10)
                self.assertEqual((p.returncode, p.stdout[:32]), (1, b""))
                self.assertTrue(p.stderr.startswith(b"writer: "))
