"""Report all tied winners for one unconstrained Optuna study on a private, closed backup."""
import argparse
from pathlib import Path

import optuna


def load(url, name=None):
    names = optuna.study.get_all_study_names(storage=url)
    if not names:
        raise ValueError("no studies in this backup")
    if name is None:
        if len(names) != 1:
            raise ValueError("multiple studies in this backup, specify --study NAME")
        name, = names
    if name not in names:
        raise ValueError("no study with that exact name in this backup")
    study = optuna.load_study(study_name=name, storage=url)
    if study.study_name != name:
        raise ValueError("the loaded study name differs from the requested name")
    return study


def winners(study):
    # best_trial omits a final tie-breaker. Compare every completed trial
    # before printing any settings. Never silently drop an equally good run.
    if len(study.directions) != 1:
        raise ValueError("this report requires one objective")
    completed = study.get_trials(deepcopy=False, states=(optuna.trial.TrialState.COMPLETE,))
    # Optuna 5 stores named constraints separately from the legacy list.
    if any(trial.constraints or "constraints" in trial.system_attrs for trial in completed):
        raise ValueError("this report requires an unconstrained study")
    best = study.best_trial
    rank = min if study.direction == optuna.study.StudyDirection.MINIMIZE else max
    score = rank(trial.value for trial in completed)
    if best.value != score:
        raise ValueError("the best score differs from the completed trials")
    tied = sorted((trial for trial in completed if trial.value == score), key=lambda trial: trial.number)
    if not any(trial.number == best.number and trial.params == best.params for trial in tied):
        raise ValueError("trial listing and best_trial disagree")
    return tied


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="path printed by snapshot.py")
    parser.add_argument("--study", help="exact name, required if the backup contains several studies")
    args = parser.parse_args()
    path = str(args.backup.absolute())
    if any(c in path for c in "?{}"):
        parser.error("use a backup path without URL options or Optuna template braces")
    try:
        selected = winners(load("sqlite+rattlesql:///" + path, args.study))
    except ValueError as error:
        parser.error(str(error))
    for trial in selected:
        print(trial.number, trial.value, trial.params)
