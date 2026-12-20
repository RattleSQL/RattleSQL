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


def main():
    with ZipFile(sys.argv[0]) as archive:
        cases = json.loads(archive.read("capture.json"))["cases"]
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


if __name__ == "__main__":
    main()
