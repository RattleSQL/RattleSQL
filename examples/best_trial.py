"""Read a private, closed backup containing one unconstrained Optuna study."""
import argparse
from pathlib import Path

import optuna


def load(url):
    name, = optuna.study.get_all_study_names(storage=url)
    return optuna.load_study(study_name=name, storage=url)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="path printed by snapshot.py")
    path = str(parser.parse_args().backup.absolute())
    if any(c in path for c in "?{}"):
        parser.error("use a backup path without URL options or Optuna template braces")
    best = load("sqlite+rattlesql:///" + path).best_trial
    print(best.number, best.value, best.params)
