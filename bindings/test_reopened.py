"""Observe real commits and restarts through the read-only C ABI."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import batches
import crash
import fixture
import rattlesql
import sequence
import upgrade_cases

# Read the table, one overflowing value and the covering index.
QUERIES = [
    (batches.TABLE, ()),
    ("SELECT value FROM items WHERE id=?", (-(2**63),)),
    ("SELECT rank,id FROM items INDEXED BY by_rank WHERE rank BETWEEN ? AND ? ORDER BY rank", (0, 2**63-1)),
]
EDITS = [("insert", -(2**63), 2**63-1, "雪" * 5000), ("delete", 2), ("update", 1, 9, "Io")]


class Recovery(unittest.TestCase):
    def refuse_sidecar(self, path, sql):
        log = path.with_name(path.name + "-journal")
        if not log.exists():
            log = path.with_name(path.name + "-wal")
        before = path.read_bytes(), log.read_bytes()
        seen = []
        with self.assertRaisesRegex(rattlesql.OperationalError, "journal or WAL") as error:
            rattlesql.visit(path, sql, seen.append, on_columns=seen.append)
        self.assertEqual(error.exception.code, "RSQL_OPEN")
        with self.assertRaisesRegex(rattlesql.OperationalError, "journal or WAL"):
            rattlesql.query(path, sql)
        self.assertEqual(seen, [])
        with self.assertRaisesRegex(rattlesql.OperationalError, "journal or WAL"):
            rattlesql.connect(path)
        self.assertEqual((path.read_bytes(), log.read_bytes()), before)

    def test_driver_retry(self):
        visits = []

        def probe(path, stage, refusal):
            visits.append((path, stage))
            if stage in ("hot", "blocked", "wal", "truncated", "regrown", "pinned", "idle"):
                self.assertEqual(refusal, "hot")
            elif stage == "closed":
                self.assertEqual(refusal, "wal-header")
            else:
                self.assertIsNone(refusal)
            for sql in (upgrade_cases.ARTIST, upgrade_cases.ALBUM):
                if refusal:
                    self.refuse_paths([path], sql, refusal)
                else:
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                        self.compare_query(path, sql, db, ())

        with TemporaryDirectory() as tmp:
            music = Path(tmp) / "music.db"
            upgrade_cases.small_catalogue(music)
            before = music.read_bytes()
            seed = Path(tmp) / "seed"
            upgrade_cases.prepare_music(seed, music)
            upgrade_cases.driver_retry(seed, probe)
            self.assertEqual(len({p for p, _ in visits}), 1)
            self.assertEqual([s for _, s in visits], [
                "hot", "recovered", "blocked", "retry", "rollback", "restored",
                "wal", "truncated", "regrown", "closed", "pinned", "idle", "converted",
            ])
            self.assertEqual(music.read_bytes(), before)

    def test_catalogue_recovery(self):
        # Use the same two-page edit as the pinned SDK run without downloading Chinook.
        with TemporaryDirectory() as tmp:
            music = Path(tmp) / "music.db"
            upgrade_cases.small_catalogue(music)
            before = music.read_bytes()
            seed = Path(tmp) / "seed"
            upgrade_cases.prepare_music(seed, music)
            with upgrade_cases.recovered_music(seed, self.refuse_paths) as paths:
                self.assertEqual(len(paths), 3)
                for path in paths:
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                        for sql in (upgrade_cases.ARTIST, upgrade_cases.ALBUM):
                            self.compare_query(path, sql, db, ())
            with upgrade_cases.wal_music(music, self.refuse_paths) as paths:
                self.assertEqual(len(paths), 11)
                for i, path in enumerate(paths):
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                        expected = upgrade_cases.EDITED if i else ("AC/DC", "For Those About To Rock We Salute You")
                        if path.name == "restart-second.db":
                            expected = upgrade_cases.SECOND
                        elif path.name in ("restart-replacement.db", "restart-trimmed.db"):
                            expected = upgrade_cases.REPLACEMENT
                        self.assertEqual(upgrade_cases.titles(db), expected)
                        for sql in (upgrade_cases.ARTIST, upgrade_cases.ALBUM):
                            self.compare_query(path, sql, db, ())
            self.assertEqual(music.read_bytes(), before)

    def refuse_paths(self, paths, sql, reason="hot"):
        for path in paths:
            if reason == "hot":
                self.refuse_sidecar(path, sql)
                continue
            self.assertEqual(reason, "wal-header")
            for visit, source in ((rattlesql.visit, path), (rattlesql.visit_image, path.read_bytes())):
                seen = []
                with self.assertRaisesRegex(rattlesql.OperationalError, "rollback journal mode") as error:
                    visit(source, sql, seen.append, on_columns=seen.append)
                self.assertEqual(error.exception.code, "RSQL_OPEN")
                self.assertEqual(seen, [])

    def test_upgrade_transfers(self):
        def read(paths, sql):
            for path in paths:
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                    self.compare_query(path, sql, db, ())

        with TemporaryDirectory() as temp:
            seed = Path(temp) / "seed"
            upgrade_cases.prepare(seed)
            upgrade_cases.exercise(seed, self.refuse_paths, read)

    def test_transfer(self):
        for cut in crash.CUTS:
            with self.subTest(cut=cut), TemporaryDirectory() as temp:
                folder = Path(temp)
                path = folder / "transfer.db"
                crash.stop_at(folder, cut)
                if (folder / "transfer.db-journal").exists():
                    self.refuse_sidecar(path, crash.SQL)
                peer = crash.fork(folder, "sqlite")
                expected = crash.sqlite(peer / "transfer.db")
                crash.recover(folder)
                self.assertEqual(path.read_bytes(), (peer / "transfer.db").read_bytes())
                self.assertEqual(crash.balances(rattlesql.query(path, crash.SQL)), expected)
                self.assertEqual(crash.balances(rattlesql.query_image(path.read_bytes(), crash.SQL)), expected)
                self.assertEqual(expected, crash.NEW if cut in ("commit", "durable") else crash.OLD)

    def check_queries(self, path, reference):
        for sql, params in QUERIES:
            self.compare_query(path, sql, reference, params)

    def test_pending_writer(self):
        with TemporaryDirectory() as temp:
            fixture.pending_snapshot(Path(temp), self.compare_query, self.refuse_sidecar)

    def test_cursor_snapshots(self):
        def compare_batch(path, db, cases):
            for sql, params in cases:
                self.compare_query(path, sql, db, params)

        with TemporaryDirectory() as temp:
            fixture.cursor_snapshots(Path(temp), compare_batch)

    def test_rank_race(self):
        with TemporaryDirectory() as temp:
            fixture.rank_snapshots(Path(temp), self.compare_query, self.refuse_sidecar)

    def test_mixed_winners(self):
        with TemporaryDirectory() as temp:
            fixture.mixed_snapshots(Path(temp), self.compare_query)

    def test_shared_priority_split(self):
        with TemporaryDirectory() as temp:
            fixture.recovered_queue(Path(temp), self.compare_query, self.refuse_sidecar)

    def compare_query(self, path, sql, reference, params):
        before = path.read_bytes()
        oracle = reference.execute(sql, params)
        expected = oracle.fetchall()
        for connect, source in ((rattlesql.connect, path), (rattlesql.connect_image, before)):
            with closing(connect(source)) as db:
                cursor = db.execute(sql, params)
                self.assertEqual(cursor.description, oracle.description)
                rows = cursor.fetchall()
                self.assertEqual(rows, expected)
                self.assertEqual([tuple(map(type, row)) for row in rows],
                                 [tuple(map(type, row)) for row in expected])
        self.assertEqual(before, path.read_bytes())

    def test_indexed_transaction(self):
        for action in ("commit", "rollback", "write-3", "synced", "double", "lost-reply"):
            with self.subTest(action=action), TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as db:
                folder = Path(temp)
                path = folder / "transfer.db"
                batches.initialize(db, batches.START)
                batches.complete(folder, "commit", batches.encode([], [("insert", *r) for r in batches.START]))
                self.check_queries(path, db)
                args = batches.edit(2, EDITS)
                batches.apply(db, EDITS)
                if action in ("commit", "rollback"):
                    batches.complete(folder, action, args)
                else:
                    cut = {"double": "synced", "lost-reply": "commit"}.get(action, action)
                    request = batches.restart(args, sequence.stop(folder, "commit", args, cut))
                    if action == "double":
                        sequence.stop(folder, "recover", request, "undo-1")
                    if action != "lost-reply":
                        self.refuse_sidecar(path, batches.TABLE)
                    batches.complete(folder, "recover", request)
                if action in ("commit", "lost-reply"):
                    db.commit()
                else:
                    db.rollback()
                self.check_queries(path, db)


if __name__ == "__main__":
    unittest.main()
