"""Turn the wheel from a published release into the one for PyPI. The library and module stay byte for byte."""
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from python_wheel import ROOT, pack, verify

GLIBC = (2, 34)
TAG = f"py3-none-manylinux_{GLIBC[0]}_{GLIBC[1]}_x86_64"
HEADERS = """Description-Content-Type: text/markdown
Project-URL: Homepage, https://rattlesql.dev
Classifier: Development Status :: 3 - Alpha
Classifier: Operating System :: POSIX :: Linux
Classifier: Programming Language :: Python :: 3
Classifier: Topic :: Database
"""


def swap(pattern, new, text):
    text, count = re.subn(pattern, new, text, flags=re.M)
    if count != 1:
        raise ValueError(f"expected one match for {pattern}, found {count}")
    return text


def entries(wheel, version):
    with ZipFile(wheel) as source:
        files = {name: source.read(name) for name in source.namelist()}
    old, = {name.split("/")[0] for name in files if ".dist-info/" in name}
    # PyPI refuses the plain linux tag. This one promises a glibc version, so check every symbol.
    symbols = re.findall(rb"GLIBC_(\d+)\.(\d+)", files["rattlesql/librattlesql.so"])
    newest = max(tuple(map(int, symbol)) for symbol in symbols)
    if newest > GLIBC:
        raise ValueError(f"the library needs glibc {newest}, newer than the tag {TAG}")
    for name, data in files.items():
        if name == f"{old}/RECORD":
            continue
        if name == f"{old}/WHEEL":
            data = swap(r"^Tag: .*$", f"Tag: {TAG}", data.decode()).encode()
        elif name == f"{old}/METADATA":
            head = swap(r"^Name: .*$", "Name: RattleSQL", data.decode())
            head = swap(r"^Version: .*$", f"Version: {version}", head).rstrip("\n")
            page = (ROOT / "bindings/pypi.md").read_text().replace("/blob/main/", f"/blob/v{version}/")
            data = f"{head}\n{HEADERS}\n{page}".encode()
        yield name.replace(old, f"rattlesql-{version}.dist-info", 1), data


def main():
    tag, wheel, dest = sys.argv[1:]
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise SystemExit("Expected a release tag such as v0.2.2")
    version = tag[1:]
    path = Path(dest).resolve() / f"rattlesql-{version}-{TAG}.whl"
    path.parent.mkdir(parents=True, exist_ok=True)
    pack(path, entries(wheel, version), f"rattlesql-{version}.dist-info")
    with ZipFile(wheel) as before, ZipFile(path) as after:
        # Older releases predate optional shadow and SQLAlchemy adapters. Keep the
        # complete runtime identical and exclude the separate writer.
        runtime = {"rattlesql/" + name for name in ("__init__.py", "librattlesql.so", "rattlesql.h")}
        shadow = "rattlesql/shadow.py" in before.namelist()
        if shadow:
            runtime.add("rattlesql/shadow.py")
        if "rattlesql/django/base.py" in before.namelist():
            runtime.update(("rattlesql/django/base.py", "rattlesql/django/__init__.py"))
        if "rattlesql/snapshot.py" in before.namelist():
            runtime.add("rattlesql/snapshot.py")
        if "rattlesql/study.py" in before.namelist():
            runtime.add("rattlesql/study.py")
        if "rattlesql/dialect.py" in before.namelist():
            runtime.add("rattlesql/dialect.py")
            entry, = [name for name in before.namelist() if name.endswith(".dist-info/entry_points.txt")]
            if before.read(entry) != after.read(f"rattlesql-{version}.dist-info/entry_points.txt"):
                raise ValueError("repack changed the installed entry points")
        for archive in (before, after):
            if {p for p in archive.namelist() if ".dist-info/" not in p} != runtime:
                raise ValueError("unexpected wheel contents")
        for name in runtime:
            if before.read(name) != after.read(name):
                raise ValueError(f"repack changed {name}")
    if sys.platform == "linux":
        with TemporaryDirectory(prefix="rattlesql-pypi-") as clean:
            verify(Path(clean), path, version, shadow=shadow)
    else:
        print("Skipped the installation check. It needs Linux x86-64.")
    print(path)


if __name__ == "__main__":
    main()
