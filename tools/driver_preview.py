"""Exercise the checked CLI and installed drivers on one shared SQLite file."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import shlex
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from c_kit import STEM as KIT
from moons import create
from package import BINARY, ROOT, cli_files, cli_reference, inspect_library, license_files, shared_library, write_archive
from python_wheel import DIST as METADATA, ENTRY_POINTS, MODULES, STEM as WHEEL, TAG

DIST = ROOT / ".local/dist"
EXAMPLES = ROOT / "examples"
STEM = "rattlesql-sdk-preview-linux-x86_64"


def staged():
    archive = DIST / (STEM + ".tar.gz")
    if Path(str(archive) + ".sha256").read_text() != f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n":
        raise ValueError("preview checksum mismatch")
    return archive


def contents(archive, prefix):
    with tarfile.open(archive) as tar:
        for entry in tar:
            path = PurePosixPath(entry.name).relative_to(prefix)
            if not entry.isfile() or ".." in path.parts or path.is_absolute():
                raise ValueError(f"unexpected archive entry {entry.name}")
            if bool(entry.mode & 0o111) != (str(path) == "rattlesql"):
                raise ValueError(f"unexpected execute permissions for {entry.name}")
            yield str(path), tar.extractfile(entry).read()


def assemble(archive):
    version = json.loads((ROOT / "bindings/node/package.json").read_text())["version"]
    node = ROOT / ".local/node" / f"rattlesql-{version}.tgz"
    wheel = ROOT / ".local/wheels" / f"{WHEEL}-{TAG}.whl"
    kit = dict(contents(DIST / (KIT + ".tar.gz"), KIT))
    library = shared_library()
    with tarfile.open(node) as tar, ZipFile(wheel) as whl:
        if (tar.extractfile("package/librattlesql.so").read() != library or
                whl.read("rattlesql/librattlesql.so") != library or kit["lib/librattlesql.so"] != library):
            raise ValueError("C, Python and Node must package the same library")
        header = (ROOT / "bindings/rattlesql.h").read_bytes()
        if not whl.read("rattlesql/rattlesql.h") == kit["include/rattlesql.h"] == header:
            raise ValueError("the packaged C headers differ")
        if whl.read(f"{METADATA}/entry_points.txt") != ENTRY_POINTS:
            raise ValueError("stale Python entry points")
        for name, source in MODULES.items():
            if whl.read(f"rattlesql/{name}") != source.read_bytes():
                raise ValueError(f"stale Python module: {name}")
        for name in ("index.js", "index.d.ts", "package.json"):
            if tar.extractfile("package/" + name).read() != (ROOT / "bindings/node" / name).read_bytes():
                raise ValueError(f"stale Node package file: {name}")
        for name, data in license_files().items():
            if (kit[name] != data or tar.extractfile("package/" + name).read() != data or
                    whl.read(f"{METADATA}/licenses/{name}") != data):
                raise ValueError(f"driver license or notice differs: {name}")
    path = archive.parent / "moons.db"
    create(path)
    guide = (EXAMPLES / "preview.md").read_text().replace("](../bindings/C.md)", "](c/README.md)")
    guide = guide.replace("](../docs/cli.md)", "](cli.md)").replace("](snapshot.py)", "](examples/snapshot.py)")
    reference = cli_reference()
    guide = guide.replace("/blob/main/", f"/blob/{reference}/")
    kit["README.md"] = kit["README.md"].replace(b"/blob/main/", f"/blob/{reference}/".encode())
    cli = cli_files(reference)
    cli["cli.md"] = cli.pop("README.md")
    files = {**cli, "README.md": guide.encode(), "LICENSE": (ROOT / "LICENSE").read_bytes(),
             "LICENSE-APACHE": (ROOT / "LICENSE-APACHE").read_bytes(),
             "moons.db": path.read_bytes(), "package.json": b'{"private":true}\n',
             "lookup.py": (EXAMPLES / "lookup.py").read_bytes(), "lookup.js": (EXAMPLES / "lookup.js").read_bytes(),
             wheel.name: wheel.read_bytes(), node.name: node.read_bytes(),
             **{"c/" + name: data for name, data in kit.items()}}
    files["SHA256SUMS"] = "".join(f"{sha256(data).hexdigest()}  {name}\n"
                                  for name, data in sorted(files.items())).encode()
    write_archive(archive, STEM, files, {"rattlesql"})
    print(f"One shared library across three packages · {len(library):,} bytes · {sha256(library).hexdigest()}")


def verify(archive, app, reference=BINARY, *, snapshot_sha256=None):
    for name, data in contents(archive, STEM):
        dest = app / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if name == "rattlesql":
            dest.chmod(0o755)
    env = os.environ.copy()
    for key in ("PYTHONPATH", "RATTLESQL_LIB", "LD_LIBRARY_PATH", "NODE_PATH", "NODE_OPTIONS", "PKG_CONFIG_PATH"):
        env.pop(key, None)
    env["PKG_CONFIG_LIBDIR"] = str(app / "c/lib/pkgconfig")

    def run(*args):
        result = subprocess.run(args, env=env, cwd=app, timeout=90, capture_output=True)
        if result.returncode:
            raise SystemExit(f"{args[0]} failed\n{result.stdout.decode()}\n{result.stderr.decode()}")
        return result.stdout

    run("sha256sum", "-c", "SHA256SUMS")
    binary = app / "rattlesql"
    if binary.read_bytes() != reference.read_bytes():
        raise ValueError("preview CLI differs from the reference executable")
    if snapshot_sha256 is None:
        snapshot_sha256 = sha256((EXAMPLES / "snapshot.py").read_bytes()).hexdigest()
    if sha256((app / "examples/snapshot.py").read_bytes()).hexdigest() != snapshot_sha256:
        raise ValueError("stale SQLite backup helper")
    info = run("readelf", "-ldW", binary)
    if b"INTERP" in info or b"NEEDED" in info:
        raise ValueError("expected a statically linked preview CLI")
    if run(binary, "--varint", "81002a") != b'{"value":128,"next":2}\n':
        raise ValueError("packaged decoder failed")
    if run(binary, "moons.db", "SELECT * FROM moons WHERE id = 128") != b'[128,"Titan","Saturn"]\n':
        raise ValueError("preview lookup failed")
    print(f"{run(binary, '--version').decode().strip()} · checked CLI · {binary.stat().st_size:,} bytes", flush=True)
    wheel, = app.glob("*.whl")
    node, = app.glob("*.tgz")
    run(os.getenv("RATTLESQL_PYTHON", sys.executable), "-I", "-m", "venv", "--without-pip", ".venv")
    run(sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", ".venv",
        "install", "--no-index", "--no-cache-dir", "--no-deps", wheel)
    run("npm", "install", "--offline", "--no-save", "--ignore-scripts", "--no-fund", "--no-audit", "--no-update-notifier", node)
    inspect_library(app / "node_modules/rattlesql/bridge.node", node=True)
    flags = shlex.split(run("pkg-config", "--cflags", "--libs", "rattlesql").decode())
    run(*shlex.split(os.getenv("CC", "cc")), "-std=c11", "c/lookup.c", *flags,
        "-Wl,-rpath,$ORIGIN/c/lib", "-o", "lookup")
    cases = {}
    with closing(sqlite3.connect(app / "moons.db")) as db:
        for name in ("Io", "Europa", "Titan", "Triton", "' OR 1=1 --"):
            rows = db.execute("SELECT id,planet FROM moons WHERE name=? ORDER BY id", [name])
            cases[name] = "".join(f"{i}\t{planet}\n" for i, planet in rows).encode()
    for command in (("./lookup", "moons.db"), (".venv/bin/python", "lookup.py"), ("node", "lookup.js")):
        for name, expected in cases.items():
            if run(*command, name) != expected:
                raise ValueError(f"{command} differed from SQLite for {name!r}")
    run("sha256sum", "-c", "SHA256SUMS")
    print("C, Python and Node matched SQLite on all five lookups", flush=True)
    return cases


def main():
    with TemporaryDirectory(dir=DIST) as tmp, TemporaryDirectory(prefix="rattlesql-demo-") as clean:
        archive = Path(tmp) / (STEM + ".tar.gz")
        assemble(archive)
        verify(archive, Path(clean))
        checksum = f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
        archive.replace(DIST / archive.name)
        (DIST / (archive.name + ".sha256")).write_text(checksum)
        print(checksum, end="")


if __name__ == "__main__":
    main()
