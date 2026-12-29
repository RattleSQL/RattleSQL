"""Run five of Django's SQLite suites in an offline disposable container."""
from collections import Counter, defaultdict
from hashlib import sha256
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
from urllib.request import urlopen

IMAGE = "python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2"
SUITES = ("basic", "lookup", "aggregation", "expressions", "queries")
DJANGO = "django-6.0.11"
SOURCES = {
    f"{DJANGO}.tar.gz": (
        "23/db/6a03c235af2b298c5b3c56932629813e42170da8849132bda9938a392d37",
        "54959d52de552eca94266c7d1ca5eff780245457432b0e8c4b26d43637bbc04e"),
    "asgiref-3.14.0-py3-none-any.whl": (
        "22/62/76b8e809b368d014dc5bca2da3ff766ffeb23b583eab3de8a34f40fcedb1",
        "45b323f140cf35211151344b25541a7221a54ac103353dff0eb9ef3a70817bf9"),
    "sqlparse-0.6.1-py3-none-any.whl": (
        "df/ff/2fee788e82e75be8f210c65c5d103bf44c880e3769c884652a4cd911b8ba",
        "3be5a72d04c873d690d7c6dedd33d6fae2ef82759881ceec02fc2efd0cba564f"),
}


def run():
    from package import ROOT, LIB
    library = Path(os.getenv("RATTLESQL_LIB", LIB)).resolve(strict=True)
    print("RattleSQL library", sha256(library.read_bytes()).hexdigest(), flush=True)
    cache = ROOT / ".local/django-shadow"
    cache.mkdir(exist_ok=True)
    for name, (prefix, digest) in SOURCES.items():
        path = cache / name
        if not path.exists():
            with urlopen(f"https://files.pythonhosted.org/packages/{prefix}/{name}", timeout=90) as response:
                data = response.read()
            if sha256(data).hexdigest() != digest:
                raise ValueError(f"bad download for {name}")
            path.write_bytes(data)
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"bad cached copy of {name}")

    command = ["docker", "run", "--rm", "--network=none", "--read-only", "--tmpfs", "/tmp:size=512m",
               "-w", "/tmp", "-e", "PYTHONHASHSEED=0", "-e", "PYTHONDONTWRITEBYTECODE=1",
               "-e", "RATTLESQL_LIB=/adapter/librattlesql.so"]
    for path, target in [(cache, "/input"), (ROOT / "bindings/rattlesql", "/adapter/rattlesql"),
                         (library, "/adapter/librattlesql.so"), (Path(__file__), "/adapter/run.py")]:
        command.extend(["--mount", f"type=bind,src={path.resolve(strict=True)},dst={target},readonly"])
    subprocess.run([*command, IMAGE, "python", "/adapter/run.py", "--inside"], check=True)


def report(connections):
    # Keep counters only. Holding live connections would change SQLite's locks.
    totals = defaultdict(Counter)
    for counts in connections:
        for key, row in counts.items():
            totals[key].update(row)
    if not totals:
        raise RuntimeError("no SELECTs reached shadow mode")
    for python in (False, True):
        shapes = {key: row for (key, udf), row in totals.items() if udf == python}
        counts = sum(shapes.values(), Counter())
        print("Python function" if python else "Other SELECTs", sum(counts.values()), "in", len(shapes), "shapes")
        print(dict(sorted(counts.items())))
        for reason in ("different", "RSQL_SQL", "RSQL_READ", "RSQL_OPEN", "RSQL_BIND"):
            ranked = sorted((shape for shape, row in shapes.items() if row[reason]),
                            key=lambda shape: (-shapes[shape][reason], shape))
            for shape in ranked[:10]:
                print(reason, shapes[shape][reason], shape)


def inside():
    import sqlite3
    import rattlesql.shadow as shadow
    with tarfile.open(f"/input/{DJANGO}.tar.gz") as archive:
        archive.extractall(filter="data")
    os.chdir(DJANGO)
    sys.path[:0] = [os.getcwd(), os.path.abspath("tests"),
                    *(f"/input/{name}" for name in SOURCES if name.endswith(".whl"))]
    # Change the import only in this temporary backend. Django's cursor
    # subclass still performs its normal conversion of %s placeholders.
    backend = Path("django/db/backends/sqlite3/base.py")
    source = backend.read_text()
    old = "from sqlite3 import dbapi2 as Database"
    if source.count(old) != 1:
        raise ValueError("review Django's SQLite backend")
    backend.write_text(source.replace(old, "import rattlesql.shadow as Database"))
    connections = []
    # One refusal can cut across many SQL shapes. Count only fixed labels.
    # Never log arbitrary messages, SQL or parameters.
    categories = {
        "unsupported comparison affinity": "affinity",
        "unsupported SQL or table definition": "syntax",
        "unknown column": "column",
        "expected an identifier": "identifier",
        "expected column arithmetic": "arithmetic",
    }
    failures = Counter()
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
    print(DJANGO, "Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version, *SUITES, flush=True)
    sys.argv = ["tests/runtests.py", "--settings=test_sqlite", "--parallel=1", *SUITES]
    try:
        runpy.run_path("tests/runtests.py", run_name="__main__")
    except SystemExit as exc:
        if exc.code:
            raise
    print("Native failures", dict(failures.most_common()))
    report(connections)


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        inside()
    else:
        run()
