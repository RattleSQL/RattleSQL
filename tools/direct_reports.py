"""Compare installed drivers in fresh Python processes on the same closed backup."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory


def install(root, wheel, orders):
    from application_shadow import inputs
    from package import ROOT

    # Reuse the shadow suite's source and shared runtime pins. Only the order
    # test imports the upstream example. Neither run modifies SQLAlchemy.
    shared = ("packaging-", "greenlet-", "typing_extensions-")
    inputs("sqlalchemy-shadow.lock", ROOT / ".local/sqlalchemy-shadow", root,
           only=shared + (("sqlalchemy-",) if orders else ()))
    if orders:
        with tarfile.open(next(root.glob("sqlalchemy-*.tar.gz"))) as archive:
            archive.extractall(root, filter="data")
        source, = (p for p in root.glob("sqlalchemy-*") if p.is_dir())
        (source / "examples").rename(root / "examples")
    inputs("optuna-report.lock", ROOT / ".local/optuna-report", root, only=("sqlalchemy-",) if orders else ())
    packages = sorted(root.glob("*.whl"))
    env = root / "venv"
    subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", env], cwd=root, check=True)
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", env,
                    "install", "-q", "--no-index", "--no-cache-dir", "--no-compile", wheel, *packages], cwd=root, check=True)
    if not orders:
        shutil.copyfile(ROOT / "examples/best_trial.py", root / "best_trial.py")
    for name in ("direct_reports", "order_report" if orders else "optuna_report"):
        shutil.copyfile(ROOT / f"tools/{name}.py", root / f"{name}.py")
    return env / "bin/python"


def worker(case, driver, samples):
    # Install the audit hook before importing the ORM. Even a caught attempt
    # to open SQLite must fail this comparison.
    native = driver == "sqlite+rattlesql"
    attempts = []

    def guard(event, args):
        if event == "sqlite3.connect":
            attempts.append(event)
            raise AssertionError("candidate attempted to open SQLite")

    if native:
        sys.addaudithook(guard)
    sys.path.insert(0, str(Path(__file__).parent))
    if case == "orders":
        import order_report as report
    else:
        import optuna_report as report
    if driver == "shadow":
        report.shadow_report()
        return
    if driver == "seed":
        if case == "orders":
            report.seed()
        else:
            report.seed(case)
        return

    from sqlalchemy import Engine, event
    if native:
        import rattlesql

    statements = 0

    @event.listens_for(Engine, "after_cursor_execute")
    def observe(conn, cursor, sql, parameters, context, many):
        nonlocal statements
        assert sql.split()[0] in ("PRAGMA", "SELECT") and not many
        if native:
            assert conn.dialect.dbapi is rattlesql and isinstance(cursor, rattlesql.Cursor)
        statements += 1

    url = driver + ":///" + ("orders.db" if case == "orders" else "study.db")
    if case == "orders":
        result, first, warm = report.read(url), 0, []
    else:
        result, first, warm = report.read(url, case, samples)
    assert statements and not attempts and "rattlesql.shadow" not in sys.modules
    peak = next(line for line in Path("/proc/self/status").read_text().splitlines() if line.startswith("VmHWM:"))
    print(json.dumps(dict(result=result, statements=statements, first=first, warm=warm, kib=int(peak.split()[1]))))


def check(root, python, case, samples):
    from package import ROOT

    env = {k: v for k, v in os.environ.items() if k not in ("RATTLESQL_LIB", "LD_LIBRARY_PATH", "PYTHONPATH")}
    env["OPENBLAS_NUM_THREADS"] = "1"
    script = root / "direct_reports.py"
    source = root / case
    source.mkdir()
    subprocess.run([python, "-I", script, "--worker", case, "seed", "0"], cwd=source, env=env, check=True, timeout=180)
    name = "orders.db" if case == "orders" else "study.db"
    # Run the same backup command documented for a user's own database.
    backup = Path(subprocess.check_output([sys.executable, "-I", ROOT / "examples/snapshot.py", source / name],
                                         cwd=root, text=True, env=env).strip())
    path = backup.rename(backup.with_name(name))
    original = path.read_bytes()
    replay = json.loads((ROOT / "site/optuna.json").read_text())
    if case in ("minimum", "maximum", "incomplete"):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            trials = db.execute("SELECT number,state,value FROM trials JOIN trial_values USING(trial_id) "
                                "WHERE number < 5 ORDER BY number").fetchall()
        expected = [(i, "PRUNED" if case == "incomplete" and i == 2 else "COMPLETE", x)
                    for i, x in enumerate(replay["scores"])]
        if trials != expected:
            raise RuntimeError("website scores disagree with the study")
    if case == "named":
        command = [python, "-I", root / "best_trial.py", path]
        for args, message in (([], "specify --study NAME"),
                              (["--study", "Model-A"], "no study with that exact name"),
                              (["--study", "missing"], "inconsistent constraints"),
                              (["--study", "none"], "No feasible trials")):
            run = subprocess.run([*command, *args], cwd=source, env=env, text=True, capture_output=True, timeout=90)
            if run.returncode != 2 or run.stdout or message not in run.stderr:
                raise RuntimeError("invalid study request must print no settings")
        for name, expected_lines in {
            "model-A": ["1 0.1 {'x': 0.1}", "2 0.1 {'x': 0.3}"],
            "limits": ["0 0.1 {'model': 'linear', 'rate': 0.01}",
                       "3 0.1 {'model': 'tree', 'rate': 0.03, 'depth': 4}"],
        }.items():
            example = subprocess.check_output([*command, "--study", name], cwd=source, env=env, text=True, timeout=90)
            if example.splitlines() != expected_lines:
                raise RuntimeError("wrong settings in the standalone study report")
    if case in ("minimum", "tied", "large"):
        # The public example enumerates all winners. Keep that extra work
        # out of the timed, unmodified best_trial comparison below.
        example = subprocess.check_output([python, "-I", root / "best_trial.py", path],
                                          cwd=source, env=env, text=True, timeout=90)
        settings = enumerate(replay["scores"]) if case == "tied" else [(2, 0.1)]
        expected_lines = [f"{i} 0.1 {{'x': {x}}}" for i, x in settings]
        if example.splitlines() != expected_lines:
            raise RuntimeError("wrong trial settings in the standalone report")
    if case == "minimum":
        original_source = (source / name).read_bytes()
        shutil.copyfile(ROOT / "bindings/dialect_check.py", root / "dialect_check.py")
        subprocess.run([python, "-I", root / "dialect_check.py", name], cwd=source, env=env, check=True, timeout=90)
        subprocess.run([python, "-I", script, "--worker", case, "shadow", "0"],
                       cwd=source, env=env, check=True, timeout=90)
        assert (source / name).read_bytes() == original_source and list(source.iterdir()) == [source / name]
    control = None
    for driver in ("sqlite", "sqlite+rattlesql"):
        for count in (samples, 0):
            output = subprocess.check_output([python, "-I", script, "--worker", case, driver, str(count)],
                                             cwd=path.parent, text=True, env=env, timeout=120)
            row = json.loads(output)
            if control is None:
                control = row["result"]
                if case in ("minimum", "maximum", "incomplete") and replay["winners"][case] != control["number"]:
                    raise RuntimeError("website winner differs from the Optuna result")
                if case == "named" and replay["limits"] != control["limits"]:
                    raise RuntimeError("website budget replay differs from the Optuna results")
            if row["result"] != control or list(path.parent.iterdir()) != [path] or path.read_bytes() != original:
                raise RuntimeError(f"{case}: different result, changed backup or unexpected sidecar")
            if count:
                p95 = sorted(row["warm"])[(95 * count - 1) // 100]
                print(f'{case} {driver}: {len(original)} bytes, first {row["first"]/1e6:.2f} ms, '
                      f'warm p95 of {count} {p95/1e6:.2f} ms, peak {row["kib"]} KiB', flush=True)
        print(f'{case} {driver}: {row["statements"]} reads on reopen, {control}', flush=True)


def main():
    import argparse
    from python_wheel import ROOT, STEM, TAG
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--bench", action="store_true", help="measure five and 1,000 trials")
    mode.add_argument("--orders", action="store_true", help="run the upstream SQLAlchemy order example")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12) or sys.platform != "linux":
        parser.error("the pinned application wheels require CPython 3.12 on Linux x86-64")
    wheel = ROOT / f".local/wheels/{STEM}-{TAG}.whl"
    print(wheel.name, sha256(wheel.read_bytes()).hexdigest(), flush=True)
    with TemporaryDirectory(prefix="rattlesql-report-") as tmp:
        root = Path(tmp)
        python = install(root, wheel, args.orders)
        cases = ["minimum", "maximum", "incomplete", "empty", "negative", "positive", "tied", "named"]
        if args.bench:
            cases = ["minimum", "large"]
        if args.orders:
            cases = ["orders"]
        for case in cases:
            check(root, python, case, 40 if args.bench else 0)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main()
