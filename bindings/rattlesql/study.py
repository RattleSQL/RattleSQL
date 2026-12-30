"""Report every feasible winner of an Optuna study on a private, closed backup."""
import argparse
import json
from math import isnan
from pathlib import Path


def load(url, name=None):
    import optuna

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


def feasible_trials(completed):
    # Optuna merges a legacy positional list and individually named values.
    # Mixing them can silently overwrite a constraint called "0". A missing
    # set also passes all([]), so check the schema before ranking any trial.
    schema = None
    feasible = []
    for trial in completed:
        attrs = trial.system_attrs
        legacy = "constraints" in attrs
        if legacy:
            values = attrs["constraints"]
            if not isinstance(values, list) or not values or any(k.startswith("constraints:") for k in attrs):
                raise ValueError("invalid or mixed constraint formats")
        limits = trial.constraints
        if "" in limits or any(type(x) not in (int, float) or (type(x) is float and isnan(x))
                               for x in limits.values()):
            raise ValueError("invalid constraint name or value")
        current = (legacy, frozenset(limits))
        if schema is not None and current != schema:
            raise ValueError("inconsistent constraints across completed trials")
        schema = current
        if all(value <= 0 for value in limits.values()):
            feasible.append(trial)
    return feasible


def winners(study):
    import optuna

    # best_trial omits a final tie-breaker. Compare every completed trial
    # before printing any settings. Never silently drop an equally good run.
    if len(study.directions) != 1:
        raise ValueError("this report requires one objective")
    completed = study.get_trials(deepcopy=False, states=(optuna.trial.TrialState.COMPLETE,))
    feasible = feasible_trials(completed)
    best = study.best_trial
    rank = min if study.direction == optuna.study.StudyDirection.MINIMIZE else max
    score = rank(trial.value for trial in feasible)
    if best.value != score:
        raise ValueError("the best score differs from the feasible trials")
    tied = sorted((trial for trial in feasible if trial.value == score), key=lambda trial: trial.number)
    if not any(trial.number == best.number and trial.params == best.params for trial in tied):
        raise ValueError("trial listing and best_trial disagree")
    return tied


def report(study, selected):
    return {
        "study": study.study_name,
        "direction": study.direction.name.lower(),
        "winners": [dict(number=t.number, value=t.value, params=t.params, constraints=t.constraints)
                    for t in selected],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="trusted, closed SQLite backup that will not change")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--study", help="exact name, required if the backup contains several studies")
    mode.add_argument("--list", action="store_true", help="list the study names as a JSON array")
    parser.add_argument("--json", action="store_true", help="export the winning settings, scores and constraints")
    args = parser.parse_args()
    path = str(args.backup.absolute())
    if any(c in path for c in "?{}"):
        parser.error("use a backup path without URL options or Optuna template braces")
    try:
        import optuna
        from sqlalchemy.exc import SQLAlchemyError
    except ImportError:
        parser.error("install the optuna extra with this wheel to read studies")

    url = "sqlite+rattlesql:///" + path
    try:
        if args.list:
            print(json.dumps(sorted(optuna.study.get_all_study_names(storage=url))))
            return
        study = load(url, args.study)
        selected = winners(study)
    except ValueError as error:
        parser.error(str(error))
    except (SQLAlchemyError, optuna.exceptions.StorageInternalError, OSError):
        parser.error("cannot read this backup, check the schema and use a closed copy without sidecars")
    if args.json:
        # Build the entire document before writing. Never emit partial
        # settings or nonstandard JSON constants for infinite scores.
        try:
            document = json.dumps(report(study, selected), allow_nan=False)
        except ValueError:
            parser.error("JSON requires finite numbers, omit --json for the text report")
        print(document)
    else:
        for trial in selected:
            print(trial.number, trial.value, trial.params)


if __name__ == "__main__":
    main()
