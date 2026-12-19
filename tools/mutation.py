"""The controls must fail on the specific contract, not just fail to build."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def reject(function, clause, before, after):
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="mutation_") as tmp:
        target = Path(tmp)
        shutil.copytree(ROOT / "wire", target, dirs_exist_ok=True)
        source = target / "src/lib.rt"
        code = source.read_text()
        if code.count(before) != 1:
            raise SystemExit(f"Update mutation for the new {function} implementation.")
        source.write_text(code.replace(before, after))
        result = subprocess.run(["tools/bazel", "build", f"//{target.name}:wire"],
                                cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = Path(".local") / f"mutation-{function}.log"
        (ROOT / log).write_text(result.stdout)
        if result.returncode == 0:
            raise SystemExit(f"Checker accepted an incorrect {function}!")
        if (f"goal returns-clause-{clause}," not in result.stdout
                or f"`{function}` has goals" not in result.stdout):
            raise SystemExit(result.stdout)
        print(f"Checker rejected {function}.{clause}. See {log} for the counterexample.")


if __name__ == "__main__":
    reject("page_size", "sentinel", "if raw == 1 { 65536 }", "if raw == 1 { 65535 }")
    reject("digit", "last", "if ninth || byte < 128", "if byte < 128")
