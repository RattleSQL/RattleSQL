"""Reproduce the same interrupted transfers for each installed SDK combination."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import sys
import shutil
from tempfile import TemporaryDirectory

import crash
import reverse
import wal_capture


DRAFT = {"draft", "records"}
CLEAN = {"ready", "locked", "commit", "durable"}
COMMITTED = {"commit", "durable"}
NATIVE = {"flushed-debit": crash.HALF, "flushed-credit": crash.NEW, "undo-3": (70, 70)}


def prepare(root):
    root.mkdir()
    # Match all 12 stops in the public demo and the separate SQLite rollback.
    raw_results = dict.fromkeys(crash.CUTS, crash.OLD)
    raw_results.update(debit=crash.HALF, credit=crash.NEW, synced=crash.NEW,
                       commit=crash.NEW, durable=crash.NEW)
    for cut, raw in (raw_results | NATIVE).items():
        folder = root / cut
        folder.mkdir()
        if cut == "undo-3":
            reverse.stop(folder, "flushed-credit")
            reverse.interrupt_rollback(folder)
        elif cut in reverse.STAGES:
            reverse.stop(folder, cut)
        else:
            crash.stop_at(folder, cut)
        journal = folder / "transfer.db-journal"
        crash.require(journal.exists() == (cut not in CLEAN), (cut, "unexpected journal"))
        # Only SQLite sees this isolated negative control. A structurally
        # valid file can contain 60, 100 or 140 credits before rollback.
        with TemporaryDirectory() as tmp:
            detached = Path(tmp) / "control.db"
            shutil.copyfile(folder / "transfer.db", detached)
            crash.require(crash.sqlite(detached) == raw, (cut, "wrong crash point"))
    return reverse.library().sqlite3_libversion().decode()


def images(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def exercise(seed, refuse, read):
    """Run path-only refusals, recover through SQLite, then allow byte images."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "transfers"
        shutil.copytree(seed, root)
        paths = sorted(root.glob("*/transfer.db"))
        guarded = [p for p in paths if p.with_name("transfer.db-journal").exists()]
        crash.require(len(paths) == 15 and len(guarded) == 11, "incomplete transfer fixtures")
        before = images(root)
        refuse(guarded, crash.SQL)
        crash.require(images(root) == before, "driver touched a database or journal during refusal")
        snapshots = []
        drafts = []
        for path in paths:
            cut = path.parent.name
            wanted = crash.NEW if cut in COMMITTED else crash.OLD
            crash.require(crash.sqlite(path) == wanted, (path, "wrong balances after recovery"))
            journal = path.with_name("transfer.db-journal")
            if cut in DRAFT:
                # SQLite ignores the zero header. The SDK must still guard this path.
                crash.require(journal.exists(), "expected SQLite to keep the draft journal")
                drafts.append(path)
                backup = path.with_name("backup.db")
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src, \
                        closing(sqlite3.connect(backup)) as dst:
                    src.backup(dst)
                crash.require(crash.sqlite(backup) == wanted, "wrong backup balances")
                snapshots.append(backup)
            else:
                crash.require(not journal.exists(), "SQLite left a hot journal")
                if cut in CLEAN:
                    crash.require(path.read_bytes() == before[path][1], "unexpected clean file change")
                snapshots.append(path)
        clean = images(root)
        refuse(drafts, crash.SQL)
        read(snapshots, crash.SQL)
        crash.require(images(root) == clean, "driver modified a recovered transfer")


ARTIST = "SELECT Name FROM Artist WHERE ArtistId=1"
ALBUM = "SELECT Title FROM Album WHERE AlbumId=1"
EDITED = ("AC/DC (live)", "Live session")


def music_worker():
    # The worker can only create a new file. It receives no writable source path.
    with reverse.transaction(Path("../music.db").read_bytes()) as (sql, flush):
        sql(b"UPDATE Artist SET Name='AC/DC (live)' WHERE ArtistId=1")
        sql(b"UPDATE Album SET Title='Live session' WHERE AlbumId=1")
        flush()
        reverse.checkpoint("flushed")
        sql(b"COMMIT")
        reverse.checkpoint("committed")


def small_catalogue(music):
    """Make a fresh two-row control for offline recovery and cross-version tests."""
    with music.open("xb"):
        pass
    with closing(sqlite3.connect(music)) as db:
        db.executescript("""CREATE TABLE Artist(ArtistId INTEGER PRIMARY KEY, Name TEXT);
            CREATE TABLE Album(AlbumId INTEGER PRIMARY KEY, Title TEXT);
            INSERT INTO Artist VALUES(1, 'AC/DC');
            INSERT INTO Album VALUES(1, 'For Those About To Rock We Salute You');""")


def titles(db):
    return tuple(db.execute(query).fetchone()[0] for query in (ARTIST, ALBUM))


ARTIST_EDIT = "UPDATE Artist SET Name=? WHERE ArtistId=1"
ALBUM_EDIT = "UPDATE Album SET Title=? WHERE AlbumId=1"
BLOCKED_MUSIC = crash.SQLITE_CHILD + """
db = sqlite3.connect('file:transfer.db?mode=rw', uri=True, timeout=0)
db.execute('BEGIN IMMEDIATE')
db.execute(sys.argv[1], [sys.argv[2]])
db.execute(sys.argv[3], [sys.argv[4]])
try:
    db.commit()
except sqlite3.OperationalError as error:
    if error.sqlite_errorcode != sqlite3.SQLITE_BUSY or not db.in_transaction:
        raise
    pause("pending")
raise RuntimeError("expected SIGKILL at blocked commit")
"""


def blocked_music(root):
    folder = root / "pending"
    folder.mkdir()
    path = folder / "transfer.db"
    shutil.copyfile(root / "music.db", path)
    block_commit(path)


