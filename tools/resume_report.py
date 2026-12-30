"""Keep winning settings from both sides of an Optuna search-space change."""
import json
from pathlib import Path
import shutil
import subprocess
import sys


def produce(resumed):
    import optuna

    assert optuna.__version__ == "5.1.0"
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    storage = "sqlite:///study.db"
    if resumed:
        study = optuna.load_study(storage=storage, study_name="booster")
        assert len(study.trials) == 2
    else:
        study = optuna.create_study(storage=storage, study_name="booster")

    settings = [
        dict(rate=0.1, depth=5, stop=True, patience=4),
        dict(rate=0.2, depth=3, stop=False),
        dict(rate=0.01, depth=16, stop=True, patience=10, fraction=0.75),
        dict(rate=0.02, depth=12, stop=False, fraction=0.5),
        dict(rate=0.03, depth=8, stop=False, fraction=1.0),
    ]
    for params in (settings[2:] if resumed else settings[:2]):
        study.enqueue_trial(params)
        trial = study.ask()
        if resumed:
            trial.suggest_float("rate", 0.01, 0.05, log=True)
            trial.suggest_int("depth", 8, 16, step=2)
            trial.suggest_float("fraction", 0.5, 1.0, step=0.25)
        else:
            trial.suggest_float("rate", 0.1, 0.5, log=True)
            trial.suggest_int("depth", 1, 6)
        if trial.suggest_categorical("stop", [False, True]):
            trial.suggest_int("patience", 1, 10)
        trial.set_constraint("memory", (384, 360, 640, 512, 480)[trial.number] - 512)
        study.tell(trial, (0.1, 0.3, 0.05, 0.1, 0.4)[trial.number])

    # Ask the producer independently. Trial 2 beats both winners but exceeds
    # the limit. Trial 0's rate and depth lie outside both new ranges.
    study = optuna.load_study(storage=storage, study_name="booster")
    winners = sorted(study.best_trials, key=lambda t: t.number)
    assert [t.number for t in winners] == ([0, 3] if resumed else [0])
    assert [t.value for t in winners] == [0.1] * len(winners)
    assert [t.constraints for t in winners] == [{"memory": -128.0}, {"memory": 0.0}][:len(winners)]
    params = [t.params for t in study.trials]
    assert json.dumps(params, sort_keys=True) == json.dumps(settings if resumed else settings[:2], sort_keys=True)
    return dict(study=study.study_name, direction=study.direction.name.lower(), winners=[
        dict(number=t.number, value=t.value, params=t.params, constraints=t.constraints) for t in winners
    ])


def check(root, python, env):
    source = root / "resume"
    source.mkdir()
    script = root / "resume_report.py"
    shutil.copyfile(__file__, script)

    def run(*args, cwd=root):
        result = subprocess.run(args, cwd=cwd, env=env, timeout=90, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        return result.stdout

    # Resume in a fresh process on the same training database. Keep both
    # snapshots for separate reports after the search space has changed.
    copies = []
    database = source / "study.db"
    for stage in ("start", "resume"):
        producer = run(python, "-I", script, stage, cwd=source)
        original = database.read_bytes()
        backup = Path(run(python.with_name("rattlesql-snapshot"), database).rstrip("\n"))
        assert backup.parent.parent == root and not backup.parent.stat().st_mode & 0o077
        assert database.read_bytes() == original and list(source.iterdir()) == [database]
        copies.append((backup, backup.read_bytes(), json.loads(producer)))
    assert copies[0][0].parent != copies[1][0].parent

    for backup, image, expected in reversed(copies):
        # The wrapper blocks SQLite connects in the native driver. Reopen
        # with the installed console script as well. Compare JSON types so
        # a boolean mistaken for its integer category index fails.
        for mode in ([], ["--compact"]):
            args = [backup, "--json", *mode]
            for command in ([python, "-I", root / "report_cost.py", "sqlite"],
                            [python, "-I", root / "report_cost.py", "sqlite+rattlesql"],
                            [python.with_name("rattlesql-study")]):
                result = json.loads(run(*command, *args, cwd=backup.parent))
                assert json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True)
                assert backup.read_bytes() == image and list(backup.parent.iterdir()) == [backup]
        print(f"Optuna resume · {len(image)} bytes · full and compact winners",
              [t["number"] for t in expected["winners"]], flush=True)
    assert database.read_bytes() == original and list(source.iterdir()) == [database]


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["start"], ["resume"]):
        raise SystemExit("run via make optuna-report with assertions enabled")
    resumed = sys.argv[1] == "resume"
    files = {Path.cwd() / "study.db"} if resumed else set()
    if Path.cwd() != Path(__file__).parent / "resume" or set(Path.cwd().iterdir()) != files:
        raise SystemExit("expected a private fixture directory")
    print(json.dumps(produce(resumed)))
