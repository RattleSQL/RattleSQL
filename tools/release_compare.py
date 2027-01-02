"""Replay the same 36 application requests on the published Linux releases."""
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
PATCH_TAG = "v0.2.1"
PATCH_CLI = "8585a7464dd8e004bb010212125ad89c4a1362183b53bd845f545d88270a11c6"
PATCH_SDK = "488ae75c6151ba9c1e19137fab669877b7360969129eadcfc214f19ce6da4293"
SCHEMA_TAG = "v0.2.2"
SCHEMA_CLI = "01021c7eebf40675c5540cab6bbe58ca0472aa66b5fa4843ceb76fc114ec396f"
SCHEMA_SDK = "ab643ea3ea99119ac548dd1b326480e7ae1d233383f79de327d7ad2d81af2ebc"
WRITER_TAG = "v0.3.0"
WRITER_CLI = "d559b345242f1ec62a413842a2c53bdd0c6ee5afc7bbb521541d9cca5f25b79f"
WRITER_SDK = "3c340120707de1b5e2309ec79f2fc810cf93fc746cb82fbf050fb3c17e5eb294"
BLOB_TAG = "v0.3.1"
BLOB_CLI = "e69c3b30d4d096b1bb994cfd3c24068b1a41bf9ceaccfa00f23cd3b879c53a54"
BLOB_SDK = "c144b3a60d0db355900d8d72ad973b87483266a45e929b83eb33a0a517e4b330"
REPORT_TAG = "v0.3.2"
REPORT_CLI = "78ee4c6b7d88f222f6e91975b1692d34fe786897004870615731abfdd14e7360"
REPORT_SDK = "a3a2cb1b0b66dc7cd608f41c4f52dc2a42cc4e1d69a86d43a7f3f951ac6542e9"
LATEST_TAG = "v0.4.0"
LATEST_CLI = "76f70c57459681f4f0b9ec87c1760561168a31190157252dffe595279ec9271b"
LATEST_SDK = "ef445a19c9621ed9bba21920fef631a258e402bd8d03c0a7110914fe1cc0df4f"
# v0.3.2 gave the snapshot helper an entry point for the wheel. Compare
# each published helper to the corresponding source, independent of main.
ORIGINAL_SNAPSHOT = "e22defd6fa394a77fc37118cb20f20cb15a28bea7f9242860401af6d8ce79dad"
WHEEL_SNAPSHOT = "f09aad32cdef05dc1714e16232b9db0d5cc8f13ea35bc43b84722edf4d39f896"
SNAPSHOTS = {
    **dict.fromkeys((TAG, PATCH_TAG, SCHEMA_TAG, WRITER_TAG, BLOB_TAG), ORIGINAL_SNAPSHOT),
    REPORT_TAG: WHEEL_SNAPSHOT,
    LATEST_TAG: WHEEL_SNAPSHOT,
}
PREVIEWS = {
    TAG: (CLI, SDK),
    PATCH_TAG: (PATCH_CLI, PATCH_SDK),
    SCHEMA_TAG: (SCHEMA_CLI, SCHEMA_SDK),
    WRITER_TAG: (WRITER_CLI, WRITER_SDK),
    BLOB_TAG: (BLOB_CLI, BLOB_SDK),
    REPORT_TAG: (REPORT_CLI, REPORT_SDK),
    LATEST_TAG: (LATEST_CLI, LATEST_SDK),
}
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
    # placeholders. Compare all CLIs to the original bound SQLite cursor.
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


def installed(path, tag):
    # Run in the freshly installed preview, without the checkout's Python driver.
    import catalogue
    import workloads
    app = Path.cwd()
    if not Path(catalogue.rattlesql.__file__).resolve().is_relative_to(app / ".venv") or BINARY != app / "rattlesql":
        raise ValueError("expected the published SDK and CLI")
    node = consumer(app, os.environ)
    # Page visits and decodes can improve on main independently of a
    # published binary. Freeze the tag's counters for all 36 requests.
    recorded = json.loads((ROOT / "tools" / f"{tag}-work.json").read_text())
    for suite, source in (("Chinook", path), ("issues", workloads.tracker(app.parent)),
                          ("airports", corpus.airports(app.parent))):
        before = corpus.fingerprint(source)
        image = source.read_bytes()
        cases = requests(suite)
        if set(recorded[suite]) != {case["name"] for case in cases}:
            raise ValueError(f"{tag} request names changed for {suite}")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for case in cases:
                answer, cost = catalogue.measure(app, os.environ, node, db, source, image, case["sql"], case["params"])
                if not answer or cost != recorded[suite][case["name"]]:
                    raise ValueError(f"SDK mismatch for {case['name']}: {cost}")
        if before != corpus.fingerprint(source):
            raise ValueError(f"{suite} snapshot changed")
        print(f"{tag} · {suite} · {len(cases)} bound requests matched · release counters verified", flush=True)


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


def sdk_archive(tag=TAG, digest=SDK):
    # The upgrade suite deliberately starts with the first published SDK.
    from driver_preview import STEM
    return corpus.source(f"RattleSQL/RattleSQL/releases/download/{tag}/{STEM}.tar.gz",
                         digest, cache_name=f"{tag}-{STEM}.tar.gz", origin="https://github.com/")


def check_sdk(tmp, path, tag, cli_digest, sdk_digest):
    from driver_preview import verify
    app = tmp / "preview"
    app.mkdir()
    binary = compatibility.download(app, tag, cli_digest)
    archive = sdk_archive(tag, sdk_digest)
    verify(archive, app, reference=binary, snapshot_sha256=SNAPSHOTS[tag])
    env = dict(os.environ, RATTLESQL_BIN=str(app / "rattlesql"))
    for key in ("RATTLESQL_LIB", "PYTHONPATH", "LD_LIBRARY_PATH", "NODE_PATH", "NODE_OPTIONS"):
        env.pop(key, None)
    subprocess.run([app / ".venv/bin/python", "-E", "-s", Path(__file__).resolve(), "--installed", path, tag],
                   cwd=app, env=env, check=True, timeout=180)
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=app, check=True)
    return binary


def main(tmp):
    print(f"SQLite {sqlite3.sqlite_version}", flush=True)
    path = tmp / "music.db"
    shutil.copyfile(corpus.chinook(), path)
    music_before = corpus.fingerprint(path)
    binaries = [(compatibility.TAG, compatibility.download(tmp))]
    for tag, (cli, sdk) in PREVIEWS.items():
        root = tmp if tag == TAG else tmp / tag
        root.mkdir(exist_ok=True)
        binaries.append((tag, check_sdk(root, path, tag, cli, sdk)))
    for suite, source in (("Chinook", path), ("issues", tmp / "issues.db"), ("airports", tmp / "airports.db")):
        before = corpus.fingerprint(source)
        compare_literals(suite, source, binaries)
        if before != corpus.fingerprint(source):
            raise ValueError(f"{suite} snapshot changed")
    memory(tmp, path, binaries)
    if corpus.fingerprint(path) != music_before:
        raise ValueError("music snapshot changed")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--installed" and sys.argv[3] in PREVIEWS:
        installed(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) == 1:
        with TemporaryDirectory() as directory:
            main(Path(directory))
    else:
        raise SystemExit("usage: make release-compare")
