"""Exercise Optuna's own storage and ORM on disposable studies."""
import json
from math import inf
from pathlib import Path
import sys
from time import perf_counter_ns
from unittest import TestCase

import optuna
from optuna.trial import TrialState

from best_trial import load, winners

VALUES = (0.8, 0.4, 0.1, 0.7, 0.5)
EXPECTED = {
    "minimum": (2, 0.1, {"x": 0.1}),
    "maximum": (0, 0.8, {"x": 0.8}),
    "incomplete": (1, 0.4, {"x": 0.4}),
    "negative": (1, -inf, {"x": 0.4}),
    "positive": (2, inf, {"x": 0.1}),
    "large": (2, 0.1, {"x": 0.1}),
}


def seed_limits(study):
    # A synthetic resource budget. Prune before measuring trial 4.
    study.set_user_attr("limit_mib", 512)
    for rate, depth in zip((0.01, 0.02, 0.05, 0.03, 0.04), (None, 6, 10, 4, None)):
        settings = {"model": "linear" if depth is None else "tree", "rate": rate}
        if depth is not None:
            settings["depth"] = depth
        study.enqueue_trial(settings)

    def objective(trial):
        model = trial.suggest_categorical("model", ["linear", "tree"])
        trial.suggest_float("rate", 0.001, 1.0, log=True)
        if model == "tree":
            trial.suggest_int("depth", 1, 12)
        minimize = study.direction == optuna.study.StudyDirection.MINIMIZE
        if trial.number == 4:
            trial.report(0.01 if minimize else 0.99, 0)
            raise optuna.TrialPruned()
        memory = (384, 576, 768, 512)[trial.number]
        trial.set_user_attr("memory_mib", memory)
        trial.set_constraint("memory", memory - 512)
        if minimize:
            return 0.05 if trial.number == 2 else 0.1
        return 0.95 if trial.number == 2 else 0.9

    study.optimize(objective, n_trials=5)


# Legacy Optuna stored a positional list. Bad or incomplete metadata must
# never turn an unmeasured trial into a winner, even if its score is better.
INVALID = {
    "missing": [{"constraints:memory": 0}, {}],
    "changed": [{"constraints:memory": 0}, {"constraints:time": 0}],
    "short": [{"constraints": [0, -1]}, {"constraints": [0]}],
    "empty": [{"constraints": []}],
    "bad-list": [{"constraints": "0"}],
    "bad-number": [{"constraints:memory": False}],
    "nan": [{"constraints:memory": float("nan")}],
    "bad-name": [{"constraints:": 1}],
    "mixed": [{"constraints": [1], "constraints:0": -1}],
    "switched": [{"constraints": [-1]}, {"constraints:0": -1}],
}


def digits():
    # Reuse the fitted classifiers from make digits-report. Here the number
    # of bytes is a second objective instead of a fixed 64 KiB constraint.
    rows = json.loads(Path(__file__).with_name("digits.json").read_text())["trials"]
    assert len(rows) == 24
    return [([float(row["correct"]), float(row["bytes"])],
             {k: v for k, v in row.items() if k not in ("correct", "bytes")}) for row in rows]


def seed_pareto():
    def create(name, *directions):
        return optuna.create_study(storage="sqlite:///study.db", study_name=name, directions=directions)

    study = create("digits", "maximize", "minimize")
    distributions = {
        "model": optuna.distributions.CategoricalDistribution(["tree", "forest"]),
        "depth": optuna.distributions.IntDistribution(4, 9),
        "fraction": optuna.distributions.FloatDistribution(.25, 1.),
        "trees": optuna.distributions.IntDistribution(3, 27),
    }
    for values, params in digits():
        study.add_trial(optuna.trial.create_trial(
            values=values, params=params, distributions={k: distributions[k] for k in params}))

    # Reverse both directions. 0 and 2 tie, 3 loses on score alone, 4 on cost
    # alone. Trial 5 would dominate every other trial if we ignored latency.
    ties = create("ties", "minimize", "maximize")
    depth = optuna.distributions.IntDistribution(1, 6)
    for i, values in enumerate(((2, 8), (1, 7), (2, 8), (1, 6), (3, 8), (0, 10))):
        ties.add_trial(optuna.trial.create_trial(
            values=values, params={"depth": i + 1}, distributions={"depth": depth},
            constraints={"memory": -i, "latency": i - 4}))
    ties.add_trial(optuna.trial.create_trial(state=TrialState.PRUNED))
    missing = create("missing", "minimize", "maximize")
    missing.add_trial(optuna.trial.create_trial(values=[2, 8], constraints={"memory": 0}))
    missing.add_trial(optuna.trial.create_trial(values=[1, 9]))
    none = create("none", "minimize", "maximize")
    none.add_trial(optuna.trial.create_trial(values=[1, 9], constraints={"memory": 1}))
    three = create("three", "minimize", "maximize", "minimize")
    three.add_trial(optuna.trial.create_trial(values=[1, 9, 1]))
    infinite = create("infinite", "minimize", "maximize")
    infinite.add_trial(optuna.trial.create_trial(values=[1, inf]))


