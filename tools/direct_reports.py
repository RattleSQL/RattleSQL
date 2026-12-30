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


def install(root, wheel, orders, *, digits=False, articles=False):
    from application_shadow import inputs
    from package import ROOT

    shutil.copyfile(ROOT / "tools/direct_reports.py", root / "direct_reports.py")
    if articles:
        from article_report import install as install_models
        cache = ROOT / ".local/django-shadow"
        inputs("django-shadow.lock", cache, root)
        inputs("django-report.lock", cache, root)
        install_models(root)
        for module in ("article_report.py", "django_check.py"):
            shutil.copyfile(ROOT / "tools" / module, root / module)
        return environment(root, f"{wheel}[django]")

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
    if digits:
        inputs("optuna-digits.lock", ROOT / ".local/optuna-digits", root)
        shutil.copyfile(ROOT / "tools/digits_report.py", root / "digits_report.py")
    if not orders:
        shutil.copyfile(ROOT / "tools/report_cost.py", root / "report_cost.py")
        # Same source as the wheel, also usable by the SQLite control
        # without importing the native library.
        source = (ROOT / "bindings/rattlesql/study.py").read_bytes()
        from zipfile import ZipFile
        with ZipFile(wheel) as package:
            assert package.read("rattlesql/study.py") == source
        (root / "best_trial.py").write_bytes(source)
        if source.count(b"sqlite+rattlesql:///") != 1:
            raise RuntimeError("expected a single driver URL in the report")
        (root / "control.py").write_bytes(source.replace(b"sqlite+rattlesql:///", b"sqlite:///"))
        shutil.copyfile(ROOT / "examples/best_trial.py", root / "example.py")
    name = "order_report.py" if orders else "optuna_report.py"
    shutil.copyfile(ROOT / "tools" / name, root / name)
    return environment(root, str(wheel) if orders else f"{wheel}[optuna]")


def environment(root, requirement):
    packages = sorted(root.glob("*.whl"))
    env = root / "venv"
    subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", env], cwd=root, check=True)
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", env,
                    "install", "-q", "--no-index", "--no-cache-dir", "--no-compile",
                    requirement, *packages], cwd=root, check=True)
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
    if case == "articles":
        import article_report
        if driver == "seed":
            article_report.seed()
            return
        if driver == "restore":
            article_report.restore(sys.stdin.read())
            return
        result = article_report.read(driver)
        if native:
            from django_check import check
            check(Path("articles.db").resolve())
        assert not attempts and "rattlesql.shadow" not in sys.modules
        print(json.dumps(dict(result=result, statements=result["reads"])))
        return
    if case == "digits":
        import digits_report as report
    elif case == "legacy":
        import legacy_report as report
    elif case == "orders":
        import order_report as report
    else:
        import optuna_report as report
    if driver == "shadow":
        report.shadow_report()
        return
    if driver == "seed":
        if case in ("orders", "digits"):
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
    if case in ("orders", "digits", "legacy"):
        result, first, warm = report.read(url), 0, []
    else:
        result, first, warm = report.read(url, case, samples)
    assert statements and not attempts and "rattlesql.shadow" not in sys.modules
    peak = next(line for line in Path("/proc/self/status").read_text().splitlines() if line.startswith("VmHWM:"))
    data = dict(result=result, statements=statements, first=first, warm=warm, kib=int(peak.split()[1]))
    if native and samples:
        from report_cost import profile
        data["profile"] = profile(url, case)
        assert not attempts
    print(json.dumps(data))


def check_digits(root, python, path, env, control):
    # Read the actual command's JSON in a different process. Pass only that
    # output to the classifier rebuild, not the database or a saved model.

    command = [python.parent / "rattlesql-study", path, "--json"]
    output = subprocess.check_output(command, cwd=root, env=env, timeout=90)
    assert json.loads(output) == control["report"]
    refit = subprocess.check_output([python, "-I", root / "digits_report.py"], input=output,
                                    cwd=root, env=env, timeout=120)
    control["test"] = json.loads(refit)
    # Use the measured values as two objectives in a second, independent
    # study. Keep the test results out of both selection decisions.
    (root / "digits.json").write_text(json.dumps(control, allow_nan=False))
    print("Rebuilt the classifier from the exported parameters", control["test"], flush=True)