def block_commit(path):
    folder = path.parent
    original = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0)) as reader:
        reader.execute("BEGIN")
        baseline = titles(reader)
        with crash.child(folder, "-c", BLOCKED_MUSIC, ARTIST_EDIT, EDITED[0],
                         ALBUM_EDIT, EDITED[1], writer=sys.executable) as worker:
            crash.step(worker, "pending")
            crash.kill(worker)
        crash.require(titles(reader) == baseline, "blocked edits escaped")
    crash.require((folder / "transfer.db-journal").read_bytes()[:8] == bytes(8), "expected cold journal")
    crash.require(path.read_bytes() == original, "blocked write changed catalogue")


def prepare_music(root, source):
    root.mkdir()
    shutil.copyfile(source, root / "music.db")
    blocked_music(root)
    for cut in ("flushed", "committed"):
        folder = root / cut
        folder.mkdir()
        with crash.child(folder, str(Path(__file__).resolve()), "--music-worker", writer=sys.executable) as worker:
            crash.step(worker, "flushed")
            if cut == "committed":
                crash.resume(worker)
                crash.step(worker, cut)
            crash.kill(worker)
        crash.require((folder / "transfer.db-journal").exists() == (cut == "flushed"), "wrong commit state")
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "control.db"
            shutil.copyfile(folder / "transfer.db", copy)
            with closing(sqlite3.connect(copy.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                crash.require(titles(db) == EDITED, "both edits must reach disk before the kill")


def edit_music(path, previous, target, *, rollback=False):
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        crash.require(titles(db) == previous, "unexpected catalogue before edit")
        db.execute("BEGIN IMMEDIATE")
        db.execute(ARTIST_EDIT, [target[0]])
        db.execute(ALBUM_EDIT, [target[1]])
        crash.require(titles(db) == target, "ineffective catalogue edit")
        if rollback:
            db.rollback()
        else:
            db.commit()
    crash.require(not path.with_name("transfer.db-journal").exists(), "edit left a journal")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        crash.require(titles(db) == (previous if rollback else target), "unexpected catalogue after edit")
        crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged catalogue")


# Follow Turso's test_checkpoint_truncate_reset_handling with two catalogue edits.
# Keep the SQLite locks in a worker while the SDK tests the path.
MODE_CHANGE = crash.SQLITE_CHILD + """
artist, album, first_name, first_title, next_name, next_title = sys.argv[1:]
db = sqlite3.connect('file:transfer.db?mode=rw', uri=True, timeout=0)
if db.execute("PRAGMA journal_mode=WAL").fetchone() != ("wal",):
    raise RuntimeError("cannot switch to WAL")
db.execute("PRAGMA wal_autocheckpoint=0")
for stage, name, title in (("wal", first_name, first_title), ("regrown", next_name, next_title)):
    db.execute("BEGIN IMMEDIATE")
    db.execute(artist, [name])
    db.execute(album, [title])
    db.commit()
    pause(stage)
    if stage == "wal":
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() != (0, 0, 0):
            raise RuntimeError("checkpoint blocked")
        pause("truncated")
db.close()
"""


# End the transaction separately from closing the connection. Both can block
# the change back to DELETE. Keep the converter open across all three attempts.
RETURN_TO_DELETE = crash.SQLITE_CHILD + """
artist, album, name, title = sys.argv[1:]
reader = sqlite3.connect('file:transfer.db?mode=ro', uri=True, timeout=0)
converter = sqlite3.connect('file:transfer.db?mode=rw', uri=True, timeout=0)
reader.execute("BEGIN")
def verify(db):
    if (db.execute(artist).fetchone()[0], db.execute(album).fetchone()[0]) != (name, title):
        raise RuntimeError("lost post-checkpoint commit")

verify(reader)
switch = "PRAGMA journal_mode=DELETE"
for stage in ("pinned", "idle"):
    try:
        converter.execute(switch).fetchone()
    except sqlite3.OperationalError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
            raise
    else:
        raise RuntimeError("mode switch succeeded with a reader attached")
    if converter.execute("PRAGMA journal_mode").fetchone() != ("wal",):
        raise RuntimeError("busy switch changed journal mode")
    if reader.in_transaction != (stage == "pinned"):
        raise RuntimeError("unexpected reader transaction")
    verify(reader)
    pause(stage)
    if stage == "pinned":
        reader.rollback()
reader.close()
if converter.execute(switch).fetchone() != ("delete",):
    raise RuntimeError("mode switch failed after reader closed")
verify(converter)
if converter.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
    raise RuntimeError("damaged catalogue after WAL")
converter.close()
"""


def transition_music(path, baseline, check):
    root = path.parent
    wal = root / "transfer.db-wal"
    with crash.child(root, "-c", MODE_CHANGE, ARTIST_EDIT, ALBUM_EDIT, *EDITED, *SECOND,
                     writer=sys.executable) as worker:
        for stage, bare, visible in (("wal", baseline, EDITED), ("truncated", EDITED, EDITED),
                                     ("regrown", EDITED, SECOND)):
            crash.step(worker, stage)
            size = wal.stat().st_size
            crash.require(size == 0 if stage == "truncated" else size > 32, f"unexpected WAL size at {stage}")
            # SQLite alone opens these detached controls. The bare file can be a commit behind.
            with TemporaryDirectory() as tmp:
                copy = Path(tmp) / "control.db"
                shutil.copyfile(path, copy)
                with closing(sqlite3.connect(copy.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
                    crash.require(titles(db) == bare, f"unexpected checkpoint at {stage}")
                shutil.copyfile(wal, Path(tmp) / "control.db-wal")
                with closing(sqlite3.connect(copy)) as db:
                    crash.require(titles(db) == visible, f"unexpected WAL result at {stage}")
            check(stage, "hot")
            crash.resume(worker)
        crash.require(worker.wait(timeout=10) == 0, worker.stderr.read())

    crash.require(set(root.iterdir()) == {path} and path.read_bytes()[18:20] == bytes([2, 2]),
                  "expected closed WAL database")
    check("closed", "wal-header")
    with crash.child(root, "-c", RETURN_TO_DELETE, ARTIST, ALBUM, *SECOND, writer=sys.executable) as worker:
        for stage in ("pinned", "idle"):
            crash.step(worker, stage)
            crash.require(wal.stat().st_size == 0, "reader unexpectedly appended frames")
            check(stage, "hot")
            crash.resume(worker)
        crash.require(worker.wait(timeout=10) == 0, worker.stderr.read())
    crash.require(set(root.iterdir()) == {path} and path.read_bytes()[18:20] == bytes([1, 1]),
                  "expected standalone rollback-mode database")
    check("converted")


def notes_retry(probe):
    """Keep a single driver alive through a hot journal, recovery and schema changes."""
    from batches import complete

    low, high, owner = -(1 << 63), (1 << 63) - 1, 1 << 62
    body = "雪" * 6000
    initial = f"""CREATE TABLE notes(id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, body TEXT NOT NULL);
        CREATE INDEX by_owner ON notes(owner_id);
        INSERT INTO notes VALUES({low},7,'first'),(1,{owner},'draft'),({high},7,'last');"""
    rows = [(low, 7, "first"), (1, owner, body), (high, 7, "last")]
    columns = [(0, "id", "INTEGER", 0, None, 1), (1, "owner_id", "INTEGER", 1, None, 0),
               (2, "body", "TEXT", 1, None, 0)]
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        complete(root, "commit", ["sql", initial, f"UPDATE notes SET body='{body}' WHERE id=1;"])
        seed = (root / "transfer.db").read_bytes()
        for cut in reverse.NOTE_STAGES:
            folder = root / cut
            folder.mkdir()
            reverse.stop(folder, cut, notes=seed)

        def check(folder, stage, migrated=False, hot=False, *, records=rows):
            path = folder / "transfer.db"
            before = images(folder)
            fields = columns + [(3, "label", "TEXT", 0, "'雪''s'", 0)] if migrated else columns
            values = [(*row, None if row[0] == 1 else "雪's") for row in records] if migrated else records
            # The released engine can read the original table but cannot
            # decode the new DEFAULT. Keep that refusal separate from OPEN.
            cases = [
                ("PRAGMA table_info(notes)", [], fields, False),
                ("PRAGMA table_xinfo(notes)", [], [(*field, 0) for field in fields], False),
                ("SELECT * FROM notes ORDER BY id", [], values, not migrated),
                ("SELECT id,body FROM notes WHERE owner_id=? ORDER BY id", [7],
                 [(low, "first"), (high, "last")], not migrated),
                ("SELECT id,label FROM notes ORDER BY id", [],
                 [(low, "雪's"), (1, None), (high, "雪's")] if migrated else None, False),
            ]
            if not hot:
                crash.require(list(before) == [path], "unexpected notes sidecar")
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged notes")
                    for sql, params, expected, _ in cases:
                        try:
                            actual = db.execute(sql, params).fetchall()
                        except sqlite3.OperationalError as error:
                            if expected is not None or str(error) != "no such column: label":
                                raise
                        else:
                            crash.require(actual == expected, (stage, sql, "unexpected SQLite rows"))
            probe(path, stage, hot, cases)
            crash.require(images(folder) == before, (stage, "notes or journal changed"))

        def recover(folder, original, hot_stage, clean_stage, *, dropping=False, records=rows):
            path = folder / "transfer.db"
            journal = folder / "transfer.db-journal"
            crash.require(journal.read_bytes()[:8] == bytes.fromhex("d9d505f920a163d7"), "expected hot journal")
            partial = path.read_bytes()
            crash.require(partial[4096:] != original[4096:], "no notes pages flushed")
            if dropping:
                # SQLite alone sees the isolated file without its journal.
                # The old schema interprets a missing field as its default.
                crash.require(partial[:4096] == original[:4096], "schema page already changed")
                control = root / "detached.db"
                control.write_bytes(partial)
                with closing(sqlite3.connect(control.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                    crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "bad drop control")
                    labels = db.execute("SELECT id,label FROM notes ORDER BY id").fetchall()
                    crash.require(labels == [(key, "雪's") for key in (low, 1, high)], "unexpected detached labels")
            check(folder, hot_stage, hot=True, migrated=dropping, records=records)
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
                crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged notes")
            crash.require(path.read_bytes() == original, "notes recovery changed original bytes")
            check(folder, clean_stage, migrated=dropping, records=records)

        folder = root / "flushed"
        path = folder / "transfer.db"
        inode = path.stat().st_ino
        recover(folder, seed, "notes-hot", "notes-recovered")
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(reverse.ADD_LABEL)
                db.execute("UPDATE notes SET label=NULL WHERE owner_id=?", (owner,))
        check(folder, "notes-added", migrated=True)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            db.execute("ALTER TABLE notes DROP COLUMN label")
        check(folder, "notes-dropped")
        crash.require(path.stat().st_ino == inode, "notes retry replaced the file")
        check(root / "committed", "notes-committed", migrated=True)

        # Compact a separate copy so the interrupted DROP rewrites a leaf
        # without also moving overflow pages or changing the freelist.
        compact = root / "compact.db"
        shutil.copyfile(root / "committed" / "transfer.db", compact)
        with closing(sqlite3.connect(compact, isolation_level=None)) as db:
            db.execute("UPDATE notes SET body='middle' WHERE id=1")
            db.execute("VACUUM")
            crash.require(db.execute("SELECT label FROM notes WHERE id=1").fetchone() == (None,),
                          "expected stored NULL before DROP")
        short = [rows[0], (1, owner, "middle"), rows[2]]
        original = compact.read_bytes()
        for cut in reverse.NOTE_STAGES:
            target = root / ("drop-" + cut)
            target.mkdir()
            reverse.stop(target, cut, notes=original, drop=True)
        recover(root / "drop-flushed", original, "notes-drop-hot", "notes-drop-recovered",
                dropping=True, records=short)
        check(root / "drop-committed", "notes-drop-committed", records=short)


def driver_retry(seed, probe):
    """Keep the reader alive while SQLite changes one disposable file in place."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "retry"
        shutil.copytree(seed / "flushed", root)
        path = root / "transfer.db"
        inode = path.stat().st_ino
        source = seed / "music.db"
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            baseline = titles(db)

        def check(stage, refusal=None):
            before = images(root)
            probe(path, stage, refusal)
            crash.require(images(root) == before, f"driver modified catalogue at {stage}")
            crash.require(path.stat().st_ino == inode, "catalogue replaced")

        check("hot", "hot")
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
            crash.require(titles(db) == baseline, "uncommitted catalogue escaped")
        crash.require(path.read_bytes() == source.read_bytes(), "rollback did not restore original bytes")
        check("recovered")
        block_commit(path)
        check("blocked", "hot")
        edit_music(path, baseline, EDITED)
        check("retry")
        edit_music(path, EDITED, baseline, rollback=True)
        check("rollback")
        edit_music(path, EDITED, baseline)
        check("restored")
        transition_music(path, baseline, check)


@contextmanager
def recovered_music(seed, refuse):
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "catalogue"
        shutil.copytree(seed, root)
        original = root / "music.db"
        hot = root / "flushed/transfer.db"
        committed = root / "committed/transfer.db"
        retried = root / "pending/transfer.db"
        before = images(root)
        refuse([hot, retried], ARTIST)
        crash.require(images(root) == before, "driver modified interrupted catalogue")
        with closing(sqlite3.connect(original.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            baseline = titles(db)
        crash.require(all(a != b for a, b in zip(baseline, EDITED)), "ineffective edits")
        for path, expected in ((hot, baseline), (committed, EDITED)):
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
                crash.require(titles(db) == expected, "unexpected album after recovery")
                crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged catalogue")
            crash.require(not path.with_name("transfer.db-journal").exists(), "catalogue journal survived")
        crash.require(hot.read_bytes() == original.read_bytes(), "catalogue rollback drift")
        edit_music(retried, baseline, EDITED)
        clean = images(root)
        yield hot, committed, retried
        crash.require(images(root) == clean, "driver changed recovered catalogue")


def backup(reader, name):
    with closing(sqlite3.connect(name, isolation_level=None)) as dst:
        reader.backup(dst)
        crash.require(dst.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",), name)
        crash.require(dst.execute("PRAGMA integrity_check").fetchall() == [("ok",)], name)


SECOND = ("AC/DC (encore)", "Encore session")


REPLACEMENT = (EDITED[0], "Studio session")
WAL_CUTS = ("pinned", "spilled", "second", "released", "replacement")


RETRIED = (SECOND[0], "Retry session")


def expect_busy(peer, statement, code, params=()):
    try:
        peer.execute(statement, params)
    except sqlite3.OperationalError as exc:
        if sys.version_info >= (3, 11):
            crash.require(exc.sqlite_errorcode == code, (statement, exc.sqlite_errorname))
        else:
            crash.require(str(exc) == "database is locked", (statement, exc))
    else:
        raise AssertionError(f"unexpected write access: {statement}")


def retry_worker(interrupt):
    """Run only inside a private fixture created by retry_run."""
    uri = (Path.cwd() / "wal/live.db").as_uri() + "?mode=rw"
    update = "UPDATE Album SET Title=? WHERE AlbumId=1 AND Title=?"
    stale, rolled, committed = Path("stale.db"), Path("rolled.db"), Path("committed.db")
    with closing(sqlite3.connect(uri, uri=True, timeout=0, isolation_level=None)) as peer:
        if interrupt:
            peer.execute("PRAGMA cache_size=3")
        expect_busy(peer, "BEGIN IMMEDIATE", 5)  # SQLITE_BUSY
        crash.require(not peer.in_transaction, "busy BEGIN opened a transaction")
        peer.execute("BEGIN")
        initial = titles(peer)
        crash.require(initial == EDITED, "uncommitted edit leaked")
        stale_params = (RETRIED[1], initial[1])
        reverse.checkpoint("stale-read")
        expect_busy(peer, update, 517, stale_params)  # SQLITE_BUSY_SNAPSHOT
        crash.require(peer.in_transaction and titles(peer) == EDITED, "lost stale view")
        backup(peer, stale)
        peer.execute("ROLLBACK")
        # A fresh transaction removes the lock error, but the app's cached title is stale.
        peer.execute("BEGIN IMMEDIATE")
        crash.require(peer.execute(update, stale_params).rowcount == 0, "stale edit overwrote a new title")
        crash.require(titles(peer) == SECOND, "rejected edit changed the album")
        peer.execute("COMMIT")
        for finish, target in (("ROLLBACK", rolled), ("COMMIT", committed)):
            peer.execute("BEGIN IMMEDIATE")
            fresh = titles(peer)
            crash.require(fresh == SECOND, "retry did not see the latest commit")
            changed = peer.execute(update, (RETRIED[1], fresh[1])).rowcount
            crash.require(changed == 1 and titles(peer) == RETRIED, "retry failed")
            if interrupt and finish == "COMMIT":
                size = peer.execute("PRAGMA page_size").fetchone()[0]
                peer.execute("INSERT INTO pressure VALUES(zeroblob(?))", (size * 24,))
                crash.require(peer.in_transaction, "unexpected retry commit")
                reverse.checkpoint("before")
            peer.execute(finish)
            if interrupt and finish == "COMMIT":
                reverse.checkpoint("after")
                raise AssertionError("expected retry writer to die")
            expected = SECOND if finish == "ROLLBACK" else RETRIED
            crash.require(titles(peer) == expected, finish)
            backup(peer, target)


TAKEOVER = {"before": (SECOND[0], "Encore remaster"), "after": (SECOND[0], "Retry remaster")}


REUSED = {cut: (artist, title + " II") for cut, (artist, title) in TAKEOVER.items()}
FOLLOWUP = {cut: (artist, title + " III") for cut, (artist, title) in TAKEOVER.items()}


def reuse_views(cut, distinct):
    if distinct:
        return ("AC/DC (studio)", TAKEOVER[cut][1]), ("AC/DC (studio)", FOLLOWUP[cut][1])
    return REUSED[cut], FOLLOWUP[cut]


def check_retry(db, cut, takeover=False, view=None):
    expected = TAKEOVER[cut] if takeover else (SECOND if cut == "before" else RETRIED)
    if view is not None:
        expected = view
    crash.require(titles(db) == expected, f"wrong retry view at {cut}")
    # Each writer inserts one large BLOB. The retry title and its BLOB commit together.
    count = 2 if cut == "after" else 1
    size = db.execute("PRAGMA page_size").fetchone()[0]
    blobs = db.execute("SELECT length(body) FROM pressure").fetchall()
    crash.require(blobs == [(24 * size,)] * count, f"partial retry at {cut}")


def replace_title(db, cut):
    # The peer died while the first process still held a read transaction.
    db.execute("BEGIN IMMEDIATE")
    check_retry(db, cut)
    update = "UPDATE Album SET Title=? WHERE AlbumId=1 AND Title=?"
    stale = RETRIED if cut == "before" else SECOND
    title = TAKEOVER[cut][1]
    crash.require(db.execute(update, (title, stale[1])).rowcount == 0, "accepted the wrong predecessor")
    current = titles(db)[1]
    crash.require(db.execute(update, (title, current)).rowcount == 1, "lost the surviving album")
    db.execute("COMMIT")
    check_retry(db, cut, takeover=True)
    busy, frames, copied = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    crash.require(busy == 1 and frames > 0 and copied == 0, (busy, frames, copied))


def release_and_reuse(writer, reader, distinct):
    current = titles(writer)
    crash.require(current in TAKEOVER.values(), "expected a takeover before reuse")
    cut = next(key for key, pair in TAKEOVER.items() if current == pair)
    busy, total, copied = writer.execute("PRAGMA wal_checkpoint(RESTART)").fetchone()
    crash.require(busy == 1 and total > 0 and copied == 0, "expected a blocked restart")
    reader.execute("ROLLBACK")
    result = writer.execute("PRAGMA wal_checkpoint(RESTART)").fetchone()
    crash.require(result == (0, total, total), result)
    check_retry(reader, cut, takeover=True)
    backup(reader, "checkpoint.db")
    reverse.checkpoint("backfilled")
    first, second = reuse_views(cut, distinct)
    if distinct:
        changed = writer.execute("UPDATE Artist SET Name=? WHERE ArtistId=1 AND Name=?",
                                 (first[0], TAKEOVER[cut][0])).rowcount
    else:
        changed = writer.execute("UPDATE Album SET Title=? WHERE AlbumId=1 AND Title=?",
                                 (first[1], TAKEOVER[cut][1])).rowcount
    crash.require(changed == 1, "missed post-checkpoint edit")
    check_retry(reader, cut, view=first)
    backup(reader, "reused.db")
    reverse.checkpoint("reused")

    # Hold the first commit open while the album changes.
    reader.execute("BEGIN")
    check_retry(reader, cut, view=first)
    changed = writer.execute("UPDATE Album SET Title=? WHERE AlbumId=1 AND Title=?",
                             (second[1], first[1])).rowcount
    crash.require(changed == 1, "missed second edit")
    check_retry(reader, cut, view=first)
    backup(reader, "pinned-again.db")
    with closing(sqlite3.connect("file:wal/live.db?mode=ro", uri=True, timeout=0)) as fresh:
        check_retry(fresh, cut, view=second)
        backup(fresh, "latest-again.db")
    reverse.checkpoint("twice")

    # A superseded page is skipped even when the first frame is checkpointed.
    passive = "PRAGMA wal_checkpoint(PASSIVE)"
    result = writer.execute(passive).fetchone()
    crash.require(result == (0, 2, 1), result)
    check_retry(reader, cut, view=first)
    check_retry(writer, cut, view=second)
    backup(reader, "held.db")
    reverse.checkpoint("partial")
    reader.execute("ROLLBACK")
    result = writer.execute(passive).fetchone()
    crash.require(result == (0, 2, 2), result)
    check_retry(reader, cut, view=second)
    backup(reader, "released.db")
    reverse.checkpoint("full")


def observe_passive(writer, path, log, base, stop, distinct):
    """Compare both files at acknowledged stops before killing the worker."""
    wal = log.read_bytes()
    width = 24 + int.from_bytes(wal[8:12], "big")
    crash.require((wal[32:36] != wal[32+width:36+width]) == distinct, "unexpected page placement")
    first = wal_capture.replay(base, wal[:32+width])
    partial = first if distinct else base
    latest = wal_capture.replay(base, wal)
    crash.require(path.read_bytes() == base and base != first and first != latest and base != latest, "unexpected starting image")
    for phase, image in (("partial", partial), ("full", latest)):
        crash.resume(writer)
        crash.step(writer, phase)
        crash.require(log.read_bytes() == wal, "PASSIVE modified the WAL")
        crash.require(path.read_bytes() == image, f"wrong database bytes at {phase}")
        crash.require(wal_capture.replay(image, wal) == latest, f"wrong replay at {phase}")
        if phase == stop:
            return image
    raise AssertionError(stop)


def reuse_control(root, cut, base, old, wal, replay, refuse, first_log, first_view):
    width = 24 + int.from_bytes(wal[8:12], "big")
    crash.require(len(wal) == len(old) and wal[16:24] != old[16:24], "expected WAL reuse")
    end = 32
    crash.require((len(wal) - 32) % width == 0, "incomplete WAL slot")
    while end < len(wal) and wal[end+8:end+16] == wal[16:24]:
        end += width
    crash.require(32 < end < len(wal) and wal[end:] == old[end:], "missing old tail")
    commits = [i + width for i in range(32, end, width) if any(wal[i+4:i+8])]
    previous = base
    if first_log is None:
        crash.require(commits == [end], "expected one new commit")
    else:
        crash.require(len(commits) == 2 and commits[-1] == end, "expected two new commits")
        boundary = commits[0]
        crash.require(first_log == wal[:boundary] + old[boundary:], "first commit or stale tail changed")
        previous = wal_capture.replay(base, first_log)
        crash.require(previous != base and previous == wal_capture.replay(base, wal[:boundary]), "bad first commit")
    crash.require(replay != previous and wal_capture.replay(base, wal[:end]) == replay, "tail affected replay")
    # Discard the stale tail and one byte of the new commit in a SQLite-only control pair.
    restart_copy(root, cut, base, wal[:end-1], previous, first_view if first_log is not None else None,
                 refuse, "short")
    return (end - 32) // width, (len(wal) - end) // width


def restart_copy(root, cut, base, log, expected, view, refuse, name):
    """Recover a private pair without carrying over the live WAL index."""
    crash.require(wal_capture.replay(base, log) == expected, f"wrong replay for {name}")
    folder = root / f"control-{name}"
    folder.mkdir()
    control = folder / "copy.db"
    control.write_bytes(base)
    (folder / "copy.db-wal").write_bytes(log)
    before = images(folder)
    refuse([control], ARTIST)
    crash.require(images(folder) == before, f"driver changed {name}")
    with closing(sqlite3.connect(control.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        check_retry(db, cut, takeover=True, view=view)
        backup(db, root / f"{name}.db")
        crash.require(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0), "busy control")
    crash.require(control.read_bytes() == expected, f"SQLite checkpoint differs for {name}")


def partial_controls(root, cut, base, wal, previous, latest, first, second, refuse):
    # Stop at the active frame boundary, before the stale tail of the reused log.
    width = 24 + int.from_bytes(wal[8:12], "big")
    end = 32 + 2 * width
    damaged = bytearray(wal)
    damaged[end - 1] ^= 1
    for name, log, image, view in (
        ("torn", wal[:end-1], previous, first),
        ("exact", wal[:end], latest, second),
        ("damaged", bytes(damaged), previous, first),
    ):
        restart_copy(root, cut, base, log, image, view, refuse, name)


def retry_run(root, source, refuse, cut, *, takeover=False, reuse=0, report=None, passive=None, distinct=False):
    crash.require(not distinct or passive, "distinct pages require a checkpoint")
    first, second = reuse_views(cut, distinct) if reuse else (None, None)
    crash.require(passive is None or reuse == 2, "PASSIVE requires both edits")
    first_log = None
    crash.require(not reuse or takeover, "reuse requires takeover")
    crash.require(cut in (TAKEOVER if takeover else ("clean", "before", "after")), cut)
    root.mkdir()
    shutil.copyfile(source, root / "seed.db")
    path = root / "wal/live.db"
    log = path.with_name("live.db-wal")
    uri = path.as_uri() + "?mode=rw"
    module = Path(__file__).resolve()
    launch = ("import sys; sys.path.insert(0, sys.argv[1]); "
              "import upgrade_cases as u; u.retry_worker(sys.argv[2] != 'clean')")
    mode = "--distinct-worker" if distinct else "--spill-worker"
    with crash.child(root, str(module), mode, writer=sys.executable) as writer:
        crash.step(writer, "pinned")
        crash.resume(writer)
        crash.step(writer, "spilled")
        with crash.child(root, "-c", launch, str(module.parent), cut, writer=sys.executable) as peer:
            crash.step(peer, "stale-read")
            crash.resume(writer)
            crash.step(writer, "second")
            prior = log.read_bytes()
            crash.resume(peer)
            if cut == "clean":
                crash.require(peer.wait(timeout=10) == 0, peer.stderr.read())
            else:
                crash.step(peer, "before")
                pending = log.read_bytes()
                check_spill(prior, pending, (RETRIED[1],))
                if cut == "after":
                    crash.resume(peer)
                    crash.step(peer, "after")
                crash.kill(peer)
        if cut != "clean":
            # A new reader must see the commit boundary even while the old read mark survives.
            crash.resume(writer)
            crash.step(writer, "still-pinned")
            interrupted = log.read_bytes()
            crash.require((interrupted == pending) == (cut == "before"), "wrong commit boundary")
            with closing(sqlite3.connect(uri, uri=True, timeout=0, isolation_level=None)) as fresh:
                if takeover:
                    replace_title(fresh, cut)
                else:
                    check_retry(fresh, cut)
                backup(fresh, root / "fresh.db")
            if takeover:
                crash.resume(writer)
                crash.step(writer, "after-takeover")
                if reuse:
                    old = log.read_bytes()
                    expected = wal_capture.replay(path.read_bytes(), old)
                    crash.resume(writer)
                    crash.step(writer, "backfilled")
                    crash.require(path.read_bytes() == expected and log.read_bytes() == old, "bad backfill")
                    crash.resume(writer)
                    crash.step(writer, "reused")
                    if reuse == 2:
                        first_log = log.read_bytes()
                        crash.resume(writer)
                        crash.step(writer, "twice")
                        if passive:
                            at_stop = observe_passive(writer, path, log, expected, passive, distinct)
        crash.kill(writer)
    before = images(root)
    refuse([path], ARTIST)
    crash.require(images(root) == before, "reader touched the interrupted retry")
    base, wal = before[path][1], before[log][1]
    replay = wal_capture.replay(base, wal)
    if reuse:
        crash.require(base == (at_stop if passive else expected), "unexpected checkpoint during reuse")
        new, stale = reuse_control(root, cut, expected, old, wal, replay, refuse, first_log, first)
        if passive == "partial":
            crash.require(new == 2, "expected two active frames")
            previous = wal_capture.replay(expected, first_log)
            partial_controls(root, cut, base, wal, previous, replay, first, second, refuse)
        if report is not None:
            report(cut, reuse, new, stale)
    elif cut != "clean":
        previous = wal_capture.replay(base, interrupted)
        crash.require((previous == wal_capture.replay(base, prior)) == (cut == "before"), "wrong retry replay")
        crash.require((previous != replay) == takeover, "unexpected takeover replay")
    with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
        check_retry(db, cut, takeover, second if reuse == 2 else first)
        backup(db, root / "reopened.db")
        crash.require(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0), "busy restart")
    crash.require(path.read_bytes() == replay, "retry checkpoint differs from SQLite")
    names = ("stale", "rolled", "committed", "reopened") if cut == "clean" else ("fresh", "reopened")
    if passive:
        names = ("held" if passive == "partial" else "released", "reopened")
    elif reuse == 2:
        names = ("pinned-again", "latest-again", "reopened", "short")
    elif reuse:
        names = ("checkpoint", "reused", "reopened", "short")
    return tuple(root / f"{name}.db" for name in names)


@contextmanager
def retry_music(source, refuse, report=None):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        paths = tuple(path for cut in ("clean", "before", "after")
                      for path in retry_run(root / cut, source, refuse, cut))
        for cut in TAKEOVER:
            paths += retry_run(root / f"takeover-{cut}", source, refuse, cut, takeover=True)
        for count in (1, 2):
            for cut in TAKEOVER:
                paths += retry_run(root / f"reuse-{count}-{cut}", source, refuse, cut,
                                   takeover=True, reuse=count, report=report)
        controls = ()
        for layout in ("same", "distinct"):
            for cut in TAKEOVER:
                for phase in ("partial", "full"):
                    folder = root / f"{layout}-{phase}-{cut}"
                    paths += retry_run(folder, source, refuse, cut,
                                       takeover=True, reuse=2, passive=phase, distinct=layout == "distinct")
                    if phase == "partial":
                        controls += tuple(folder / f"{name}.db" for name in ("torn", "exact", "damaged"))
        paths += controls
        clean = images(root)
        yield paths
        crash.require(images(root) == clean, "driver modified retry files")


def spill(writer, reader, original, savepoint, tiny, distinct):
    size = writer.execute("PRAGMA page_size").fetchone()[0]
    writer.execute("PRAGMA cache_size=8" if savepoint and not tiny else "PRAGMA cache_size=3")
    writer.execute("BEGIN IMMEDIATE")
    if savepoint:
        writer.execute("SAVEPOINT rename")
    writer.execute("UPDATE Artist SET Name=? WHERE ArtistId=1", (SECOND[0],))
    writer.execute("UPDATE Album SET Title=? WHERE AlbumId=1", (SECOND[1],))
    # Evict both edited pages before commit, even on the miniature two-table fixture.
    writer.execute("CREATE TABLE pressure(body BLOB)")
    writer.execute("INSERT INTO pressure VALUES(zeroblob(?))", (size * 24,))
    crash.require(writer.in_transaction and titles(writer) == SECOND, "missing pending edit")
    crash.require(titles(reader) == original, "pinned reader advanced during spill")
    reverse.checkpoint("spilled")
    if savepoint:
        writer.execute("ROLLBACK TO rename")
        crash.require(titles(writer) == EDITED, "rollback kept a discarded edit")
        writer.execute("UPDATE Album SET Title=? WHERE AlbumId=1", (REPLACEMENT[1],))
        writer.execute("RELEASE rename")
        crash.require(writer.in_transaction and titles(writer) == REPLACEMENT, "lost outer transaction")
        reverse.checkpoint("released")
    writer.execute("COMMIT")
    expected = REPLACEMENT if savepoint else SECOND
    crash.require(titles(reader) == original and titles(writer) == expected, "lost pinned reader")
    reverse.checkpoint("replacement" if savepoint else "second")
    crash.require(reader.in_transaction and titles(reader) == original, "peer changed pinned view")
    reverse.checkpoint("still-pinned")
    crash.require(reader.in_transaction and titles(reader) == original, "takeover changed pinned view")
    reverse.checkpoint("after-takeover")
    release_and_reuse(writer, reader, distinct)
    raise AssertionError("expected SIGKILL after second commit")


def wal_worker(stress=False, savepoint=False, tiny=False, distinct=False):
    # The observer opens descriptors to compare files. Hold POSIX locks in this process only.
    # Refuse any pre-existing directory, including sidecars and backup targets.
    Path("wal").mkdir(mode=0o700)
    path = "wal/live.db"
    shutil.copyfile("seed.db", path)
    with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as writer:
        crash.require(writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",), "WAL unavailable")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as reader:
            reader.execute("BEGIN")
            original = titles(reader)  # BEGIN alone does not pin a snapshot.
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE Artist SET Name=? WHERE ArtistId=1", (EDITED[0],))
            writer.execute("UPDATE Album SET Title=? WHERE AlbumId=1", (EDITED[1],))
            writer.execute("COMMIT")
            crash.require(titles(reader) == original and titles(writer) == EDITED, "lost WAL read mark")
            busy, frames, copied = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            crash.require(busy == 1 and frames >= 2 and copied == 0, (busy, frames, copied))
            reverse.checkpoint("pinned")
            if stress:
                spill(writer, reader, original, savepoint, tiny, distinct)
            backup(reader, "wal/pinned.db")
            backup(writer, "wal/latest.db")
        result = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        crash.require(result == (0, 0, 0), result)
        reverse.checkpoint("truncated")


def check_spill(first, pending, edits=SECOND):
    width = int.from_bytes(first[8:12], "big") + 24
    crash.require(pending.startswith(first) and len(pending) > len(first), "WAL did not append")
    crash.require((len(first) - 32) % width == (len(pending) - 32) % width == 0, "partial frame")
    crash.require(any(first[-width+4:-width+8]), "missing first commit")
    tail = pending[len(first):]
    crash.require(not any(any(tail[i+4:i+8]) for i in range(0, len(tail), width)), "unexpected commit")
    for title in edits:
        crash.require(title.encode() in tail, f"edit never spilled: {title}")


def interrupted_backup(folder, source, refuse, cut, output, *, tiny=False):
    """Kill SQLite at the first commit, during the next edit or after its commit."""
    folder.mkdir()
    shutil.copyfile(source, folder / "seed.db")
    root = folder / "wal"
    live = root / "live.db"
    log = root / "live.db-wal"
    crash.require(cut in WAL_CUTS, cut)
    savepoint = cut in ("released", "replacement")
    mode = "--spill-worker"
    if savepoint:
        mode = "--tiny-worker" if tiny else "--savepoint-worker"
    with crash.child(folder, str(Path(__file__).resolve()), mode, writer=sys.executable) as worker:
        crash.step(worker, "pinned")
        first = log.read_bytes()
        crash.require(len(first) > 32, "missing committed WAL")
        if cut != "pinned":
            crash.resume(worker)
            crash.step(worker, "spilled")
            pending = log.read_bytes()
            check_spill(first, pending)
            if savepoint:
                crash.resume(worker)
                crash.step(worker, "released")
            if cut in ("second", "replacement"):
                crash.resume(worker)
                crash.step(worker, cut)
        crash.kill(worker)
    before = images(root)
    base, wal = before[live][1], before[log][1]
    replay = wal_capture.replay(base, wal)
    if cut == "released":
        crash.require(wal.startswith(first) and replay == wal_capture.replay(base, first), "release became visible")
    if cut == "spilled":
        crash.require(wal == pending and replay == wal_capture.replay(base, first), "spill changed checkpoint")
    # A detached file can pass integrity_check and still expose the previous title.
    control = folder / "control.db"
    shutil.copyfile(live, control)
    with closing(sqlite3.connect(control.as_uri() + "?mode=ro&immutable=1", uri=True)) as bare, \
            closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
        crash.require(titles(bare) == titles(original) != EDITED, "expected stale base database")
        crash.require(bare.execute("PRAGMA integrity_check").fetchall() == [("ok",)], control)
    variants = [(cut, live, replay)]
    if cut == "replacement":
        # SQLite reuses the first spilled frames and leaves the old tail in place.
        width = int.from_bytes(first[8:12], "big") + 24
        ends = [i + width for i in range(len(first), len(wal), width) if any(wal[i+4:i+8])]
        crash.require(len(ends) == 1 and ends[0] < len(wal), "missing stale frames")
        end = ends[0]
        crash.require(wal.startswith(first) and wal[end:] == pending[end:], "unexpected WAL reuse")
        crash.require(wal_capture.replay(base, wal[:end]) == replay, "stale frames changed checkpoint")
        copy = folder / "trimmed"
        copy.mkdir()
        path = copy / "live.db"
        path.write_bytes(base)
        (copy / "live.db-wal").write_bytes(wal[:end])
        variants.append(("trimmed", path, replay))
    if cut == "second":
        # Rebuild each WAL index from scratch. Never truncate or corrupt the captured pair.
        prior = wal_capture.replay(base, first)
        crash.require(replay != prior, "second commit did not change the checkpoint")
        for name, damaged in (("short", wal[:-1]), ("flipped", wal[:-1] + bytes([wal[-1] ^ 1]))):
            copy = folder / name
            copy.mkdir()
            path = copy / "live.db"
            path.write_bytes(base)
            (copy / "live.db-wal").write_bytes(damaged)
            crash.require(wal_capture.replay(base, damaged) == prior, f"accepted {name} frame")
            variants.append((name, path, prior))
    untouched = images(folder)
    refuse([path for _, path, _ in variants], ARTIST)
    crash.require(images(folder) == untouched, "driver touched interrupted WAL files")
    for name, path, wanted in variants:
        target = output / f"restart-{name}.db"
        recover_checkpoint(path, name, target, wanted)
        yield target


def recover_checkpoint(live, cut, target, replay):
    # Only SQLite can reassemble the committed view. No detached file goes to a driver.
    with closing(sqlite3.connect(live.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        expected = {"second": SECOND, "replacement": REPLACEMENT, "trimmed": REPLACEMENT}.get(cut, EDITED)
        actual = titles(db)
        crash.require(actual == expected, f"{cut}: SQLite {sqlite3.sqlite_version} recovered {actual}, expected {expected}")
        tables = db.execute("SELECT count(*) FROM sqlite_master WHERE name='pressure'").fetchone()
        crash.require(tables == (int(cut == "second"),), "unexpected schema after restart")
        backup(db, target)
        crash.require(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0), cut)
    crash.require(live.read_bytes() == replay, f"offline checkpoint differs at {cut}")


@contextmanager
def wal_music(source, refuse):
    """Compare two simultaneous SQLite views and the final standalone checkpoint."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "wal"
        live = root / "live.db"
        shutil.copyfile(source, Path(tmp) / "seed.db")
        with crash.child(tmp, str(Path(__file__).resolve()), "--wal-worker", writer=sys.executable) as worker:
            for stage in ("pinned", "truncated"):
                crash.step(worker, stage)
                before = images(root)
                wal = before[root / "live.db-wal"][1]
                crash.require((len(wal) > 32 if stage == "pinned" else not wal), stage)
                refuse([live], ARTIST)
                crash.require(images(root) == before, f"driver touched WAL files at {stage}")
                crash.resume(worker)
            crash.require(worker.wait(timeout=10) == 0, worker.stderr.read())
        recovered = []
        for cut in WAL_CUTS:
            recovered.extend(interrupted_backup(Path(tmp) / cut, source, refuse, cut, root))
        paths = root / "pinned.db", root / "latest.db", live, *recovered
        closed = images(root)
        crash.require(set(closed) == set(paths) and closed[live][1][18:20] == bytes([2, 2]),
                      "expected a closed WAL-mode database without sidecars")
        refuse([live], ARTIST, "wal-header")
        crash.require(images(root) == closed, "driver modified closed WAL database")
        # Only this disposable copy changes mode. Never rewrite a user's live file.
        with closing(sqlite3.connect(live, timeout=0, isolation_level=None)) as db:
            crash.require(db.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",), live)
            crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], live)
        clean = images(root)
        crash.require(set(clean) == set(paths), "sidecar survived conversion to DELETE")
        yield paths
        crash.require(images(root) == clean, "driver modified WAL snapshots")


if __name__ == "__main__":
    if sys.argv[1:] == ["--music-worker"]:
        music_worker()
    elif sys.argv[1:] == ["--wal-worker"]:
        wal_worker()
    elif sys.argv[1:] == ["--spill-worker"]:
        wal_worker(stress=True)
    elif sys.argv[1:] == ["--distinct-worker"]:
        wal_worker(stress=True, distinct=True)
    elif sys.argv[1:] == ["--savepoint-worker"]:
        wal_worker(stress=True, savepoint=True)
    elif sys.argv[1:] == ["--tiny-worker"]:
        wal_worker(stress=True, savepoint=True, tiny=True)
