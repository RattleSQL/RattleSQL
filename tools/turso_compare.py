"""Compare the checked reader, both SDKs and a pinned Turso wheel with SQLite."""
from contextlib import closing
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import corpus
import dialect
from node_corpus import consumer
from release_compare import requests

VERSION = "0.8.4"
WHEEL = ("79/af/b083137b8b07d307abe8a8f79595f6e6559d8cbbbc0c3a573a50508562c2/"
         f"pyturso-{VERSION}-cp310-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl")
DIGEST = "a4aca3cca9b83696ba850db2be4e081809d58f59bf2ac99e7926a684455869a6"

# -I -S excludes site packages, PYTHONPATH and the repository's own
# tools/turso.py. This process receives no path to the source database.
WORKER = """
from contextlib import closing
import json
import os
import sys
sys.path.insert(0, os.getcwd())
import turso

def field(value):
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    if isinstance(value, float):
        return {"real": repr(value)}
    return value

answers = []
with closing(turso.connect("copy.db")) as db:
    for name, sql, params in json.load(sys.stdin):
        try:
            cursor = db.execute(sql, params)
        except turso.DatabaseError as exc:
            answers.append([name, str(exc)])
            continue
        rows = [[field(x) for x in row] for row in cursor.fetchall()]
        answers.append([name, [col[0] for col in cursor.description], rows])
json.dump(answers, sys.stdout, allow_nan=False)
"""


def replay(wheel, image, cases):
    # Even a SELECT can change the journal mode on open. Always start
    # from fresh bytes and discard the main file and all sidecars together.
    with TemporaryDirectory(prefix="rattlesql-turso-") as tmp:
        with ZipFile(wheel) as package:
            package.extractall(tmp)
        (Path(tmp) / "copy.db").write_bytes(image)
        result = subprocess.run([sys.executable, "-I", "-S", "-c", WORKER], cwd=tmp,
                                input=json.dumps(cases), text=True, stdout=subprocess.PIPE,
                                timeout=90, check=True)
        answers = json.loads(result.stdout)
        if len(answers) != len(cases):
            raise ValueError("incomplete Turso replay")
        return answers


def verify(name, expected, actual):
    if expected is None:
        raise ValueError(f"RattleSQL refused {name}")
    if len(actual) == 2:
        raise ValueError(f"Turso error on {name}: {actual[1]}")
    if actual[:2] != [name, expected["columns"]] or len(actual) != 3:
        raise ValueError(f"Turso returned different columns or case order for {name}")
    rows = expected["rows"]
    if len(rows) != len(actual[2]):
        raise ValueError(f"Turso returned a different row count for {name}")
    for i, (left, right) in enumerate(zip(rows, actual[2]), 1):
        if list(map(dialect.field, left)) != list(map(dialect.field, right)):
            raise ValueError(f"Turso differs on {name} row {i}: {right!r} versus SQLite {left!r}")


def check(app, env, node, wheel, suite, path, cases):
    import catalogue
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    answers = replay(wheel, image, cases)
    count = 0
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for (name, sql, params), actual in zip(cases, answers):
            expected, _ = catalogue.measure(app, env, node, db, path, image, sql, params)
            verify(name, expected, actual)
            count += len(expected["rows"])
    if corpus.fingerprint(path) != before or any(path.parent.glob(path.name + "-*")):
        raise ValueError(f"{suite} snapshot changed")
    print(f"{suite:16} {len(cases):2} queries  {count:3} rows  matched", flush=True)
    return count


# Only this exact prepare error counts as a refusal. A failed fetch
# after returning a prefix exits the worker and fails the comparison.
REFUSAL = ["where/where-date-function-with-right-join",
           "Parse error: RIGHT JOIN following another join is not yet supported. "
           "Try rewriting as LEFT JOIN or using a subquery."]


def sample(wheel, path):
    dialect.snapshot(path)
    before = corpus.fingerprint(path)
    cases = [(f"{suite}/{name}", sql, []) for suite, pin in dialect.SUITES.items()
             for name, _, sql in dialect.selected(suite, *pin)]
    answers = replay(wheel, path.read_bytes(), cases)
    reordered = []
    refused = []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for (name, sql, _), actual in zip(cases, answers):
            suite, case = name.split("/", 1)
            status, _ = dialect.run_query(db, path, suite, case, sql)
            if status is None:
                raise ValueError(f"RattleSQL refused {name}")
            if status == "different order":
                reordered.append(name)
            if name == REFUSAL[0] and actual == REFUSAL:
                refused.append(name)
                continue
            cursor = db.execute(sql)
            verify(name, {"columns": [c[0] for c in cursor.description], "rows": cursor.fetchall()}, actual)
    if corpus.fingerprint(path) != before:
        raise ValueError("sample snapshot changed")
    report = json.loads((dialect.ROOT / "site/queries.json").read_text())
    known = {f"{suite}/{case}" for suite, results in report["suites"].items()
             for case in results.get("differentOrder", [])}
    if report["pin"] != dialect.PIN or set(reordered) != known:
        raise ValueError("review the sample pin or changed RattleSQL order with make dialect")
    if len(cases) != 358 or refused != [REFUSAL[0]]:
        raise ValueError("review changed Turso selection or refusal")
    print(f"First sample · RattleSQL {len(cases)}/{len(cases)} · {len(reordered)} in a different order")
    for name in reordered:
        print(f"  reordered  {name}")
    print(f"First sample · pyturso {len(cases) - len(refused)}/{len(cases)} · all matches in order")
    print(f"  refused    {REFUSAL[0]} · {REFUSAL[1]}")


def run(app, env):
    import catalogue
    import workloads
    if (sys.platform != "linux" or platform.machine() != "x86_64"
            or sys.implementation.name != "cpython" or sys.version_info < (3, 10)):
        raise RuntimeError("the pinned wheel requires Linux x86-64 and CPython 3.10+")
    wheel = corpus.source(WHEEL, DIGEST, origin="https://files.pythonhosted.org/packages/")
    node = consumer(app, env)
    print(f"SQLite {sqlite3.sqlite_version} · RattleSQL CLI, Python and Node · pyturso {VERSION}", flush=True)
    windows = [(name, sql, params) for name, sql, params, _ in catalogue.NEIGHBOR_INPUTS + catalogue.PAIRED_WINDOWS]
    if len(windows) != 16 or len({case[0] for case in windows}) != 16:
        raise ValueError("expected the 16 Chinook window requests")
    music = corpus.chinook()
    with TemporaryDirectory() as tmp:
        total = 0
        folder = Path(tmp)
        for suite, path in (("Chinook", music), ("issues", workloads.tracker(folder)),
                            ("airports", corpus.airports(folder))):
            cases = [(r["name"], r["sql"], r["params"]) for r in requests(suite)]
            total += check(app, env, node, wheel, suite, path, cases)
        total += check(app, env, node, wheel, "Chinook windows", music, windows)
        if total != 269:
            raise ValueError("review changed application row count")
        print(f"52 queries · {total} rows · matching column names, values, types and order", flush=True)
        sample(wheel, folder / "sample.db")
