"""Compare an Optuna 4 producer with Optuna 5 on two copies of the original study."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import subprocess

VERSION = "4.5.0"


def produce():
    import optuna

    if not __debug__ or any(Path.cwd().iterdir()):
        raise RuntimeError("run with assertions in a new private directory")
    assert optuna.__version__ == VERSION
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    # Use the sampler's own persistence path. No editing system attributes
    # or transplanting old positional lists into a new database.
    sampler = optuna.samplers.TPESampler(seed=7, constraints_func=lambda t: [t.user_attrs["memory"] - 512])
    study = optuna.create_study(storage="sqlite:///study.db", study_name="legacy", sampler=sampler)
    for i, depth in enumerate((None, 3, 7, 5, None)):
        params = {"model": "linear" if depth is None else "tree", "rate": (i + 1) / 100}
        if depth is not None:
            params["depth"] = depth
        study.enqueue_trial(params)

    def objective(trial):
        model = trial.suggest_categorical("model", ["linear", "tree"])
        trial.suggest_float("rate", 0.001, 0.1)
        if model == "tree":
            trial.suggest_int("depth", 1, 9)
        trial.set_user_attr("memory", (384, 640, 768, 512, 320)[trial.number])
        if trial.number == 4:
            trial.report(0.01, 0)
            raise optuna.TrialPruned()
        return (0.1, 0.1, 0.05, 0.1)[trial.number]

    study.optimize(objective, n_trials=5)
    study = optuna.load_study(storage="sqlite:///study.db", study_name="legacy")
    assert [t.system_attrs["constraints"] for t in study.trials] == [[-128], [128], [256], [0], [-192]]
    selected = sorted(study.best_trials, key=lambda t: t.number)
    assert study.best_trial.number in (0, 3)
    assert [(t.number, t.value, t.params) for t in selected] == [
        (0, 0.1, {"model": "linear", "rate": 0.01}),
        (3, 0.1, {"model": "tree", "rate": 0.04, "depth": 5}),
    ]
    # Optuna 5 exposes the positional constraints as a dictionary keyed by index.
    return dict(study=study.study_name, direction=study.direction.name.lower(), winners=[
        dict(number=t.number, value=t.value, params=t.params, constraints={"0": t.system_attrs["constraints"][0]})
        for t in selected
    ])


def read(url):
    import optuna
    from best_trial import load, report, winners

    assert optuna.__version__ == "5.1.0"
    study = load(url)
    trials = study.get_trials(deepcopy=False)
    assert [t.state.name for t in trials] == ["COMPLETE"] * 4 + ["PRUNED"]
    assert [t.constraints for t in trials] == [{"0": x} for x in (-128, 128, 256, 0, -192)]
    return report(study, winners(study))


def check(root, python, env):
    import sqlite3
    from application_shadow import inputs
    from direct_reports import environment
    from package import ROOT

    # Reuse only verified dependency wheels. The older producer gets no
    # RattleSQL package or Optuna 5 and cannot import the checkout.
    old = root / "producer"
    old.mkdir()
    for package in root.glob("*.whl"):
        if not package.name.startswith("optuna-"):
            (old / package.name).symlink_to(package)
    inputs("optuna-legacy.lock", ROOT / ".local/optuna-legacy", root)
    producer = environment(old, next(root.glob(f"optuna-{VERSION}-*.whl")))
    script = root / "legacy_report.py"
    shutil.copyfile(__file__, script)
    source = old / "source"
    source.mkdir()

    def run(*args, cwd=root):
        return subprocess.check_output(args, cwd=cwd, env=env, timeout=120, text=True)

    expected = json.loads(run(producer, "-I", script, cwd=source))
    path = source / "study.db"
    original = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("SELECT schema_version, library_version FROM version_info").fetchall() == [(12, VERSION)]
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [("v3.2.0.a",)]

    def compare(actual):
        # JSON spelling distinguishes integer parameters from floats.
        assert json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)

    snapshots = [Path(run(python.with_name("rattlesql-snapshot"), path).rstrip("\n")) for _ in range(2)]
    assert snapshots[0].parent != snapshots[1].parent
    image = snapshots[0].read_bytes()
    for driver, backup in zip(("sqlite", "sqlite+rattlesql"), snapshots):
        assert backup.parent.parent == root and not backup.parent.stat().st_mode & 0o077
        backup = backup.rename(backup.with_name("study.db"))
        for _ in range(2):
            assert backup.read_bytes() == image
            result = json.loads(run(python, "-I", root / "direct_reports.py", "--worker", "legacy", driver, "0",
                                    cwd=backup.parent))
            compare(result["result"])
            assert backup.read_bytes() == image and list(backup.parent.iterdir()) == [backup]
        if driver == "sqlite+rattlesql":
            compare(json.loads(run(python.with_name("rattlesql-study"), backup, "--json")))
            assert backup.read_bytes() == image and list(backup.parent.iterdir()) == [backup]
        print(f"Optuna {VERSION} schema 12 v3.2.0.a to {driver} · {len(image)} bytes · "
              f"{result['statements']} reads on reopen · trials 0 and 3", flush=True)
    assert path.read_bytes() == original and list(source.iterdir()) == [path]


if __name__ == "__main__":
    print(json.dumps(produce()))
