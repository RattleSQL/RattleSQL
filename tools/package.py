"""Stage the checked CLI and share the runtime inventory with local driver builds."""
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


def license_files():
    return {"LICENSE": (ROOT / "LICENSE").read_bytes(),
            "LICENSE-APACHE": (ROOT / "LICENSE-APACHE").read_bytes(),
            "third_party/turso/LICENSE.md": (ROOT / "third_party/turso/LICENSE.md").read_bytes(),
            **dict(notices())}


def inspect_library(path, *, node=False):
    """Check the dynamic loader contract. ELF headers alone cannot establish AVX2 compatibility."""
    data = path.read_bytes()
    # ELF64, little endian, ET_DYN, EM_X86_64.
    if data[:6] != b"\x7fELF\x02\x01" or data[16:20] != b"\x03\x00\x3e\x00":
        raise ValueError(f"{path.name} is not an x86-64 shared object")
    info = subprocess.check_output(["readelf", "-dVW", path], text=True, env=dict(os.environ, LC_ALL="C"))
    needed = set(re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", info))
    expected = {"libc.so.6", "librattlesql.so"} if node else {"libc.so.6"}
    paths = re.findall(r"\((?:RUNPATH|RPATH)\).*?\[([^\]]*)\]", info)
    if needed != expected or paths != (["$ORIGIN"] if node else []):
        raise ValueError(f"{path.name} has unexpected dependencies or search paths: {needed}, {paths}")
    if node and not re.search(r"\(FLAGS(?:_1)?\).*?\b(?:BIND_)?NOW\b", info):
        raise ValueError("the Node bridge must resolve engine symbols when loaded")
    if not node and not re.search(r"\(FLAGS_1\).*\bNODELETE\b", info):
        raise ValueError("the Rattle library must remain loaded")
    versions = re.findall(r"Name: GLIBC_(\S+)", info)
    if not versions or any(not re.fullmatch(r"\d+(?:\.\d+)+", version)
                           or tuple(map(int, version.split("."))) > (2, 34) for version in versions):
        raise ValueError(f"{path.name} requires unsupported glibc symbols: {versions}")
    return data


def shared_library():
    return inspect_library(LIB)


def write_archive(archive, stem, files, executables=()):
    with archive.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for name, data in sorted(files.items()):
                entry = tarfile.TarInfo(f"{stem}/{name}")
                entry.size = len(data)
                entry.mode = 0o755 if name in executables else 0o644
                tar.addfile(entry, BytesIO(data))


def cli_files(reference):
    source = f"https://github.com/RattleSQL/RattleSQL/blob/{reference}"
    guide = (ROOT / "docs/cli.md").read_text().replace("](../examples/snapshot.py)", "](examples/snapshot.py)")
    guide = guide.replace("](../", f"]({source}/")
    # Only the backup helper ships alongside the guide. Keep fragments on sibling docs.
    guide = re.sub(r"\]\(([\w.-]+\.md)(?=[#)])", rf"]({source}/docs/\1", guide)
    return {"rattlesql": BINARY.read_bytes(), "README.md": guide.encode(),
            "examples/snapshot.py": (ROOT / "examples/snapshot.py").read_bytes()}


def cli_reference():
    version = subprocess.check_output([BINARY, "--version"], text=True).strip()
    match = re.fullmatch(r"RattleSQL ([0-9]+\.[0-9]+\.[0-9]+)(-dev)?", version)
    if not match:
        raise ValueError(f"unexpected CLI version: {version!r}")
    return "main" if match[2] else "v" + match[1]


def package():
    tag = cli_reference()
    if tag == "main":
        raise ValueError("packaging requires a release version")
    stem = f"rattlesql-{tag}-linux-x86_64"
    dist = ROOT / ".local" / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / (stem + ".tar.gz")
    files = {**cli_files(tag), **license_files()}
    write_archive(archive, stem, files, {"rattlesql"})
    checksum = f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
    (dist / (archive.name + ".sha256")).write_text(checksum)
    print(checksum, end="")


if __name__ == "__main__":
    package()
