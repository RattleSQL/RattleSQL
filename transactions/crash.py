"""Kill the Rattle writer, let SQLite recover its files, then compare readers."""
import argparse
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import select
import shutil
import signal
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

WRITER = Path(os.getenv("RATTLESQL_TX", ".local/transactions")).resolve()
READER = Path(os.getenv("RATTLESQL_BIN", ".local/rattlesql")).resolve()
SQL = "SELECT name, credits FROM accounts ORDER BY id"
OLD, HALF, NEW = (70, 30), (30, 30), (30, 70)
CUTS = {
    "ready": "Starting balances",
    "locked": "Exclusive lock",
    "draft": "Journal written",
    "records": "Old pages synced",
    "published": "Header published",
    "armed": "Journal synced",
    "header": "Counter advanced",
    "debit": "Titan debited",
    "credit": "Europa credited",
    "synced": "Database synced",
    "commit": "Journal deleted",
    "durable": "Directory synced",
}


# The observer reads the files from a different process. No second open
# and close of the database can release the child's POSIX locks.
SQLITE_CHILD = """
import sqlite3
import sys

def pause(event):
    print(event, flush=True)
    if sys.stdin.buffer.read(1) != b'+':
        raise RuntimeError('observer disconnected')
"""


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def journal_frame(image, log):
    return struct.pack(">II", len(image), len(log)) + image + log


def replay(data):
    with TemporaryDirectory() as tmp:
        result = subprocess.run([WRITER, "journal-image"], cwd=tmp, input=data,
                                capture_output=True, timeout=10)
        require(not list(Path(tmp).iterdir()), "journal-image created files")
        return result


@contextmanager
def child(folder, mode="transfer", *args, restore_signals=True, writer=WRITER):
    with subprocess.Popen([writer, mode, *args], cwd=folder, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          restore_signals=restore_signals) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)


def next_event(process, name):
    require(select.select([process.stdout], [], [], 10)[0], f"timeout before {name}")
    observed = process.stdout.readline().decode().strip()
    if not observed:
        process.wait(timeout=10)
        raise AssertionError(f"writer stopped before {name}: {process.stderr.read()!r}")
    return observed


def step(process, name):
    observed = next_event(process, name)
    require(name == observed, f"expected {name}, saw {observed}")


def resume(process):
    process.stdin.write(b"+")
    process.stdin.flush()


def kill(process):
    process.kill()
    require(process.wait(timeout=10) == -signal.SIGKILL, "child did not die by SIGKILL")


def stop_at(folder, cut):
    with child(folder) as process:
        for name in CUTS:
            step(process, name)
            if name == cut:
                kill(process)
                return
            resume(process)
        raise AssertionError(f"unknown cut {cut}")


def balances(rows):
    rows = list(rows)
    require([name for name, _ in rows] == ["Titan", "Europa"], rows)
    return tuple(value for _, value in rows)


def sqlite(path):
    # Never create a missing file. The first SELECT on this connection
    # is SQLite's opportunity to inspect and replay a hot journal.
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        result = balances(db.execute(SQL).fetchall())
        check = db.execute("PRAGMA integrity_check").fetchall()
        require(check == [("ok",)], (path, check))
        require(db.execute("SELECT id, note FROM accounts ORDER BY id").fetchall() ==
                [(1, bytes(2100)), (2, bytes(2100))], "unexpected record payload")
        return result


def rattle(path):
    output = subprocess.check_output([READER, path, SQL], timeout=10)
    return balances([json.loads(row) for row in output.splitlines()])


@dataclass(frozen=True)
class Result:
    cut: str
    journal: str
    raw: tuple
    reopened: tuple


UNDO = ("recover-locked", "verified", "undo-header", "undo-debit", "undo-credit",
        "undo-synced", "undo-delete", "recovered")


def recover(folder):
    result = subprocess.run([WRITER, "recover"], cwd=folder, input=b"+" * len(UNDO),
                            capture_output=True, timeout=10)
    require(result.returncode == 0, result.stderr)
    require(not (folder / "transfer.db-journal").exists(), "recovery left journal")
    return tuple(result.stdout.decode().splitlines())


