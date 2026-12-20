"""Build the experimental Node-API module and test a local npm install."""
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
from fixture import create
from package import ROOT, notices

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
    CACHE.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="rattlesql-node-") as tmp:
        base = Path(tmp)
        package, app = base / "package", base / "consumer"
        package.mkdir()
        app.mkdir()
        include(base)
        for name in ("index.js", "index.d.ts", "package.json", "README.md"):
            shutil.copyfile(SOURCE / name, package / name)
        shutil.copyfile(ROOT / "bazel-bin/bindings/librattlesql.so", package / "librattlesql.so")
        shutil.copyfile(ROOT / "LICENSE", package / "LICENSE")
        for name, data in [("third_party/turso/LICENSE.md", (ROOT / "third_party/turso/LICENSE.md").read_bytes()),
                           *notices()]:
            target = package / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        subprocess.run([*shlex.split(os.getenv("CC", "cc")), "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-O2", "-pthread", "-shared", "-fPIC", "-I", ROOT / "bindings", "-I", base,
                        SOURCE / "bridge.c", "-L", package, "-lrattlesql", "-Wl,-rpath,$ORIGIN",
                        "-o", package / "bridge.node"], check=True)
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
        transfers(app)
        shutil.copyfile(SOURCE / "test.js", app / "test.js")
        subprocess.run(["node", "test.js"], cwd=app, env=env, timeout=30, check=True)
        shutil.copyfile(archive, CACHE / archive.name)
        print((CACHE / archive.name).relative_to(ROOT))


if __name__ == "__main__":
    main()
