"""Run from a prepared Bazel workspace. The only dependency is @rattle."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

CASE = Path(__file__).resolve().parent
EXPECTED = b"true 18446744073709551615 9\ntrue 128 2\ntrue 42 3\n"
MUTATIONS = (
    ("ninth", "append(prefix, bytes[start], true)", "append(prefix, bytes[start] & 127, true)"),
    ("first", "return (true, value, start + 1);", "return (true, value, start);"),
)


def build(bazel, package):
    return subprocess.run([bazel, "build", "--nofetch", f"//{package}:varint"],
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def check(bazel):
    package = CASE.relative_to(Path.cwd())
    baseline = build(bazel, package)
    if baseline.returncode:
        raise SystemExit(baseline.stdout)
    actual = subprocess.check_output([Path("bazel-bin") / package / "varint"], timeout=10)
    if actual != EXPECTED:
        raise SystemExit(f"unexpected decoder output {actual!r}")
    print(actual.decode(), end="", flush=True)

    for function, before, after in MUTATIONS:
        with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix="broken_") as tmp:
            dest = Path(tmp)
            for name in ("src", "specs", "proofs"):
                shutil.copytree(CASE / name, dest / name)
            shutil.copyfile(CASE / "BUILD.bazel", dest / "BUILD.bazel")
            source = dest / "src/main.rt"
            text = source.read_text()
            if text.count(before) != 1:
                raise SystemExit(f"expected one mutation site for {function}")
            source.write_text(text.replace(before, after))
            output = Path("bazel-bin") / dest.name
            if output.exists() or output.is_symlink():
                raise FileExistsError(output)
            try:
                result = build(bazel, dest.name)
            finally:
                # A rejected theorem still leaves a read-only proof cache.
                if output.is_dir() and not output.is_symlink():
                    for folder, _, _ in os.walk(output):
                        Path(folder).chmod(0o700)
                    shutil.rmtree(output)
            diagnostic = result.stdout.partition(f"error: `{function}` has goals")[2].split("\nerror:", 1)[0]
            if not result.returncode or not re.search(r"goal returns[^\s,]*-clause-decode,", diagnostic):
                raise SystemExit(f"expected rejection of {function}.decode\n{result.stdout}")
            print(f"Rejected by {function}.decode", flush=True)


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "bazel")
