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

from package import ROOT, notices

VERSION = "0.0.dev1"
TAG = "py3-none-linux_x86_64"
STEM = f"rattlesql-{VERSION}"
DIST = f"{STEM}.dist-info"
LIB = ROOT / "bazel-bin/bindings/librattlesql.so"


def entries():
    dynamic = subprocess.check_output(["readelf", "-dW", LIB], text=True)
    if "NODELETE" not in dynamic or "libsqlite" in dynamic or "RUNPATH" in dynamic or "RPATH" in dynamic:
        raise ValueError("unexpected shared library dependencies or lifetime")
    yield "rattlesql/__init__.py", (ROOT / "bindings/rattlesql.py").read_bytes()
    yield "rattlesql/librattlesql.so", LIB.read_bytes()
    yield "rattlesql/rattlesql.h", (ROOT / "bindings/rattlesql.h").read_bytes()
    yield f"{DIST}/WHEEL", f"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: {TAG}\n".encode()
    licenses = {"LICENSE": (ROOT / "LICENSE").read_bytes(),
                "third_party/turso/LICENSE.md": (ROOT / "third_party/turso/LICENSE.md").read_bytes(),
                **dict(notices())}
    metadata = (f"Metadata-Version: 2.4\nName: rattlesql\nVersion: {VERSION}\n"
                "Summary: Experimental read-only SQLite snapshot reader for Linux x86-64 with AVX2\n"
                "Requires-Python: >=3.10\nProject-URL: Source, https://github.com/RattleSQL/RattleSQL\n")
    metadata += "".join(f"License-File: {name}\n" for name in licenses)
    yield f"{DIST}/METADATA", metadata.encode()
    for name, data in licenses.items():
        yield f"{DIST}/licenses/{name}", data


def build(path):
    # PEP 427. The native library is already linked by Bazel. No extension
    # build or Python ABI dependency. Fix timestamps and order for repeatability.
    record = StringIO()
    rows = csv.writer(record, lineterminator="\n")
    with ZipFile(path, "w") as archive:
        for name, data in entries():
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
            digest = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
            rows.writerow([name, "sha256=" + digest, len(data)])
        name = f"{DIST}/RECORD"
        rows.writerow([name, "", ""])
        archive.writestr(ZipInfo(name), record.getvalue(), compress_type=ZIP_DEFLATED)


def verify(folder, wheel):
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
    run(python, "-I", "installed.py", VERSION)
    run(*pip, "uninstall", "-y", "rattlesql")
    run(python, "-I", "-c", "import importlib.util; assert importlib.util.find_spec('rattlesql') is None")


def main():
    dest = ROOT / ".local/wheels"
    dest.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        path = Path(tmp) / f"{STEM}-{TAG}.whl"
        build(path)
        with TemporaryDirectory(prefix="rattlesql-install-") as clean:
            verify(Path(clean), path)
        path.replace(dest / path.name)
    print(f"{sha256((dest / path.name).read_bytes()).hexdigest()}  .local/wheels/{path.name}")


if __name__ == "__main__":
    main()
