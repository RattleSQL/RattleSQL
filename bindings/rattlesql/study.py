"""Report every feasible winner of an Optuna study on a private, closed backup."""
import argparse
import json
from math import isfinite, isnan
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
        raise ValueError("this report requires one objective, use --pareto for two")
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


def compact_winners(study, storage):
    """Project scores and constraints, then load the winners in batches."""
    import optuna

    if len(study.directions) != 1:
        raise ValueError("--compact requires one objective")
    # The pinned Optuna 5.1 storage has already checked the schema version.
    # LEFT JOIN keeps a completed trial with a missing score visible so we
    # refuse it. Scope both reads by study ID, never by the local trial number.
    study_id = storage.get_study_id_from_name(study.study_name)
    attrs = {}
    completed = {}
    with storage.engine.connect() as conn:
        for key, name, raw in conn.exec_driver_sql(
            "SELECT s.trial_id, s.key, s.value_json FROM trial_system_attributes s "
            "JOIN trials t ON t.trial_id=s.trial_id WHERE t.study_id=? AND t.state='COMPLETE'", (study_id,)
        ):
            if name == "constraints" or name.startswith("constraints:"):
                attrs.setdefault(key, {})[name] = json.loads(raw)
        for key, number, objective, value, kind in conn.exec_driver_sql(
            "SELECT t.trial_id, t.number, v.objective, v.value, v.value_type "
            "FROM trials t LEFT JOIN trial_values v ON v.trial_id=t.trial_id "
            "WHERE t.study_id=? AND t.state='COMPLETE'", (study_id,)
        ):
            if objective != 0 or type(number) is not int or number in completed:
                raise ValueError("unexpected objective or trial number in backup")
            if kind in ("INF_NEG", "INF_POS") and value is None:
                value = float("-inf" if kind == "INF_NEG" else "inf")
            elif kind != "FINITE" or type(value) not in (int, float) or not isfinite(value):
                raise ValueError("invalid completed score in backup")
            trial = optuna.trial.create_trial(value=value, system_attrs=attrs.pop(key, {}))
            trial.number = number
            completed[number] = (key, trial)
    if attrs:
        raise ValueError("constraint without a completed score")
    feasible = feasible_trials(trial for _, trial in completed.values())
    if not feasible:
        raise ValueError("No feasible trials are completed yet.")
    rank = min if study.direction == optuna.study.StudyDirection.MINIMIZE else max
    score = rank(t.value for t in feasible)
    return _load_winners(storage, study_id, [completed[t.number] for t in feasible if t.value == score])


def _load_winners(storage, study_id, projected):
    from optuna.storages._rdb.models import TrialModel
    from optuna.trial import TrialState
    from sqlalchemy import select
    from sqlalchemy.orm import Session, raiseload, selectinload

    # Use the pinned Optuna 5.1 decoder for conditional and categorical
    # parameters. RDBStorage._get_trials can fall back to loading every
    # trial. Select only these IDs and disallow per-trial lazy reads.
    query = select(TrialModel).where(TrialModel.study_id == study_id).options(
        selectinload(TrialModel.params), selectinload(TrialModel.values),
        selectinload(TrialModel.user_attributes), selectinload(TrialModel.system_attributes),
        selectinload(TrialModel.intermediate_values), raiseload("*"),
    )
    selected = []
    batch_size = 128
    with Session(storage.engine) as session:
        for start in range(0, len(projected), batch_size):
            pending = dict(projected[start:start + batch_size])
            for row in session.scalars(query.where(TrialModel.trial_id.in_(pending))):
                trial = pending.pop(row.trial_id, None)
                if trial is None or row.study_id != study_id:
                    raise ValueError("unexpected winning trial in backup")
                item = storage._build_frozen_trial_from_trial_model(row)
                if (item.state != TrialState.COMPLETE or item.number != trial.number or
                        item.value != trial.value or item.constraints != trial.constraints):
                    raise ValueError("projected score and Optuna trial disagree")
                selected.append(item)
    if len(selected) != len(projected):
        raise ValueError("missing winning trial in backup")
    return sorted(selected, key=lambda t: t.number)


def pareto(study):
    """Return all feasible, nondominated trials in a two-objective study."""
    import optuna

    directions = [d.name.lower() for d in study.directions]
    if len(directions) != 2 or any(d not in ("maximize", "minimize") for d in directions):
        raise ValueError("--pareto requires exactly two objectives")
    completed = study.get_trials(deepcopy=False, states=(optuna.trial.TrialState.COMPLETE,))
    feasible = feasible_trials(completed)
    if not feasible:
        raise ValueError("No feasible trials are completed yet.")

    # Orient both objectives toward lower scores. Sorting by the pair puts
    # every possible dominator before its target. A new frontier point must
    # beat the best second score, or tie both coordinates of that point.
    points = []
    for trial in feasible:
        values = trial.values
        if values is None or len(values) != 2 or not all(type(v) in (int, float) and isfinite(v) for v in values):
            raise ValueError("JSON requires finite numbers for both objectives")
        pair = tuple(-v if d == "maximize" else v for d, v in zip(directions, values))
        points.append((pair, trial.number))
    expected = []
    best = None
    points.sort()
    for pair, number in points:
        if best is None or pair[1] < best[1] or pair == best:
            expected.append(number)
            best = pair

    selected = sorted(study.best_trials, key=lambda t: t.number)
    if [t.number for t in selected] != sorted(expected):
        raise ValueError("trial listing and best_trials disagree")
    for trial in selected:
        metadata = (*trial.params.values(), *trial.constraints.values())
        if any(type(v) is float and not isfinite(v) for v in metadata):
            raise ValueError("JSON requires finite numbers for parameters and constraints")
    return {
        "study": study.study_name,
        "directions": directions,
        "frontier": [dict(number=t.number, values=t.values, params=t.params, constraints=t.constraints)
                     for t in selected],
    }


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
    strategy = parser.add_mutually_exclusive_group()
    strategy.add_argument("--compact", action="store_true", help="load parameters only for single-objective winners")
    strategy.add_argument("--pareto", action="store_true", help="export the two-objective Pareto frontier as JSON")
    parser.add_argument("--json", action="store_true", help="export the winning settings, scores and constraints")
    args = parser.parse_args()
    if args.list and (args.compact or args.pareto):
        parser.error("--list cannot be used with --compact or --pareto")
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
        storage = optuna.storages.RDBStorage(url) if args.compact else url
        study = load(storage, args.study)
        if args.compact:
            selected = compact_winners(study, storage)
        elif args.pareto:
            result = pareto(study)
        else:
            selected = winners(study)
    except ValueError as error:
        parser.error(str(error))
    except (SQLAlchemyError, optuna.exceptions.StorageInternalError, OSError):
        parser.error("cannot read this backup, check the schema and use a closed copy without sidecars")
    if args.pareto or args.json:
        # Build the entire document before writing. Never emit partial
        # settings or nonstandard JSON constants for infinite scores.
        try:
            document = json.dumps(result if args.pareto else report(study, selected), allow_nan=False)
        except ValueError:
            hint = "" if args.pareto else ", omit --json for the text report"
            parser.error("JSON requires finite numbers" + hint)
        print(document)
    else:
        for trial in selected:
            print(trial.number, trial.value, trial.params)


if __name__ == "__main__":
    main()
