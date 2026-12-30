"""Read two private Optuna backups while SQLite keeps training in WAL mode."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import optuna

SNAPSHOT = Path(sys.executable).with_name("rattlesql-snapshot")
REPORT = Path(sys.executable).with_name("rattlesql-study")
SOURCE = Path("training.db")
WAL = Path("training.db-wal")


def fingerprint(*paths):
    # Closing another descriptor in the writer can release its POSIX locks.
    return subprocess.check_output(["sha256sum", *paths], timeout=15).splitlines()


def refused(path):
    before = set(Path.cwd().iterdir())
    result = subprocess.run([SNAPSHOT, path], capture_output=True, timeout=15)
    assert result.returncode and result.stderr and not result.stdout
    assert set(Path.cwd().iterdir()) == before


def backup(second_state):
    before = fingerprint(SOURCE, WAL)
    directories = set(Path.cwd().iterdir())
    output = subprocess.check_output([SNAPSHOT, SOURCE], text=True, timeout=30)
    assert fingerprint(SOURCE, WAL) == before
    copy = Path(output.rstrip("\n"))
    assert copy.parent.parent == Path.cwd() and copy.parent not in directories
    assert not copy.parent.stat().st_mode & 0o077
    assert list(copy.parent.iterdir()) == [copy]
    digest = fingerprint(copy)
    rows = subprocess.check_output([sys.executable, "-I", "-c", """
import json, rattlesql, sys
print(json.dumps(rattlesql.query(sys.argv[1], "SELECT number, state FROM trials ORDER BY number")))
""", copy], timeout=15)
    assert json.loads(rows) == [[0, "COMPLETE"], [1, second_state]]
    return copy, digest


def winner(snapshot, number, rate, score):
    path, digest = snapshot
    result = subprocess.check_output([REPORT, path, "--json"], timeout=90)
    assert json.loads(result) == {
        "study": "training", "direction": "minimize",
        "winners": [{"number": number, "value": score, "params": {"rate": rate}, "constraints": {}}],
    }
    assert fingerprint(path) == digest and list(path.parent.iterdir()) == [path]


def main():
    if not __debug__ or any(Path.cwd().iterdir()):
        raise RuntimeError("run with assertions in a new private directory")
    refused("missing.db")
    with closing(sqlite3.connect("busy.db")) as locked:
        locked.executescript("CREATE TABLE t(n); BEGIN EXCLUSIVE;")
        before = fingerprint("busy.db")
        refused("busy.db")
        assert fingerprint("busy.db") == before

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    with closing(sqlite3.connect(SOURCE)) as keeper:
        mode = keeper.execute("PRAGMA journal_mode=WAL").fetchone()
        assert mode == ("wal",)
        study = optuna.create_study(study_name="training", storage="sqlite:///training.db")
        assert keeper.execute("SELECT count(*) FROM trials").fetchone() == (0,)
        busy, frames, saved = keeper.execute("PRAGMA wal_checkpoint").fetchone()
        assert not busy and frames == saved
        base = fingerprint(SOURCE)
        for rate in (0.01, 0.02):
            study.enqueue_trial({"rate": rate})
        initial = study.ask()
        initial.suggest_float("rate", 0, 1)
        study.tell(initial, 0.4)
        running = study.ask()
        running.suggest_float("rate", 0, 1)
        running.report(0.1, step=0)
        first = backup("RUNNING")
        winner(first, 0, 0.01, 0.4)
        study.tell(running, 0.1)
        second = backup("COMPLETE")
        winner(second, 1, 0.02, 0.1)
        winner(first, 0, 0.01, 0.4)
        # Only the WAL contains the new trials throughout both snapshots.
        assert fingerprint(SOURCE) == base and WAL.stat().st_size > 32
    print("Live Optuna WAL · winners 0, 1, 0 · first backup unchanged · missing and locked sources refused")


if __name__ == "__main__":
    main()
