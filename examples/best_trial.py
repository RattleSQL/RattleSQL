"""Read a private, closed backup containing one unconstrained Optuna study."""
import argparse
from pathlib import Path

import optuna


def load(url):
    name, = optuna.study.get_all_study_names(storage=url)
    return optuna.load_study(study_name=name, storage=url)


def winners(study):
    # best_trial omits a final tie-breaker. Compare every completed trial
    # before printing any settings. Never silently drop an equally good run.
    best = study.best_trial
    completed = study.get_trials(deepcopy=False, states=(optuna.trial.TrialState.COMPLETE,))
    if any("constraints" in trial.system_attrs for trial in completed):
        raise ValueError("this report requires an unconstrained study")
    tied = sorted((trial for trial in completed if trial.value == best.value), key=lambda trial: trial.number)
    if not any(trial.number == best.number and trial.params == best.params for trial in tied):
        raise ValueError("trial listing and best_trial disagree")
    return tied


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="path printed by snapshot.py")
    path = str(parser.parse_args().backup.absolute())
    if any(c in path for c in "?{}"):
        parser.error("use a backup path without URL options or Optuna template braces")
    study = load("sqlite+rattlesql:///" + path)
    for trial in winners(study):
        print(trial.number, trial.value, trial.params)
