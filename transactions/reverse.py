"""Kill SQLite between cache flushes and recover the resulting files in Rattle."""
from contextlib import contextmanager
from ctypes import CDLL, byref, c_char_p, c_int, c_void_p
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import crash

STAGES = ("cached-debit", "flushed-debit", "cached-credit", "flushed-credit", "committed")


def library():
    # A separate SQLite handle owned entirely by the worker. Never use
    # CPython's connection internals to get at sqlite3_db_cacheflush().
    lib = CDLL("libsqlite3.so.0")
    lib.sqlite3_libversion.restype = c_char_p
    lib.sqlite3_open_v2.argtypes = [c_char_p, c_void_p, c_int, c_char_p]
    lib.sqlite3_exec.argtypes = [c_void_p, c_char_p, c_void_p, c_void_p, c_void_p]
    lib.sqlite3_db_cacheflush.argtypes = [c_void_p]
    lib.sqlite3_close.argtypes = [c_void_p]
    return lib


def checkpoint(name):
    print(name, flush=True)
    crash.require(sys.stdin.buffer.read(1) == b"+", "missing acknowledgement")


@contextmanager
def transaction(data):
    """Start a SQLite writer in a fresh worker directory, never on a caller's file."""
    with Path("transfer.db").open("xb") as fresh:
        fresh.write(data)
    lib = library()
    db = c_void_p()
    # SQLITE_OPEN_READWRITE. No CREATE, fixed relative name, private directory.
    crash.require(lib.sqlite3_open_v2(b"transfer.db", byref(db), 2, None) == 0, "SQLite open failed")

    def sql(stmt):
        crash.require(lib.sqlite3_exec(db, stmt, None, None, None) == 0, stmt)

    def flush():
        crash.require(lib.sqlite3_db_cacheflush(db) == 0, "SQLite flush failed")

    try:
        sql(b"PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL; BEGIN IMMEDIATE")
        yield sql, flush
    finally:
        lib.sqlite3_close(db)


def worker():
    data = sys.stdin.buffer.read(4 * 4096)
    crash.require(len(data) == 4 * 4096, "missing fixture")
    with transaction(data) as (sql, flush):
        sql(b"UPDATE accounts SET credits=credits-40 WHERE id=1")
        checkpoint("cached-debit")
        flush()
        checkpoint("flushed-debit")
        sql(b"UPDATE accounts SET credits=credits+40 WHERE id=2")
        checkpoint("cached-credit")
        flush()
        checkpoint("flushed-credit")
        sql(b"COMMIT")
        checkpoint("committed")


NOTE_STAGES = ("flushed", "committed")
ADD_LABEL = "ALTER TABLE notes ADD COLUMN label TEXT DEFAULT '雪''s'"


def notes_worker(size, drop):
    crash.require(0 < size <= 64 * 4096 and size % 4096 == 0, "unexpected notes fixture size")
    data = sys.stdin.buffer.read(size)
    crash.require(len(data) == size, "missing notes fixture")
    with transaction(data) as (sql, flush):
        if drop:
            sql(b"ALTER TABLE notes DROP COLUMN label")
        else:
            sql(ADD_LABEL.encode())
            sql(f"UPDATE notes SET label=NULL WHERE owner_id={1 << 62}".encode())
        flush()
        checkpoint("flushed")
        sql(b"COMMIT")
        checkpoint("committed")


def stop(folder, cut, *, notes=None, drop=False):
    if notes is None:
        seed = subprocess.check_output([crash.WRITER, "seed"], timeout=10)
        args, stages = ["--worker"], STAGES
    else:
        seed = notes
        args, stages = ["--drop" if drop else "--notes", str(len(seed))], NOTE_STAGES
    with subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *args],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          cwd=folder) as process:
        try:
            process.stdin.write(seed)
            process.stdin.flush()
            for name in stages:
                crash.step(process, name)
                if name == cut:
                    crash.kill(process)
                    return
                crash.resume(process)
            raise AssertionError(cut)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)


