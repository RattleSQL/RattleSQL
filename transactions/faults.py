"""Check actual Linux call ordering and inject failed calls in disposable child processes."""
from collections import Counter
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

import crash

# Invocation order, path, and (for positioned calls) byte count and offset.
# A failure that moves to a different operation must fail the test.
SETUP = [
    "openat dir", "openat db", "pwrite64 db 16384@0", "fsync db", "fsync dir",
]
WRITE = [
    "fcntl db", "pread64 db 16384@0", "openat journal",
    "pwrite64 journal 16407@1", "fsync journal", "pwrite64 journal 1@0",
    "fsync journal", "fsync dir",
]
PAGES = ["pwrite64 db 4096@0", "pwrite64 db 4096@8192", "pwrite64 db 4096@12288"]
FINISH = ["fsync db", "unlinkat journal", "fsync dir"]
RECOVER = [
    "openat dir", "openat db", "fcntl db", "pread64 db 16384@0",
    "openat journal", "pread64 journal 16408@0",
]
TRACE = "openat,fcntl,pread64,pwrite64,fsync,fdatasync,unlinkat,unlink,ftruncate,rename,renameat"


def describe(line, folder):
    call = line.split("(", 1)[0]
    if call in ("openat", "unlinkat"):
        filename = line.split('"')[1]
    else:
        filename = str(Path(line.split("<", 1)[1].split(">", 1)[0]).relative_to(folder))
    target = {".": "dir", "transfer.db": "db", "transfer.db-journal": "journal"}[filename]
    desc = f"{call} {target}"
    if call in ("pwrite64", "pread64"):
        length, offset = re.search(r", (\d+), (\d+)\)\s+=", line).groups()
        desc += f" {length}@{offset}"
    if call == "fcntl":
        crash.require("F_SETLK" in line and "l_type=F_WRLCK" in line and
                      "l_start=1073741824, l_len=512" in line, line)
    return desc


def trace(mode, sequence, failure=None):
    with TemporaryDirectory(prefix="rattlesql-fault-") as scratch:
        folder = Path(scratch).resolve()
        if mode == "recover":
            crash.stop_at(folder, "synced")
        command = ["strace", "-qq", "-s", "0", "-y", "-o", "trace", "-e", f"trace={TRACE}"]
        if failure:
            index, error = failure
            calls = [entry.split()[0] for entry in sequence[:index + 1]]
            operation = calls[-1]
            ordinal = calls.count(operation)
            command.extend(["-e", f"inject={operation}:error={error}:when={ordinal}"])
        result = subprocess.run([*command, crash.WRITER, mode], cwd=folder, capture_output=True,
                                input=b"+" * 32, timeout=15)
        lines = (folder / "trace").read_text().splitlines()
        observed = [describe(line, folder) for line in lines]
        expected = sequence[:failure[0] + 1] if failure else sequence
        crash.require(observed == expected, (mode, failure, observed, expected, result.stderr))
        committed = mode == "transfer" and (not failure or failure[0] == len(sequence) - 1)
        if failure:
            crash.require(result.returncode == 1 and b"transaction:" in result.stderr, result)
            crash.require(f"= -1 {error} " in lines[-1] and "(INJECTED)" in lines[-1], lines[-1])
            if committed:
                crash.require(b"outcome uncertain" in result.stderr, result.stderr)
        else:
            crash.require(result.returncode == 0 and not result.stderr, result)
        balances = crash.compare_recovery(folder)
        crash.require(balances == (crash.NEW if committed else crash.OLD), (mode, failure, balances))


def main():
    if not shutil.which("strace"):
        raise SystemExit("Install strace with syscall injection support to run make fault-test.")
    print(f"SQLite {sqlite3.sqlite_version} · {subprocess.check_output(['strace', '-V'], text=True).splitlines()[0]}")
    for mode, sequence, start in [("transfer", SETUP + WRITE + PAGES + FINISH, len(SETUP)),
                                  ("recover", RECOVER + PAGES + FINISH, 0)]:
        trace(mode, sequence)
        counts = Counter()
        for i in range(start, len(sequence)):
            call = sequence[i].split()[0]
            errors = ["EIO"]
            if call in ("pwrite64", "fsync") or (mode == "transfer" and call == "openat"):
                errors.append("ENOSPC")
            if call == "fcntl":
                errors.append("EAGAIN")
            for error in errors:
                trace(mode, sequence, (i, error))
                counts[error] += 1
        print(f"{mode:8}  {len(sequence) - start:2} calls   " +
              "   ".join(f"{name} × {n}" for name, n in counts.items()))
    print("Both engines recovered identical files. A failed directory sync after commit kept the new balances.")


if __name__ == "__main__":
    main()
