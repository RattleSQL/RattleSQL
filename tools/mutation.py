"""The negative control must fail on the specific contract, not just fail to build."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(dir=root, prefix="mutation_") as tmp:
    target = Path(tmp)
    shutil.copytree(root / "wire", target, dirs_exist_ok=True)
    source = target / "src/lib.rt"
    code = source.read_text()
    before = "if raw == 1 { 65536 }"
    if code.count(before) != 1:
        raise SystemExit("Update mutation for the new page_size implementation.")
    source.write_text(code.replace(before, "if raw == 1 { 65535 }"))
    result = subprocess.run(["tools/bazel", "build", f"//{target.name}:wire"],
                            cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode == 0:
        raise SystemExit("Checker accepted an incorrect sentinel!")
    (root / ".local" / "mutation.log").write_text(result.stdout)
    if "goal returns-clause-sentinel," not in result.stdout or "`page_size` has goals" not in result.stdout:
        raise SystemExit(result.stdout)
    print("Checker rejected 65,535 in place of 65,536. See .local/mutation.log for the counterexample.")
