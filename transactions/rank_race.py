"""Race a same-size SQLite commit, then interrupt a fresh edit on a disposable copy."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3

import batches
import crash
import sequence

NATIVE = [("update", 1, 51, "Aa")]
EDITS = [("update", 2, 45, "Atlas")]
MODES = {
    "edit": (batches.edit(2, EDITS), b"stale"),
    "existing": (batches.encode(batches.START, EDITS, version=2), b"starting image changed"),
}


def race(folder, mode):
    path = folder / "transfer.db"
    size = path.stat().st_size
    args, reason = MODES[mode]
    with crash.child(folder, "commit", *args) as writer:
        crash.step(writer, "ready")
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
            batches.apply(db, NATIVE)
            db.commit()
            crash.require(db.execute(batches.CUTOFF, (50, 0)).fetchall() == [(-1, 40)], "wrong native winner")
        changed = path.read_bytes()
        crash.require(len(changed) == size and changed[96:100] != bytes(4), "expected native in-place update")
        crash.resume(writer)
        crash.require(writer.wait(timeout=10) == 1 and reason in writer.stderr.read(), "accepted stale request")
    crash.require(not (folder / "transfer.db-journal").exists(), "stale journal")
    crash.require(path.read_bytes() == changed, "stale writer changed SQLite commit")
    return changed


def check(folder, rows, winner, image):
    path = folder / "transfer.db"
    # SQLite may perform the first recovery read on its own independent copy.
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        result = db.execute(batches.CUTOFF, (50, 0)).fetchall()
        crash.require(result == [winner], "wrong cutoff winner")
        crash.require(db.execute(batches.TABLE).fetchall() == rows, "wrong rows")
        keys = sorted((rank, key) for key, rank, _ in rows)
        crash.require(db.execute(batches.KEYS).fetchall() == keys, "wrong rank index")
        crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "bad rank index")
    crash.require(path.read_bytes() == image, "wrong recovered bytes")
    crash.require(not (folder / "transfer.db-journal").exists(), "journal survived recovery")
    return result[0]


def detached_control(partial):
    # Negative control only. SQLite reads an isolated copy missing the journal.
    # Never open the live pair here or pass this detached file to a driver.
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "detached.db"
        path.write_bytes((partial / "transfer.db").read_bytes())
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            scan = batches.CUTOFF.replace("INDEXED BY by_rank", "NOT INDEXED")
            table = db.execute(scan, (50, 0)).fetchall()
            index = db.execute(batches.CUTOFF, (50, 0)).fetchall()
            crash.require((table, index) == ([(-1, 40)], [(2, 45)]), (table, index))
            crash.require(db.execute("PRAGMA integrity_check").fetchall() != [("ok",)], "expected index drift")
            return table[0], index[0]


def snapshots(folder, mode, refuse=None, observations=None):
    # Genuine receipt for the same edit before SQLite changes the generation.
    prior = batches.edit(2, EDITS)
    stale = batches.restart(prior, sequence.stop(crash.fork(folder, "prior"), "commit", prior, "receipt"))
    old = race(folder, mode)
    before = batches.reference(batches.START, NATIVE)
    after = batches.reference(before, EDITS)
    check(folder, before, (-1, 40), old)
    direct = batches.edit(3, EDITS)
    control = crash.fork(folder, "control")
    batches.complete(control, "commit", direct)
    new = (control / "transfer.db").read_bytes()
    crash.require(new[96:100] == bytes(4), "expected RattleSQL version bytes")
    check(control, after, (2, 45), new)
    for cut in ("synced", "commit"):
        target = crash.fork(folder, cut)
        request = batches.restart(direct, sequence.stop(target, "commit", direct, cut))
        crash.require((target / "transfer.db").read_bytes() == new, "unexpected persisted pages")
        stops = [("writer", target)]
        if cut == "synced":
            partial = crash.fork(target, "partial")
            sequence.stop(partial, "recover", request, "undo-2")
            # Old header and table, new index. Never hand out the detached image.
            crash.require((partial / "transfer.db").read_bytes() == old[:8192] + new[8192:], "wrong undo order")
            crash.require(old[8192:] != new[8192:], "index did not change")
            table, index = detached_control(partial)
            if observations is not None:
                observations.append((table, index))
            stops.append(("undo-2", partial))
        for stage, snapshot in stops:
            path = snapshot / "transfer.db"
            journal = snapshot / "transfer.db-journal"
            hot = cut == "synced"
            crash.require(journal.exists() == hot, (mode, cut, stage))
            peer = crash.fork(snapshot, "sqlite")
            retry = crash.fork(snapshot, "retry")
            rejected = batches.execute(snapshot, "retry", stale)
            reason = b"starting receipt mismatch" if hot else b"unexpected clean image"
            crash.require(rejected.returncode == 1 and reason in rejected.stderr, "accepted stale receipt")
            crash.require(journal.exists() == hot and path.read_bytes() == (peer / path.name).read_bytes(),
                          "stale replay changed database")
            if hot:
                crash.require(journal.read_bytes() == (peer / journal.name).read_bytes(), "changed journal")
            if hot and refuse:
                refuse(path, batches.TABLE)
                for file in (path, journal):
                    crash.require(file.read_bytes() == (peer / file.name).read_bytes(), "driver modified hot pair")
            rows, winner, image = (before, (-1, 40), old) if hot else (after, (2, 45), new)
            native = check(peer, rows, winner, image)
            batches.complete(snapshot, "recover", request)
            # Check before opening SQLite so it cannot mask a failed replay.
            crash.require(not journal.exists() and path.read_bytes() == image, "receipt replay differs")
            replay = check(snapshot, rows, winner, image)
            yield snapshot, rows
            events = batches.complete(retry, "retry", request)
            crash.require(events[-1] == ("durable" if hot else "already-committed"), events)
            crash.require((retry / path.name).read_bytes() == new and not (retry / journal.name).exists(),
                          "first retry did not finish")
            repeated = batches.complete(retry, "retry", request)
            crash.require(repeated == ["recover-locked", "already-committed"], repeated)
            committed = check(retry, after, (2, 45), new)
            if observations is not None:
                observations.append((cut if stage == "writer" else stage, native, replay, committed, events[-1]))
            yield retry, after


def demo():
    observations = []
    with TemporaryDirectory(prefix="rattlesql-race-") as tmp:
        folder = Path(tmp)
        batches.complete(folder, "commit", batches.encode([], [("insert", *row) for row in batches.START]))
        list(snapshots(folder, "edit", observations=observations))
    (table, index), *runs = observations
    print(f"SQLite {sqlite3.sqlite_version} · Which item has the highest rank at or below 50?")
    print("Each pair shows (item ID, rank). Kill the writer, then kill recovery after restoring the table.")
    print(f"On a copy missing its journal, a table scan gives {table} and an index scan gives {index}.")
    print()
    print("With journal recovery enabled")
    print("Kill after         SQLite       RattleSQL    After retry  Retry outcome")
    labels = {"synced": "Database sync", "undo-2": "Table restored", "commit": "Journal deletion"}
    for stage, native, replay, committed, outcome in runs:
        print(f"{labels[stage]:<19}{str(native):<13}{str(replay):<13}{str(committed):<13}{outcome}")


if __name__ == "__main__":
    demo()
