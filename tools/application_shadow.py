"""Compare upstream SQLite suites with and without the Python shadow adapter."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import runpy
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from urllib.request import urlopen

IMAGE = "python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2"
SUITES = {
    "sqlalchemy": ("test/sql/test_select.py", "test/sql/test_query.py", "test/orm/test_query.py",
                   "test/orm/test_selectin_relations.py", "test/orm/test_subquery_relations.py"),
    "django": ("basic", "lookup", "aggregation", "expressions", "queries"),
    "wagtail": ("wagtail.tests.test_page_queryset", "wagtail.tests.test_collection_model",
                "wagtail.tests.test_locale_model", "wagtail.tests.test_revision_model"),
}
RESULT = "RATTLESQL_RESULT "


def inputs(lock, cache, folder, *, only=()):
    # Expose exactly the verified files, even if a previous run used other pins.
    cache.mkdir(parents=True, exist_ok=True)
    for line in Path(__file__).with_name(lock).read_text().splitlines():
        digest, location = line.split()
        path = cache / Path(location).name
        if only and not path.name.startswith(only):
            continue
        if path.exists():
            data = path.read_bytes()
        else:
            with urlopen(f"https://files.pythonhosted.org/packages/{location}", timeout=90) as response:
                data = response.read()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"bad digest for {path.name}")
        if not path.exists():
            path.write_bytes(data)
        (folder / path.name).write_bytes(data)


def container(name, library, folder, mode):
    command = ["docker", "run", "--rm", "--network=none", "--read-only", "--tmpfs", "/tmp:size=768m,exec",
               "-w", "/tmp", "-e", "PYTHONHASHSEED=0", "-e", "PYTHONDONTWRITEBYTECODE=1",
               "-e", "RATTLESQL_LIB=/adapter/librattlesql.so"]
    for path, target in [(folder, "/input"), (Path(__file__), "/adapter/run.py"),
                         (Path(__file__).resolve().parents[1] / "bindings/rattlesql", "/adapter/rattlesql"),
                         (library, "/adapter/librattlesql.so")]:
        command.extend(["--mount", f"type=bind,src={path.resolve(strict=True)},dst={target},readonly"])
    proc = subprocess.run([*command, IMAGE, "python", "/adapter/run.py", "--inside", name, mode],
                          text=True, stdout=subprocess.PIPE)
    lines = proc.stdout.splitlines()
    if proc.returncode or not lines or not lines[-1].startswith(RESULT):
        print("\n".join(lines[-50:]), file=sys.stderr)
        raise RuntimeError(f"{name} {mode} failed")
    result = json.loads(lines[-1][len(RESULT):])
    print(name, mode, result["tests"], result["fingerprint"], flush=True)
    return result


def observe():
    import rattlesql.shadow as shadow
    # Holding live connections here would change SQLite's locks.
    connections, failures = [], Counter()
    categories = {
        "unsupported comparison affinity": "affinity",
        "unsupported SQL or table definition": "syntax",
        "unknown column": "column",
        "expected an identifier": "identifier",
        "expected column arithmetic": "arithmetic",
    }
    visit = shadow.rattlesql.visit_image

    def classify(*args, **kwargs):
        try:
            return visit(*args, **kwargs)
        except shadow.rattlesql.OperationalError as error:
            failures[categories.get(str(error), "other")] += 1
            raise

    shadow.rattlesql.visit_image = classify

    class Observed(shadow.Connection):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            connections.append(self._counts)

    shadow.Connection = Observed
    return connections, failures


def collect(connections):
    totals = defaultdict(Counter)
    for counts in connections:
        for key, row in counts.items():
            totals[key].update(row)
    return [(shape, udf, dict(+row)) for (shape, udf), row in sorted(totals.items())]


def run_tests(name, shadow):
    root = Path.cwd()
    packages = root / "packages"
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--root-user-action=ignore", "--no-cache-dir",
                    "--no-index", "--no-deps", "--no-compile", "--target", str(packages),
                    *sorted(Path("/input").glob("*.whl"))], check=True)
    sys.path.insert(0, str(packages))
    for source in Path("/input").glob("*.tar.gz"):
        with tarfile.open(source) as archive:
            archive.extractall(filter="data")
        os.chdir(root / source.name.removesuffix(".tar.gz"))
        sys.path.insert(0, os.getcwd())

    if name == "sqlalchemy":
        backend = Path("lib/sqlalchemy/dialects/sqlite/pysqlite.py")
        old, label = "from sqlite3 import dbapi2 as sqlite", "sqlite"
    else:
        backend = (packages if name == "wagtail" else Path.cwd()) / "django/db/backends/sqlite3/base.py"
        old, label = "from sqlite3 import dbapi2 as Database", "Database"
    source = backend.read_text()
    if source.count(old) != 1:
        raise ValueError(f"review {name}'s SQLite backend")
    if shadow:
        backend.write_text(source.replace(old, f"import rattlesql.shadow as {label}"))

    outcomes = []
    if name == "sqlalchemy":
        import pytest

        # test_yield_per chooses both its batch size and its offset at random.
        random.seed(0)

        class Recorder:
            def pytest_runtest_logreport(self, report):
                if report.when == "call" or not report.passed:
                    status = report.outcome
                    if hasattr(report, "wasxfail"):
                        status = "xfailed" if report.skipped else "xpassed"
                    outcomes.append((report.nodeid, status))

        code = pytest.main(["-o", "addopts=", "-q", "--tb=short", "--db", "sqlite", *SUITES[name]],
                           plugins=[Recorder()])
        if code:
            raise RuntimeError(f"pytest exited with {code}")
    else:
        # Record success, skip and expected failure for the *same* test IDs.
        # An unexpected outcome also fails the upstream command.
        for method, status in (("addSuccess", "passed"), ("addSkip", "skipped"),
                               ("addExpectedFailure", "xfailed")):
            original = getattr(unittest.TestResult, method)

            def record(self, test, *args, original=original, status=status):
                outcomes.append((test.id(), status))
                return original(self, test, *args)

            setattr(unittest.TestResult, method, record)
        try:
            if name == "django":
                sys.path.insert(0, os.path.abspath("tests"))
                sys.argv = ["tests/runtests.py", "--settings=test_sqlite", "--parallel=1", *SUITES[name]]
                runpy.run_path("tests/runtests.py", run_name="__main__")
            else:
                from django.core.management import execute_from_command_line
                execute_from_command_line(["django", "test", "--settings=wagtail.test.settings",
                                           "--parallel=1", *SUITES[name]])
        except SystemExit as exc:
            if exc.code:
                raise
    if not outcomes:
        raise RuntimeError("no test outcomes captured")
    return outcomes


def inside(name, mode):
    shadow = mode == "shadow"
    connections, failures = observe() if shadow else ([], {})
    outcomes = run_tests(name, shadow)
    result = dict(tests=Counter(status for _, status in outcomes),
                  fingerprint=sha256(json.dumps(sorted(outcomes)).encode()).hexdigest(),
                  shapes=collect(connections), failures=failures,
                  sqlite=sqlite3.sqlite_version, python=sys.version.split()[0])
    print(RESULT + json.dumps(result))


def report(rows):
    if not rows:
        raise RuntimeError("no SELECTs reached shadow mode")
    for python in (False, True):
        shapes = {shape: Counter(row) for shape, udf, row in rows if udf == python}
        counts = Counter()
        for row in shapes.values():
            counts.update(row)
        print("Python function" if python else "Other SELECTs", sum(counts.values()), "in", len(shapes), "shapes")
        print(dict(sorted(counts.items())))
        for reason in ("different", "RSQL_SQL", "RSQL_READ", "RSQL_OPEN", "RSQL_BIND", "incomplete"):
            ranked = sorted((shape for shape, row in shapes.items() if row[reason]),
                            key=lambda shape: (-shapes[shape][reason], shape))
            for shape in ranked[:10]:
                print(reason, shapes[shape][reason], shape)


def compare(control, experiment):
    for key in ("fingerprint", "tests", "sqlite", "python"):
        if control[key] != experiment[key]:
            raise RuntimeError(f"control and shadow disagree on {key}")
    rows = experiment["shapes"]
    if not any(row.get("same") for _, _, row in rows):
        raise RuntimeError("no completed matches")
    if any(row.get("different") for _, _, row in rows):
        raise RuntimeError("investigate different answers")


def ranking(suites, python):
    # Merge every shape before taking a top ten. A common shape may never
    # make the top ten in any individual project.
    shapes = defaultdict(Counter)
    for name, rows in suites.items():
        for shape, udf, counts in rows:
            if udf == python:
                native = sum(n for key, n in counts.items() if key.startswith("RSQL_"))
                if native:
                    shapes[shape][name] += native
    return sorted(shapes.items(), key=lambda pair: (-sum(pair[1].values()), pair[0]))


def run(name):
    from package import ROOT, LIB
    # A checked rebuild can replace the output between the SQLite control
    # and a later container launch. Hash and mount one private copy for
    # every suite in this comparison.
    data = Path(os.getenv("RATTLESQL_LIB", LIB)).read_bytes()
    digest = sha256(data).hexdigest()
    with TemporaryDirectory(dir=ROOT / ".local") as tmp:
        library = Path(tmp) / "librattlesql.so"
        library.write_bytes(data)
        if name == "all":
            return {key: measure(key, library, digest) for key in SUITES}
        return measure(name, library, digest)


def measure(name, library, digest):
    from package import ROOT
    print("RattleSQL library", digest, *SUITES[name], flush=True)
    cache = ROOT / ".local" / (name + "-shadow")
    with TemporaryDirectory(dir=ROOT / ".local") as tmp:
        inputs(name + "-shadow.lock", cache, Path(tmp))
        control = container(name, library, Path(tmp), "sqlite")
        experiment = container(name, library, Path(tmp), "shadow")
    print("Python", experiment["python"], "SQLite", experiment["sqlite"])
    print("Native failures", experiment["failures"])
    report(experiment["shapes"])
    compare(control, experiment)
    experiment.update(library=digest, suites=SUITES[name], image=IMAGE)
    (cache / "report.json").write_text(json.dumps(experiment, indent=2, sort_keys=True) + "\n")
    return experiment["shapes"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=[*SUITES, "all"])
    name = parser.parse_args().suite
    suites = run(name)
    if name != "all":
        return
    for python in (False, True):
        print("Native refusals", "with Python functions" if python else "without Python functions")
        print("total", *suites, "shape")
        for shape, counts in ranking(suites, python)[:10]:
            print(sum(counts.values()), *(counts[name] for name in suites), shape)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        inside(*sys.argv[2:])
    else:
        main()
