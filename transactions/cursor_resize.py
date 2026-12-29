"""Keep a SQLite statement active while a disposable RattleSQL writer resizes its index."""
from contextlib import closing, ExitStack
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import batches
import crash
import sequence
import sql_crash


# Only the insertion that splits the root can win. Keep its full-width
# rank in SQL so the installed Node consumer gets the same predicate.
WINNER = (f"SELECT id,count(*),max(rank) FILTER (WHERE rank>={(1 << 62) + 185}) "
          "FROM items INDEXED BY by_rank WHERE rank>=?")


# Use a separate process so closing one descriptor cannot unlock both readers.
PEER = crash.SQLITE_CHILD + """
import json
db = sqlite3.connect('file:transfer.db?mode=ro', uri=True, timeout=0)
scan = db.execute(sys.argv[1])
pause(json.dumps(scan.fetchmany(91)))
pause(json.dumps(scan.fetchall()))
pause(json.dumps(db.execute(sys.argv[1]).fetchall()))
db.close()
"""


def check_peer(peer, expected):
    observed = json.loads(crash.next_event(peer, "peer index rows"))
    crash.require([tuple(row) for row in observed] == expected, "wrong peer index rows")


def blocked(folder, args):
    # Opening and closing the database here would release SQLite's process locks.
    result = batches.execute(folder, "commit", args)
    crash.require(result.returncode == 1 and result.stdout == b"ready\n" and b"database busy" in result.stderr, result)
    crash.require(not (folder / "transfer.db-journal").exists(), "busy writer created a journal")


def keys(rows):
    return sorted((rank, rowid) for rowid, rank, _ in rows)


def kill_reader(db, folder, args, rows, peer, last):
    # Both processes have an active statement. Keep the local cursor and
    # connection alive through SIGKILL so close() cannot mask lock behavior.
    scan = db.execute(batches.KEYS)
    head = scan.fetchmany(91)
    crash.require(head == keys(rows)[:91], "wrong surviving reader head")
    blocked(folder, args)
    if last:
        crash.require(head + scan.fetchall() == keys(rows), "wrong completed scan")
        blocked(folder, args)
    crash.kill(peer)
    if not last:
        blocked(folder, args)
        crash.require(head + scan.fetchall() == keys(rows), "wrong surviving reader tail")
    return scan


def hold(db, folder, args, rows, release):
    if release == "rollback":
        db.execute("BEGIN")
        crash.require(db.execute(batches.KEYS).fetchall() == keys(rows), "wrong transaction keys")
        crash.require(db.in_transaction, "missing read transaction")
        blocked(folder, args)
        db.rollback()
        return
    if release in ("close", "interrupt-tx"):
        db.execute("BEGIN")
    scan = db.execute(batches.KEYS)
    head = scan.fetchmany(91)
    crash.require(head == keys(rows)[:91], "wrong first index page")
    if release == "close":
        db.commit()
    if release in ("interrupt", "interrupt-tx"):
        explicit = release == "interrupt-tx"
        crash.require(db.in_transaction == explicit, "wrong transaction before interruption")
        blocked(folder, args)
        db.interrupt()
        try:
            scan.fetchall()
        except sqlite3.OperationalError as error:
            crash.require(error.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT, error)
        else:
            raise AssertionError("the active statement escaped cancellation")
        crash.require(db.in_transaction == explicit, "interruption changed transaction state")
        if explicit:
            # Cancelling a SELECT ends the scan, but BEGIN still owns a read lock.
            blocked(folder, args)
            db.rollback()
        # Keep the cursor alive until the retry succeeds. Its destructor could
        # otherwise release a lingering statement lock and mask a regression.
        return scan
    crash.require(not db.in_transaction, "explicit transaction still active")
    blocked(folder, args)
    if release == "close":
        scan.close()
    elif release == "drain":
        # Finishing the first of two statements cannot release the second one's lock.
        table = db.execute(batches.TABLE)
        crash.require(table.fetchone() == rows[0], "wrong first row")
        crash.require(head + scan.fetchall() == keys(rows), "index changed while busy")
        blocked(folder, args)
        crash.require(table.fetchall() == rows[1:], "table changed while busy")
    else:
        raise ValueError(release)


