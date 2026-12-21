"""Replay the same 36 application requests on the two published Linux releases."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

import compatibility
import corpus
from dialect import compare
import footprint
from matrix import ROOT, BINARY
from node_corpus import consumer

TAG = "v0.2.0"
CLI = "958533ab59876d5a3066755a1a108235066316bad11cd521007eaf91d51443db"
SDK = "b0a7acd2571e6bccf668418bdbec35afd50cb782665ee3905b4c04e1d5426d63"
OLD_MATCHES = {
    "Chinook": {"artist", "track", "missing track"},
    "issues": {"issue detail"},
    "airports": set(),
}


def requests(suite):
    if suite == "Chinook":
        cases = json.loads((ROOT / "site/catalogue.json").read_text())
        count = 16
    else:
        cases = json.loads((ROOT / "site/workloads.json").read_text())[suite]
        count = 10
    if len(cases) != count or len({case["name"] for case in cases}) != count:
        raise ValueError(f"expected the original {count} {suite} requests")
    return cases


def literal(db, sql, params):
    # v0.1.0 predates binding. Only expand the fixed fixture's anonymous
    # placeholders. Compare both CLIs to the original bound SQLite cursor.
    parts = sql.split("?")
    if len(parts) != len(params) + 1:
        raise ValueError("expected simple anonymous parameters")
    return parts[0] + "".join(db.execute("SELECT quote(?)", [v]).fetchone()[0] + tail
                              for v, tail in zip(params, parts[1:]))


def compare_literals(suite, path, binaries):
    cases = requests(suite)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for tag, binary in binaries:
            matched = set()
            for case in cases:
                sql = literal(db, case["sql"], case["params"])
                run = subprocess.run([binary, path, sql], capture_output=True, text=True, timeout=10)
                verdict = compare(run, db.execute(case["sql"], case["params"]), sql)
                if verdict == "match":
                    matched.add(case["name"])
                elif verdict is not None or run.stderr.strip() not in {
                    "rattlesql: expected a rowid or INTEGER PRIMARY KEY",
                    "rattlesql: unsupported SQL or table definition",
                    "rattlesql: unsupported trailing syntax",
                }:
                    raise ValueError(f"unexpected outcome for {tag} {case['name']}: {run}")
            expected = OLD_MATCHES[suite] if tag == compatibility.TAG else {c["name"] for c in cases}
            if matched != expected:
                raise ValueError(f"{tag} changed: {matched ^ expected}")
            print(f"{tag} · {suite} · {len(matched)}/{len(cases)} exact matches · "
                  f"{len(cases)-len(matched)} refusals", flush=True)


def installed(path):
    # Run in the freshly installed preview, without the checkout's Python driver.
    import catalogue
    import workloads
    app = Path.cwd()
    if not Path(catalogue.rattlesql.__file__).resolve().is_relative_to(app / ".venv") or BINARY != app / "rattlesql":
        raise ValueError("expected the published SDK and CLI")
    node = consumer(app, os.environ)
    # Page visits and decodes can improve on main independently of a
    # published binary. Freeze the tag's counters for all 36 requests.
    recorded = json.loads((ROOT / "tools" / f"{TAG}-work.json").read_text())
    for suite, source in (("Chinook", path), ("issues", workloads.tracker(app.parent)),
                          ("airports", corpus.airports(app.parent))):
        before = corpus.fingerprint(source)
        image = source.read_bytes()
        cases = requests(suite)
        if set(recorded[suite]) != {case["name"] for case in cases}:
            raise ValueError(f"{TAG} request names changed for {suite}")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for case in cases:
                answer, cost = catalogue.measure(app, os.environ, node, db, source, image, case["sql"], case["params"])
                if not answer or cost != recorded[suite][case["name"]]:
                    raise ValueError(f"SDK mismatch for {case['name']}: {cost}")
        if before != corpus.fingerprint(source):
            raise ValueError(f"{suite} snapshot changed")
        print(f"{TAG} · {suite} · {len(cases)} bound requests matched · release counters verified", flush=True)


def memory(tmp, path, binaries):
    monitor = tmp / "peak"
    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", ROOT / "tools/peak.c", "-o", monitor], check=True)
    deep = tmp / "deep.db"
    depth, pages = footprint.deep(deep)
    before = corpus.fingerprint(deep)
    print(f"{footprint.ROWS:,} events · {depth} levels · {pages:,} table pages")
    print("Query             Decoded  Table pages     KiB p50    Peaks (KiB)")
    for tag, binary in binaries:
        print(tag)
        footprint.measure(monitor, path, "Chinook", "SELECT TrackId FROM Track WHERE TrackId=1",
                          1, 2, "[1]\n", binary=binary)
        footprint.measure(monitor, deep, "Point", "SELECT id FROM events WHERE id=999999",
                          1, depth, "[999999]\n", binary=binary)
        footprint.measure(monitor, deep, "Count", "SELECT count(*) FROM events",
                          0, pages, f"[{footprint.ROWS}]\n", binary=binary)
    if before != corpus.fingerprint(deep):
        raise ValueError("event snapshot changed")


def sdk_archive():
    from driver_preview import STEM
    return corpus.source(f"RattleSQL/RattleSQL/releases/download/{TAG}/{STEM}.tar.gz",
                         SDK, cache_name=f"{TAG}-{STEM}.tar.gz", origin="https://github.com/")


def main(tmp):
    from driver_preview import verify
    print(f"SQLite {sqlite3.sqlite_version}", flush=True)
    app = tmp / "preview"
    app.mkdir()
    path = tmp / "music.db"
    shutil.copyfile(corpus.chinook(), path)
    music_before = corpus.fingerprint(path)
    binary = compatibility.download(app, TAG, CLI)
    binaries = [(compatibility.TAG, compatibility.download(tmp)), (TAG, binary)]
    archive = sdk_archive()
    verify(archive, app, reference=binary)
    env = dict(os.environ, RATTLESQL_BIN=str(app / "rattlesql"))
    for key in ("RATTLESQL_LIB", "PYTHONPATH", "LD_LIBRARY_PATH", "NODE_PATH", "NODE_OPTIONS"):
        env.pop(key, None)
    subprocess.run([app / ".venv/bin/python", "-E", "-s", Path(__file__).resolve(), "--installed", path],
                   cwd=app, env=env, check=True, timeout=180)
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=app, check=True)
    for suite, source in (("Chinook", path), ("issues", tmp / "issues.db"), ("airports", tmp / "airports.db")):
        before = corpus.fingerprint(source)
        compare_literals(suite, source, binaries)
        if before != corpus.fingerprint(source):
            raise ValueError(f"{suite} snapshot changed")
    memory(tmp, path, binaries)
    if corpus.fingerprint(path) != music_before:
        raise ValueError("music snapshot changed")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--installed":
        installed(Path(sys.argv[2]))
    elif len(sys.argv) == 1:
        with TemporaryDirectory() as directory:
            main(Path(directory))
    else:
        raise SystemExit("usage: make release-compare")
