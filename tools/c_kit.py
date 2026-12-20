"""Build and exercise the relocatable Linux C kit outside the checkout."""
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from package import ROOT, notices, shared_library, write_archive

VERSION = "0.0.0-dev.1"
STEM = f"rattlesql-c-{VERSION}-linux-x86_64"
PC = """prefix=${pcfiledir}/../..
libdir=${prefix}/lib
includedir=${prefix}/include

Name: RattleSQL
Description: Experimental read-only SQLite snapshot reader
Version: %s
Libs: -L${libdir} -lrattlesql
Cflags: -I${includedir}
""" % VERSION


def build(archive):
    src = ROOT / "bindings"
    guide = (src / "C.md").read_text().replace("](rattlesql.h)", "](include/rattlesql.h)")
    files = {"include/rattlesql.h": (src / "rattlesql.h").read_bytes(),
             "lib/librattlesql.so": shared_library(),
             "lib/pkgconfig/rattlesql.pc": PC.encode(),
             "lookup.c": (src / "lookup.c").read_bytes(),
             "README.md": guide.encode(),
             "LICENSE": (ROOT / "LICENSE").read_bytes(),
             "third_party/turso/LICENSE.md": (ROOT / "third_party/turso/LICENSE.md").read_bytes(),
             **dict(notices())}
    write_archive(archive, STEM, files)


def verify(archive, folder):
    env = os.environ.copy()
    for key in ("LD_LIBRARY_PATH", "LD_PRELOAD", "LIBRARY_PATH", "CPATH", "C_INCLUDE_PATH",
                "CPLUS_INCLUDE_PATH", "PKG_CONFIG_PATH", "PKG_CONFIG_SYSROOT_DIR"):
        env.pop(key, None)
    prefix = folder / STEM
    env["PKG_CONFIG_LIBDIR"] = str(prefix / "lib/pkgconfig")

    def run(*args, check=True):
        return subprocess.run(args, cwd=folder, env=env, check=check, timeout=30, capture_output=True)

    # Only unpack the archive this process just wrote.
    with tarfile.open(archive) as tar:
        for entry in tar:
            target = folder / entry.name
            if not entry.isfile() or not target.resolve().is_relative_to(prefix):
                raise ValueError(f"unexpected kit entry {entry.name}")
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(tar.extractfile(entry).read())
    if run("pkg-config", "--modversion", "rattlesql").stdout.decode().strip() != VERSION:
        raise ValueError("unexpected package version")
    flags = shlex.split(run("pkg-config", "--cflags", "--libs", "rattlesql").stdout.decode())
    for var, default, lang, std in [("CC", "cc", "c", "c11"), ("CXX", "c++", "c++", "c++17")]:
        command = shlex.split(os.getenv(var, default))
        build = run(*command, "-x", lang, "-std=" + std, "-Wall", "-Wextra", "-Werror", prefix / "lookup.c",
                    *flags, "-Wl,-rpath,$ORIGIN/lib", "-o", prefix / std, check=False)
        if build.returncode:
            raise SystemExit(build.stderr.decode())
    moved = prefix.rename(folder / "relocated kit")
    path = folder / "moons.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("CREATE TABLE moons(id INTEGER PRIMARY KEY,name TEXT,planet TEXT);"
                         "INSERT INTO moons VALUES(128,'Titan','Saturn'),(-12,'雪','木星'),"
                         "(9223372036854775807,'Titan','Saturn');")
    original = path.read_bytes()
    for std in ("c11", "c++17"):
        app = moved / std
        libs = run("ldd", app).stdout.decode()
        if f"{moved}/lib/librattlesql.so" not in libs or "libsqlite" in libs:
            raise ValueError(f"unexpected linked libraries: {libs}")
        for term, expected in (("Titan", "128\tSaturn\n9223372036854775807\tSaturn\n"),
                               ("雪", "-12\t木星\n"), ("' OR 1=1 --", "")):
            result = run(app, path, term)
            if result.stdout != expected.encode() or result.stderr:
                raise ValueError(f"{std} returned unexpected rows for {term!r}")
        bad = run(app, folder / "missing.db", "Titan", check=False)
        if bad.returncode != 1 or bad.stdout or b"RattleSQL error 2" not in bad.stderr:
            raise ValueError(f"{std} failed to report RSQL_OPEN")
    if path.read_bytes() != original or (folder / "missing.db").exists():
        raise ValueError("consumer changed a snapshot")
    print("Relocated C11 and C++17 examples passed without SQLite linked")


def main():
    dest = ROOT / ".local/dist"
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp, TemporaryDirectory(prefix="rattlesql-c-") as clean:
        archive = Path(tmp) / (STEM + ".tar.gz")
        build(archive)
        verify(archive, Path(clean))
        checksum = f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
        archive.replace(dest / archive.name)
        (dest / (archive.name + ".sha256")).write_text(checksum)
        print(checksum, end="")


if __name__ == "__main__":
    main()
