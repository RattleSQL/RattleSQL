"""Exercise Optuna's own storage and ORM on disposable single-objective studies."""
from math import inf
from pathlib import Path
import sys
from time import perf_counter_ns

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


def seed(case):
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    assert not Path("study.db").exists()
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
        limited = create("limits", "minimize")
        for x in (-1.0, 1.0):
            limited.add_trial(optuna.trial.create_trial(
                value=0.1, params={"x": x}, constraints={"limit": x},
                distributions={"x": optuna.distributions.FloatDistribution(-1, 1)}))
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


def read(url, case, samples):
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
        try:
            winners(load(url, "limits"))
        except ValueError as error:
            assert "requires an unconstrained study" in str(error)
        else:
            raise AssertionError("infeasible tied settings could be printed")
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
