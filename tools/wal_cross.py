"""Cross-check captured catalogue WAL files using two Python SQLite builds and offline replay."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import corpus
import crash
import upgrade_cases
import wal_capture

# The reader always works on its own copy and rebuilds the WAL index from scratch.
READER = """
import json, sqlite3
db = sqlite3.connect("file:copy.db?mode=rw", uri=True, timeout=0)
artist = db.execute("SELECT Name FROM Artist WHERE ArtistId=1").fetchone()[0]
album = db.execute("SELECT Title FROM Album WHERE AlbumId=1").fetchone()[0]
if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
    raise ValueError("bad integrity check")
if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() != (0, 0, 0):
    raise ValueError("checkpoint failed")
db.close()
print(json.dumps([sqlite3.sqlite_version, artist, album]))
"""


def capture(python, seed, tiny):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copyfile(seed, root / "seed.db")
        mode = "--tiny-worker" if tiny else "--savepoint-worker"
        with crash.child(root, str(Path(upgrade_cases.__file__).resolve()), mode, writer=python) as worker:
            log = root / "wal/live.db-wal"
            crash.step(worker, "pinned")
            first = log.read_bytes()
            crash.resume(worker)
            crash.step(worker, "spilled")
            upgrade_cases.check_spill(first, log.read_bytes())
            crash.resume(worker)
            crash.step(worker, "released")
            crash.resume(worker)
            crash.step(worker, "replacement")
            crash.kill(worker)
        return (root / "wal/live.db").read_bytes(), log.read_bytes()


def reopen(python, base, wal, expected):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "copy.db"
        path.write_bytes(base)
        (Path(tmp) / "copy.db-wal").write_bytes(wal)
        output = subprocess.check_output([python, "-I", "-c", READER], cwd=tmp, text=True, timeout=15)
        version, artist, album = json.loads(output)
        crash.require(path.read_bytes() == expected, f"SQLite {version} differs from offline checkpoint")
        return version, (artist, album)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", help="Python interpreter linked to another SQLite build")
    parser.add_argument("--small", action="store_true", help="use the offline two-row catalogue")
    args = parser.parse_args()
    runtimes = [sys.executable, str(Path(args.peer).resolve(strict=True))]
    versions = [subprocess.check_output([p, "-I", "-c", "import sqlite3;print(sqlite3.sqlite_version)"],
                                        text=True, timeout=10).strip() for p in runtimes]
    if versions[0] == versions[1]:
        parser.error("choose two distinct SQLite versions")
    with TemporaryDirectory() as tmp:
        if args.small:
            seed = Path(tmp) / "music.db"
            upgrade_cases.small_catalogue(seed)
        else:
            seed = corpus.chinook()
        print(f"{seed.name} · {seed.stat().st_size:,} bytes")
        compare(seed, runtimes, versions)


def compare(seed, runtimes, versions):
    failures = []
    print("Cache   Writer    Reader    Recovered title    Checkpoint vs RattleSQL")
    for tiny in (False, True):
        for writer, version in zip(runtimes, versions):
            base, wal = capture(writer, seed, tiny)
            image = wal_capture.replay(base, wal)
            for reader in runtimes:
                peer, titles = reopen(reader, base, wal, image)
                cache = 3 if tiny else 8
                print(f"{cache:5}   {version:9} {peer:9} {titles[1]:18} identical", flush=True)
                if titles != upgrade_cases.REPLACEMENT:
                    failures.append((cache, version, peer, titles))
    if failures:
        raise SystemExit(f"Missing committed replacement in {len(failures)} cases: {failures}")


if __name__ == "__main__":
    main()
