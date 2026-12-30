"""Choose a digits classifier under a 64 KiB tree-array budget, then rebuild it."""
import json
from pathlib import Path
import sys

BUDGET = 64 * 1024
NAME = "Digits / 64 KiB"


def split():
    from sklearn.datasets import load_digits
    from sklearn.model_selection import train_test_split

    features, labels = load_digits(return_X_y=True)
    pool, test, target, truth = train_test_split(features, labels, test_size=.2, stratify=labels, random_state=17)
    train, valid, y, answers = train_test_split(pool, target, test_size=.25, stratify=target, random_state=19)
    assert (len(train), len(valid), len(test)) == (1077, 360, 360)
    return (train, y), (valid, answers), (test, truth)


def fit(params, train):
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.tree import DecisionTreeClassifier

    common = dict(random_state=23, max_depth=params["depth"], max_features=params["fraction"])
    if params["model"] == "tree":
        model = DecisionTreeClassifier(**common)
    else:
        model = RandomForestClassifier(**common, n_estimators=params["trees"])
    model.fit(*train)
    # Count only the actual node and prediction arrays. The Python process,
    # transient working memory and serialized model have different costs.
    trees = [model] if params["model"] == "tree" else model.estimators_
    size = sum(array.nbytes for tree in trees for key, array in tree.tree_.__getstate__().items()
               if key in ("nodes", "values"))
    return model, size


def correct(model, sample):
    x, y = sample
    return int((model.predict(x) == y).sum())


def seed():
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    assert not Path("study.db").exists()
    study = optuna.create_study(storage="sqlite:///study.db", study_name=NAME, direction="maximize")
    train, valid, _ = split()
    grid = []
    for depth in (4, 6, 9):
        for fraction in (.25, 1.0):
            for trees in (1, 3, 9, 27):
                params = dict(model="tree" if trees == 1 else "forest", depth=depth, fraction=fraction)
                if trees != 1:
                    params.update(trees=trees)
                grid.append(params)
                study.enqueue_trial(params)

    def objective(trial):
        kind = trial.suggest_categorical("model", ["tree", "forest"])
        trial.suggest_int("depth", 4, 9)
        trial.suggest_float("fraction", .25, 1.)
        if kind == "forest":
            trial.suggest_int("trees", 3, 27)
        assert trial.params == grid[trial.number]
        model, size = fit(trial.params, train)
        trial.set_constraint("tree_bytes", size - BUDGET)
        return correct(model, valid)

    study.optimize(objective, n_trials=len(grid))


def read(url):
    from best_trial import load, winners, report

    study = load(url, NAME)
    rows = []
    for trial in study.get_trials(deepcopy=False):
        p = trial.params
        assert type(trial.number) is int and trial.number == len(rows)
        assert type(trial.value) is float and trial.value.is_integer()
        assert type(p["model"]) is str and type(p["depth"]) is int and type(p["fraction"]) is float
        assert ("trees" not in p if p["model"] == "tree" else type(p["trees"]) is int)
        size = trial.constraints["tree_bytes"] + BUDGET
        assert type(size) is float and size.is_integer() and size > 0
        rows.append({**p, "bytes": int(size), "correct": int(trial.value)})
    assert len(rows) == 24
    chosen = winners(study)
    allowed = [r["correct"] for r in rows if r["bytes"] <= BUDGET]
    assert max(r["correct"] for r in rows) > max(allowed)
    assert [t.number for t in chosen] == [i for i, r in enumerate(rows)
                                        if r["bytes"] <= BUDGET and r["correct"] == max(allowed)]
    return dict(budget=BUDGET, validation=360, trials=rows, report=report(study, chosen))


if __name__ == "__main__":
    # Rebuild using only the exported settings. No storage, model files
    # or access to the search process's Python objects.
    result = json.load(sys.stdin)
    assert result["study"] == NAME and result["direction"] == "maximize"
    winner, = result["winners"]
    train, valid, test = split()
    model, size = fit(winner["params"], train)
    assert size <= BUDGET and winner["constraints"] == {"tree_bytes": size - BUDGET}
    assert correct(model, valid) == winner["value"]
    print(json.dumps({"held_out": len(test[1]), "correct": correct(model, test)}))
