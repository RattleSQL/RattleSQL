"""Exercise Linux package upgrades from integer-only drivers or the published SDK."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from package import LIB, ROOT
from python_wheel import TAG, VERSION

OLD_PYTHON = "0.0.dev0"
OLD_NODE = "0.0.0-dev.0"
PREVIEW_PYTHON = "0.0.dev1"
PREVIEW_NODE = "0.0.0-dev.1"
NODE = json.loads((ROOT / "bindings/node/package.json").read_text())["version"]


def check_baseline(wheel, tarball):
    # The same dev0 version also shipped in local builds with typed parameters.
    # Check the source files at 585941e before importing either old package.
    with ZipFile(wheel) as py, tarfile.open(tarball) as js:
        if sha256(py.read("rattlesql/__init__.py")).hexdigest() != (
                "f6555d5384d769ee82657eb316c110b221e9004fb0d0f5413c6309b2ce4cfbab"):
            raise ValueError("expected the integer-only Python module at 585941e")
        if sha256(js.extractfile("package/index.js").read()).hexdigest() != (
                "31049fb72f105911b3900bca626649b13a32d4ad8e0c08a04c30b01dce913f71"):
            raise ValueError("expected the integer-only Node module at 585941e")
        if py.read("rattlesql/librattlesql.so") != js.extractfile("package/librattlesql.so").read():
            raise ValueError("old packages contain different engines")


def released_packages(app):
    # Verify the tag's pinned digest before reading either installer. A
    # local build with the same dev1 version need not be the public binary.
    from driver_preview import STEM, contents
    from release_compare import sdk_archive
    files = dict(contents(sdk_archive(), STEM))
    folder = app / "release"
    for kind, name in (("wheels", f"rattlesql-{PREVIEW_PYTHON}-{TAG}.whl"),
                       ("node", f"rattlesql-{PREVIEW_NODE}.tgz")):
        (folder / kind).mkdir(parents=True)
        (folder / kind / name).write_bytes(files[name])
    library = files["c/lib/librattlesql.so"]
    with ZipFile(folder / "wheels" / f"rattlesql-{PREVIEW_PYTHON}-{TAG}.whl") as wheel:
        if wheel.read("rattlesql/librattlesql.so") != library:
            raise ValueError("expected the same C library in the published Python wheel")
    return folder, library


def group_probe(app, db):
    # Cross the old buffer limit. One bucket is NULL and one has no
    # qualifying rows for its filtered count. Save the typed SQLite answer.
    db.executescript("""CREATE TABLE events(n INTEGER);
        WITH RECURSIVE s(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM s WHERE i<65536)
        INSERT INTO events SELECT nullif(i,0) FROM s;""")
    sql = ("SELECT n BETWEEN ? AND ? AS fits,count(*) AS events,count(*) FILTER (WHERE n<=?) AS early "
           "FROM events GROUP BY 1 ORDER BY 1")
    params = [1, 50000, 10000]
    cursor = db.execute(sql, params)
    rows = cursor.fetchall()
    if rows != [(None, 1, 0), (0, 15536, 0), (1, 50000, 10000)]:
        raise ValueError("unexpected SQLite counts")
    (app / "groups.json").write_text(json.dumps(dict(sql=sql, params=params, rows=rows,
                                                     columns=[d[0] for d in cursor.description])))


def verify(app, previous):
    preview = previous is None
    env = os.environ.copy()
    for key in ("PYTHONPATH", "NODE_PATH", "NODE_OPTIONS", "RATTLESQL_LIB", "LD_LIBRARY_PATH"):
        env.pop(key, None)

    def run(*args, **overrides):
        subprocess.run(args, cwd=app, env=env | overrides, check=True, timeout=90)

    with closing(sqlite3.connect(app / "test.db")) as db:
        db.executescript("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, bytes BLOB);"
                         "INSERT INTO t VALUES(128,'Titan',X'00FF'),(42,NULL,NULL);")
        if preview:
            group_probe(app, db)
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
        if py_version == OLD_PYTHON:
            check_baseline(wheel, tarball)
        run(*pip, "install", "--upgrade", "--no-index", "--no-deps", "--no-cache-dir", wheel)
        run(*npm, "install", tarball)

    def check(py_version, js_version, mode, *probe, **overrides):
        run(*python, ROOT / "bindings/upgrade.py", py_version, mode, *probe, **overrides)
        run("node", "upgrade.js", js_version, mode, *probe, **overrides)

    if preview:
        py_version, js_version = PREVIEW_PYTHON, PREVIEW_NODE
        if py_version == VERSION or js_version == NODE:
            raise ValueError("an upgrade requires distinct package versions")
        folder, released = released_packages(app)
        install(folder, py_version, js_version)
        result = "v0.2.0 SDK, four driver/library combinations and 65,537 rows"
    else:
        py_version, js_version = OLD_PYTHON, OLD_NODE
        result = "old ABI and stale library rejection"
        install(previous, OLD_PYTHON, OLD_NODE)
        bridge = app / "node_modules/rattlesql/bridge.node"
        imports = subprocess.check_output(["nm", "-D", "--undefined-only", bridge], text=True, env=env)
        symbols = [line.split()[-1] for line in imports.splitlines() if "rattlesql_" in line]
        if symbols != ["rattlesql_select_v0"]:
            raise ValueError(f"expected integer-only Node bridge, found {symbols}")
        check(OLD_PYTHON, OLD_NODE, "old")
    old = app / "previous"
    old.mkdir()
    old_lib = old / "librattlesql.so"
    shutil.copyfile(app / "node_modules/rattlesql/librattlesql.so", old_lib)
    if preview:
        if old_lib.read_bytes() != released:
            raise ValueError("expected the published SDK engine")
        check(py_version, js_version, "new", "released")
    # Keep the installed Python module and compiled Node bridge while
    # substituting the new C library. Then upgrade both packages in place.
    library = LIB.resolve(strict=True)
    probe = ("current",) if preview else ()
    check(py_version, js_version, str(library), *probe,
          RATTLESQL_LIB=str(library), LD_LIBRARY_PATH=str(library.parent))
    install(ROOT / ".local", VERSION, NODE)
    if preview:
        check(VERSION, NODE, str(old_lib), "released", RATTLESQL_LIB=str(old_lib), LD_LIBRARY_PATH=str(old))
    else:
        stale_imports(run, python, old_lib)
    check(VERSION, NODE, "new", *probe)
    run(*pip, "uninstall", "-y", "rattlesql")
    run(*python, "-c", "import importlib.util; assert importlib.util.find_spec('rattlesql') is None")
    run(*npm, "uninstall", "rattlesql")
    if (app / "node_modules/rattlesql").exists() or (app / "test.db").read_bytes() != original:
        raise SystemExit("Incomplete removal or modified snapshot")
    print(f"Python {py_version} → {VERSION} and Node {js_version} → {NODE} · {result}, upgrade and removal passed")


def stale_imports(run, python, old_lib):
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
""", LD_LIBRARY_PATH=str(old_lib.parent))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="start from the published v0.2.0 SDK")
    preview = parser.parse_args().preview
    if not preview and not os.getenv("RATTLESQL_PREVIOUS"):
        raise SystemExit("Set RATTLESQL_PREVIOUS to the .local directory built at 585941e")
    with TemporaryDirectory(prefix="rattlesql-upgrade-") as tmp:
        verify(Path(tmp), None if preview else Path(os.environ["RATTLESQL_PREVIOUS"]).resolve())