def seed(case):
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    assert not Path("study.db").exists()
    if case == "pareto":
        return seed_pareto()
    if case == "named":
        # Same trial numbers, interleaved rows, opposite directions and
        # case-sensitive names. A trial from the other study must never win.
        def create(name, direction):
            return optuna.create_study(storage="sqlite:///study.db", study_name=name, direction=direction)
        low = create("model-A", "minimize")
        high = create("model-a", "maximize")
        for study, value, x in ((low, 0.4, 0.4), (high, 0.0, 0.0), (low, 0.1, 0.1),
                                (high, 0.9, 0.9), (low, 0.1, 0.3)):
            study.add_trial(optuna.trial.create_trial(
                value=value, params={"x": x},
                distributions={"x": optuna.distributions.FloatDistribution(0, 1)}))
        seed_limits(create("limits", "minimize"))
        seed_limits(create("limits-max", "maximize"))
        for name, rows in {
            "legacy": [{"constraints": [0, -1]}, {"constraints": [-1, 1]}],
            "none": [{"constraints:memory": 2}, {"constraints:memory": 1}],
            **INVALID,
        }.items():
            study = create(name, "minimize")
            for i, attrs in enumerate(rows):
                study.add_trial(optuna.trial.create_trial(value=0.5 - 0.1 * i, system_attrs=attrs))
        return
    direction = "maximize" if case in ("maximum", "positive") else "minimize"
    study = optuna.create_study(storage="sqlite:///study.db", direction=direction)
    if case == "empty":
        return

    def objective(trial):
        x = trial.suggest_float("x", 0, 1)
        if case in ("negative", "positive"):
            return (0.8, -inf, inf, 0.7, 0.5)[trial.number]
        if case == "incomplete" and x == 0.1:
            trial.report(x, 0)
            raise optuna.TrialPruned()
        return x

    for x in VALUES:
        study.enqueue_trial({"x": x})
    if case == "tied":
        trials = [study.ask() for _ in VALUES]
        for trial in trials:
            trial.suggest_float("x", 0, 1)
        for trial in reversed(trials):
            study.tell(trial, 0.1)
        return
    study.optimize(objective, n_trials=5)
    if case == "incomplete":
        study.tell(study.ask(), state=TrialState.FAIL)
        study.ask()
        study.enqueue_trial({"x": 0.0})
    if case == "large":
        for i in range(995):
            x = (i + 1000) / 2000
            study.add_trial(optuna.trial.create_trial(
                value=x, params={"x": x},
                distributions={"x": optuna.distributions.FloatDistribution(0, 1)}))


def answer(study, case):
    if case == "empty":
        try:
            study.best_trial
        except ValueError as error:
            return {"error": str(error)}
        raise AssertionError("empty study returned a winner")
    best = study.best_trial
    assert type(best.number) is int and type(best.value) is float
    assert type(best.params) is dict and type(best.params["x"]) is float
    if case == "tied":
        # The ORDER BY has no tie-breaker. Either engine can select any
        # winning trial, but its parameters must belong to that trial.
        assert 0 <= best.number < len(VALUES)
        assert best.value == 0.1 and best.params == {"x": VALUES[best.number]}
        print("tied winner", best.number, best.params, file=sys.stderr)
        return {"tied score": best.value}
    assert (best.number, best.value, best.params) == EXPECTED[case]
    return {"number": best.number, "value": repr(best.value), "params": best.params}


def read_limits(url):
    # Recover all inputs for the public replay from Optuna's own objects.
    result = {}
    for name, metric, expected in (("limits", "loss", 0.1), ("limits-max", "accuracy", 0.9)):
        study = load(url, name)
        best = study.best_trial
        rows = winners(study)
        assert [(t.number, t.value, t.params) for t in rows] == [
            (0, expected, {"model": "linear", "rate": 0.01}),
            (3, expected, {"model": "tree", "rate": 0.03, "depth": 4})]
        assert best.number in (0, 3) and best.value == expected
        trials = study.get_trials(deepcopy=False)
        assert [t.state for t in trials] == [TrialState.COMPLETE] * 4 + [TrialState.PRUNED]
        for t in [best, *rows, *trials]:
            assert type(t.number) is int and type(t.value) is float
            assert type(t.params["model"]) is str and type(t.params["rate"]) is float
            if t.params["model"] == "tree":
                assert type(t.params["depth"]) is int
            else:
                assert "depth" not in t.params
        limit = study.user_attrs["limit_mib"]
        for t in trials[:-1]:
            assert t.constraints == {"memory": t.user_attrs["memory_mib"] - limit}
        shared = dict(limit=limit, memory=[t.user_attrs.get("memory_mib") for t in trials],
                      model=[t.params["model"] for t in trials], rate=[t.params["rate"] for t in trials],
                      depth=[t.params.get("depth") for t in trials], winners=[t.number for t in rows])
        if result:
            assert all(result[k] == v for k, v in shared.items())
        result.update(shared)
        result[metric] = [t.value for t in trials[:-1]] + [trials[-1].intermediate_values[0]]
    return result