def check_frontier(root, python, path, env, control, record):
    from package import ROOT

    command = [python.parent / "rattlesql-study", path]
    for name, expected in control.items():
        data = subprocess.check_output([*command, "--study", name, "--pareto"], cwd=root, env=env, timeout=90)
        assert json.loads(data) == expected
    for name, flags, error in [
        ("digits", ["--json"], "one objective"),
        ("missing", ["--pareto"], "inconsistent constraints"),
        ("none", ["--pareto"], "No feasible trials"),
        ("three", ["--pareto"], "two objectives"),
        ("infinite", ["--pareto"], "finite numbers"),
    ]:
        run = subprocess.run([*command, "--study", name, *flags], cwd=root, env=env, timeout=90,
                             text=True, capture_output=True)
        assert run.returncode == 2 and not run.stdout and error in run.stderr, name

    replay = json.loads((root / "digits.json").read_text())
    replay["frontier"] = [row["number"] for row in control["digits"]["frontier"]]
    dest = ROOT / "site/digits.json"
    if record:
        dest.write_text(json.dumps(replay, indent=2, allow_nan=False) + "\n")
    elif json.loads(dest.read_text()) != replay:
        raise RuntimeError("digits result changed, inspect before updating the public replay")


def report_environment():
    env = {k: v for k, v in os.environ.items() if k not in ("RATTLESQL_LIB", "LD_LIBRARY_PATH", "PYTHONPATH")}
    env["OPENBLAS_NUM_THREADS"] = env["OMP_NUM_THREADS"] = "1"
    return env


