"""Exercise local package upgrades from the last integer-only drivers on Linux."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from package import LIB, ROOT
from python_wheel import TAG, VERSION

OLD_PYTHON = "0.0.dev0"
OLD_NODE = "0.0.0-dev.0"
NODE = json.loads((ROOT / "bindings/node/package.json").read_text())["version"]


def verify(app, previous):
    env = os.environ.copy()
    for key in ("PYTHONPATH", "NODE_PATH", "NODE_OPTIONS", "RATTLESQL_LIB", "LD_LIBRARY_PATH"):
        env.pop(key, None)

    def run(*args, **overrides):
        subprocess.run(args, cwd=app, env=env | overrides, check=True, timeout=90)

    with closing(sqlite3.connect(app / "test.db")) as db:
        db.executescript("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, bytes BLOB);"
                         "INSERT INTO t VALUES(128,'Titan',X'00FF'),(42,NULL,NULL);")
    original = (app / "test.db").read_bytes()
    venv = app / "venv"
    run(os.getenv("RATTLESQL_PYTHON", sys.executable), "-I", "-m", "venv", "--without-pip", venv)
    pip = [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", venv, "-q"]
    npm = ["npm", "--offline", "--ignore-scripts", "--no-fund", "--no-audit", "--no-update-notifier", "--silent"]
    python = [venv / "bin/python", "-I"]
    (app / "package.json").write_text('{"private":true}')
    shutil.copyfile(ROOT / "bindings/node/upgrade.js", app / "upgrade.js")

    def install(folder, py_version, js_version):
        wheel = folder / "wheels" / f"rattlesql-{py_version}-{TAG}.whl"
        tarball = folder / "node" / f"rattlesql-{js_version}.tgz"
        if not wheel.is_file() or not tarball.is_file():
            raise SystemExit(f"Build both packages first. Expected {wheel} and {tarball}")
        run(*pip, "install", "--upgrade", "--no-index", "--no-deps", "--no-cache-dir", wheel)
        run(*npm, "install", tarball)

    def check(py_version, js_version, mode, **overrides):
        run(*python, ROOT / "bindings/upgrade.py", py_version, mode, **overrides)
        run("node", "upgrade.js", js_version, mode, **overrides)

    install(previous, OLD_PYTHON, OLD_NODE)
    check(OLD_PYTHON, OLD_NODE, "old")
    old = app / "previous"
    old.mkdir()
    old_lib = old / "librattlesql.so"
    shutil.copyfile(app / "node_modules/rattlesql/librattlesql.so", old_lib)
    # Exercise the original, already compiled Node bridge against the new C ABI.
    library = LIB.resolve(strict=True)
    check(OLD_PYTHON, OLD_NODE, str(library), RATTLESQL_LIB=str(library), LD_LIBRARY_PATH=str(library.parent))
    install(ROOT / ".local", VERSION, NODE)
    # A stale library must be a catchable import error, even before a first query.
    run(*python, "-c", """
try:
    import rattlesql
except ImportError as exc:
    if "rattlesql_select_v1" not in str(exc):
        raise
else:
    raise RuntimeError("loaded an incompatible engine")
""", RATTLESQL_LIB=str(old_lib))
    run("node", "-e", """
require('node:assert/strict').throws(() => require('rattlesql'), {
    code: 'ERR_DLOPEN_FAILED', message: /rattlesql_select_v1/
});
""", LD_LIBRARY_PATH=str(old))
    check(VERSION, NODE, "new")
    run(*pip, "uninstall", "-y", "rattlesql")
    run(*python, "-c", "import importlib.util; assert importlib.util.find_spec('rattlesql') is None")
    run(*npm, "uninstall", "rattlesql")
    if (app / "node_modules/rattlesql").exists() or (app / "test.db").read_bytes() != original:
        raise SystemExit("Incomplete removal or modified snapshot")
    print(f"Python {OLD_PYTHON} → {VERSION} and Node {OLD_NODE} → {NODE} · "
          "old ABI, stale library rejection, upgrade and removal passed")


if __name__ == "__main__":
    if not os.getenv("RATTLESQL_PREVIOUS"):
        raise SystemExit("Set RATTLESQL_PREVIOUS to the .local directory built at 585941e")
    with TemporaryDirectory(prefix="rattlesql-upgrade-") as tmp:
        verify(Path(tmp), Path(os.environ["RATTLESQL_PREVIOUS"]).resolve())
