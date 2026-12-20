"""Compare a fixed cross-section of Turso SQL with local SQLite on the same data."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from corpus import fingerprint, source
from matrix import BINARY, ROOT
from turso import PIN

SCORE = ROOT / "site/queries.json"
DATABASE = "0c221ee2a92cc7c20ea2d4ba763098f708eff851156efd844a87960a99aef039"
# Each suite is a separate default.sqltest file at PIN.
SUITES = {
    "select": (52, "4a725882d2298c68170092636ce8bf738b563767ec993d506d79ee30ad506864"),
    "where": (103, "2c4a025025040c392ef79573de8783ffda5ab4e4815797d2c2422337d646d976"),
    "orderby": (29, "4a32d001c6968fb7eda84a72dcf7cccceb43add084c8da165b857634426252dc"),
    "offset": (6, "0a804f0cee9024e77f27a669ce3bda3d6e06264d1c516e14eefe08b1550e300f"),
    "join": (47, "78c529bb7c87ae324f1022cda4172af59fa694126f9fa114d5b21f0a7373f818"),
    "groupby": (31, "99ac2d6e77abe7c968a43733e0557e6f9016418e26142c272a34c4c3d7692934"),
    "agg-functions": (44, "70702988d5b980ee74fecaa2400ebd7c8d6ae24f960ae17bf4087b4e7b612b35"),
    "subquery": (46, "b1def1154f056d674883abc836afdfb2e3ab0b8438d49911a97f78b6734a6e7b"),
}
CASE = re.compile(r"^test ([^\n{]+)\{\s*([\s\S]*?)^\}\s*^expect([^{\n]*)\{", re.M)


def queries(text):
    # Only the grammar of the pinned files. Let SQLite recognize quoted semicolons.
    for m in CASE.finditer(text):
        name, sql, expectation = (s.strip() for s in m.groups())
        if "error" in expectation or not re.match(r"(?i)^(select|with)\b", sql):
            continue
        if re.search(r"(?i)\b(random|sqlite_version)\s*\(", sql):
            continue
        for semicolon in re.finditer(";", sql):
            if sqlite3.complete_statement(sql[:semicolon.end()]):
                if re.sub(r"(?m)^\s*--.*$", "", sql[semicolon.end():]).strip():
                    break
                yield name, text.count("\n", 0, m.start()) + 1, sql
                break
        else:
            yield name, text.count("\n", 0, m.start()) + 1, sql


def snapshot(path):
    original = source(f"tursodatabase/turso/{PIN}/testing/system/testing.db", DATABASE)
    with closing(sqlite3.connect(original.as_uri() + "?mode=ro&immutable=1", uri=True)) as db, \
            closing(sqlite3.connect(path)) as copy:
        db.backup(copy)
        mode = copy.execute("PRAGMA journal_mode=DELETE").fetchone()
        if mode != ("delete",) or copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("could not prepare a closed snapshot")


def field(value):
    if isinstance(value, dict):
        if set(value) == {"hex"}:
            value = bytes.fromhex(value["hex"])
        elif set(value) == {"real"}:
            value = float(value["real"])
        else:
            raise ValueError(f"unexpected field {value!r}")
    return type(value), value


def compare(result, expected, sql):
    if result.returncode == 1 and not result.stdout and result.stderr.startswith("rattlesql: "):
        return None
    result.check_returncode()
    if result.stderr:
        raise ValueError("unexpected diagnostics")
    actual = [tuple(field(x) for x in json.loads(line)) for line in result.stdout.splitlines()]
    wanted = [tuple(field(x) for x in row) for row in expected]
    if actual == wanted:
        return "match"
    # Conservative on the frozen sample. Even an inner ORDER BY, a comment,
    # or a quoted "limit" keeps the strict comparison. Never ignore duplicates.
    if not re.search(r"(?i)\b(order|limit|offset)\b", sql) and Counter(actual) == Counter(wanted):
        return "different order"
    raise ValueError("different rows, types or order")


def measure(path, verbose):
    before = fingerprint(path)
    scores = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as oracle:
        oracle.execute("PRAGMA trusted_schema=OFF")
        for suite, (size, digest) in SUITES.items():
            url = f"tursodatabase/turso/{PIN}/sqlite/conformance/sqlite-sqltests/{suite}/default.sqltest"
            text = source(url, digest, cache_name=f"{suite}.sqltest").read_text(encoding="utf-8")
            batch = list(queries(text))
            if len(batch) != size or len({name for name, _, _ in batch}) != size:
                raise ValueError(f"selection changed for {suite}")
            hits = {}
            reordered = []
            for name, line, sql in batch:
                expected = oracle.execute(sql).fetchall()
                result = subprocess.run([BINARY, path, sql], capture_output=True, text=True, timeout=10)
                try:
                    matched = compare(result, expected, sql)
                except Exception as exc:
                    raise ValueError(f"{suite}/{name} · {sql}\n{result.stderr}") from exc
                if matched:
                    hits[name] = line
                    if matched == "different order":
                        reordered.append(name)
                if verbose:
                    print(f"{suite}/{name} · {matched or result.stderr.strip()}")
            scores[suite] = {"queries": size, "matches": hits}
            if reordered:
                scores[suite]["differentOrder"] = reordered
                print(f"{suite} · same rows in different order: {', '.join(reordered)}")
            print(f"{suite:16} {len(hits):3}/{size}")
    if fingerprint(path) != before:
        raise ValueError("snapshot changed")
    return scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="refresh the site after checking for lost matches")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "sample.db"
        snapshot(path)
        scores = measure(path, args.verbose)
    count = sum(len(row["matches"]) for row in scores.values())
    print(f"SQLite {sqlite3.sqlite_version} · {count}/358 matched · {358-count} refused")
    current = {"pin": PIN, "suites": scores}
    if SCORE.exists():
        previous = json.loads(SCORE.read_text())
        for suite, old in previous["suites"].items():
            lost = old["matches"].keys() - scores[suite]["matches"].keys()
            if lost:
                raise ValueError(f"{suite} lost matches: {sorted(lost)}")
    if args.record:
        SCORE.write_text(json.dumps(current, indent=2) + "\n")
    elif not SCORE.exists() or previous != current:
        raise SystemExit("Review changed matches and run make dialect-record")


if __name__ == "__main__":
    main()
