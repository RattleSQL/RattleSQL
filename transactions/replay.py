"""Run as the entry point of the offline crash archive. Requires only Python and sqlite3."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def read(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        rows = db.execute("SELECT name, credits FROM accounts ORDER BY id").fetchall()
        if [row[0] for row in rows] != ["Titan", "Europa"]:
            raise ValueError(f"unexpected accounts in {path.name}")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError(f"integrity check failed for {path.name}")
        return [row[1] for row in rows]


def reopen(archive, case):
    name = case["cut"]
    with TemporaryDirectory(prefix="rattlesql-replay-") as tmp:
        db = Path(tmp).resolve() / "transfer.db"
        raw = db.with_name("alone.db")
        pages = archive.read(f"{name}/pages.bin")
        raw.write_bytes(pages)
        db.write_bytes(pages)
        if case["journal"]:
            db.with_name("transfer.db-journal").write_bytes(archive.read(f"{name}/journal.bin"))
        before, after = read(raw), read(db)
        if before != case["raw"] or after != case["reopened"]:
            raise ValueError(f"{name} gave unexpected balances {before} -> {after}")
        if sha256(db.read_bytes()).hexdigest() != case["rattle_sha256"]:
            raise ValueError(f"{name} differs from the file recovered by RattleSQL")
        return before, after


def pair(values):
    a, b = values
    return f"{a} + {b} = {a + b:3}"


def queue_size(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        rows = db.execute("SELECT priority,pk FROM jobs INDEXED BY queue ORDER BY priority DESC,pk").fetchall()
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("queue failed integrity_check")
        return len(rows)


def replay_queue(archive, digest):
    print("\nDelete one of 186 jobs. Kill the writer before commit, then interrupt recovery.")
    print("Last completed step       Pages   File alone       With journal")
    cuts = [("synced", "Writer synced", 5, 185), ("undo-3", "Index root restored", 5, None),
            ("undo-6", "First leaf restored", 6, None), ("undo-7", "Both leaves restored", 7, 186)]
    for cut, label, size, expected in cuts:
        with TemporaryDirectory(prefix="rattlesql-queue-") as tmp:
            db = Path(tmp).resolve() / "transfer.db"
            raw = db.with_name("alone.db")
            pages = archive.read(f"queue/{cut}/pages.bin")
            if len(pages) != size * 4096:
                raise ValueError(f"{cut}: wrong queue length")
            raw.write_bytes(pages)
            db.write_bytes(pages)
            db.with_name("transfer.db-journal").write_bytes(archive.read(f"queue/{cut}/journal.bin"))
            try:
                count = queue_size(raw)
            except sqlite3.DatabaseError as exc:
                # Only the missing-leaf controls should fail. Never accept I/O or lock errors.
                if getattr(exc, "sqlite_errorname", None) != "SQLITE_CORRUPT" and "malformed" not in str(exc):
                    raise
                count = None
            if count != expected:
                raise ValueError(f"{cut}: unexpected bare queue result {count}")
            restored = queue_size(db)
            if restored != 186 or sha256(db.read_bytes()).hexdigest() != digest:
                raise ValueError(f"{cut}: queue differs from uninterrupted recovery")
            alone = "malformed" if count is None else f"{count} jobs"
            print(f"{label:<24} {size:>5}   {alone:<14}   {restored} jobs")
    print("All four restored queues match uninterrupted RattleSQL recovery.")


def main():
    with ZipFile(sys.argv[0]) as archive:
        info = json.loads(archive.read("capture.json"))
        cases = info["cases"]
        print(f"Move 40 credits from Titan to Europa     Local SQLite {sqlite3.sqlite_version}")
        print("SQLite opens a second copy with any surviving journal.")
        previous = None
        for case in cases:
            if case["writer"] != previous:
                previous = case["writer"]
                print(f"\n{previous + ' stopped':<25} File alone       SQLite reopens")
            raw, recovered = reopen(archive, case)
            print(f"{case['label']:<25} {pair(raw)}   ->   {pair(recovered)}")
        print(f"\nAll {len(cases)} recovered files match the recorded RattleSQL hashes.")
        print("Every copy passed integrity_check, including the ones with 60 and 140 credits.")
        print("The transfer survives once the writer deletes the journal.")
        replay_queue(archive, info["queue_sha256"])


if __name__ == "__main__":
    main()
