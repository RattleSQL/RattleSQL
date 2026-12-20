"""Build the experimental Node-API module and test a local npm install."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory, TemporaryFile
from urllib.request import urlopen

import crash
from fixture import (batch_cases, create, parameter_cases, overlapping_cases,
                     PARALLEL_SQL, REJECTED, FAILURES)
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


def tagged(value):
    if isinstance(value, int):
        return ["integer", str(value)]
    if isinstance(value, float):
        return ["real", value]
    if isinstance(value, bytes):
        return ["blob", value.hex()]
    return value


def public_data(app, env):
    import corpus

    def compare(path, sql, db):
        # A regular temporary file avoids buffering a full scan in either process.
        with TemporaryFile() as data:
            subprocess.run(["node", "corpus.js", path, sql], cwd=app, env=env,
                           stdout=data, timeout=120, check=True)
            data.seek(0)
            for mode in ("path", "image"):
                expected = db.execute(sql)
                if json.loads(data.readline()) != [col[0] for col in expected.description]:
                    raise ValueError(f"Node {mode} column names differ: {sql}")
                for number, row in enumerate(expected, 1):
                    if json.loads(data.readline()) != [tagged(value) for value in row]:
                        raise ValueError(f"Node {mode} row {number} differs: {sql}")
                if json.loads(data.readline()) is not None:
                    raise ValueError(f"Node {mode} unexpected extra rows: {sql}")
            if data.read(1):
                raise ValueError(f"Node trailing output: {sql}")

    shutil.copyfile(SOURCE / "corpus.js", app / "corpus.js")
    print("Also checking Node.js file and image queries, types, headers and cancellation", flush=True)
    corpus.run(compare_consumer=compare)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", action="store_true", help="also test the public snapshots")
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
                        SOURCE / "bridge.c", "-L", package, "-lrattlesql", "-Wl,-rpath,$ORIGIN",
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
        (app / "failures.json").write_text(json.dumps(FAILURES))
        (app / "parameters.json").write_text(json.dumps(dict(valid=valid, rejected=rejected)))
        transfers(app)
        for test in ("test.js", "overlap.js"):
            shutil.copyfile(SOURCE / test, app / test)
            subprocess.run(["node", test], cwd=app, env=env, timeout=30, check=True)
        if args.corpus:
            public_data(app, env)
        with TemporaryDirectory(dir=CACHE) as staging:
            copy = Path(staging) / archive.name
            shutil.copyfile(archive, copy)
            copy.replace(CACHE / archive.name)
        print((CACHE / archive.name).relative_to(ROOT))


if __name__ == "__main__":
    main()