def run(root, release):
    small, large = sql_crash.reference(*sql_crash.index_resize(False))
    batches.complete(root, "commit", batches.encode([], [("insert", *row) for row in small]))
    path = root / "transfer.db"
    log = root / "transfer.db-journal"
    inode = path.stat().st_ino
    control = crash.fork(root, "control")
    # Count SELECT preparations, not executions. A cache miss must fail the test.
    prepared = []

    def authorize(action, *_):
        if action == sqlite3.SQLITE_SELECT:
            prepared.append(action)
        return sqlite3.SQLITE_OK

    snapshots = []
    # Close this descriptor only after SQLite closes. A read_bytes() between
    # hold and retry could accidentally unlock the reader and hide a leak.
    uri = path.as_uri() + "?mode=rw"
    with (path.open("rb", buffering=0) as probe,
          closing(sqlite3.connect(uri, uri=True, timeout=0, cached_statements=16)) as db,
          ExitStack() as peers):
        def image_bytes():
            probe.seek(0)
            return probe.read()

        db.set_authorizer(authorize)

        def check(rows):
            count = len(prepared)
            crash.require(db.execute(batches.KEYS).fetchall() == keys(rows), "stale keys")
            crash.require(db.execute(batches.TABLE).fetchall() == rows, "stale rows")
            winner = rows[-1] if rows == large else None
            expected = (winner[0] if winner else rows[0][0], len(rows), winner[1] if winner else None)
            crash.require(db.execute(WINNER, (0,)).fetchall() == [expected], "stale filtered winner")
            crash.require(len(prepared) == count, "statement recompiled")
            crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "bad index")
            crash.require(path.stat().st_ino == inode and not log.exists(), "unexpected file state")

        db.execute(batches.KEYS).fetchall()
        db.execute(batches.TABLE).fetchall()
        db.execute(WINNER, (0,)).fetchall()
        crash.require(len(prepared) == 3, "expected three prepared statements")
        for version, name, before, after, op in (
                (2, "split", small, large, ("insert", *large[-1])),
                (3, "merge", large, small, ("delete", large[-1][0]))):
            check(before)
            original = image_bytes()
            prior = db.execute("PRAGMA data_version").fetchone()
            args = batches.edit(version, [op])
            batches.complete(control, "commit", args)
            count = len(prepared)
            if release in ("peer", "kill-first", "kill-last"):
                peer = peers.enter_context(crash.child(root, "-c", PEER, batches.KEYS, writer=sys.executable))
                check_peer(peer, keys(before)[:91])
                if release == "peer":
                    cursor = hold(db, root, args, before, "interrupt")
                    # The first statement has been cancelled. Only the peer still scans.
                    blocked(root, args)
                    crash.resume(peer)
                    check_peer(peer, keys(before)[91:])
                else:
                    cursor = kill_reader(db, root, args, before, peer, release == "kill-last")
            else:
                cursor = hold(db, root, args, before, release)
            crash.require(len(prepared) == count, "active scans missed the statement cache")
            crash.require(image_bytes() == original, "busy attempt modified database")
            crash.require(db.execute("PRAGMA data_version").fetchone() == prior, "busy version changed")

            # The first retry dies while the journal is still hot. Let the warm
            # connection recover it and compare an independent receipt replay.
            receipt = sequence.stop(root, "commit", args, "synced")
            if cursor is not None:
                cursor.close()
            crash.require(log.exists() and image_bytes() != original, "missing uncommitted resize")
            recovered = crash.fork(root, name + "-undo")
            batches.complete(recovered, "recover", batches.restart(args, receipt))
            check(before)
            crash.require(image_bytes() == (recovered / path.name).read_bytes() == original, "rollback drift")
            snapshots.append((recovered, before))

            prior = db.execute("PRAGMA data_version").fetchone()
            sequence.stop(root, "commit", args, "commit")
            crash.require(not log.exists(), "commit left a journal")
            check(after)
            crash.require(db.execute("PRAGMA data_version").fetchone() != prior, "missed commit")
            image = image_bytes()
            crash.require(image == (control / path.name).read_bytes(), "retry differs from clean commit")
            crash.require(len(image) == (7 if name == "split" else 5) * 4096, "unexpected page count")
            if release == "peer":
                # The peer connection stayed open across recovery and commit.
                crash.resume(peer)
                check_peer(peer, keys(after))
                crash.resume(peer)
                crash.require(peer.wait(timeout=10) == 0, peer.stderr.read())
            snapshots.append((crash.fork(root, name + "-commit"), after))
    return snapshots