def restore(folder):
    result = subprocess.run([crash.WRITER, "recover-sqlite"], input=b"+" * 12,
                            capture_output=True, cwd=folder, timeout=10)
    crash.require(result.returncode == 0, (result.stderr, result.stdout))
    crash.require(not (folder / "transfer.db-journal").exists(), "journal survived recovery")
    return result.stdout.decode().splitlines()


def run(cut):
    with TemporaryDirectory(prefix="rattlesql-sqlite-") as tmp:
        folder = Path(tmp)
        stop(folder, cut)
        path = folder / "transfer.db"
        raw = folder / "raw.db"
        shutil.copyfile(path, raw)
        isolated = crash.sqlite(raw)
        expected = {"cached-debit": crash.OLD, "flushed-debit": crash.HALF,
                    "cached-credit": crash.HALF}.get(cut, crash.NEW)
        crash.require(isolated == expected, (cut, isolated))
        other = crash.fork(folder, "sqlite")
        events = restore(folder)
        result = crash.rattle(path)
        oracle = crash.sqlite(other / "transfer.db")
        crash.require(result == oracle == (crash.NEW if cut == "committed" else crash.OLD), result)
        crash.require(path.read_bytes() == (other / "transfer.db").read_bytes(), "different files")
        crash.require(crash.sqlite(path) == result, "restored database failed SQLite check")
        return isolated, result, [e for e in events if e.startswith("undo-") and e[5:].isdigit()]


def interrupt_rollback(folder):
    with crash.child(folder, "recover-sqlite") as p:
        for event in ("recover-locked", "verified", "undo-3"):
            crash.step(p, event)
            if event == "undo-3":
                crash.kill(p)
                break
            crash.resume(p)


def twice():
    with TemporaryDirectory(prefix="rattlesql-twice-") as tmp:
        folder = Path(tmp)
        path = folder / "transfer.db"
        raw = folder / "raw.db"
        stop(folder, "flushed-credit")
        shutil.copyfile(path, raw)
        flushed = crash.sqlite(raw)
        interrupt_rollback(folder)
        shutil.copyfile(path, raw)
        partial = crash.sqlite(raw)
        other = crash.fork(folder, "other")
        restore(folder)
        final = crash.rattle(path)
        crash.require(crash.sqlite(other / "transfer.db") == final, "recovery disagrees")
        crash.require(path.read_bytes() == (other / "transfer.db").read_bytes(), "different recoveries")
        crash.require((flushed, partial, final) == (crash.NEW, (70, 70), crash.OLD), "bad double kill")
        return {"flushed": flushed, "partial": partial, "recovered": final}


def main():
    if sys.argv[1:] == ["--json"]:
        print(json.dumps(twice(), indent=2))
        return
    print(f"SQLite {library().sqlite3_libversion().decode()} writes. RattleSQL recovers.\n")
    print("SIGKILL after        File alone        RattleSQL         Pages restored")
    for cut in STAGES:
        raw, result, undo = run(cut)
        pages = ", ".join(event[5:] for event in undo) or "none"
        print(f"{cut:<20} {crash.pair(raw)}    →   {crash.pair(result)}     {pages}")
    print("\nIndependent SQLite recovery produced the same bytes at all five stops.")
    results = twice()
    print("\nKill SQLite after both writes. Kill RattleSQL halfway through rollback.")
    print(f"  First kill       {crash.pair(results['flushed'])}")
    print(f"  Second kill      {crash.pair(results['partial'])}   both moons have the same 40 credits")
    print(f"  After restart    {crash.pair(results['recovered'])}   both engines agree")


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    elif len(sys.argv) == 3 and sys.argv[1] in ("--notes", "--drop"):
        notes_worker(int(sys.argv[2]), sys.argv[1] == "--drop")
    else:
        main()
