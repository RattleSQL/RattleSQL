"""Stage the experimental Linux writer separately from the read-only SDK."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from package import ROOT, license_files, shared_library, write_archive

NAME = "rattlesql-update-preview-linux-x86_64"
EXECUTABLE = "bin/transactions"


def inventory():
    writer = ROOT / "bazel-bin/transactions/transactions"
    info = subprocess.check_output(["readelf", "-d", writer], env=dict(os.environ, LC_ALL="C"), text=True)
    if "(NEEDED)" in info:
        raise ValueError("expected a standalone writer")
    files = license_files()
    files[EXECUTABLE] = writer.read_bytes()
    files["README.md"] = (ROOT / "docs/update.md").read_bytes()
    files["rattlesql/librattlesql.so"] = shared_library()
    for module in ("__init__.py", "shadow.py"):
        files["rattlesql/" + module] = (ROOT / "bindings/rattlesql" / module).read_bytes()
    for source in ("transactions/experimental.py", "transactions/update_demo.py", "tools/peak.c"):
        files[source] = (ROOT / source).read_bytes()
    files["SHA256SUMS"] = "".join(f"{sha256(data).hexdigest()}  {path}\n"
                                  for path, data in sorted(files.items())).encode()
    return files


def verify(folder, archive, files):
    # Extract only the exact files we assembled. Run the copy, without a
    # developer's installed packages, environment overrides or build paths.
    app = folder / NAME
    expected = set(files)
    with tarfile.open(archive) as tar:
        for item in tar:
            name = str(Path(item.name).relative_to(NAME))
            if not item.isfile() or name not in expected or item.mode != (0o755 if name == EXECUTABLE else 0o644):
                raise ValueError(f"unexpected entry {item.name}")
            expected.remove(name)
            dest = app / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(tar.extractfile(item).read())
            dest.chmod(item.mode)
            if dest.read_bytes() != files[name]:
                raise ValueError(f"changed entry {item.name}")
    if expected:
        raise ValueError(f"missing update files {expected}")
    env = dict(os.environ, PYTHONPATH=str(app), RATTLESQL_TX=str(app / EXECUTABLE))
    for key in ("RATTLESQL_LIB", "LD_LIBRARY_PATH", "PYTHONHOME"):
        env.pop(key, None)
    subprocess.run([sys.executable, "-B", "-S", "transactions/update_demo.py"], cwd=app, env=env,
                   check=True, timeout=180)
    examples = (app / "README.md").read_text().split("```python\n")[1:]
    results = ("[(3, 1), (3, 2), (3, 3)]", "28672 28672 [(186,)]")
    for example, expected_line in zip(examples, results, strict=True):
        code = example.split("```")[0]
        output = subprocess.check_output([sys.executable, "-B", "-S", "-c", code], cwd=app, text=True,
                                         env=dict(env, TMPDIR=str(folder)), timeout=30)
        if output.splitlines()[-1:] != [expected_line]:
            raise ValueError("the queue in the README changed")
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=app, check=True)


def main():
    dest = ROOT / ".local/dist"
    dest.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        folder = Path(tmp)
        archive = folder / (NAME + ".tar.gz")
        files = inventory()
        write_archive(archive, NAME, files, {EXECUTABLE})
        verify(folder, archive, files)
        checksum = f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
        digest = folder / (archive.name + ".sha256")
        digest.write_text(checksum)
        archive.replace(dest / archive.name)
        digest.replace(dest / digest.name)
        print(checksum, end="")


if __name__ == "__main__":
    main()
