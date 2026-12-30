"""Stage the Linux development wheel only after a clean offline installation."""
import base64
import csv
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import sqlite3
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from package import ROOT, license_files, shared_library

VERSION = "0.0.dev2"
TAG = "py3-none-linux_x86_64"
STEM = f"rattlesql-{VERSION}"
DIST = f"{STEM}.dist-info"
MODULES = {name: ROOT / "bindings/rattlesql" / name for name in (
    "__init__.py", "shadow.py", "dialect.py", "study.py", "django/__init__.py", "django/base.py",
)}
# Keep one standalone SQLite helper for the source tree, CLI, SDK and wheel.
MODULES["snapshot.py"] = ROOT / "examples/snapshot.py"
ENTRY_POINTS = (b"[sqlalchemy.dialects]\nsqlite.rattlesql = rattlesql.dialect:RattleSQLDialect\n"
                b"[console_scripts]\nrattlesql-study = rattlesql.study:main\n"
                b"rattlesql-snapshot = rattlesql.snapshot:main\n")


def entries():
    for name, source in MODULES.items():
        yield f"rattlesql/{name}", source.read_bytes()
    yield "rattlesql/librattlesql.so", shared_library()
    yield "rattlesql/rattlesql.h", (ROOT / "bindings/rattlesql.h").read_bytes()
    yield f"{DIST}/WHEEL", f"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: {TAG}\n".encode()
    yield f"{DIST}/entry_points.txt", ENTRY_POINTS
    licenses = license_files()
    metadata = (f"Metadata-Version: 2.4\nName: rattlesql\nVersion: {VERSION}\n"
                "Summary: Experimental read-only SQLite snapshot reader for Linux x86-64 with AVX2\n"
                "Provides-Extra: django\n"
                "Requires-Dist: Django==6.0.11; extra == 'django'\n"
                "Provides-Extra: optuna\n"
                "Requires-Dist: optuna==5.1.0; extra == 'optuna'\n"
                "Requires-Dist: SQLAlchemy==2.1.10; extra == 'optuna'\n"
                "Requires-Python: >=3.10\nProject-URL: Source, https://github.com/RattleSQL/RattleSQL\n")
    metadata += "".join(f"License-File: {name}\n" for name in licenses)
    yield f"{DIST}/METADATA", metadata.encode()
    for name, data in licenses.items():
        yield f"{DIST}/licenses/{name}", data


def pack(path, files, dist):
    # PEP 427. The native library is already linked by Bazel. No extension
    # build or Python ABI dependency. Fix timestamps and order for repeatability.
    record = StringIO()
    rows = csv.writer(record, lineterminator="\n")
    with ZipFile(path, "w") as archive:
        for name, data in files:
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
            digest = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
            rows.writerow([name, "sha256=" + digest, len(data)])
        name = f"{dist}/RECORD"
        rows.writerow([name, "", ""])
        archive.writestr(ZipInfo(name), record.getvalue(), compress_type=ZIP_DEFLATED)


def verify(folder, wheel, version=VERSION, *, shadow=False):
    env = os.environ.copy()
    for key in ("PYTHONPATH", "RATTLESQL_LIB", "LD_LIBRARY_PATH"):
        env.pop(key, None)

    def run(*command):
        subprocess.run(command, cwd=folder, env=env, timeout=90, check=True)

    venv = folder / "venv"
    python = venv / "bin/python"
    run(os.environ.get("RATTLESQL_PYTHON", sys.executable), "-I", "-m", "venv", "--without-pip", venv)
    pip = [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", venv]
    run(*pip, "install", "--no-index", "--no-cache-dir", "--no-deps", wheel)
    # Only the fixture producer imports sqlite3. The installed consumer runs
    # separately with no checkout, network, site overrides or SQLite imports.
    db = sqlite3.connect(folder / "snapshot.db")
    try:
        db.executescript("CREATE TABLE moons(id INTEGER PRIMARY KEY,name TEXT);"
                         "INSERT INTO moons VALUES(128,'Titan'),(1,'Io');")
    finally:
        db.close()
    shutil.copyfile(ROOT / "bindings/installed.py", folder / "installed.py")
    run(python, "-I", "installed.py", version)
    with ZipFile(wheel) as archive:
        snapshot = "rattlesql/snapshot.py" in archive.namelist()
    if snapshot:
        # Exercise the installed console script without importing SQLite in
        # the native consumer. An older repacked wheel may lack this helper.
        command = python.with_name("rattlesql-snapshot")
        path = Path(subprocess.check_output([command, "snapshot.db"], cwd=folder,
                                            env=env, timeout=30, text=True).rstrip("\n"))
        if path.parent.parent != folder or path.parent.stat().st_mode & 0o077 or list(path.parent.iterdir()) != [path]:
            raise ValueError("expected one closed backup in a new private directory")
        run(python, "-I", "-c", """
import rattlesql, sys
assert rattlesql.query(sys.argv[1], 'SELECT id FROM moons ORDER BY id') == [(1,), (128,)]
assert "sqlite3" not in sys.modules
""", path)
    if shadow:
        # Loading sqlite3 here must be opt-in. Keep installed.py independent.
        run(python, "-I", "-c", """
import rattlesql.shadow as sqlite3
db = sqlite3.connect("snapshot.db")
assert db.execute("SELECT name FROM moons WHERE id=?", (128,)).fetchall() == [("Titan",)]
assert db.shadow_report()[0]["same" if hasattr(db, "serialize") else "refused"] == 1
db.close()
""")
    run(*pip, "uninstall", "-y", "rattlesql")
    if any(python.with_name(tool).exists() for tool in ("rattlesql-snapshot", "rattlesql-study")):
        raise ValueError("uninstall left a RattleSQL console script")
    run(python, "-I", "-c", "import importlib.util; assert importlib.util.find_spec('rattlesql') is None")


def main():
    dest = ROOT / ".local/wheels"
    dest.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        path = Path(tmp) / f"{STEM}-{TAG}.whl"
        pack(path, entries(), DIST)
        with TemporaryDirectory(prefix="rattlesql-install-") as clean:
            verify(Path(clean), path, shadow=True)
        path.replace(dest / path.name)
    print(f"{sha256((dest / path.name).read_bytes()).hexdigest()}  .local/wheels/{path.name}")


if __name__ == "__main__":
    main()
