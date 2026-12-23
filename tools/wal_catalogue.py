"""Measure the last visible album title across SQLite WAL restarts."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

import corpus
import upgrade_cases
from dialect import compare
from matrix import BINARY, ROOT, arguments


def check_snapshot(path, requests):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        pair = upgrade_cases.titles(db)
        for request in requests:
            sql, params = request["sql"], request["params"]
            result = subprocess.run([BINARY, path, sql, *arguments(params)], capture_output=True,
                                    text=True, timeout=10)
            if compare(result, db.execute(sql, params), sql) != "match":
                raise ValueError((path.name, request["name"]))
    return pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tiny-cache", action="store_true", help="repeat savepoints with three cache pages")
    args = parser.parse_args()
    requests = json.loads((ROOT / "site/catalogue.json").read_text())
    if len(requests) != 16:
        raise ValueError("review the catalogue requests")
    lengths = {}

    def refuse(paths, sql):
        for path in paths:
            result = subprocess.run([BINARY, path, sql], capture_output=True, timeout=10)
            if result.returncode != 1 or result.stdout or b"journal or WAL" not in result.stderr:
                raise ValueError(f"expected a path refusal for {path}")

    def measure(paths, sql):
        refuse(paths, sql)
        for path in paths:
            # The captured pair lives under <cut>/wal. Damaged twins use their variant name.
            name = path.parent.parent.name if path.parent.name == "wal" else path.parent.name
            lengths[name] = path.with_name(path.name + "-wal").stat().st_size

    print(f"SQLite {sqlite3.sqlite_version} · Chinook · album 1 · savepoint cache {3 if args.tiny_cache else 8} pages")
    print("Writer stopped at          WAL bytes   Recovered title      CLI queries")
    labels = {"pinned": "First commit", "spilled": "Second edit on disk", "second": "Second commit",
              "short": "Copy missing last byte", "flipped": "Copy with one bit flipped",
              "released": "Release savepoint", "replacement": "Commit replacement",
              "trimmed": "Copy without stale frames"}
    observed = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        music = corpus.chinook()
        for cut in upgrade_cases.WAL_CUTS:
            for path in upgrade_cases.interrupted_backup(root / cut, music, measure, cut, root, tiny=args.tiny_cache):
                name = path.stem.removeprefix("restart-")
                _, title = check_snapshot(path, requests)
                observed.append(name)
                print(f"{labels[name]:25} {lengths[name]:10,}   {title:19}  16/16")
    if observed != list(labels) or lengths["short"] + 1 != lengths["second"] or lengths["flipped"] != lengths["second"]:
        raise ValueError(f"unexpected WAL captures: {observed} {lengths}")
    print("All eight offline RattleSQL checkpoints matched SQLite byte for byte.")
    print("\nCompeting writer          Artist             Album                CLI queries")
    reuse = []
    with upgrade_cases.retry_music(music, refuse, lambda *row: reuse.append(row)) as snapshots:
        stages = ("Stale read", "After rollback", "Retry committed", "After restart",
                  "Kill before commit", "Restart before commit", "Kill after commit", "Restart after commit",
                  "Takeover after early kill", "Reopen first remaster", "Takeover after late kill", "Reopen second remaster",
                  "Early kill: checkpoint", "Reuse WAL", "Restart", "New commit 1 byte short",
                  "Late kill: checkpoint", "Reuse WAL", "Restart", "New commit 1 byte short",
                  "Early kill: pinned II", "Fresh III", "Restart III", "Commit III 1 byte short",
                  "Late kill: pinned II", "Fresh III", "Restart III", "Commit III 1 byte short",
                  "Early kill: PASSIVE 1/2", "Restart after 1/2", "PASSIVE 2/2", "Restart after 2/2",
                  "Late kill: PASSIVE 1/2", "Restart after 1/2", "PASSIVE 2/2", "Restart after 2/2",
                  "Early: artist first 1/2", "Restart after 1/2", "Album 2/2", "Restart after 2/2",
                  "Late: artist first 1/2", "Restart after 1/2", "Album 2/2", "Restart after 2/2")
        expected = (upgrade_cases.EDITED, upgrade_cases.SECOND, upgrade_cases.RETRIED, upgrade_cases.RETRIED,
                    upgrade_cases.SECOND, upgrade_cases.SECOND, upgrade_cases.RETRIED, upgrade_cases.RETRIED)
        for cut in ("before", "after"):
            expected += (upgrade_cases.TAKEOVER[cut],) * 2
        for cut in ("before", "after"):
            expected += (upgrade_cases.TAKEOVER[cut], upgrade_cases.REUSED[cut], upgrade_cases.REUSED[cut], upgrade_cases.TAKEOVER[cut])
        for cut in ("before", "after"):
            first, second = upgrade_cases.REUSED[cut], upgrade_cases.FOLLOWUP[cut]
            expected += (first, second, second, first)
        for cut in ("before", "after"):
            expected += (upgrade_cases.REUSED[cut],) + (upgrade_cases.FOLLOWUP[cut],) * 3
        for cut in ("before", "after"):
            artist = "AC/DC (studio)"
            expected += ((artist, upgrade_cases.TAKEOVER[cut][1]),) + ((artist, upgrade_cases.FOLLOWUP[cut][1]),) * 3
        for start in range(28, 44, 4):
            held, restarted = expected[start:start+2]
            expected += (held, restarted, held)
        for label in ("Same early", "Same late", "Split early", "Split late"):
            stages += tuple(f"{label}: {case}" for case in ("1 byte short", "exact", "1 bit wrong"))
        if len(snapshots) != len(stages) or len(expected) != len(stages):
            raise ValueError("missing retry snapshot")
        for path, stage, wanted in zip(snapshots, stages, expected):
            artist, title = check_snapshot(path, requests)
            if (artist, title) != wanted:
                raise ValueError((stage, artist, title))
            print(f"{stage:25} {artist:18} {title:19}  16/16")
    for cut, count, new, stale in reuse:
        print(f"Kill {cut} commit · edits {count}, new frames {new}, stale frames ignored {stale}")
    print("PASSIVE 1/2 · same page: no change · distinct pages: artist only. At 2/2 both matched full replay.")
    print("All retry and reuse checkpoints matched SQLite byte for byte.")


if __name__ == "__main__":
    main()