def fork(folder, name):
    # Two independent engines each get the exact pre-recovery bytes.
    other = folder / name
    other.mkdir()
    for filename in ("transfer.db", "transfer.db-journal"):
        if (folder / filename).exists():
            shutil.copyfile(folder / filename, other / filename)
    return other


def compare_recovery(folder, restore=recover):
    other = fork(folder, "rattle")
    path = folder / "transfer.db"
    reopened = sqlite(path)
    restore(other)
    restored = other / "transfer.db"
    require(rattle(restored) == reopened, "independent recovery disagrees with SQLite")
    require(restored.read_bytes() == path.read_bytes(), "recovered files differ byte for byte")
    return reopened


def observe(folder, cut):
    path = folder / "transfer.db"
    journal = folder / "transfer.db-journal"
    state = "none"
    if journal.exists():
        prefix = journal.read_bytes()[:8]
        require(prefix in (bytes.fromhex("00d505f920a163d7"), bytes.fromhex("d9d505f920a163d7")), prefix)
        state = "draft" if prefix[0] == 0 else "hot"
        attempt = subprocess.run([READER, path, SQL], capture_output=True, timeout=10)
        require(attempt.returncode == 1 and b"journal or WAL" in attempt.stderr
                and not attempt.stdout, "reader accepted a live sidecar")

    # Counterfactual control. Never separate the original journal from its database.
    isolated = folder / "without-journal.db"
    shutil.copyfile(path, isolated)
    raw = sqlite(isolated)
    require(rattle(isolated) == raw, "raw readers disagree")
    reopened = compare_recovery(folder)
    require(path.stat().st_size == 4 * 4096, "database changed size")
    if state == "draft":
        # SQLite can leave the disabled header in place. Retain this evidence.
        # The CLI rejects any sidecar, so check the closed, identical bytes separately.
        require(path.read_bytes() == isolated.read_bytes(), "draft changed database")
        require(reopened == raw, "draft changed query result")
    else:
        require(not journal.exists(), "hot journal survived recovery")
        require(rattle(path) == reopened, "recovered readers disagree")
    return Result(cut, state, raw, reopened)


def run(cut):
    with TemporaryDirectory(prefix="rattlesql-kill-") as directory:
        folder = Path(directory)
        stop_at(folder, cut)
        result = observe(folder, cut)
    committed = cut in ("commit", "durable")
    raw = HALF if cut == "debit" else NEW if committed or cut in ("credit", "synced") else OLD
    state = "none" if committed or cut in ("ready", "locked") else (
        "draft" if cut in ("draft", "records") else "hot")
    require(result == Result(cut, state, raw, NEW if committed else OLD), result)
    return result


def pair(values):
    return f"{values[0]:2} + {values[1]:2} = {sum(values):3}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cut", choices=CUTS, help="stop after just this operation")
    parser.add_argument("--json", action="store_true", help="emit the observations as JSON")
    args = parser.parse_args()
    cuts = [args.cut] if args.cut else CUTS
    if args.json:
        print(json.dumps([asdict(run(cut)) for cut in cuts], indent=2))
        return
    print(f"\nMove 40 credits from Titan to Europa     SQLite {sqlite3.sqlite_version}")
    print("Each row kills a fresh Rattle writer with SIGKILL.\n")
    print("Kill after            Journal   File alone       SQLite reopens")
    print("─" * 63)
    for cut in cuts:
        result = run(cut)
        print(f"{CUTS[cut]:<21} {result.journal:<9} {pair(result.raw)}   →   {pair(result.reopened)}")
    print("\nRattleSQL recovered a separate copy. The files match byte for byte.")
    if "debit" in cuts:
        print("\nThe file alone passes integrity_check with 40 credits missing.")
        print("SQLite finds the journal and puts those credits back.")
    if "synced" in cuts:
        print("\nEven a synced transfer rolls back until the journal is deleted.")


if __name__ == "__main__":
    main()