def indexed_update(folder):
    """A cached SQLite index scan, a RESERVED writer, then a committed key move."""
    path = folder / "transfer.db"
    query = "SELECT priority,id FROM tasks INDEXED BY queue ORDER BY priority,id"
    with closing(sqlite3.connect(path, timeout=0)) as db:
        db.executescript("""CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER);
                          CREATE INDEX queue ON tasks(priority);
                          INSERT INTO tasks VALUES (1,7),(2,3),(3,3);""")
        inode = path.stat().st_ino
        before = [(3, 2), (3, 3), (7, 1)]
        args = ["update", "UPDATE tasks SET priority=3 WHERE id=1"]
        scan = db.execute(query)
        head = scan.fetchone()
        blocked(folder, args)
        crash.require([head] + scan.fetchall() == before, "cursor changed while busy")
        db.execute("BEGIN IMMEDIATE")
        blocked(folder, args)
        db.execute("UPDATE tasks SET priority=9 WHERE id=2")
        # SQLite now has a journal. Lock contention must still report busy.
        result = batches.execute(folder, "commit", args)
        crash.require(result.returncode == 1 and b"database busy" in result.stderr, result)
        db.commit()
        peer = db.execute(query).fetchall()
        crash.require(peer == [(3, 3), (7, 1), (9, 2)], "lost the SQLite commit")
        prior = db.execute("PRAGMA data_version").fetchone()
        crash.require(batches.complete(folder, "commit", args)[-1] == "durable", "no commit")
        after = db.execute(query).fetchall()
        crash.require(after == [(3, 1), (3, 3), (9, 2)], "cached index did not refresh")
        crash.require(db.execute("PRAGMA data_version").fetchone() != prior, "missed commit")
        crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "index integrity")
        crash.require(path.stat().st_ino == inode, "changed inode")
        return before, peer, after


RELEASES = ("drain", "close", "rollback", "interrupt", "interrupt-tx", "peer", "kill-first", "kill-last")


def summary(result):
    folder, rows = result
    pages = (folder / "transfer.db").stat().st_size // 4096
    return f"{len(rows)} rows / {pages} pages"


if __name__ == "__main__":
    print(f"SQLite {sqlite3.sqlite_version} · one persistent connection · three cached statements")
    print("Reader case   Resize    Killed before commit    Killed after commit")
    for release in RELEASES:
        with TemporaryDirectory(prefix="rattlesql-cursor-") as tmp:
            results = run(Path(tmp), release)
            for name, (undo, commit) in zip(("split", "merge"), (results[:2], results[2:])):
                print(f"{release:14}{name:10}{summary(undo):24}{summary(commit)}")
    with TemporaryDirectory(prefix="rattlesql-key-") as tmp:
        print("Indexed update · busy at scan, reservation and dirty write · priority and id")
        for label, keys_seen in zip(("Before", "SQLite", "RattleSQL"), indexed_update(Path(tmp))):
            print(f"{label:12}", keys_seen)
