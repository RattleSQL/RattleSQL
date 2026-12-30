"""Measure full and compact winner exports on a private 10,000-trial Optuna backup."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns


def settings(i):
    params = {"model": "tree" if i % 2 else "linear", "rate": (i % 1000 + 1) / 1000}
    if i % 2:
        params["depth"] = i % 20 + 1
    return params


def seed():
    import optuna
    from optuna.distributions import CategoricalDistribution, FloatDistribution, IntDistribution

    assert not Path("study.db").exists()
    study = optuna.create_study(storage="sqlite:///study.db", direction="minimize", study_name="long")
    distributions = {"model": CategoricalDistribution(["linear", "tree"]),
                     "rate": FloatDistribution(0., 1.), "depth": IntDistribution(1, 20)}
    for i in range(10_000):
        params = settings(i)
        # One better and one tied trial violate the constraint. The last
        # feasible winner lies exactly on it and in a different ORM batch.
        score = 0. if i == 1 else 0.1 if i in (0, 2, 9999) else 1. + i
        margin = 1 if i in (1, 2) else -1 if i < 9999 else 0
        study.add_trial(optuna.trial.create_trial(
            value=score, params=params, distributions={k: distributions[k] for k in params},
            constraints={"memory": margin}))
        if (i + 1) % 1000 == 0:
            print(f"{i + 1} completed trials", flush=True)


def controls(root, python, env):
    # Small negative controls use existing interleaved, pruned and malformed
    # studies. Compare each successful export with the original full reader.
    folder = root / "controls"
    folder.mkdir()
    subprocess.run([python, "-I", root / "direct_reports.py", "--worker", "named", "seed", "0"],
                   cwd=folder, env=env, check=True, timeout=90)
    command = [python.with_name("rattlesql-study"), folder / "study.db", "--json"]
    original = command[1].read_bytes()
    for name in ("model-A", "model-a", "limits", "limits-max", "legacy"):
        args = [*command, "--study", name]
        full = subprocess.check_output(args, cwd=folder, env=env, timeout=90)
        compact = subprocess.check_output([*args, "--compact"], cwd=folder, env=env, timeout=90)
        assert compact == full
    for name in ("missing", "switched", "mixed", "none"):
        result = subprocess.run([*command, "--study", name, "--compact"], cwd=folder, env=env,
                                capture_output=True, timeout=90)
        assert result.returncode == 2 and not result.stdout
    assert command[1].read_bytes() == original and list(folder.iterdir()) == [command[1]]

    # A damaged copy missing a losing score must fail too. An inner join
    # would silently omit the evidence that a complete trial was unreadable.
    broken = folder / "broken.db"
    broken.write_bytes(original)
    with closing(sqlite3.connect(broken)) as db:
        changed = db.execute("DELETE FROM trial_values WHERE trial_id IN "
                             "(SELECT trial_id FROM trials JOIN studies USING(study_id) "
                             "WHERE study_name='model-A' AND number=0)")
        assert changed.rowcount == 1
        db.commit()
    result = subprocess.run([command[0], broken, "--study", "model-A", "--compact", "--json"],
                            cwd=folder, env=env, capture_output=True, timeout=90)
    assert result.returncode == 2 and not result.stdout and b"unexpected objective" in result.stderr

    for case in ("negative", "positive", "empty"):
        folder = root / case
        folder.mkdir()
        subprocess.run([python, "-I", root / "direct_reports.py", "--worker", case, "seed", "0"],
                       cwd=folder, env=env, check=True, timeout=90)
        args = [command[0], folder / "study.db"]
        if case != "empty":
            full = subprocess.check_output(args, cwd=folder, env=env, timeout=90)
            compact = subprocess.check_output([*args, "--compact"], cwd=folder, env=env, timeout=90)
            assert compact == full and b"inf" in full
        result = subprocess.run([*args, "--compact", "--json"], cwd=folder, env=env,
                                capture_output=True, timeout=90)
        error = b"No feasible" if case == "empty" else b"finite numbers"
        assert result.returncode == 2 and not result.stdout and error in result.stderr


def tie_copy(root, backup, ties):
    # Change only the scores of trials 3 through ties in a private copy.
    # Trial numbers start at zero and need not equal the storage IDs.
    folder = root / f"ties-{ties}"
    folder.mkdir()
    path = folder / "study.db"
    path.write_bytes(backup.read_bytes())
    with closing(sqlite3.connect(path)) as db:
        changed = db.execute("UPDATE trial_values SET value=0.1 WHERE objective=0 AND trial_id IN "
                             "(SELECT trial_id FROM trials WHERE number BETWEEN 3 AND ?)", (ties,))
        assert changed.rowcount == ties - 2
        db.commit()
    return path


def compare(root, python, path, env, ties):
    # Use the producer's parameters, independent of either driver's decoded output.
    expected = dict(study="long", direction="minimize", winners=[
        dict(number=i, value=0.1, params=settings(i), constraints={"memory": 0. if i == 9999 else -1.})
        for i in (0, *range(3, ties + 1), 9999)
    ])
    original = path.read_bytes()
    print(f"{len(original)} bytes, {ties} feasible winners", flush=True)
    order = [("sqlite", False), ("sqlite+rattlesql", False), ("sqlite+rattlesql", True), ("sqlite", True)]
    if ties in (128, 129):
        order = order[2:]  # Extra compact checks at the parameter batch boundary.
    for driver, compact in [*order, *reversed(order)]:
        mode = ["--compact"] if compact else []
        # The timing wrapper includes startup, imports, discovery, SQL counts and exit,
        # and blocks SQLite connections before importing the native reader.
        start = perf_counter_ns()
        result = subprocess.run([python, "-I", root / "report_cost.py", driver, "--count", path, *mode, "--json"],
                                cwd=path.parent, env=env, text=True, capture_output=True, timeout=180, check=True)
        elapsed = (perf_counter_ns() - start) / 1e6
        peak, statements, selects, parameters = map(int, result.stderr.split())
        assert json.dumps(json.loads(result.stdout), sort_keys=True) == json.dumps(expected, sort_keys=True)
        assert list(path.parent.iterdir()) == [path] and path.read_bytes() == original
        print(driver, "compact" if compact else "full", f"{elapsed:.2f} ms, peak {peak} KiB,",
              f"{statements} statements, {selects} SELECTs, {parameters} parameter queries", flush=True)
        assert statements >= selects >= parameters > 0
        if compact:
            assert parameters == (ties + 127) // 128
    # Also test the installed entry point outside the timing wrapper.
    output = subprocess.check_output([python.with_name("rattlesql-study"), path, "--compact", "--json"],
                                     cwd=path.parent, env=env, timeout=180)
    assert json.loads(output) == expected
    assert list(path.parent.iterdir()) == [path] and path.read_bytes() == original


def main():
    from direct_reports import install, report_environment
    from python_wheel import ROOT, STEM, TAG

    if not __debug__ or sys.version_info[:2] != (3, 12) or sys.platform != "linux":
        raise SystemExit("run with assertions on CPython 3.12, Linux x86-64")
    wheel = ROOT / f".local/wheels/{STEM}-{TAG}.whl"
    env = report_environment()
    with TemporaryDirectory(prefix="rattlesql-long-") as tmp:
        root = Path(tmp)
        python = install(root, wheel, False)
        controls(root, python, env)
        subprocess.run([python, "-I", Path(__file__).resolve(), "--seed"], cwd=root, env=env, timeout=900, check=True)
        backup = subprocess.check_output([python.with_name("rattlesql-snapshot"), "study.db"],
                                         cwd=root, env=env, text=True, timeout=60)
        path = Path(backup.rstrip("\n"))
        original = path.read_bytes()
        compare(root, python, path, env, 2)
        for ties in (20, 200, 128, 129):
            compare(root, python, tie_copy(root, path, ties), env, ties)
        assert list(path.parent.iterdir()) == [path] and path.read_bytes() == original


if __name__ == "__main__":
    if sys.argv[1:] == ["--seed"]:
        seed()
    else:
        main()
