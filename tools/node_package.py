"""Build the experimental Node-API module and test a local npm install."""
import argparse
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import crash
from node_corpus import compare_batch, consumer, tagged
from fixture import (batch_cases, create, cursor_snapshots, mixed_snapshots, parameter_cases, overlapping_cases,
                     pending_snapshot, rank_snapshots, recovered_queue, PARALLEL_SQL, REJECTED, DATA_ERRORS, FAILURES)
from package import ROOT, inspect_library, license_files, shared_library

CACHE = ROOT / ".local/node"
SOURCE = ROOT / "bindings/node"
HEADERS = "node-v22.14.0-headers.tar.gz"
DIGEST = "715aedf641a024efdeeccd545ce4acdc4759155e08c32efdfe9069921fcfa86b"


def include(path):
    archive = CACHE / HEADERS
    if not archive.is_file():
        with urlopen("https://nodejs.org/dist/v22.14.0/" + HEADERS, timeout=60) as response:
            data = response.read()
        if sha256(data).hexdigest() != DIGEST:
            raise ValueError("unexpected Node headers")
        archive.write_bytes(data)
    if sha256(archive.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("unexpected cached Node headers")
    with tarfile.open(archive) as tar:
        for name in ("node_api.h", "node_api_types.h", "js_native_api.h", "js_native_api_types.h"):
            (path / name).write_bytes(tar.extractfile("node-v22.14.0/include/node/" + name).read())


def transfers(app):
    cases = []
    for cut in crash.CUTS:
        folder = app / cut
        folder.mkdir()
        crash.stop_at(folder, cut)
        sqlite = crash.fork(folder, "sqlite")
        rattle = crash.fork(folder, "rattle")
        expected = crash.sqlite(sqlite / "transfer.db")
        crash.recover(rattle)
        crash.require((rattle / "transfer.db").read_bytes() == (sqlite / "transfer.db").read_bytes(),
                      "recovery paths differ")
        cases.append(dict(cut=cut, journal=(folder / "transfer.db-journal").exists(), expected=expected))
    (app / "transfers.json").write_text(json.dumps(dict(sql=crash.SQL, cases=cases)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", action="store_true", help="also test the public snapshots")
    parser.add_argument("--catalogue", action="store_true", help="also compare the Chinook workload")
    parser.add_argument("--summaries", action="store_true", help="check scalar and grouped summaries on a million rows")
    parser.add_argument("--text-seeks", action="store_true", help="only the indexed text pages of the million-row suite")
    parser.add_argument("--music", action="store_true", help="measure the Python and TypeScript examples")
    parser.add_argument("--turso-compare", action="store_true", help="also run the pinned Turso engine")
    parser.add_argument("--workloads", action="store_true", help="compare issue tracking and airport queries")
    parser.add_argument("--record-workloads", action="store_true", help="refresh the two workload reports")
    args = parser.parse_args()
    CACHE.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="rattlesql-node-") as tmp:
        base = Path(tmp)
        package, app = base / "package", base / "consumer"
        package.mkdir()
        app.mkdir()
        include(base)
        for name in ("index.js", "index.d.ts", "package.json", "README.md"):
            shutil.copyfile(SOURCE / name, package / name)
        (package / "librattlesql.so").write_bytes(shared_library())
        for name, data in license_files().items():
            target = package / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        subprocess.run([*shlex.split(os.getenv("CC", "cc")), "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-O2", "-pthread", "-shared", "-fPIC", "-I", ROOT / "bindings", "-I", base,
                        # Resolve the C ABI during require(). Lazy resolution can terminate
                        # Node on the first query if a different engine is already loaded.
                        SOURCE / "bridge.c", "-L", package, "-lrattlesql", "-Wl,-z,now,-rpath,$ORIGIN",
                        "-o", package / "bridge.node"], check=True)
        inspect_library(package / "bridge.node", node=True)
        env = os.environ.copy()
        for name in ("NODE_PATH", "NODE_OPTIONS", "LD_LIBRARY_PATH"):
            env.pop(name, None)
        npm = ["npm", "--offline", "--no-fund", "--no-audit", "--ignore-scripts", "--no-update-notifier"]
        subprocess.run([*npm, "pack", "--silent"], cwd=package, env=env, timeout=60, check=True)
        archive, = package.glob("*.tgz")
        (app / "package.json").write_text('{"private":true}')
        subprocess.run([*npm, "install", archive], cwd=app, env=env, timeout=60, check=True)
        if compiler := os.getenv("RATTLESQL_TSC"):
            shutil.copyfile(SOURCE / "types.ts", app / "types.ts")
            subprocess.run([compiler, "--strict", "--module", "node16", "--target", "es2022", "--noEmit",
                            "types.ts"], cwd=app, env=env, timeout=30, check=True)
        create(app / "星.db")
        batch_cases(app / "batch.db")
        workers = [[params, [[str(i), text, blob.hex()] for i, text, blob in rows]]
                   for params, rows in overlapping_cases(app / "batch.db")]
        (app / "overlap.json").write_text(json.dumps(dict(sql=PARALLEL_SQL, workers=workers)))
        cases = parameter_cases(app / "params.db")
        valid = [[sql, list(map(tagged, params)), names, [list(map(tagged, row)) for row in rows]]
                 for sql, params, names, rows in cases]
        rejected = [[sql, list(map(tagged, params))] for sql, params in REJECTED]
        failures = [[sql, list(map(tagged, params)), code] for sql, params, code in FAILURES]
        (app / "failures.json").write_text(json.dumps(failures))
        data_errors = [[sql, list(map(tagged, params)), name] for sql, params, name in DATA_ERRORS]
        (app / "parameters.json").write_text(json.dumps(dict(valid=valid, rejected=rejected, dataErrors=data_errors)))
        transfers(app)
        for test in ("test.js", "overlap.js"):
            shutil.copyfile(SOURCE / test, app / test)
            # test.js walks million-row series for both paths and images.
            # Keep the shorter deadline for the worker overlap check.
            limit = 180 if test == "test.js" else 30
            subprocess.run(["node", test], cwd=app, env=env, timeout=limit, check=True)
        compare = consumer(app, env)

        def refuse_journal(path, sql):
            subprocess.run(["node", "corpus.js", path, sql, "[]", "RSQL_OPEN", "path"],
                           cwd=app, env=env, timeout=15, check=True)

        recovered_queue(app, compare, refuse_journal)
        pending_snapshot(app, compare, refuse_journal)
        cursor_snapshots(app, partial(compare_batch, app, env))
        mixed_snapshots(app, compare)
        rank_snapshots(app, compare, refuse_journal)
        if args.catalogue or args.music:
            import catalogue
            catalogue.run(app, env)
        if args.summaries:
            import scale
            scale.check_summaries(app, env)
        elif args.text_seeks:
            import scale
            scale.check_index_pages(app, env, compare, text_only=True)
        if args.music:
            import music_bench
            music_bench.run(app, env, os.getenv("RATTLESQL_TSC") or shutil.which("tsc"))
        if args.turso_compare:
            import turso_compare
            turso_compare.run(app, env)
        if args.workloads or args.record_workloads:
            import workloads
            workloads.run(app, env, record=args.record_workloads)
        if args.corpus:
            import corpus
            corpus.run(compare_consumer=compare)
        with TemporaryDirectory(dir=CACHE) as staging:
            copy = Path(staging) / archive.name
            shutil.copyfile(archive, copy)
            copy.replace(CACHE / archive.name)
        print((CACHE / archive.name).relative_to(ROOT))


if __name__ == "__main__":
    main()
