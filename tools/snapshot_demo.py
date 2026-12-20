"""Compare a bare file with two SQLite backups taken across a WAL commit."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from corpus import BINARY, ROOT, compare, compare_native, fingerprint

HELPER = ROOT / "examples/snapshot.py"
SQL = "SELECT id, name FROM moons ORDER BY id"
ROWS = [(1, "Io"), (128, "Titan"), (129, "Europa")]


def backup(path, helper):
    wal = Path(str(path) + "-wal")

    def digest():
        # Keep all extra opens in children. Closing another descriptor in
        # this process can release the SQLite writer's POSIX locks.
        return subprocess.check_output(["sha256sum", path, wal], timeout=10)

    before = digest()
    output = subprocess.check_output([sys.executable, helper, path], cwd=path.parent, text=True, timeout=15)
    if digest() != before:
        raise ValueError("backup changed source database or WAL bytes")
    result = Path(output.rstrip("\n"))
    if result.parent.parent != path.parent or list(result.parent.iterdir()) != [result]:
        raise ValueError("expected one file in a fresh snapshot directory")
    if result.read_bytes()[18:20] != b"\x01\x01":
        raise ValueError("expected a rollback-mode header")
    return result


def exercise(release=None, driver=None, node=None, helper=HELPER):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "app #1?.db"
        wal = Path(str(path) + "-wal")
        with closing(sqlite3.connect(path)) as writer:
            writer.executescript("""
                PRAGMA page_size=4096;
                PRAGMA journal_mode=WAL;
                PRAGMA wal_autocheckpoint=0;
                PRAGMA cache_size=4;
                CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE notes(body BLOB);
                INSERT INTO moons VALUES(1,'Io');
                PRAGMA wal_checkpoint(TRUNCATE);
                INSERT INTO moons VALUES(128,'Titan');
            """)
            committed = wal.stat().st_size
            writer.executescript("""
                BEGIN IMMEDIATE;
                INSERT INTO moons VALUES(129,'Europa');
                INSERT INTO notes VALUES(zeroblob(131072));
            """)
            pending = wal.stat().st_size
            if not 0 < committed < pending or writer.execute(SQL).fetchall() != ROWS:
                raise ValueError("expected a committed frame and an uncommitted spill")
            # This deliberately incomplete copy is only a control. The original stays intact.
            bare = Path(tmp) / "alone.db"
            subprocess.run(["cp", path, bare], check=True, timeout=10)
            with closing(sqlite3.connect(bare.as_uri() + "?mode=ro&immutable=1", uri=True)) as isolated:
                if isolated.execute(SQL).fetchall() != ROWS[:1]:
                    raise ValueError("expected only Io before WAL replay")
            first = backup(path, helper)
            initial = fingerprint(first)
            writer.commit()
            second = backup(path, helper)
            if first == second or initial != fingerprint(first):
                raise ValueError("a later commit changed the first backup")

        print(f"SQLite {sqlite3.sqlite_version} · WAL grew from {committed:,} to {pending:,} bytes before commit")
        print("Database file alone       Io")
        print("Writer in transaction     Io, Titan, Europa")
        for snapshot, count in ((first, 2), (second, 3)):
            before = fingerprint(snapshot)
            with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                if db.execute(SQL).fetchall() != ROWS[:count]:
                    raise ValueError("wrong committed rows in backup")
                for binary in ((BINARY, release) if release else (BINARY,)):
                    compare(snapshot, [SQL], db.execute(SQL), binary=binary)
                if driver:
                    compare_native(driver.visit, snapshot, SQL, db.execute(SQL))
                    compare_native(driver.visit_image, snapshot.read_bytes(), SQL, db.execute(SQL))
                if node:
                    node(snapshot, SQL, db)
            if fingerprint(snapshot) != before:
                raise ValueError("reader changed a backup")
            label = "before" if count == 2 else "after"
            print(f"Backup {label:6} commit      " + ", ".join(name for _, name in ROWS[:count]))
        print("The first backup still contains two rows. RattleSQL read only closed snapshots.", flush=True)


if __name__ == "__main__":
    exercise()
