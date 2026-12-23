"""Reproduce the same interrupted transfers for each installed SDK combination."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import sys
import shutil
from tempfile import TemporaryDirectory

import crash
import reverse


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


def titles(db):
    return tuple(db.execute(query).fetchone()[0] for query in (ARTIST, ALBUM))


def prepare_music(root, source):
    root.mkdir()
    shutil.copyfile(source, root / "music.db")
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


@contextmanager
def recovered_music(seed, refuse):
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "catalogue"
        shutil.copytree(seed, root)
        original = root / "music.db"
        hot = root / "flushed/transfer.db"
        committed = root / "committed/transfer.db"
        before = images(root)
        refuse([hot], ARTIST)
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
        clean = images(root)
        yield hot, committed
        crash.require(images(root) == clean, "driver changed recovered catalogue")


if __name__ == "__main__" and sys.argv[1:] == ["--music-worker"]:
    music_worker()
