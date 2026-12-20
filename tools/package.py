"""Pack the checked binary with the notices from its pinned runtime."""
import gzip
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".local" / "toolchain"
BINARY = ROOT / "bazel-bin" / "rattlesql"
LIB = ROOT / "bazel-bin/bindings/librattlesql.so"


def notices():
    if os.environ.get("RATTLE_HOME"):
        raise ValueError("packaging expects the pinned community toolchain for its license inventory")
    sums = dict()
    for line in (KIT / "SHA256SUMS").read_text().splitlines():
        digest, path = line.split("  ./", 1)
        sums[path] = digest
    names = {"LICENSE", "NOTICE", "NOTICE.rattle-toolchain", "TOOLCHAIN.json", "rattle/NOTICE",
             "rattle/third_party/compiler-builtins/LICENSE.txt"}
    # Include the complete library notice set even if the linker drops a module.
    for name in sums:
        if name.startswith(("rattle/library/", "rattle/third_party/rust/")):
            if re.match("(?i)(unlicense|license|copyright|copying|notice|authors)", Path(name).name):
                names.add(name)
    for name in sorted(names):
        data = (KIT / name).read_bytes()
        if sha256(data).hexdigest() != sums[name]:
            raise ValueError(f"toolchain notice changed: {name}")
        yield "third_party/runtime/" + name, data


def shared_library():
    dynamic = subprocess.check_output(["readelf", "-dW", LIB], text=True)
    if "NODELETE" not in dynamic or "libsqlite" in dynamic or "RUNPATH" in dynamic or "RPATH" in dynamic:
        raise ValueError("unexpected shared library dependencies or lifetime")
    return LIB.read_bytes()


def write_archive(archive, stem, files, executables=()):
    with archive.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for name, data in sorted(files.items()):
                entry = tarfile.TarInfo(f"{stem}/{name}")
                entry.size = len(data)
                entry.mode = 0o755 if name in executables else 0o644
                tar.addfile(entry, BytesIO(data))


def package():
    version = subprocess.check_output([BINARY, "--version"], text=True).strip()
    if not re.fullmatch(r"RattleSQL [0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError(f"expected a release version, got {version!r}")
    tag = "v" + version.split()[1]
    stem = f"rattlesql-{tag}-linux-x86_64"
    dist = ROOT / ".local" / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / (stem + ".tar.gz")
    source = f"https://github.com/RattleSQL/RattleSQL/blob/{tag}"
    guide = (ROOT / "docs/cli.md").read_text().replace("](../src/", f"]({source}/src/")
    guide = guide.replace("](varint.md)", f"]({source}/docs/varint.md)")
    files = {"rattlesql": BINARY.read_bytes(), "LICENSE": (ROOT / "LICENSE").read_bytes(),
             "README.md": guide.encode(),
             "third_party/turso/LICENSE.md": (ROOT / "third_party/turso/LICENSE.md").read_bytes(),
             **dict(notices())}
    write_archive(archive, stem, files, {"rattlesql"})
    checksum = f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
    (dist / (archive.name + ".sha256")).write_text(checksum)
    print(checksum, end="")


if __name__ == "__main__":
    package()
