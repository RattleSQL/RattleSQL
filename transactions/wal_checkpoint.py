"""Interrupt real SQLite checkpoints on disposable copies of a committed WAL."""
from ctypes import (byref, CFUNCTYPE, POINTER, Structure, c_char_p, c_int, c_int64, c_size_t,
                    c_ssize_t, c_void_p)
import os
from pathlib import Path
import sqlite3
import struct
import sys
from tempfile import TemporaryDirectory

import crash
from crash import require
from reverse import library
from wal_capture import GROW, SHRINK, compare, packet, replay


# Only the system SQLite worker installs hooks. The public sqlite3_vfs
# prefix through xGetSystemCall, for the Linux x86-64 unix VFS.
class Vfs(Structure):
    _fields_ = [
        ("version", c_int), ("file_size", c_int), ("max_path", c_int),
        ("next", c_void_p), ("name", c_char_p), ("app", c_void_p),
        ("v1", c_void_p * 12), ("time64", c_void_p),
        ("set_call", CFUNCTYPE(c_int, c_void_p, c_char_p, c_void_p)),
        ("get_call", CFUNCTYPE(c_void_p, c_void_p, c_char_p)),
    ]


WRITE = CFUNCTYPE(c_ssize_t, c_int, c_void_p, c_size_t, c_int64)
TRUNCATE = CFUNCTYPE(c_int, c_int, c_int64)


def pause(event):
    # ctypes cannot propagate an exception from a callback through SQLite.
    try:
        print(event, flush=True)
        if sys.stdin.buffer.read(1) == b"+":
            return
    except OSError:
        os._exit(2)
    os._exit(2)


def worker():
    require(not any(Path.cwd().iterdir()), "expected a private empty directory")
    n, m = struct.unpack(">II", sys.stdin.buffer.read(8))
    require(0 < n <= 1 << 20 and 0 < m <= 1 << 20, "unexpected fixture size")
    for path, length in (("source.db", n), ("source.db-wal", m)):
        buf = sys.stdin.buffer.read(length)
        require(len(buf) == length, "missing input")
        with open(path, "xb") as out:
            out.write(buf)
    ino = os.stat("source.db")
    lib = library()
    lib.sqlite3_vfs_find.argtypes = [c_char_p]
    lib.sqlite3_vfs_find.restype = POINTER(Vfs)
    vfs = lib.sqlite3_vfs_find(b"unix")
    require(vfs and vfs.contents.version >= 3, "expected unix VFS v3")
    db = c_void_p()
    require(lib.sqlite3_open_v2(b"source.db", byref(db), 2, b"unix") == 0, "open failed")
    require(lib.sqlite3_exec(db, b"SELECT * FROM items", None, None, None) == 0, "open WAL")
    hooks = {}  # Keep callback references alive until after sqlite3_close.

    def watch(name, signature):
        address = vfs.contents.get_call(vfs, name)
        if not address:
            return
        original = signature(address)

        @signature
        def observe(fd, *args):
            result = original(fd, *args)
            if os.path.samestat(ino, os.fstat(fd)):
                if signature is WRITE and result == args[1]:
                    pause(f"write {args[1]} {args[2]}")
                elif signature is TRUNCATE and result == 0:
                    pause(f"truncate {args[0]}")
                else:
                    os._exit(3)
            return result

        hooks[name] = observe
        require(vfs.contents.set_call(vfs, name, observe) == 0, name)

    watch(b"pwrite", WRITE)
    watch(b"pwrite64", WRITE)
    watch(b"ftruncate", TRUNCATE)
    require(b"ftruncate" in hooks and len(hooks) >= 2, "missing file operations")
    pause("ready")
    require(lib.sqlite3_exec(db, b"PRAGMA wal_checkpoint(TRUNCATE)", None, None, None) == 0,
            "checkpoint failed")
    pause("done")
    lib.sqlite3_close(db)


def pair(size, shrinking):
    with TemporaryDirectory(prefix="rattlesql-wal-commit-") as tmp:
        folder = Path(tmp)
        db, wal = folder / "source.db", folder / "source.db-wal"
        reset = """
if db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() != (0,0,0):
    raise RuntimeError('reset failed')
pause('reset')
"""
        with crash.child(folder, "-c", GROW + reset + SHRINK, str(size), writer=sys.executable) as writer:
            for event in (["base", "grown", "reset"] if shrinking else ["base"]):
                crash.step(writer, event)
                crash.resume(writer)
            crash.step(writer, "shrunk" if shrinking else "grown")
            crash.kill(writer)
        return db.read_bytes(), wal.read_bytes()


def interrupt(base, wal, expected, stop=None):
    with TemporaryDirectory(prefix="rattlesql-wal-checkpoint-") as tmp:
        folder = Path(tmp)
        with crash.child(folder, str(Path(__file__).resolve()), "--worker", writer=sys.executable) as child:
            child.stdin.write(packet(base, wal))
            child.stdin.flush()
            crash.step(child, "ready")
            for i, event in enumerate(expected, 1):
                crash.resume(child)
                crash.step(child, event)
                if i == stop:
                    crash.kill(child)
                    require((folder / "source.db-wal").read_bytes() == wal, "WAL changed")
                    break
            else:
                require(stop is None, "missed cut")
                crash.resume(child)
                crash.step(child, "done")
                require((folder / "source.db-wal").stat().st_size == 0, "checkpoint did not truncate WAL")
                crash.resume(child)
                require(child.wait(timeout=10) == 0, child.stderr.read())
        return (folder / "source.db").read_bytes()


def exercise(size, shrinking):
    base, wal = pair(size, shrinking)
    before, after = (6, 4) if shrinking else (4, 6)
    names = ("Rhea",) if shrinking else ("Titan", "Europa")
    require(len(base) == before * size, "unexpected base size")
    steps = [f"write {size} {n * size}" for n in range(after)] + [f"truncate {after * size}"]
    # Establish the complete I/O sequence before killing any checkpointer.
    target = interrupt(base, wal, steps)
    require(len(target) == after * size and replay(base, wal) == target, "baseline checkpoint")
    mismatches = 0
    for stop in range(1, len(steps) + 1):
        partial = interrupt(base, wal, steps, stop)
        written = min(stop, after) * size
        expected = target if stop == len(steps) else target[:written] + base[written:]
        require(partial == expected, f"unexpected checkpoint prefix after {steps[stop-1]}")
        mismatches += int.from_bytes(partial[28:32], "big") * size != len(partial)
        require(compare(partial, wal) == (len(target), names), "SQLite restart")
        require(replay(partial, wal) == target, "Rattle replay differs from complete checkpoint")
    return len(steps), mismatches


def demo():
    version = library().sqlite3_libversion().decode()
    print(f"Checkpointer SQLite {version} · recovery SQLite {sqlite3.sqlite_version}")
    print("Page size    Grow   Shrink   Header and file size disagree    Recovered")
    for power in range(9, 17):
        size = 1 << power
        grow, g = exercise(size, False)
        shrink, s = exercise(size, True)
        print(f"{size:9} {grow:7} {shrink:8} {g+s:31} {grow+shrink:12}/{grow+shrink}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    elif len(sys.argv) == 1:
        demo()
    else:
        raise SystemExit("use make wal-checkpoint")
