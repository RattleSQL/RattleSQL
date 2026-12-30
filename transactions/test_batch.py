"""Compare indexed batches and interrupted resizes against SQLite's own SQL."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

import crash
import reverse
import sql_crash
import upgrade_cases
import update_demo
from batches import START, edit, compare, complete, encode, execute, interrupt, reference


JOBS = """CREATE TABLE jobs(pk INTEGER PRIMARY KEY,
    priority INTEGER NOT NULL CHECK(priority >= 0), title TEXT NOT NULL);
    CREATE UNIQUE INDEX "queue order" ON jobs(priority);"""


class Batches(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-batch-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def trial(self, rows, edits, label, resize):
        args = encode(rows, edits)
        old = reference(rows, [])
        new = reference(rows, edits)
        self.replay(args, old, new, label, resize)

    def replay(self, args, old, new, label, resize, check=compare, *, root_changed=True, seed=None):
        def prepare(folder):
            folder.mkdir()
            if seed is not None:
                with (folder / "transfer.db").open("xb") as db:
                    db.write(seed)

        base = self.root / label
        prepare(base)
        steps = complete(base, "commit", args)
        committed = check(base, new)
        if check is compare:
            self.assertEqual("write-3" in steps, root_changed)
        self.assertEqual("truncate" in steps, resize == "shrink")
        abort = base / "abort"
        prepare(abort)
        complete(abort, "rollback", args)
        original = check(abort, old)
        for version, image in enumerate((original, committed), 1):
            self.assertEqual([int.from_bytes(image[i:i+4], "big") for i in (24, 92)], [version] * 2)
        self.assertEqual(len(original) < len(committed), resize == "grow")
        self.assertEqual(len(original) > len(committed), resize == "shrink")

        for stop in steps:
            with self.subTest(case=label, cut=stop):
                folder = base / stop
                prepare(folder)
                interrupt(folder, "commit", args, steps, stop)
                done = stop in ("commit", "durable")
                expected = new if done else old
                other = crash.fork(folder, "rattle")
                complete(other, "recover", args)
                crash.require(not (other / "transfer.db-journal").exists(), "Rattle left a sidecar")
                self.assertEqual(check(other, expected), committed if done else original)
                self.assertEqual(check(folder, expected), committed if done else original)

        # Repeat every restore step after the file length has changed.
        source = base / "source"
        prepare(source)
        interrupt(source, "commit", args, steps, "synced")
        restore = complete(crash.fork(source, "control"), "recover", args)
        self.assertEqual("undo-size" in restore, resize != "same")
        for stop in restore:
            with self.subTest(case=label, recovery=stop):
                folder = crash.fork(source, stop)
                interrupt(folder, "recover", args, restore, stop)
                other = crash.fork(folder, "rattle")
                complete(other, "recover", args)
                self.assertEqual(check(folder, old), original)
                self.assertEqual(check(other, old), original)

        return steps, restore

    def test_edits(self):
        self.trial(START, [("update", 1, 99, "雪"), ("delete", -1),
                           ("insert", 0, 40, "--"), ("delete", 99),
                           ("update", 88, -3, "missing")], "replace", "same")

    def test_extend_and_truncate(self):
        row = (-(1 << 63), (1 << 63) - 1, "t" * 18000)
        self.trial(START, [("insert", *row)], "extend", "grow")
        self.trial(START + [row], [("delete", row[0])], "truncate", "shrink")

    def test_constraints_are_immediate(self):
        for edits in [[("update", 2, 40, "duplicate"), ("delete", -1)],
                      [("insert", 1, 10, "duplicate")],
                      [("delete", 1), ("insert", 3, -1, "negative")]]:
            with self.subTest(edits=edits):
                with self.assertRaises(sqlite3.IntegrityError):
                    reference(START, edits)
                result = execute(self.root, "commit", encode(START, edits))
                self.assertEqual(result.returncode, 1)
                self.assertTrue(b"CHECK" in result.stderr or b"UNIQUE" in result.stderr)
                self.assertFalse(result.stdout)
                self.assertFalse(list(self.root.iterdir()))

    def test_sql_table_and_index_disagree_mid_commit(self):
        results = list(sql_crash.replay(self.root))
        self.assertEqual([row for row in results if row[1] != row[2]], [("write-2", 2, 1, 1)])
        self.assertIn(("synced", 2, 2, 1), results)
        self.assertIn(("commit", 2, 2, 2), results)

    def test_sql_resizes_and_interrupted_recovery(self):
        large = "☽" * 6000
        grow = f"UPDATE items SET value='{large}', rank=90 WHERE id=1;"
        shrink = "DELETE FROM items WHERE id=1; INSERT INTO items VALUES(0,50,'O''Brien');"
        for initial, changes, resize in [(sql_crash.INITIAL, grow, "grow"),
                                         (sql_crash.INITIAL + grow, shrink, "shrink")]:
            old, new = sql_crash.reference(initial, changes)
            self.replay(["sql", initial, changes], old, new, resize, resize)

    def named_replay(self, initial, edits, query, label, cover=None, resize="same"):
        def check(folder, expected):
            path = folder / "transfer.db"
            cases = [(query, expected)]
            if cover:
                cases.append((cover, sorted((rank, key) for key, rank, *_ in expected)))
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
                for sql, rows in cases:
                    self.assertEqual(db.execute(sql).fetchall(), rows)
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            if not (folder / "transfer.db-journal").exists():
                for sql, rows in cases:
                    raw = subprocess.check_output([crash.READER, path, sql], timeout=10)
                    self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], rows)
            return path.read_bytes()

        old, new = sql_crash.reference(initial, edits, query)
        self.replay(["sql", initial, edits], old, new, label, resize, check)
        return old

    def test_sql_queue(self):
        initial, edits, table, index = update_demo.queue_scripts()
        self.named_replay(initial, edits, table, "queue", index, "grow")
        path = self.root / "queue" / "transfer.db"
        self.assertEqual(path.stat().st_size, 7*4096)
        before = path.read_bytes()
        # The fresh script cannot replace an existing file.
        again = execute(path.parent, "commit", ["sql", initial, edits])
        self.assertEqual((again.returncode, again.stdout), (1, b""))
        self.assertEqual(path.read_bytes(), before)

    def test_sql_named_index(self):
        initial = JOBS + "INSERT INTO jobs VALUES(-1,40,'Europa'),(1,50,'Io'),(2,20,'Titan');"
        edits = """UPDATE jobs SET priority=99 WHERE pk=1;
            DELETE FROM jobs WHERE pk=-1;
            INSERT INTO jobs VALUES(0,50,'Rhea');"""
        cover = 'SELECT priority,pk FROM jobs INDEXED BY "queue order" WHERE priority>=0 ORDER BY priority'
        old = self.named_replay(initial, edits, "SELECT * FROM jobs ORDER BY pk", "queue", cover)
        # Identical rows must not authorize canonical existing-file or receipt edits.
        self.reject_canonical(self.root / "queue" / "abort", old)

    def reject_canonical(self, folder, old):
        path = folder / "transfer.db"
        original = path.read_bytes()
        changes = [("delete", 1)]
        for args in (encode(old, changes, version=1), edit(1, changes)):
            run = execute(folder, "commit", args)
            self.assertEqual((run.returncode, run.stdout), (1, b"ready\n"))
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(folder.iterdir()), [path])

    def test_shared_priority_recovery(self):
        # Entry 93 lives in the root when there are 186 full-width pairs.
        priority = 1 << 62
        low = -(1 << 63)
        seed = JOBS.replace("UNIQUE ", "") + "INSERT INTO jobs VALUES " + ",".join(
            f"({low+i},{priority},'x')" for i in reversed(range(185))) + ";"
        insert = f"INSERT INTO jobs VALUES({low+185},{priority},'x');"
        delete = f"DELETE FROM jobs WHERE pk={low+92};"
        move = f"UPDATE jobs SET priority={priority+1} WHERE pk={low+92};"
        cover = 'SELECT priority,pk FROM jobs INDEXED BY "queue order" WHERE priority>=0 ORDER BY priority,pk'
        for initial, edits, resize in [(seed, insert, "grow"), (seed + insert, delete, "shrink"),
                                       (seed + insert, move, "same")]:
            self.named_replay(initial, edits, "SELECT * FROM jobs ORDER BY pk", resize, cover, resize)
            folder = self.root / resize
            before = (folder / "abort" / "transfer.db").read_bytes()
            after = (folder / "transfer.db").read_bytes()
            self.assertEqual(before[8192], 10 if resize == "grow" else 2)
            self.assertEqual(after[8192], 10 if resize == "shrink" else 2)
            self.assertNotEqual(before[8192:12288], after[8192:12288])

    def test_descending_split(self):
        # Keep both fields eight bytes wide. The root promotes a tied key.
        low = -(1 << 63)
        priority = 1 << 62
        schema = JOBS.replace("UNIQUE ", "").replace("jobs(priority)", "jobs(priority DESC)")
        seed = schema + "INSERT INTO jobs VALUES " + ",".join(
            f"({low+i},{priority+i%3},'x')" for i in reversed(range(185))) + ";"
        insert = f"INSERT INTO jobs VALUES({(1 << 63)-1},{priority+1},'x');"
        # 61 larger keys precede the 32nd row in the middle priority.
        promoted = low + 94
        delete = f"DELETE FROM jobs WHERE pk={promoted};"
        table = "SELECT * FROM jobs ORDER BY pk"
        physical = "SELECT priority,pk FROM jobs ORDER BY priority DESC,pk"
        group = ('SELECT priority,count(*) FROM jobs INDEXED BY "queue order" '
                 f'WHERE priority>={priority+1} GROUP BY priority ORDER BY priority')
        for initial, edits, resize in [(seed, insert, "grow"), (seed + insert, delete, "shrink")]:
            old, new = sql_crash.reference(initial, edits, table)
            cases = [(sql, sql_crash.reference(initial, edits, sql)) for sql in (physical, group, group + " DESC")]

            def check(folder, expected):
                path = folder / "transfer.db"
                with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
                    self.assertEqual(db.execute(table).fetchall(), expected)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    for sql, results in cases:
                        self.assertEqual(db.execute(sql).fetchall(), results[expected == new])
                if not (folder / "transfer.db-journal").exists():
                    for sql, results in cases:
                        cmd = ["--index", "queue order"] if sql == physical else [sql]
                        raw = subprocess.check_output([crash.READER, path, *cmd], timeout=10)
                        self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], results[expected == new])
                return path.read_bytes()

            steps, undo = self.replay(["sql", initial, edits], old, new, resize, resize, check)
            folder = self.root / resize
            large = folder if resize == "grow" else folder / "abort"
            root = (large / "transfer.db").read_bytes()[8192:12288]
            self.assertEqual(root[0], 2)
            pos = int.from_bytes(root[12:14], "big")
            self.assertEqual(int.from_bytes(root[pos+8:pos+16], "big"), priority + 1)
            self.assertEqual(int.from_bytes(root[pos+16:pos+24], "big", signed=True), promoted)
            for page in (6, 7):
                self.assertIn(f"write-{page}" if resize == "grow" else f"undo-{page}",
                              steps if resize == "grow" else undo)

    def test_queue_recovery_holds_lock_until_death(self):
        queue = sql_crash.InterruptedQueue(self.root)
        steps = ["recover-locked", "verified", *(f"undo-{n}" for n in range(1, 8)),
                 "undo-size", "undo-synced", "undo-delete", "recovered"]
        for target in ("undo-5", "undo-6", "undo-7", "undo-synced", "undo-delete", "recovered"):
            with self.subTest(target=target):
                folder = crash.fork(self.root, target)
                path = folder / "transfer.db"
                with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
                    with crash.child(folder, "recover", *queue.args) as owner:
                        for step in steps:
                            crash.step(owner, step)
                            if step == target:
                                break
                            crash.resume(owner)
                        self.assertEqual(step, target)
                        other = execute(folder, "recover", queue.args)
                        self.assertEqual((other.returncode, other.stdout), (1, b""))
                        self.assertIn(b"database busy", other.stderr)
                        with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                            db.execute("SELECT count(*) FROM jobs INDEXED BY queue").fetchone()
                        crash.kill(owner)

                    # Retry on the same connection that saw the busy lock.
                    peer = crash.fork(folder, "rattle")
                    pages = {"undo-5": 5, "undo-6": 6}.get(target, 7)
                    self.assertEqual((peer / "transfer.db").read_bytes(), queue.original[:4096 * pages])
                    journal = peer / "transfer.db-journal"
                    if target in ("undo-delete", "recovered"):
                        self.assertFalse(journal.exists())
                    else:
                        self.assertEqual(journal.read_bytes(), queue.journal)
                    for query, expected in queue.scans.items():
                        self.assertEqual(db.execute(query).fetchall(), expected)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                complete(peer, "recover", queue.args)
                for directory in (folder, peer):
                    self.assertFalse((directory / "transfer.db-journal").exists())
                    self.assertEqual((directory / "transfer.db").read_bytes(), queue.original)

    def test_incomplete_queue_rejects_damaged_journal(self):
        queue = sql_crash.InterruptedQueue(self.root)
        saved = queue.journal
        for name, damaged, reason in (
                ("short", saved[:-1], b"unexpected recovery size"),
                ("checksum", saved[:-1] + bytes([saved[-1] ^ 1]), b"journal checksum mismatch")):
            with self.subTest(name=name):
                folder = crash.fork(self.root, name)
                path = folder / "transfer.db"
                journal = folder / "transfer.db-journal"
                journal.write_bytes(damaged)
                run = execute(folder, "recover", queue.args)
                self.assertEqual(run.returncode, 1)
                self.assertIn(reason, run.stderr)
                self.assertEqual(run.stdout.splitlines(), [b"recover-locked"])
                self.assertEqual((path.read_bytes(), journal.read_bytes()), (queue.partial, damaged))

                journal.write_bytes(saved)
                queue.check_retry(folder)

    def test_explicit_order_cannot_be_reused_as_canonical(self):
        for order in ("ASC", "DESC"):
            initial = sql_crash.INITIAL.replace("items(rank)", f"items(rank {order})")
            folder = self.root / order
            folder.mkdir()
            complete(folder, "rollback", ["sql", initial, sql_crash.EDITS])
            old, _ = sql_crash.reference(initial, sql_crash.EDITS)
            self.reject_canonical(folder, old)

    def test_plain_items_cannot_be_reused_as_unique(self):
        # Every row is distinct. Only the declaration rules out canonical replay.
        initial = sql_crash.INITIAL.replace("UNIQUE ", "")
        complete(self.root, "rollback", ["sql", initial, sql_crash.EDITS])
        old, _ = sql_crash.reference(initial, sql_crash.EDITS)
        self.reject_canonical(self.root, old)

    def test_missing_check_cannot_be_reused_as_canonical(self):
        # Positive ranks and identical names do not imply the canonical CHECK.
        initial = sql_crash.INITIAL.replace(" CHECK(rank >= 0)", "")
        self.assertNotEqual(initial, sql_crash.INITIAL)
        complete(self.root, "rollback", ["sql", initial, sql_crash.EDITS])
        old, _ = sql_crash.reference(initial, sql_crash.EDITS)
        self.reject_canonical(self.root, old)

    def test_notes_driver_retry(self):
        stages = []

        def probe(path, stage, hot, cases):
            stages.append(stage)
            self.assertEqual(hot, stage.endswith("-hot"))
            for sql, params, expected, _ in cases:
                run = subprocess.run([crash.READER, path, sql, *map(str, params)],
                                     capture_output=True, timeout=10)
                if hot or expected is None:
                    self.assertEqual((run.returncode, run.stdout), (1, b""))
                    self.assertIn(b"journal or WAL" if hot else b"unknown column", run.stderr)
                else:
                    self.assertEqual((run.returncode, run.stderr), (0, b""))
                    self.assertEqual([tuple(json.loads(line)) for line in run.stdout.splitlines()], expected)

        upgrade_cases.notes_retry(probe)
        self.assertEqual(stages, ["notes-hot", "notes-recovered", "notes-added",
                                  "notes-dropped", "notes-committed", "notes-drop-hot",
                                  "notes-drop-recovered", "notes-drop-committed"])

    def test_notes_resize(self):
        # The promoted pair belongs to a negative owner. Move it across zero
        # without changing the entry width, then collapse the root by deleting it.
        low = -(1 << 63)
        schema = """CREATE TABLE notes(id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, body TEXT NOT NULL);
            CREATE INDEX by_owner ON notes(owner_id);"""
        seed = schema + "INSERT INTO notes VALUES " + ",".join(
            f"({low+i},{low},'x')" for i in reversed(range(185))) + ";"
        insert = f"INSERT INTO notes VALUES({low+185},{low},'x');"
        move = f"UPDATE notes SET owner_id={1 << 62} WHERE id={low+92};"
        delete = f"DELETE FROM notes WHERE id={low+92};"
        cover = f"SELECT owner_id,id FROM notes INDEXED BY by_owner WHERE owner_id>={low} ORDER BY owner_id,id"
        # Grow the body of the promoted note in the same batch as the split.
        # The index children now follow overflow pages. Reverse both changes too.
        expand = f"UPDATE notes SET body='{'雪' * 6000}' WHERE id={low+92};"
        contract = f"UPDATE notes SET body='x' WHERE id={low+92};"
        remove = f"DELETE FROM notes WHERE id={low+185};"
        for initial, edits, resize, label in [
                (seed, insert, "grow", "grow"),
                (seed + insert, move, "same", "same"),
                (seed + insert + move, delete, "shrink", "shrink"),
                (seed, insert + expand, "grow", "expand"),
                (seed + insert + expand, contract + remove, "shrink", "contract")]:
            self.named_replay(initial, edits, "SELECT * FROM notes ORDER BY id", label, cover, resize)
            folder = self.root / label
            before = (folder / "abort" / "transfer.db").read_bytes()
            after = (folder / "transfer.db").read_bytes()
            self.assertEqual(before[8192], 10 if resize == "grow" else 2)
            self.assertEqual(after[8192], 10 if resize == "shrink" else 2)
            self.assertNotEqual(before[8192:12288], after[8192:12288])
        expanded = (self.root / "expand" / "transfer.db").read_bytes()
        compact = (self.root / "contract" / "transfer.db").read_bytes()
        self.assertEqual((len(compact), len(expanded)), (5 * 4096, 11 * 4096))
        self.assertEqual((expanded[-8192], expanded[-4096]), (10, 10))
        # Same contents on the reverse path apart from the two change counters.
        for label, expected in (("expand", compact), ("contract", expanded)):
            original = (self.root / label / "abort" / "transfer.db").read_bytes()
            self.assertEqual(original[:24] + original[28:92] + original[96:],
                             expected[:24] + expected[28:92] + expected[96:])

        # Let SQLite edit a fresh copy after commit, rollback and a second
        # crash during rollback. Keep the byte controls above untouched.
        for label in ("expand", "contract"):
            for stop in ("commit", "synced", "source/undo-size"):
                for engine in (".", "rattle"):
                    with self.subTest(batch=label, stop=stop, recovered_by=engine):
                        source = self.root / label / stop / engine
                        wide = (label == "expand") == (stop == "commit")
                        self.edit_recovered_notes(crash.fork(source, "sqlite-edit"), low, wide, cover)

    def edit_recovered_notes(self, folder, low, wide, cover):
        path = folder / "transfer.db"
        key = low + 92
        owner = 1 << 62
        body = "short" if wide else "雪" * 6000
        rows = [(low+i, low, "x") for i in range(186 if wide else 185)]
        rows[92] = (key, owner, body)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            with db:
                change = db.execute("UPDATE notes SET owner_id=?,body=? WHERE id=?", (owner, body, key))
                self.assertEqual(change.rowcount, 1)
            self.assertEqual(db.execute("PRAGMA freelist_count").fetchone()[0] >= 4, wide)

        self.check_edited_notes(folder, rows, low, owner, cover)
        if wide:
            # A different note can use the released pages without extending the file.
            size = path.stat().st_size
            replacement = "界" * 6000
            rows[91] = (key - 1, low, replacement)
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
                free = db.execute("PRAGMA freelist_count").fetchone()[0]
                with db:
                    db.execute("UPDATE notes SET body=? WHERE id=?", (replacement, key - 1))
                self.assertEqual(db.execute("PRAGMA freelist_count").fetchone()[0], free - 4)
            self.assertEqual(path.stat().st_size, size)
            self.check_edited_notes(folder, rows, low, owner, cover)

        # Exercise SQLite schema rollback and commit on the same recovered
        # inode, with old short records alongside a newly stored NULL.
        ddl = reverse.ADD_LABEL
        migrated = [(*row, None if row[0] == key else "雪's") for row in rows]
        self.interrupt_note_migration(folder, rows, low, owner, cover, migrated)
        saved = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(ddl)
            self.assertEqual(len(db.execute("PRAGMA table_info(notes)").fetchall()), 4)
            db.rollback()
        self.assertEqual(path.read_bytes(), saved)
        self.check_edited_notes(folder, rows, low, owner, cover)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(ddl)
                db.execute("UPDATE notes SET label=NULL WHERE id=?", (key,))
        self.check_edited_notes(folder, migrated, low, owner, cover)

    def interrupt_note_migration(self, folder, rows, low, owner, cover, migrated):
        seed = (folder / "transfer.db").read_bytes()
        for cut in reverse.NOTE_STAGES:
            target = folder.parent / ("migration-" + cut)
            target.mkdir()
            reverse.stop(target, cut, notes=seed)
            path = target / "transfer.db"
            journal = target / "transfer.db-journal"
            if cut == "flushed":
                partial = path.read_bytes()
                undo = journal.read_bytes()
                self.assertNotEqual(partial[4096:], seed[4096:])
                self.assertEqual(undo[:8], bytes.fromhex("d9d505f920a163d7"))
                for sql in ("PRAGMA table_info(notes)", "PRAGMA table_xinfo(notes)", "SELECT * FROM notes"):
                    result = subprocess.run([crash.READER, path, sql], capture_output=True, timeout=10)
                    self.assertEqual((result.returncode, result.stdout), (1, b""))
                    self.assertIn(b"journal or WAL present", result.stderr)
                self.assertEqual((path.read_bytes(), journal.read_bytes()), (partial, undo))
                # Only SQLite can roll this journal back.
                with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual(path.read_bytes(), seed)
            self.assertFalse(journal.exists())
            expected = migrated if cut == "committed" else rows
            self.check_edited_notes(target, expected, low, owner, cover)

    def check_edited_notes(self, folder, rows, low, owner, cover):
        path = folder / "transfer.db"
        page = "SELECT id,body FROM notes WHERE owner_id=?1 ORDER BY id DESC LIMIT ?2"
        metadata = [(0, "id", "INTEGER", 0, None, 1), (1, "owner_id", "INTEGER", 1, None, 0),
                    (2, "body", "TEXT", 1, None, 0)]
        if len(rows[0]) == 4:
            metadata.append((3, "label", "TEXT", 0, "'雪''s'", 0))
        cases = [("PRAGMA table_info(notes)", (), metadata),
                 ("PRAGMA table_xinfo(notes)", (), [(*field, 0) for field in metadata]),
                 ("SELECT * FROM notes ORDER BY id", (), rows),
                 (cover, (), sorted((row[1], row[0]) for row in rows)),
                 (page, (owner, 2), [(i, text) for i, o, text, *_ in rows if o == owner]),
                 (page, (low, 2), [(i, text) for i, o, text, *_ in reversed(rows) if o == low][:2])]
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            for sql, args, expected in cases:
                self.assertEqual(db.execute(sql, args).fetchall(), expected)
        saved = path.read_bytes()
        for sql, args, expected in cases:
            raw = subprocess.check_output([crash.READER, path, sql, *map(str, args)], timeout=10)
            self.assertEqual([tuple(json.loads(line)) for line in raw.splitlines()], expected)
        self.assertEqual(path.read_bytes(), saved)
        self.assertEqual(list(folder.iterdir()), [path])

    def test_named_index_resize(self):
        # Full-width integer pairs cross the root capacity at entry 186.
        def row(i):
            return f"({-(1 << 63) + i},{(1 << 62) + i},'x')"

        seed = JOBS + "INSERT INTO jobs VALUES " + ",".join(map(row, range(185))) + ";"
        insert = f"INSERT INTO jobs VALUES {row(185)};"
        delete = f"DELETE FROM jobs WHERE pk={-(1 << 63) + 185};"
        for initial, edits, resize in [(seed, insert, "grow"), (seed + insert, delete, "shrink")]:
            cover = 'SELECT priority,pk FROM jobs INDEXED BY "queue order" WHERE priority>=0 ORDER BY priority'
            self.named_replay(initial, edits, "SELECT * FROM jobs ORDER BY pk", resize, cover, resize)
            folder = self.root / resize
            before = (folder / "abort" / "transfer.db").read_bytes()
            after = (folder / "transfer.db").read_bytes()
            small, large = sorted((before, after), key=len)
            self.assertEqual((small[8192], large[8192], len(large) - len(small)), (10, 2, 8192))

    def test_sql_named_table_with_null(self):
        query = "SELECT * FROM moons ORDER BY id"
        initial = "CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT); INSERT INTO moons VALUES(1,NULL),(-1,'Io');"
        edits = "UPDATE moons SET name='Europa' WHERE id=1; DELETE FROM moons WHERE id=-1; INSERT INTO moons VALUES(2,NULL)"
        self.named_replay(initial, edits, query, "nullable")

    def test_sql_rejection_precedes_fixture_creation(self):
        for bad in ["UPDATE items SET rank=40 WHERE id=1; DELETE FROM items WHERE id=-1",
                    "INSERT INTO items VALUES(3,-1,'bad')",
                    "DELETE FROM items WHERE id=2; INSERT INTO items VALUES(1,30,'duplicate')"]:
            with self.assertRaises(sqlite3.IntegrityError):
                sql_crash.reference(sql_crash.INITIAL, bad)
            self.reject_sql(bad)
        for unsupported in ["", "COMMIT", "ATTACH 'other.db' AS other", sql_crash.SCHEMA,
                            "DELETE FROM items WHERE id=1; DROP TABLE items"]:
            self.reject_sql(unsupported)

    def test_sql_index_split_and_collapse(self):
        # The table layout is stable at this boundary. All growth comes
        # from replacing page three's leaf with a root and two children.
        for change in ("grow", "shrink"):
            seed, edits = sql_crash.index_resize(change == "shrink")
            old, new = sql_crash.reference(seed, edits)
            steps, restore = self.replay(["sql", seed, edits], old, new, change, change)
            # Use the same logical change but supply rows in reverse order.
            op = ("insert", *new[-1]) if change == "grow" else ("delete", old[-1][0])
            self.assertEqual(reference(old, [op]), new)
            typed = encode(old[::-1], [op])
            self.assertEqual(self.replay(typed, old, new, "typed-" + change, change), (steps, restore))
            base = self.root / change
            before = (base / "abort" / "transfer.db").read_bytes()
            after = (base / "transfer.db").read_bytes()
            twin = self.root / ("typed-" + change)
            self.assertEqual((twin / "abort" / "transfer.db").read_bytes(), before)
            self.assertEqual((twin / "transfer.db").read_bytes(), after)
            existing = encode(old, [op], version=1)
            label = "existing-" + change
            self.assertEqual(self.replay(existing, old, new, label, change, seed=before), (steps, restore))
            self.assertEqual((self.root / label / "transfer.db").read_bytes(), after)
            self.assertEqual((self.root / label / "abort" / "transfer.db").read_bytes(), before)
            small, large = (before, after) if change == "grow" else (after, before)
            self.assertEqual((small[8192], large[8192], len(large) - len(small)), (10, 2, 8192))
            for page in (len(large)//4096 - 1, len(large)//4096):
                self.assertEqual(large[(page-1)*4096], 10)
                self.assertEqual(f"write-{page}" in steps, change == "grow")
                self.assertEqual(f"undo-{page}" in restore, change == "shrink")

    def test_promoted_rank_and_leaf_edits(self):
        rows, _ = sql_crash.reference(*sql_crash.index_resize(True))
        # The first leaf holds 92 entries. Its successor lives only in the root.
        owner, rank, _ = rows[92]
        conflict = [("update", rows[0][0], rank, "x"), ("delete", owner)]
        with self.assertRaises(sqlite3.IntegrityError):
            reference(rows, conflict)
        result = execute(self.root, "commit", encode(rows, conflict))
        self.assertEqual((result.returncode, result.stdout), (1, b""))
        self.assertIn(b"UNIQUE failed: items.rank", result.stderr)
        self.assertFalse(list(self.root.iterdir()))

        for i, index_page in [(0, 6), (92, 3), (185, 7)]:
            # Move one rank without changing record width or key position.
            spaced = [(key, r + n, value) for n, (key, r, value) in enumerate(rows)]
            key, r, value = spaced[i]
            edits = [("update", key, r+1, value)]
            steps, undo = self.replay(encode(spaced, edits), spaced, reference(spaced, edits),
                                      f"page-{index_page}", "same", root_changed=index_page == 3)
            for page in (3, 6, 7):
                self.assertEqual(f"write-{page}" in steps, page == index_page)
                self.assertEqual(f"undo-{page}" in undo, page == index_page)

    def reject_sql(self, edits):
        result = execute(self.root, "commit", ["sql", sql_crash.INITIAL, edits])
        self.assertEqual((result.returncode, result.stdout), (1, b""))
        self.assertTrue(result.stderr.startswith(b"transaction: "))
        self.assertEqual(list(self.root.iterdir()), [])