def read_pareto(url):
    from best_trial import pareto

    # Independent pairwise check on the original fitted models. A competitor
    # must do at least as well on both metrics and strictly better on one.
    models = digits()
    frontier = []
    for i, (values, params) in enumerate(models):
        correct, size = values
        if not any(score >= correct and cost <= size and (score > correct or cost < size)
                   for (score, cost), _ in models):
            frontier.append(dict(number=i, values=values, params=params, constraints={}))
    ties = [dict(number=i, values=values, params={"depth": i + 1},
                 constraints={"memory": float(-i), "latency": float(i - 4)})
            for i, values in enumerate(([2., 8.], [1., 7.], [2., 8.]))]
    expected = {
        "digits": dict(study="digits", directions=["maximize", "minimize"], frontier=frontier),
        "ties": dict(study="ties", directions=["minimize", "maximize"], frontier=ties),
    }
    result = {name: pareto(load(url, name)) for name in expected}
    # Compare JSON so a float in place of an integer parameter also fails.
    assert json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True)
    for name, message in (("missing", "inconsistent constraints"), ("none", "No feasible trials"),
                          ("three", "exactly two objectives"), ("infinite", "finite numbers")):
        study = load(url, name)
        with TestCase().assertRaisesRegex(ValueError, message):
            pareto(study)
    return result


def read(url, case, samples):
    if case == "pareto":
        return read_pareto(url), 0, []
    if case == "named":
        results = {}
        for name in ("model-A", "model-a"):
            trials = winners(load(url, name))
            for trial in trials:
                assert type(trial.number) is int and type(trial.value) is float
                assert type(trial.params) is dict and type(trial.params["x"]) is float
            results[name] = [(t.number, t.value, t.params) for t in trials]
        assert results == {"model-A": [(1, 0.1, {"x": 0.1}), (2, 0.1, {"x": 0.3})],
                           "model-a": [(1, 0.9, {"x": 0.9})]}
        results["limits"] = read_limits(url)
        assert [(t.number, t.value) for t in winners(load(url, "legacy"))] == [(0, 0.5)]
        none = load(url, "none")
        for read_result in (lambda: none.best_trial, lambda: winners(none)):
            try:
                read_result()
            except ValueError as error:
                assert str(error) == "No feasible trials are completed yet."
            else:
                raise AssertionError("study without feasible trials returned a winner")
        for name in INVALID:
            try:
                winners(load(url, name))
            except ValueError as error:
                assert "constraint" in str(error)
            else:
                raise AssertionError(f"accepted invalid constraints in {name}")
        return results, 0, []
    start = perf_counter_ns()
    study = load(url)
    result = answer(study, case)
    first = perf_counter_ns() - start
    warm = []
    if case == "tied":
        assert [(t.number, t.value, t.params) for t in winners(study)] == [
            (i, 0.1, {"x": x}) for i, x in enumerate(VALUES)]
    if samples:
        assert answer(study, case) == result
        for _ in range(samples):
            start = perf_counter_ns()
            current = answer(study, case)
            warm.append(perf_counter_ns() - start)
            assert current == result
    return result, first, warm


def shadow_report():
    """A separate diagnostic pass. Only SQLite serves these answers."""
    import rattlesql.shadow as shadow

    with shadow.task() as task:
        with task.operation("setup"):
            storage = optuna.storages.RDBStorage("sqlite:///study.db", engine_kwargs={"module": shadow})
        with task.operation("lookup"):
            name, = optuna.study.get_all_study_names(storage=storage)
        with task.operation("load"):
            study = optuna.load_study(study_name=name, storage=storage)
        with task.operation("rank"):
            answer(study, "minimum")
    storage.engine.dispose()
    rows = task.report()
    assert {row["operation"] for row in rows} == {"setup", "lookup", "load", "rank"}
    assert all(row["same"] and not row["refused"] and not row["different"] for row in rows)
    print("shadow matches", {row["operation"]: row["same"] for row in rows})
