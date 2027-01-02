"""Compare complete fresh-image scripts with SQLite on disposable images."""
from contextlib import closing
import json
from pathlib import Path
import random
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

    def test_mutations_in_statement_order(self):
        self.compare("""CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT);
            UPDATE moons SET name='absent' WHERE id=7;
            DELETE FROM moons WHERE id=7;
            INSERT INTO moons VALUES(7,NULL),(-1,'Io'),(9,'Rhea');
            UPDATE Moons SET NAME='O''Brien' WHERE ID=7;
            UPDATE moons SET name=NULL WHERE id=-1;
            DELETE FROM moons WHERE id=9;
            INSERT INTO moons VALUES(9,'Europa');
            DELETE FROM moons WHERE id=777;""")
        self.compare("""CREATE TABLE "stars"("key" INTEGER PRIMARY KEY, "value" TEXT);
            INSERT INTO stars VALUES(-9223372036854775808,'min'),(9223372036854775807,'max');
            UPDATE stars SET "value"='last' WHERE "key"=9223372036854775807;
            DELETE FROM stars WHERE "key"=-9223372036854775808;""", "stars", "key", "value")
        self.compare("CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT);"
                     "INSERT INTO moons VALUES(1,'x'); DELETE FROM moons WHERE id=1")
        initial = ",".join(f"({n},'old')" for n in range(400))
        large = "雪" * 3500
        self.compare(f"CREATE TABLE moons(id INTEGER PRIMARY KEY,name TEXT); INSERT INTO moons VALUES {initial};"
                     f"UPDATE moons SET name='{large}' WHERE id=0; UPDATE moons SET name='{large}' WHERE id=399;"
                     "UPDATE moons SET name='small' WHERE id=399; DELETE FROM moons WHERE id=201;")

    def test_seeded_scripts(self):
        # Every script starts empty. Keep the generated inserts valid while
        # deliberately updating and deleting IDs that may no longer exist.
        for seed in range(50):
            rng = random.Random(seed)
            present = set()
            sql = ["CREATE TABLE moons(id INTEGER PRIMARY KEY,name TEXT);"]
            for i in range(100):
                key = rng.randrange(-12, 13)
                value = rng.choice(["NULL", "''", "'O''Brien'", "'雪'", f"'row {i}'"])
                op = rng.randrange(3)
                if op == 0 and key not in present:
                    sql.append(f"INSERT INTO moons VALUES({key},{value});")
                    present.add(key)
                elif op == 1:
                    sql.append(f"DELETE FROM moons WHERE id={key};")
                    present.discard(key)
                else:
                    sql.append(f"UPDATE moons SET name={value} WHERE id={key};")
            with self.subTest(seed=seed):
                self.compare("".join(sql))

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
            create + "DELETE FROM moons WHERE name=3",
            create + "DELETE FROM moons WHERE id=3 OR id=5",
            create + "UPDATE moons SET name=NULL",
            create + "UPDATE other SET name='missing' WHERE id=4",
            create + "UPDATE moons SET id=1 WHERE id=4",
            create + "UPDATE moons SET name=1 WHERE id=4",
            create + "INSERT INTO moons VALUES(1,NULL),(1,'x'); DELETE FROM moons WHERE id=1",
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


ITEMS = """CREATE TABLE items(id INTEGER PRIMARY KEY,
    rank INTEGER NOT NULL CHECK(rank >= 0), value TEXT NOT NULL);"""
INDEX = "CREATE UNIQUE INDEX by_rank ON items(rank);"
PLAIN = "CREATE INDEX by_rank ON items(rank);"


