"""Reuse the same locked image. Reject stale plans before writing anything."""
from contextlib import closing, ExitStack
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import crash
import cursor_resize
import rank_race
import sequence
import sql_crash
from batches import (CUTOFF, KEYS, PENDING_WRITER, START, TABLE, apply, compare, complete, edit, encode, execute,
                     interrupt, reference, restart)


READER = crash.SQLITE_CHILD + """
import json
db = sqlite3.connect('file:transfer.db?mode=ro', uri=True, timeout=0)
db.execute('BEGIN')
for _ in range(2):
    pause(json.dumps([db.execute(query).fetchall() for query in sys.argv[1:]]))
db.rollback()
db.close()
"""

def existing(version, rows, edits):
    return encode(rows, edits, version=version)


class Existing(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-existing-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "transfer.db"
        self.log = self.root / "transfer.db-journal"
        complete(self.root, "commit", encode([], [("insert", *row) for row in START]))
        self.edits = [("update", 1, 11, "hello")]
        self.args = existing(2, START, self.edits)
        self.before = compare(self.root, reference(START, []))

    def reject(self, args, message):
        state = self.path.read_bytes()
        result = execute(self.root, "commit", args)
        self.assertEqual(result.returncode, 1)
        self.assertIn(message, result.stderr)
        self.assertEqual(state, self.path.read_bytes())
        self.assertFalse(self.log.exists())

    def test_rollback_retry_stale(self):
        inode = self.path.stat().st_ino
        complete(self.root, "rollback", self.args)
        self.assertEqual(self.path.read_bytes(), self.before)
        complete(self.root, "commit", self.args)
        new = reference(START, self.edits)
        compare(self.root, new)
        self.reject(self.args, b"starting image changed")
        self.reject(existing(2, new, self.edits), b"starting image changed")
        self.reject(existing(3, START, self.edits), b"starting image changed")
        complete(self.root, "commit", existing(3, new, [("delete", 1)]))
        self.assertEqual(self.path.stat().st_ino, inode)
        after = compare(self.root, reference(new, [("delete", 1)]))
        self.assertEqual(after[24:28], (4).to_bytes(4, "big"))
        self.assertEqual(after[24:28], after[92:96])

    def test_cached_cursor_resize(self):
        for release in cursor_resize.RELEASES:
            with self.subTest(release=release):
                folder = self.root / release
                folder.mkdir()
                snapshots = cursor_resize.run(folder, release)
                self.assertEqual([len(rows) for _, rows in snapshots], [185, 186, 186, 185])
                for snapshot, rows in snapshots:
                    compare(snapshot, rows)

    def test_index_resize_on_one_inode(self):
        small, large = sql_crash.reference(*sql_crash.index_resize(False))
        insert = [("insert", *large[-1])]
        delete = [("delete", large[-1][0])]
        seed = [("delete", i) for i, _, _ in START] + [("insert", *row) for row in small]
        inode = self.path.stat().st_ino
        complete(self.root, "commit", existing(2, START, seed))
        before = compare(self.root, small)
        grow = existing(3, small, insert)
        with closing(sqlite3.connect(self.path, timeout=0)) as db:
            db.execute("BEGIN")
            self.assertEqual(db.execute(KEYS).fetchall(), [(r, i) for i, r, _ in small])
            busy = execute(self.root, "commit", grow)
            self.assertEqual(busy.returncode, 1)
            self.assertIn(b"database busy", busy.stderr)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.log.exists())
        complete(self.root, "commit", grow)
        after = compare(self.root, large)
        self.assertEqual(len(after), len(before) + 8192)
        self.reject(existing(3, large, delete), b"starting image changed")
        self.reject(edit(3, delete), b"noncanonical or stale image")
        shrink = existing(4, large, delete)
        # Modify unused space in each child. The logical rows still agree.
        for page in (6, 7):
            damaged = bytearray(after)
            damaged[(page - 1) * 4096 + 512] ^= 1
            self.path.write_bytes(damaged)
            compare(self.root, large)
            self.reject(shrink, b"starting image changed")
            self.reject(edit(4, delete), b"noncanonical or stale image")
            self.shared_refusal(b"noncanonical shared fixture")
            self.path.write_bytes(after)
        complete(self.root, "commit", shrink)
        final = compare(self.root, small)
        expected = bytearray(before)
        for offset in (24, 92):
            expected[offset:offset + 4] = (5).to_bytes(4, "big")
        self.assertEqual(final, expected)
        self.assertEqual(self.path.stat().st_ino, inode)

    def test_two_writers_and_sqlite(self):
        with crash.child(self.root, "commit", *self.args) as owner:
            crash.step(owner, "ready")
            with closing(sqlite3.connect(self.path, timeout=0)) as reader:
                reader.execute("BEGIN")
                reader.execute(TABLE).fetchall()
                contender = execute(self.root, "commit", self.args)
                self.assertIn(b"database busy", contender.stderr)
            crash.resume(owner)
            crash.step(owner, "locked")
            contender = execute(self.root, "commit", self.args)
            self.assertIn(b"database busy", contender.stderr)
            with closing(sqlite3.connect(self.path, timeout=0)) as reader:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    reader.execute(TABLE).fetchall()
            crash.kill(owner)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertFalse(self.log.exists())

    def check_locks(self, pending, reserved):
        # Both SQLite owners are in child processes. Only probe these bytes
        # when this process holds no handle to the database.
        for offset, blocked in enumerate((pending, reserved), 0x40000000):
            with self.path.open("rb") as db:
                try:
                    fcntl.lockf(db, fcntl.LOCK_SH | fcntl.LOCK_NB, 1, offset)
                except BlockingIOError:
                    self.assertTrue(blocked, offset)
                else:
                    self.assertFalse(blocked, offset)

    @staticmethod
    def shared_rows(rows):
        table = "".join(f" {i},{r},{value.encode().hex()}" for i, r, value in sorted(rows))
        keys = "".join(f" {r},{i}" for r, i in sorted((r, i) for i, r, _ in rows))
        return "rows" + table + " keys" + keys

    def shared_refusal(self, reason):
        result = execute(self.root, "shared", [])
        self.assertEqual(result.returncode, 1)
        self.assertIn(result.stdout, (b"", b"ready\n"))
        self.assertIn(reason, result.stderr)

    def start_reader(self, children, original, rattle):
        context = (crash.child(self.root, "shared") if rattle else
                   crash.child(self.root, "-c", READER, TABLE, KEYS, writer=sys.executable))
        process = children.enter_context(context)
        if rattle:
            crash.step(process, "ready")
            crash.resume(process)
            expected_rows = self.shared_rows(original)
        else:
            expected_rows = json.dumps([original, cursor_resize.keys(original)])
        crash.step(process, expected_rows)
        return process, expected_rows

    def lock_transition(self, finish, shared=False, kill_first=False):
        original = sorted(START)
        native = [("update", 1, 51, "Aa")] if finish in ("commit", "kill") else []
        expected = crash.fork(self.root, "uncontended")
        with closing(sqlite3.connect(expected / "transfer.db", timeout=0)) as db:
            apply(db, native)
            db.commit()
        stable = (expected / "transfer.db").read_bytes()
        edits = [("update", 2, 17, "Dione")]
        old_plan = edit(2, edits)
        # Open the Rattle contender before SQLite creates its journal. A
        # later open would hit the sidecar guard before attempting a lock.
        with ExitStack() as children:
            if kill_first:
                victim, _ = self.start_reader(children, original, shared)
            survivor, expected_rows = self.start_reader(children, original, not shared if kill_first else shared)
            contender = children.enter_context(crash.child(self.root, "commit", *old_plan))
            writer = children.enter_context(crash.child(self.root, "-c", PENDING_WRITER, finish,
                                                         "2" if kill_first else "1", writer=sys.executable))
            crash.step(contender, "ready")
            crash.step(writer, "opened")
            crash.resume(writer)
            crash.step(writer, "reserved")
            self.check_locks(False, True)
            self.assertEqual(complete(self.root, "shared", []), ["ready"] + [self.shared_rows(original)] * 2)
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0)) as reader:
                self.assertEqual(reader.execute(TABLE).fetchall(), original)
            attempt = execute(self.root, "commit", old_plan)
            self.assertEqual((attempt.returncode, attempt.stdout), (1, b"ready\n"))
            self.assertIn(b"database busy", attempt.stderr)
            crash.resume(writer)
            crash.step(writer, "pending")
            self.check_locks(True, True)
            self.assertEqual(self.path.read_bytes(), self.before)
            journal = self.log.read_bytes()
            self.shared_refusal(b"database busy")
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0)) as fresh:
                with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                    fresh.execute(TABLE).fetchall()
            if kill_first:
                # Keep the same pending SQLite transaction. Losing one reader
                # cannot release the other process's SHARED lock.
                crash.kill(victim)
                crash.resume(writer)
                crash.step(writer, "pending")
                self.check_locks(True, True)
                self.shared_refusal(b"database busy")
                self.assertEqual(self.log.read_bytes(), journal)
                self.assertEqual(self.path.read_bytes(), self.before)
            if finish == "kill":
                # SQLite could not get EXCLUSIVE, so its journal is unpublished.
                # The surviving reader still owns SHARED when the writer dies.
                self.assertEqual(journal[:8], bytes(8))
                crash.kill(writer)
                self.check_locks(False, False)
                self.shared_refusal(b"sidecar")
            crash.resume(survivor)
            crash.step(survivor, expected_rows)
            crash.resume(survivor)
            self.assertEqual(survivor.wait(timeout=10), 0)
            pending = finish != "kill"
            self.check_locks(pending, pending)
            crash.resume(contender)
            self.assertEqual(contender.wait(timeout=10), 1)
            self.assertEqual(contender.stdout.read(), b"")
            self.assertIn(b"sidecar" if finish == "kill" else b"database busy", contender.stderr.read())
            self.assertEqual(self.log.read_bytes(), journal)
            self.assertEqual(self.path.read_bytes(), self.before)
            if pending:
                crash.resume(writer)
                self.assertEqual(writer.wait(timeout=10), 0)

        self.check_locks(False, False)
        if finish == "kill":
            # SQLite can read the original index without deleting a cold journal.
            self.assertEqual(compare(self.root, original), self.before)
            cli = subprocess.run([crash.READER, self.path, TABLE], capture_output=True, timeout=10)
            self.assertEqual((cli.returncode, cli.stdout), (1, b""))
            self.assertIn(b"journal or WAL", cli.stderr)
            self.assertEqual(self.log.read_bytes(), journal)
            self.assertEqual(self.path.read_bytes(), self.before)
            # Only SQLite may reuse the abandoned journal. Replay the lost edit
            # and require byte equality with a single uninterrupted transaction.
            with closing(sqlite3.connect(self.path, timeout=0)) as db:
                apply(db, native)
                db.commit()
        self.assertFalse(self.log.exists())
        self.assertEqual(compare(self.root, reference(START, native)), stable)
        if native:
            self.reject(old_plan, b"stale")
        retry = edit(3 if native else 2, edits)
        complete(self.root, "commit", retry)
        complete(expected, "commit", retry)
        rows = reference(START, native + edits)
        self.assertEqual(compare(self.root, rows), compare(expected, rows))
        self.assertEqual(complete(self.root, "shared", []), ["ready"] + [self.shared_rows(rows)] * 2)

    def test_pending_writer_dies_with_sqlite_survivor(self):
        self.lock_transition("kill", shared=True, kill_first=True)

    def test_pending_writer_dies_with_rattle_survivor(self):
        self.lock_transition("kill", kill_first=True)

    def test_pending_commit_after_sqlite_reader_death(self):
        self.lock_transition("commit", kill_first=True)

    def test_pending_rollback_after_sqlite_reader_death(self):
        self.lock_transition("rollback", kill_first=True)

    def test_pending_commit_after_rattle_reader_death(self):
        self.lock_transition("commit", shared=True, kill_first=True)

    def test_pending_rollback_after_rattle_reader_death(self):
        self.lock_transition("rollback", shared=True, kill_first=True)

    def test_commit_retry_after_pending_lock(self):
        self.lock_transition("commit")

    def test_rollback_after_pending_lock(self):
        self.lock_transition("rollback")

    def test_shared_reader_holds_off_sqlite_commit(self):
        self.lock_transition("commit", shared=True)

    def test_shared_reader_allows_sqlite_rollback(self):
        self.lock_transition("rollback", shared=True)

    def test_shared_index_resize(self):
        small, large = sql_crash.reference(*sql_crash.index_resize(False))
        seed = [("delete", i) for i, _, _ in START] + [("insert", *row) for row in small]
        complete(self.root, "commit", existing(2, START, seed))
        for version, rows, op in [(3, large, ("insert", *large[-1])), (4, small, ("delete", large[-1][0]))]:
            # Open before the resize, acquire the shared lock after commit.
            with crash.child(self.root, "shared") as reader:
                crash.step(reader, "ready")
                complete(self.root, "commit", edit(version, [op]))
                crash.resume(reader)
                expected = self.shared_rows(rows)
                crash.step(reader, expected)
                inverse = ("delete", large[-1][0]) if version == 3 else ("insert", *large[-1])
                for request in (edit(version+1, [inverse]), existing(version+1, rows, [inverse])):
                    busy = execute(self.root, "commit", request)
                    self.assertEqual(busy.returncode, 1)
                    self.assertIn(b"database busy", busy.stderr)
                crash.resume(reader)
                crash.step(reader, expected)
                crash.resume(reader)
                self.assertEqual(reader.wait(timeout=10), 0)
            compare(self.root, rows)
            self.assertFalse(self.log.exists())

    def test_shared_range_and_exit(self):
        with crash.child(self.root, "shared") as reader:
            crash.step(reader, "ready")
            crash.resume(reader)
            crash.step(reader, self.shared_rows(START))
            with self.path.open("r+b") as db:
                # A fresh reader is allowed during RESERVED. Hold PENDING
                # without any journal to isolate the entry gate.
                fcntl.lockf(db, fcntl.LOCK_EX | fcntl.LOCK_NB, 2, 0x40000000)
                self.shared_refusal(b"database busy")
                for pos in (0x40000002, 0x400001ff):
                    with self.assertRaises(BlockingIOError):
                        fcntl.lockf(db, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, pos)
            self.assertIn(b"database busy", execute(self.root, "commit", self.args).stderr)
            crash.kill(reader)
        complete(self.root, "commit", self.args)
        compare(self.root, reference(START, self.edits))

    def test_shared_rechecks_after_open_and_never_recovers(self):
        # A writer can die after open but before the read lock. Its
        # interrupted table/index pair must not become a visible snapshot.
        with crash.child(self.root, "shared") as reader:
            crash.step(reader, "ready")
            interrupt(self.root, "commit", self.args,
                      ["ready", "locked", "draft", "records", "published", "armed", "write-1", "write-2"],
                      "write-2")
            before = [p.read_bytes() for p in (self.path, self.log)]
            crash.resume(reader)
            self.assertEqual(reader.wait(timeout=10), 1)
            self.assertEqual(reader.stdout.read(), b"")
            self.assertIn(b"sidecar", reader.stderr.read())
            self.shared_refusal(b"sidecar")
            self.assertEqual([p.read_bytes() for p in (self.path, self.log)], before)
        self.assertEqual(compare(self.root, sorted(START)), self.before)
        self.assertEqual(complete(self.root, "shared", []), ["ready"] + [self.shared_rows(START)] * 2)

    def test_shared_rejects_sidecars_aliases_and_stale_index(self):
        for suffix in ("-shm", "-wal", "-journal"):
            sidecar = self.root / ("transfer.db" + suffix)
            sidecar.write_bytes(b"")
            self.shared_refusal(b"sidecar")
            sidecar.unlink()
        alias = self.root / "copy"
        os.link(self.path, alias)
        self.shared_refusal(b"unexpected recovery file")
        self.path.unlink()
        self.path.symlink_to(alias)
        self.shared_refusal(b"cannot open recovery file")
        self.path.unlink()
        alias.rename(self.path)
        self.path.write_bytes(self.before[:-1] + bytes([self.before[-1] ^ 1]))
        self.shared_refusal(b"noncanonical")

    def test_shared_sees_growth_before_lock(self):
        changes = [("insert", -(1 << 63), (1 << 63)-1, "雪\n" * 3000)]
        with crash.child(self.root, "shared") as reader:
            crash.step(reader, "ready")
            complete(self.root, "commit", edit(2, changes))
            expected = self.shared_rows(reference(START, changes))
            for _ in range(2):
                crash.resume(reader)
                crash.step(reader, expected)
            crash.resume(reader)
            self.assertEqual(reader.wait(timeout=10), 0)

    def test_same_size_rank_race(self):
        for mode in rank_race.MODES:
            with self.subTest(mode=mode):
                folder = crash.fork(self.root, mode)
                checked = 0
                for snapshot, rows in rank_race.snapshots(folder, mode):
                    compare(snapshot, rows)
                    path = snapshot / "transfer.db"
                    output = subprocess.check_output([crash.READER, path, CUTOFF, "50", "0"],
                                                     timeout=10)
                    rank, key = max((rank, key) for key, rank, _ in rows if rank <= 50)
                    actual = json.loads(output)
                    self.assertEqual(actual, [key, rank])
                    self.assertEqual(list(map(type, actual)), [int, int])
                    checked += 1
                self.assertEqual(checked, 6)

    def test_retry_after_sqlite_recovery(self):
        old = rank_race.race(self.root, "edit")
        direct = edit(3, rank_race.EDITS)
        request = restart(direct, sequence.stop(self.root, "commit", direct, "synced"))
        clean_commit = self.path.read_bytes()
        for intervening in (False, True):
            with self.subTest(intervening=intervening):
                folder = crash.fork(self.root, str(intervening))
                path = folder / "transfer.db"
                # The first read recovers the hot journal. Keep its shared
                # lock until rollback, even though the SELECT has finished.
                with path.open("rb", buffering=0) as probe, closing(sqlite3.connect(path, timeout=0)) as db:
                    db.execute("BEGIN")
                    self.assertEqual(db.execute(CUTOFF, (50, 0)).fetchall(), [(-1, 40)])
                    self.assertEqual(probe.read(), old)
                    busy = execute(folder, "retry", request)
                    self.assertEqual(busy.returncode, 1)
                    self.assertIn(b"database busy", busy.stderr)
                    self.assertFalse((folder / "transfer.db-journal").exists())
                    probe.seek(0)
                    self.assertEqual(probe.read(), old)
                    db.rollback()
                    if intervening:
                        # Same counter as a successful retry, different rank.
                        changes = [("update", 2, 46, "Atlas")]
                        apply(db, changes)
                        db.commit()
                        probe.seek(0)
                        changed = probe.read()
                        self.assertEqual(changed[24:28], clean_commit[24:28])
                        self.assertNotEqual(changed, clean_commit)
                        stale = execute(folder, "retry", request)
                        self.assertEqual(stale.returncode, 1)
                        self.assertIn(b"unexpected clean image", stale.stderr)
                        expected = changed
                    else:
                        changes = rank_race.EDITS
                        self.assertEqual(complete(folder, "retry", request)[-1], "durable")
                        expected = clean_commit
                    self.assertEqual(db.execute(CUTOFF, (50, 0)).fetchall(), [(2, 46 if intervening else 45)])
                self.assertFalse((folder / "transfer.db-journal").exists())
                self.assertEqual(path.read_bytes(), expected)
                compare(folder, reference(START, rank_race.NATIVE + changes))

    def test_retry_resize_after_sqlite_recovery(self):
        small, large = sql_crash.reference(*sql_crash.index_resize(False))
        for name, before, after, change in (
                ("split", small, large, ("insert", *large[-1])),
                ("collapse", large, small, ("delete", large[-1][0]))):
            for interrupted in (False, True):
                with self.subTest(name=name, interrupted=interrupted):
                    folder = self.root / f"{name}-{interrupted}"
                    folder.mkdir()
                    self.retry_resize(folder, before, after, change, interrupted)

    def retry_resize(self, folder, before, after, change, interrupted):
        complete(folder, "commit", encode([], [("insert", *row) for row in before]))
        path = folder / "transfer.db"
        inode = path.stat().st_ino
        original = compare(folder, before)
        direct = edit(2, [change])
        control = crash.fork(folder, "control")
        complete(control, "commit", direct)
        committed = compare(control, after)
        receipt = sequence.stop(folder, "commit", direct, "synced")
        request = restart(direct, receipt)
        self.assertEqual(path.read_bytes(), committed)

        if interrupted:
            # The root has reverted, but the file still has its post-commit length.
            sequence.stop(folder, "recover", request, "undo-3")
            partial = path.read_bytes()
            self.assertEqual(partial[8192:12288], original[8192:12288])
            self.assertEqual(len(partial), len(committed))
            self.assertNotEqual(len(partial), len(original))

        def check(db, rows, image):
            # The first read must hit the entry promoted to the root on split.
            page = db.execute(KEYS + " LIMIT 5 OFFSET 90").fetchall()
            self.assertEqual(page, cursor_resize.keys(rows)[90:95])
            split = len(rows) == 186
            self.assertEqual(db.execute("PRAGMA page_count").fetchone(), (7 if split else 5,))
            self.assertEqual(image[8192], 2 if split else 10)
            winner = (rows[-1][0], 186, rows[-1][1]) if split else (rows[0][0], 185, None)
            self.assertEqual(db.execute(cursor_resize.WINNER, (0,)).fetchall(), [winner])
            probe.seek(0)
            self.assertEqual(probe.read(), image)
            self.assertFalse((folder / "transfer.db-journal").exists())

        with path.open("rb", buffering=0) as probe, closing(sqlite3.connect(path, timeout=0)) as db:
            db.execute("BEGIN")
            check(db, before, original)
            busy = execute(folder, "retry", request)
            self.assertEqual(busy.returncode, 1)
            self.assertIn(b"database busy", busy.stderr)
            check(db, before, original)
            db.rollback()
            prior = db.execute("PRAGMA data_version").fetchone()
            self.assertEqual(complete(folder, "retry", request)[-1], "durable")
            check(db, after, committed)
            self.assertNotEqual(db.execute("PRAGMA data_version").fetchone(), prior)
            self.assertEqual(complete(folder, "retry", request), ["recover-locked", "already-committed"])
            check(db, after, committed)
        self.assertEqual(path.stat().st_ino, inode)
        self.assertEqual(compare(folder, after), committed)

    def test_indexed_update_contention(self):
        folder = self.root / "sqlite"
        folder.mkdir()
        self.assertEqual(cursor_resize.indexed_update(folder)[-1], [(3, 1), (3, 3), (9, 2)])

    def test_update_rechecks_under_lock(self):
        self.path.unlink()
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER);
                              CREATE INDEX queue ON tasks(priority);
                              INSERT INTO tasks VALUES(1,7),(2,9);""")
        sql = "UPDATE tasks SET priority=5 WHERE id=1"
        for explicit in (False, True):
            version = int.from_bytes(self.path.read_bytes()[24:28], "big")
            args = ["update", str(version), sql] if explicit else ["update", sql]
            with crash.child(self.root, "commit", *args) as writer:
                crash.step(writer, "ready")
                with closing(sqlite3.connect(self.path, timeout=0)) as db:
                    db.execute("UPDATE tasks SET priority=priority+1 WHERE id=2")
                    db.commit()
                changed = self.path.read_bytes()
                crash.resume(writer)
                self.assertEqual(writer.wait(timeout=10), 1)
                self.assertIn(b"change counter", writer.stderr.read())
                self.assertEqual(self.path.read_bytes(), changed)
                self.assertFalse(self.log.exists())
        self.reject(["update", str(version), sql], b"change counter")
        for name in ("replace", "link", "-journal", "-shm", "-wal"):
            with self.subTest(name=name), crash.child(self.root, "commit", "update", sql) as writer:
                crash.step(writer, "ready")
                other = self.root / ("transfer.db" + name)
                if name == "replace":
                    self.path.rename(other)
                    self.path.write_bytes(changed)
                elif name == "link":
                    os.link(self.path, other)
                else:
                    other.symlink_to("missing")
                crash.resume(writer)
                self.assertEqual(writer.wait(timeout=10), 1)
                self.assertIn(b"sidecar" if name.startswith("-") else b"identity", writer.stderr.read())
                self.assertEqual(self.path.read_bytes(), changed)
                other.unlink()
        fresh = ["update", str(version + 1), sql]
        self.assertEqual(complete(self.root, "commit", fresh)[-1], "durable")
        self.reject(fresh, b"change counter")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT priority FROM tasks INDEXED BY queue ORDER BY priority").fetchall(),
                             [(5,), (11,)])
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])

    def test_sqlite_commits_while_writer_waits(self):
        with crash.child(self.root, "commit", *self.args) as writer:
            crash.step(writer, "ready")
            with closing(sqlite3.connect(self.path, timeout=0)) as peer:
                peer.execute("DELETE FROM items WHERE id = 2")
                peer.commit()
            changed = self.path.read_bytes()
            crash.resume(writer)
            self.assertEqual(writer.wait(timeout=10), 1)
            self.assertIn(b"starting image changed", writer.stderr.read())
        self.assertEqual(self.path.read_bytes(), changed)
        self.assertFalse(self.log.exists())
        compare(self.root, reference(START, [("delete", 2)]))

    def test_sidecar_appears_before_lock(self):
        for suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(suffix=suffix), crash.child(self.root, "commit", *self.args) as writer:
                crash.step(writer, "ready")
                sidecar = self.root / ("transfer.db" + suffix)
                sidecar.write_bytes(b"other process")
                crash.resume(writer)
                self.assertEqual(writer.wait(timeout=10), 1)
                self.assertIn(b"sidecar", writer.stderr.read())
                self.assertEqual(sidecar.read_bytes(), b"other process")
                sidecar.unlink()
                self.assertEqual(self.path.read_bytes(), self.before)

    def test_reject_aliases_and_damaged_images(self):
        alternate = self.root / "alias"
        os.link(self.path, alternate)
        self.reject(self.args, b"unexpected recovery file")
        self.path.unlink()
        self.path.symlink_to(alternate)
        self.reject(self.args, b"cannot open recovery file")
        self.path.unlink()
        alternate.rename(self.path)
        for index in (18, 56, 4095, 8191, -1):
            damaged = bytearray(self.before)
            damaged[index] ^= 1
            self.path.write_bytes(damaged)
            self.reject(self.args, b"starting image changed")

    def test_version_boundaries(self):
        for version in (0, -1, 2**32, 2**32 - 1):
            self.reject(existing(version, START, self.edits), b"change counter")
        before = bytearray(self.before)
        before[24:28] = before[92:96] = (2**32 - 2).to_bytes(4, "big")
        self.path.write_bytes(before)
        complete(self.root, "commit", existing(2**32 - 2, START, self.edits))
        after = compare(self.root, reference(START, self.edits))
        self.assertEqual(after[24:28], b"\xff" * 4)
        self.assertEqual(after[24:28], after[92:96])

    def test_read_rows_from_locked_image(self):
        changes = [("insert", -(1 << 63), (1 << 63) - 1, "雪" * 5000),
                   ("delete", 2), ("update", 1, 3, "--")]
        rows = reference(START, changes)
        direct = ["edit", "2", *[str(v) for edit in changes for v in edit]]
        known = crash.fork(self.root, "known")
        complete(known, "commit", existing(2, START, changes))
        complete(self.root, "rollback", direct)
        self.assertEqual(self.path.read_bytes(), self.before)
        complete(self.root, "commit", direct)
        self.assertEqual(compare(self.root, rows), compare(known, rows))
        self.reject(["edit", "2", "delete", "1"], b"stale")
        self.reject(["edit", "3", "insert", "7", "3", "duplicate"], b"UNIQUE")
        complete(self.root, "commit", ["edit", "3", "delete", str(-(1 << 63))])
        compare(self.root, reference(rows, [("delete", -(1 << 63))]))

    def test_memory_reader_does_not_release_process_lock(self):
        with crash.child(self.root, "commit", "edit", "2", "delete", "1") as writer:
            crash.step(writer, "ready")
            crash.resume(writer)
            crash.step(writer, "locked")
            with closing(sqlite3.connect(self.path, timeout=0)) as peer:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    peer.execute(TABLE).fetchall()
            crash.kill(writer)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_reject_noncanonical_image_and_wrong_index(self):
        for offset in (4095, 8192, -1):
            with self.subTest(offset=offset):
                changed = bytearray(self.before)
                changed[offset] ^= 1
                self.path.write_bytes(changed)
                self.reject(["edit", "2", "delete", "1"], b"noncanonical")
