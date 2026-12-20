"""Run the local preview on glibc 2.34 with portable Python and Node distributions."""
from argparse import ArgumentParser
import os
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory

from driver_preview import staged, verify

IMAGE = "almalinux@sha256:4af44be4e5e2a369bec919a213a7c372207f5532f33fff29634ea272ec85b46e"


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("python_root", type=Path, help="standalone CPython with bin/python3")
    parser.add_argument("node_root", type=Path, help="Node distribution with bin/node")
    args = parser.parse_args()
    python = args.python_root.resolve(strict=True)
    node = args.node_root.resolve(strict=True)
    archive = staged()
    os.environ["RATTLESQL_PYTHON"] = str(python / "bin/python3")
    os.environ["PATH"] = f"{node}/bin:" + os.environ["PATH"]
    with TemporaryDirectory(prefix="rattlesql-runtime-") as tmp:
        app = Path(tmp)
        cases = verify(archive, app)
        packages, = (app / ".venv/lib").glob("python*/site-packages")
        env = dict(os.environ, PKG_CONFIG_LIBDIR=str(app / "c/lib/pkgconfig"), PKG_CONFIG_PATH="")
        flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "rattlesql"], env=env, text=True)
        subprocess.run([*shlex.split(os.getenv("CXX", "c++")), "-std=c++17", "c/lookup.c", *shlex.split(flags),
                        "-Wl,-rpath,$ORIGIN/c/lib", "-o", "lookupcpp"], cwd=app, check=True)
        # The host venv may contain absolute symlinks. Use the mounted interpreter directly.
        docker = ["docker", "run", "--rm", "--pull=never", "--network=none", "--read-only", "-w", "/app",
                  "-v", f"{python}:/py:ro", "-v", f"{node}:/node:ro", "-v", f"{app}:/app:ro",
                  "-e", f"PYTHONPATH=/app/{packages.relative_to(app)}", IMAGE]
        commands = (("./lookup", "moons.db"), ("./lookupcpp", "moons.db"),
                    ("/py/bin/python3", "-B", "lookup.py"), ("/node/bin/node", "lookup.js"))
        version = subprocess.check_output([*docker, "/lib64/libc.so.6"], timeout=30).splitlines()[0]
        if not version.endswith(b"version 2.34."):
            raise ValueError(version)
        print(version.decode())
        output = subprocess.check_output([*docker, "./rattlesql", "moons.db",
                                          "SELECT * FROM moons WHERE id = ?", "128"], timeout=30)
        if output != b'[128,"Titan","Saturn"]\n':
            raise ValueError("unexpected preview CLI result")
        print("Standalone CLI returned Titan")
        for command in commands:
            for name, expected in cases.items():
                if subprocess.check_output([*docker, *command, name], timeout=30) != expected:
                    raise ValueError(f"{command} differed from SQLite for {name!r}")
            print(f"{command[0]} matched SQLite on all {len(cases)} lookups")
        subprocess.run([*docker, "sha256sum", "--quiet", "-c", "SHA256SUMS"], check=True, timeout=30)


if __name__ == "__main__":
    main()