def check(root, python, case, samples, *, record=False):
    from package import ROOT

    env = report_environment()
    script = root / "direct_reports.py"
    source = root / case
    source.mkdir()
    subprocess.run([python, "-I", script, "--worker", case, "seed", "0"], cwd=source, env=env, check=True, timeout=180)
    name = {"articles": "articles.db", "orders": "orders.db"}.get(case, "study.db")
    # Run the same backup command documented for a user's own database.
    backup = Path(subprocess.check_output([python.with_name("rattlesql-snapshot"), source / name],
                                         cwd=root, text=True, env=env, timeout=60).rstrip("\n"))
    assert backup.parent.parent == root and not backup.parent.stat().st_mode & 0o077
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
        command = [python.parent / "rattlesql-study", path]
        names = json.loads(subprocess.check_output([*command, "--list"], cwd=source, env=env, timeout=90))
        assert sorted(names) == names and len(names) == 16 and {"limits", "model-A", "model-a"} <= set(names)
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
        item = json.loads(subprocess.check_output([*command, "--study", "limits", "--json"],
                                                   cwd=source, env=env, timeout=90))
        a, b = item["winners"]
        assert item["study"] == "limits" and item["direction"] == "minimize"
        assert (a["number"], b["number"]) == (0, 3) and a["value"] == b["value"] == 0.1
        assert [a["constraints"], b["constraints"]] == [{"memory": -128.0}, {"memory": 0.0}]
        assert "depth" not in a["params"] and type(b["params"]["depth"]) is int
        assert type(b["params"]["rate"]) is float and b["params"]["model"] == "tree"
    if case == "positive":
        run = subprocess.run([python, "-I", "-m", "rattlesql.study", path, "--json"],
                             cwd=source, env=env, text=True, capture_output=True, timeout=90)
        assert run.returncode == 2 and not run.stdout and "finite" in run.stderr
    if case in ("minimum", "tied", "large"):
        # The public example enumerates all winners. Keep that extra work
        # out of the timed, unmodified best_trial comparison below.
        example = subprocess.check_output([python, "-I", root / "example.py", path],
                                          cwd=source, env=env, text=True, timeout=90)
        settings = enumerate(replay["scores"]) if case == "tied" else [(2, 0.1)]
        expected_lines = [f"{i} 0.1 {{'x': {x}}}" for i, x in settings]
        if example.splitlines() != expected_lines:
            raise RuntimeError("wrong trial settings in the standalone report")
    if case == "minimum":
        original_source = (source / name).read_bytes()
        # These must fail before the command writes a single byte to stdout.
        command = [python.parent / "rattlesql-study"]
        missing = source / "absent.db"
        journal = source / (name + "-journal")
        journal.touch(exist_ok=False)
        for candidate in (missing, source / name):
            run = subprocess.run([*command, candidate, "--json"], cwd=source, env=env, capture_output=True, timeout=90)
            assert run.returncode == 2 and not run.stdout and b"cannot read this backup" in run.stderr
        assert not missing.exists() and journal.read_bytes() == b""
        journal.unlink()
        shutil.copyfile(ROOT / "bindings/dialect_check.py", root / "dialect_check.py")
        subprocess.run([python, "-I", root / "dialect_check.py", name], cwd=source, env=env, check=True, timeout=90)
        subprocess.run([python, "-I", script, "--worker", case, "shadow", "0"],
                       cwd=source, env=env, check=True, timeout=90)
        assert (source / name).read_bytes() == original_source and list(source.iterdir()) == [source / name]
    control = exported = None
    sqlite, native = "sqlite", "sqlite+rattlesql"
    # Counterbalance process order and repeat the entire export separately
    # from the time spent in best_trial on an already loaded study.
    timed = samples or case == "digits"
    order = (sqlite, native, native, sqlite) if timed else (sqlite, sqlite, native, native)
    for i, driver in enumerate(order):
        output = subprocess.check_output([python, "-I", script, "--worker", case, driver, str(samples)],
                                         cwd=path.parent, text=True, env=env, timeout=120)
        row = json.loads(output)
        if control is None:
            control = row["result"]
            if case in ("minimum", "maximum", "incomplete") and replay["winners"][case] != control["number"]:
                raise RuntimeError("website winner differs from the Optuna result")
            if case == "named" and replay["limits"] != control["limits"]:
                raise RuntimeError("website budget replay differs from the Optuna results")
        if timed:
            from report_cost import command
            document = command(root, python, path, env, case, driver)
            if exported is None:
                exported = document
                if case == "digits":
                    assert exported == control["report"]
                else:
                    assert exported["winners"] == [{"number": 2, "value": 0.1, "params": {"x": 0.1}, "constraints": {}}]
            assert document == exported
        if row["result"] != control or list(path.parent.iterdir()) != [path] or path.read_bytes() != original:
            raise RuntimeError(f"{case}: different result, changed backup or unexpected sidecar")
        if samples:
            p95 = sorted(row["warm"])[(95 * samples - 1) // 100]
            print(f'{case} {driver}: {len(original)} bytes, first {row["first"]/1e6:.2f} ms, '
                  f'warm p95 of {samples} {p95/1e6:.2f} ms, peak {row["kib"]} KiB', flush=True)
            if "profile" in row:
                print('Native medians [path, image] in microseconds', row["profile"], flush=True)
        if driver in order[:i]:
            detail = control["report"] if case == "digits" else control
            if case == "articles":
                detail = {k: v for k, v in control.items() if k != "fixture"}
            if case == "pareto":
                detail = {name: [t["number"] for t in doc["frontier"]] for name, doc in control.items()}
            print(f'{case} {driver}: {row["statements"]} reads on reopen, {detail}', flush=True)
    if case == "articles":
        # Restore the last native dump, never the control's fixture. SQLite
        # runs in its own process with a new database in an empty directory.
        assert driver == native
        restored = root / "restored"
        restored.mkdir()
        subprocess.run([python, "-I", script, "--worker", case, "restore", "0"],
                       input=row["result"]["fixture"], cwd=restored, text=True, env=env, check=True, timeout=90)
        assert path.read_bytes() == original and list(path.parent.iterdir()) == [path]
        print("Django restored the native export and reproduced it in SQLite", flush=True)
    if case in ("digits", "pareto"):
        if case == "digits":
            check_digits(root, python, path, env, control)
        else:
            check_frontier(root, python, path, env, control, record)
        assert path.read_bytes() == original and list(path.parent.iterdir()) == [path]


def main():
    import argparse
    from python_wheel import ROOT, STEM, TAG
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--bench", action="store_true", help="measure whole commands and repeated reads in both orders")
    mode.add_argument("--orders", action="store_true", help="run the upstream SQLAlchemy order example")
    mode.add_argument("--articles", action="store_true", help="navigate articles with Django's model API")
    mode.add_argument("--digits", action="store_true", help="train, refit and compare accuracy and size")
    parser.add_argument("--record", action="store_true", help="refresh the verified digits results for the site")
    args = parser.parse_args()
    if args.record and not args.digits:
        parser.error("--record requires --digits")
    if not __debug__:
        parser.error("disable Python optimization to keep the comparisons enabled")
    if sys.version_info[:2] != (3, 12) or sys.platform != "linux":
        parser.error("the pinned application wheels require CPython 3.12 on Linux x86-64")
    wheel = ROOT / f".local/wheels/{STEM}-{TAG}.whl"
    print(wheel.name, sha256(wheel.read_bytes()).hexdigest(), flush=True)
    with TemporaryDirectory(prefix="rattlesql-report-") as tmp:
        root = Path(tmp)
        python = install(root, wheel, args.orders, digits=args.digits, articles=args.articles)
        cases = ["minimum", "maximum", "incomplete", "empty", "negative", "positive", "tied", "named"]
        if args.bench:
            cases = ["minimum", "large"]
        if args.orders:
            cases = ["orders"]
        if args.digits:
            cases = ["digits", "pareto"]
        if args.articles:
            cases = ["articles"]
        for case in cases:
            check(root, python, case, 40 if args.bench else 0, record=args.record)
        if "named" in cases:
            from legacy_report import check as check_legacy
            from resume_report import check as check_resume
            check_legacy(root, python, report_environment())
            check_resume(root, python, report_environment())
            live = root / "live"
            live.mkdir()
            shutil.copyfile(ROOT / "tools/live_report.py", root / "live_report.py")
            subprocess.run([python, "-I", root / "live_report.py"], cwd=live, env=report_environment(), check=True, timeout=120)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main()