class RankedScripts(unittest.TestCase):
    def test_queue(self):
        # Adapt Turso's padded_index fixture (btree.rs:15204) to two
        # full-width integers. Each table cell costs one more byte than
        # the corresponding index entry because of its nine-byte rowid.
        base = 1 << 60
        for count, pages in ((0, 3), (177, 3), (178, 5), (185, 5), (186, 7), (371, 8), (372, 9)):
            for order, required in (("ASC", ""), ("DESC", " NOT NULL")):
                with self.subTest(count=count, order=order):
                    schema = f'CREATE TABLE "job""s"("key" INTEGER PRIMARY KEY, [Sort Key] INTEGER{required});'
                    index = f'CREATE INDEX "by""priority" ON "job""s"([Sort Key] {order});'
                    data = ""
                    if count:
                        rows = ",".join(f"({base+i},{-base+i%7})" for i in reversed(range(count)))
                        data = f'INSERT INTO "job""s"("key",[sort key]) VALUES {rows};'
                    image = self.queue_image(schema + data + index, pages, order)
                    if count:
                        late = subprocess.check_output([WRITER, "--sql", schema + index + data], timeout=10)
                        self.assertEqual(image, late)

    def test_queue_edits(self):
        self.queue_image('''CREATE TABLE "job""s"("key" INTEGER PRIMARY KEY, [Sort Key] INTEGER);
            INSERT INTO "job""s" VALUES(-9223372036854775808,0),(0,-1),(9223372036854775807,0);
            CREATE INDEX "by""priority" ON "job""s"([Sort Key]);
            UPDATE "job""s" SET [Sort Key]=9223372036854775807 WHERE "key"=0;
            DELETE FROM "job""s" WHERE "key"=9223372036854775807;
            INSERT INTO "job""s" VALUES(9223372036854775807,-9223372036854775808);
            UPDATE "job""s" SET [Sort Key]=1 WHERE "key"=-9223372036854775808;''', 3, "")

    def test_unique_queue(self):
        # Adapt Turso unique.test to the named two-column queue.
        # Build before or after loading. Once indexed, ties must fail.
        schema = 'CREATE TABLE "job""s"("key" INTEGER PRIMARY KEY, [Sort Key] INTEGER NOT NULL);'
        base = 1 << 60
        data = 'INSERT INTO "job""s" VALUES ' + ",".join(
            f"({base+i},{-base+i})" for i in reversed(range(372))) + ";"
        def unique_index(order):
            return f'CREATE UNIQUE INDEX "by""priority" ON "job""s"([Sort Key] {order});'

        for order in ("ASC", "DESC"):
            index = unique_index(order)
            image = self.queue_image(schema + data + index, 9, order, unique=True)
            self.assertEqual(image, subprocess.check_output([WRITER, "--sql", schema + index + data], timeout=10))

        index = unique_index("ASC")
        seed = 'INSERT INTO "job""s" VALUES(7,3),(9,3);'
        fix = 'UPDATE "job""s" SET [Sort Key]=5 WHERE "key"=7;'
        drop = 'DELETE FROM "job""s" WHERE "key"=9;'
        again = 'INSERT INTO "job""s" VALUES(11,3);'
        self.queue_image(schema + seed + fix + index + drop + again, 3, "ASC", unique=True)
        for statements in (seed + index + fix, index + seed + drop, seed + fix + index + again + drop,
                           seed + fix + index + 'UPDATE "job""s" SET [Sort Key]=3 WHERE "key"=7;' + drop):
            with self.subTest(sql=statements), closing(sqlite3.connect(":memory:")) as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.executescript(schema + statements)
                self.reject(schema + statements, b"UNIQUE failed: indexed column")

    def queue_image(self, script, pages, order, *, unique=False):
        scan = 'SELECT * FROM "job""s" NOT INDEXED ORDER BY "key"'
        keys = ('SELECT [Sort Key],"key" FROM "job""s" INDEXED BY "by""priority" '
                f'WHERE [Sort Key] IS NOT NULL ORDER BY [Sort Key] {order},"key"')
        with TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as oracle:
            oracle.executescript(script)
            path = Path(temp) / "queue.db"
            image = subprocess.check_output([WRITER, "--sql", script], timeout=10)
            self.assertEqual(len(image), pages * 4096)
            with path.open("xb") as out:
                out.write(image)
            for edited in (False, True):
                with closing(sqlite3.connect(path)) as db:
                    if edited:
                        for conn in (db, oracle):
                            if unique:
                                with self.assertRaises(sqlite3.IntegrityError):
                                    conn.execute('INSERT INTO "job""s" VALUES(-1,8),(1,8)')
                                conn.executescript('INSERT INTO "job""s" VALUES(-1,8),(1,9);'
                                                   'DELETE FROM "job""s" WHERE "key"=1;'
                                                   'UPDATE "job""s" SET [Sort Key]=9 WHERE "key"=-1;')
                            else:
                                conn.executescript('INSERT INTO "job""s" VALUES(-1,-1),(1,-1),(2,0);'
                                                   'DELETE FROM "job""s" WHERE "key"=1;'
                                                   'UPDATE "job""s" SET [Sort Key]=-1 WHERE "key"=2;')
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    self.assertEqual(db.execute("SELECT rootpage FROM sqlite_schema ORDER BY type").fetchall(),
                                     [(3,), (2,)])
                    direction = f" {order}" if order else ""
                    kind = "UNIQUE INDEX" if unique else "INDEX"
                    ddl = f'CREATE {kind} "by""priority" ON "job""s"("Sort Key"{direction})'
                    self.assertEqual(db.execute("SELECT sql FROM sqlite_schema WHERE type='index'").fetchone(), (ddl,))
                    for query in (scan, keys, 'PRAGMA table_info("job""s")', 'PRAGMA index_xinfo("by""priority")',
                                  'SELECT type,name,tbl_name FROM sqlite_schema ORDER BY type'):
                        self.assertEqual(db.execute(query).fetchall(), oracle.execute(query).fetchall())
                for args, sql in [([scan], scan), ([keys], keys), (["--index", 'by"priority'], keys)]:
                    raw = subprocess.check_output([READER, path, *args], timeout=10)
                    rows = [tuple(json.loads(line)) for line in raw.splitlines()]
                    self.assertEqual(rows, oracle.execute(sql).fetchall())
            return image

    def test_queue_rejections(self):
        create = "CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER);"
        index = "CREATE INDEX queue ON tasks(priority);"
        script = create + index
        for sql in [create, script + index, script.replace("priority INTEGER", "ID INTEGER"),
                    script.replace("queue", "tasks"), script.replace("queue", "SQLITE_private"),
                    script.replace("priority", "\ufeffpriority"),
                    script.replace("ON tasks(priority)", "ON tasks(id)"),
                    script.replace("priority INTEGER", "priority INTEGER NOT NULL CHECK(priority >= 0)"),
                    script + "INSERT INTO tasks VALUES(1,NULL)", script + "INSERT INTO tasks VALUES(1,2,'extra')",
                    script + "INSERT INTO tasks(priority,id) VALUES(1,2)", script + "UPDATE tasks SET value='x' WHERE id=1",
                    script + "INSERT INTO tasks VALUES(1,2),(1,3); DELETE FROM tasks WHERE id=1"]:
            with self.subTest(sql=sql):
                self.reject(sql)

    def test_index_direction(self):
        # Whole runs straddle interior entries. Reversing the rowid suffix
        # would leave group counts unchanged but corrupt the physical index.
        ids = [-(1 << 63), *range(-650, 650), (1 << 63) - 1]
        random.Random(43).shuffle(ids)
        seed = "INSERT INTO items VALUES " + ",".join(f"({key},{key % 3},'雪')" for key in ids) + ";"
        for direction in ("ASC", "DESC"):
            for unique in (False, True):
                with self.subTest(direction=direction, unique=unique), TemporaryDirectory() as temp, \
                        closing(sqlite3.connect(":memory:")) as oracle:
                    index = (INDEX if unique else PLAIN).replace("(rank)", f"(rank {direction.lower()})")
                    data = seed if not unique else "INSERT INTO items VALUES " + ",".join(
                        f"({key},{i},'雪')" for i, key in enumerate(ids)) + ";"
                    script = ITEMS + data + index
                    oracle.executescript(script)
                    path = Path(temp) / "order.db"
                    image = subprocess.check_output([WRITER, "--sql", script], timeout=10)
                    self.assertEqual(image[8192], 2)
                    path.write_bytes(image)
                    physical = f"SELECT rank,id FROM items ORDER BY rank {direction},id"
                    grouped = "SELECT rank,count(*) FROM items INDEXED BY by_rank WHERE rank>=1 GROUP BY rank ORDER BY rank"
                    queries = ["SELECT * FROM items ORDER BY id", grouped, grouped + " DESC"]
                    for edited in (False, True):
                        with closing(sqlite3.connect(path)) as db:
                            if edited:
                                for conn in (db, oracle):
                                    conn.executescript("DELETE FROM items WHERE id=1; UPDATE items SET rank=2000 WHERE id=0;"
                                                       "INSERT INTO items VALUES(800,2001,'late');")
                            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                            info = "PRAGMA index_xinfo(by_rank)"
                            self.assertEqual(db.execute(info).fetchall(), oracle.execute(info).fetchall())
                            for sql in [physical, *queries]:
                                self.assertEqual(db.execute(sql).fetchall(), oracle.execute(sql).fetchall())
                        for command, sql in [(["--index", "by_rank"], physical)] + [([q], q) for q in queries]:
                            raw = subprocess.check_output([READER, path, *command], timeout=10)
                            rows = [tuple(json.loads(line)) for line in raw.splitlines()]
                            expected = oracle.execute(sql).fetchall()
                            self.assertEqual(rows, expected)
                            self.assertEqual([tuple(map(type, r)) for r in rows], [tuple(map(type, r)) for r in expected])

    def test_invalid_direction(self):
        for suffix in ("ASC DESC", "DESC ASC", "DESC DESC", "DESC NULLS LAST", "backwards"):
            self.reject(ITEMS + PLAIN.replace("(rank)", f"(rank {suffix})"))
        duplicate = "INSERT INTO items VALUES(1,3,'a'),(2,3,'b');"
        index = INDEX.replace("(rank)", "(rank DESC)")
        for script in (index + duplicate, duplicate + index):
            self.reject(ITEMS + script, b"UNIQUE failed")

    def test_shared_rank(self):
        from test_indexed import COVER, TABLE

        # Make the entire interior of the index a single tie. Include both
        # signed rowid extremes and change membership after index creation.
        ids = [-(1 << 63), *range(-650, 650), (1 << 63) - 1]
        random.Random(42).shuffle(ids)
        seed = ITEMS + "INSERT INTO items VALUES " + ",".join(f"({key},3,'x')" for key in ids) + ";"
        edits = """INSERT INTO items VALUES(700,2,'before'),(701,4,'after'),(702,3,'extra');
                   UPDATE items SET rank=3 WHERE id=701;
                   DELETE FROM items WHERE id=702;
                   UPDATE items SET rank=4 WHERE id=701;"""
        with TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as oracle:
            path = Path(temp) / "shared.db"
            script = seed + PLAIN + edits
            oracle.executescript(script)
            image = subprocess.check_output([WRITER, "--sql", script], timeout=10)
            self.assertEqual(image[8192], 2)
            self.assertEqual(image, subprocess.check_output([WRITER, "--sql", ITEMS + PLAIN +
                             seed[len(ITEMS):] + edits], timeout=10))
            path.write_bytes(image)
            cases = [TABLE, COVER, "SELECT rank,count(*) FROM items GROUP BY rank ORDER BY rank",
                     "SELECT rank,id FROM items INDEXED BY by_rank WHERE rank=3 ORDER BY rank,id",
                     "SELECT rank,id FROM items INDEXED BY by_rank WHERE rank=3 ORDER BY rank DESC,id DESC",
                     "SELECT id,value FROM items INDEXED BY by_rank WHERE rank=3 ORDER BY id LIMIT 9 OFFSET 645"]
            for edited in (False, True):
                with closing(sqlite3.connect(path)) as db:
                    if edited:
                        for conn in (db, oracle):
                            conn.executescript("DELETE FROM items WHERE id=0; UPDATE items SET rank=3 WHERE id=700;"
                                               "INSERT INTO items VALUES(703,3,'late');")
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    self.assertEqual(db.execute("PRAGMA index_list(items)").fetchone()[2], 0)
                    for sql in cases:
                        self.assertEqual(db.execute(sql).fetchall(), oracle.execute(sql).fetchall())
                for command, sql in [(["--index", "by_rank"], COVER)] + [([sql], sql) for sql in cases]:
                    raw = subprocess.check_output([READER, path, *command], timeout=10)
                    self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], oracle.execute(sql).fetchall())

    def test_plain_index_constraints(self):
        for suffix in (INDEX, PLAIN, "CREATE INDEX extra ON items(rank);",
                       "INSERT INTO items VALUES(1,3,'duplicate id')",
                       "UPDATE items SET rank=-1 WHERE id=1"):
            self.reject(ITEMS + PLAIN + "INSERT INTO items VALUES(1,3,'x');" + suffix)
        self.reject(ITEMS + INDEX + PLAIN)
        self.reject(ITEMS + PLAIN.replace("(rank)", "(rank,id)"))


    def compare(self, script):
        from test_indexed import COVER, TABLE

        with TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as oracle:
            path = Path(temp) / "ranked.db"
            oracle.executescript(script)
            data = subprocess.check_output([WRITER, "--sql", script], timeout=10)
            rows = oracle.execute(TABLE).fetchall()
            args = [str(x) for row in rows for x in row]
            self.assertEqual(data, subprocess.check_output([WRITER, "--indexed", *args], timeout=10))
            path.write_bytes(data)
            for edited in (False, True):
                with closing(sqlite3.connect(path)) as db:
                    if edited:
                        for conn in (db, oracle):
                            conn.executescript("INSERT INTO items VALUES (8001,8001,'Rhea');"
                                               "UPDATE items SET rank=8002 WHERE id=8001")
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    for query in ("PRAGMA table_info(items)", "PRAGMA index_list(items)", "PRAGMA index_xinfo(by_rank)"):
                        self.assertEqual(db.execute(query).fetchall(), oracle.execute(query).fetchall())
                    keys = oracle.execute(COVER).fetchall()
                    probes = {8001, 8002, *(r for r, _ in keys[:2]), *(r for r, _ in keys[-2:])}
                    cases = [TABLE, COVER] + [
                        f"SELECT id,rank,value FROM items INDEXED BY by_rank WHERE rank={r}" for r in probes]
                    for query in cases:
                        self.assertEqual(db.execute(query).fetchall(), oracle.execute(query).fetchall())
                for cmd in [[query] for query in cases] + [["--index", "by_rank"]]:
                    expected = keys if len(cmd) == 2 else oracle.execute(cmd[0]).fetchall()
                    raw = subprocess.check_output([READER, path, *cmd], timeout=10)
                    self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], expected)

    def test_notes(self):
        # rattle-foundation/rattle#845. Include enough ties for a second page of results.
        schema = """CREATE TABLE notes(id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, body TEXT NOT NULL);
            CREATE INDEX by_owner ON notes(owner_id);"""
        rows = ",".join(f"({i},7,'雪')" for i in range(24))
        script = schema + f"""
            INSERT INTO notes VALUES {rows},(-1,-9223372036854775808,'first'),(-2,-7,'draft');
            UPDATE notes SET owner_id=-7,body='revised' WHERE id=0;
            DELETE FROM notes WHERE id=1;"""
        edits = """UPDATE notes SET owner_id=-7 WHERE id=23;
            DELETE FROM notes WHERE id=-2;
            INSERT INTO notes VALUES(24,7,'new'),(25,-1,'draft');"""
        physical = "SELECT owner_id,id FROM notes ORDER BY owner_id,id"
        queries = ["SELECT * FROM notes ORDER BY id",
                   "SELECT owner_id,id FROM notes INDEXED BY by_owner WHERE owner_id>=-9223372036854775808 "
                   "ORDER BY owner_id,id",
                   "SELECT id,owner_id,body FROM notes WHERE owner_id=7 ORDER BY id DESC LIMIT 20",
                   "SELECT id,owner_id,body FROM notes WHERE owner_id=-7 ORDER BY id DESC LIMIT 20"]
        with TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as oracle:
            path = Path(temp) / "notes.db"
            oracle.executescript(script)
            path.write_bytes(subprocess.check_output([WRITER, "--sql", script], timeout=10))
            for edited in (False, True):
                with closing(sqlite3.connect(path)) as db:
                    if edited:
                        for conn in (db, oracle):
                            conn.executescript(edits)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    for sql in ["PRAGMA table_info(notes)", "PRAGMA index_list(notes)",
                                "PRAGMA index_xinfo(by_owner)", *queries]:
                        self.assertEqual(db.execute(sql).fetchall(), oracle.execute(sql).fetchall())
                for cmd, sql in [(["--index", "by_owner"], physical)] + [([q], q) for q in queries]:
                    raw = subprocess.check_output([READER, path, *cmd], timeout=10)
                    self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], oracle.execute(sql).fetchall())
        for bad in ("INSERT INTO notes VALUES(0,-1,'again')", "INSERT INTO notes VALUES(28,NULL,'bad')",
                    "UPDATE notes SET body=NULL WHERE id=0"):
            self.reject(script + bad)
        self.reject(script.replace("CREATE INDEX", "CREATE UNIQUE INDEX"), b"UNIQUE failed")

    def test_named_index(self):
        rows = ",".join(f"({i},{700-i},'雪')" for i in range(700))
        script = f"""
            CREATE TABLE "job""s" ("select" INTEGER PRIMARY KEY,
                [Sort Key] INTEGER NOT NULL CHECK("sort key" >= 0), "内容" TEXT NOT NULL);
            INSERT INTO "JOB""S" ("SELECT",[sort key],"内容") VALUES {rows};
            CREATE UNIQUE INDEX "by""priority" ON "job""s" ([Sort Key]);
            UPDATE "job""s" SET [sort key]=0, "内容"='done' WHERE "select"=699;
            DELETE FROM "job""s" WHERE "select"=0;
            INSERT INTO "job""s" VALUES (-1,700,'queued');
        """
        table = 'SELECT * FROM "job""s" ORDER BY "select"'
        cover = 'SELECT [Sort Key],"select" FROM "job""s" INDEXED BY "by""priority" WHERE [Sort Key]>=0 ORDER BY [Sort Key]'
        with TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as oracle:
            path = Path(temp) / "jobs.db"
            oracle.executescript(script)
            image = subprocess.check_output([WRITER, "--sql", script], timeout=10)
            self.assertEqual(image[8192], 2)
            path.write_bytes(image)
            for edited in (False, True):
                with closing(sqlite3.connect(path)) as db:
                    if edited:
                        for conn in (db, oracle):
                            conn.executescript('UPDATE "job""s" SET [Sort Key]=701 WHERE "select"=-1;'
                                               'INSERT INTO "job""s" VALUES (701,700,\'new\');')
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    for query in (table, cover, "SELECT type,name,tbl_name FROM sqlite_schema ORDER BY type",
                                  'PRAGMA table_info("job""s")', 'PRAGMA index_xinfo("by""priority")'):
                        self.assertEqual(db.execute(query).fetchall(), oracle.execute(query).fetchall())
                for query in (table, cover):
                    raw = subprocess.check_output([READER, path, query], timeout=10)
                    self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], oracle.execute(query).fetchall())

    def test_named_rejections(self):
        schema = """CREATE TABLE jobs(pk INTEGER PRIMARY KEY,
            priority INTEGER NOT NULL CHECK(priority >= 0), title TEXT NOT NULL);
            CREATE UNIQUE INDEX queue ON jobs(priority);"""
        limit = "雪" * 42 + '""'

        def named(index):
            return schema.replace("queue", '"' + index.replace('"', '""') + '"')

        image = subprocess.check_output([WRITER, "--sql", named(limit)], timeout=10)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "limit.db"
            path.write_bytes(image)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual(db.execute("PRAGMA index_list(jobs)").fetchone()[1], limit)

        for sql in [named(limit + "a"), named(""), schema.replace("queue", "JoBs"), schema.replace("queue", "SQLITE_hidden"),
                    schema.replace("jobs", "sQLite_jobs"), schema.replace("title", "PK"),
                    schema.replace("title", "Priority"), schema.replace("pk", "PRIORITY"),
                    schema.replace("CHECK(priority", "CHECK(pk"), schema.replace("jobs(priority)", "jobs(title)"),
                    schema + "INSERT INTO items VALUES (1,2,'oops')",
                    schema + "DELETE FROM jobs WHERE id=1", schema + "UPDATE jobs SET rank=2 WHERE pk=1",
                    schema + "INSERT INTO jobs VALUES (1,2,'x'),(2,2,'y')",
                    schema + "INSERT INTO jobs VALUES (1,-2,'x')"]:
            with self.subTest(sql=sql):
                self.reject(sql)

    def test_create_before_and_after_rows(self):
        self.compare(ITEMS + INDEX)
        self.compare(ITEMS + """
            INSERT INTO items VALUES(-9223372036854775808,0,'min'),(7,0,'same'),(3,3,'free');
            UPDATE items SET rank=9223372036854775807 WHERE id=7;
            CREATE UNIQUE INDEX "by_rank" ON Items([RANK]);
            UPDATE items SET rank=0, value='O''Brien' WHERE id=-9223372036854775808;
            DELETE FROM items WHERE id=3;
            INSERT INTO Items(ID,rank,"value") VALUES (9223372036854775807,3,'雪');
            UPDATE items SET value='shift',rank=42 WHERE id=7;
            UPDATE items SET rank=-1 WHERE id=4;
            INSERT INTO items VALUES(3,9223372036854775807,'new');
            UPDATE items SET value='' WHERE id=3;""")
        rows = ",".join(f"({i},{350-i},'{'a'*42}')" for i in range(350))
        self.compare(ITEMS + INDEX + f"INSERT INTO items VALUES {rows};"
                     f"UPDATE items SET value='{'雪' * 3500}' WHERE id=349;")

    def reject(self, script, reason=b"writer: "):
        run = subprocess.run([WRITER, "--sql", script], capture_output=True, timeout=10)
        self.assertEqual((run.returncode, run.stdout[:16]), (1, b""))
        self.assertIn(reason, run.stderr)

    def test_conflicts_are_not_hidden_by_later_deletes(self):
        seed = "INSERT INTO items VALUES(1,20,'first'),(2,30,'second');"
        duplicate = "INSERT INTO items VALUES(3,40,'third'),(4,20,'duplicate');"
        for statements, reason in [
            (duplicate + INDEX, b"UNIQUE failed: items.rank"),
            (INDEX + duplicate, b"UNIQUE failed: items.rank"),
            (INDEX + "UPDATE items SET rank=30 WHERE id=1;", b"UNIQUE failed: items.rank"),
            ("INSERT INTO items VALUES(1,40,'same id');" + INDEX, b"UNIQUE failed: items.id"),
            ("UPDATE items SET rank=-1 WHERE id=1;" + INDEX, b"CHECK failed"),
        ]:
            script = ITEMS + seed + statements + "DELETE FROM items WHERE id=1;"
            with self.subTest(statements=statements), closing(sqlite3.connect(":memory:")) as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.executescript(script)
                self.reject(script, reason)

    def test_unsupported_schema_and_edits(self):
        for script in [
            ITEMS, ITEMS + INDEX * 2, ITEMS.replace(">= 0", "> 0") + INDEX,
            ITEMS.replace("rank INTEGER", "position INTEGER") + INDEX,
            ITEMS.replace("value TEXT NOT NULL", "value TEXT") + INDEX,
            ITEMS + INDEX.replace("(rank)", "(id)"),
            ITEMS + INDEX.replace("by_rank", "ItEmS"), ITEMS + INDEX.replace("items", "other"),
            ITEMS + INDEX + "INSERT INTO items(rank,id,value) VALUES(1,2,'x')",
            ITEMS + INDEX + "INSERT INTO items VALUES(NULL,1,'x')",
            ITEMS + INDEX + "INSERT INTO items VALUES(0,1,NULL)",
            ITEMS + INDEX + "UPDATE items SET rank=1,rank=2 WHERE id=1",
            ITEMS + INDEX + "DELETE FROM items WHERE rank=1",
        ]:
            with self.subTest(script=script):
                self.reject(script)

    def test_multi_page_index(self):
        rows = ",".join(f"({i},{1200-i},'x')" for i in range(1200))
        self.compare(ITEMS + f"INSERT INTO items VALUES {rows};" + INDEX +
                     "DELETE FROM items WHERE id=300; UPDATE items SET rank=900 WHERE id=301;")
