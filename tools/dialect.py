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
# Other read-only default.sqltest suites at the same revision. Keep the
# second sample separate so that the original 358 remain comparable.
EXTRA = {
    "coalesce": (3, "bea971816cb901b5099ee72233d9099647641d8b48b44ea876403c3678265685"),
    "glob": (9, "65c86edb16ec1bc1599656301d14bf3bd1f20c0a55e2b5056f300c30883b3d59"),
    "math": (43, "09719911e2b8f65d26837846806fe79b583147eace3cabd4adfe2a5bd6b3fd43"),
    "null": (6, "91f3c369262849907424b5d0918dfa9038ed23944c2703f03cbcf206891119a5"),
    "window": (37, "9b53e02ee43f56b26d31194007aaceed0c55b71275d1b371f2d3fdc3313543ca"),
    "json": (470, "651bfd2f60aa22901d8729e166c9d85316fbc6207715e79f4f2f6aa58b404aa5"),
}

# Fixed before running RattleSQL. No dynamic skipping on SQLite errors.
# The first needs a shell extension and the others require SQLite 3.47+.
UNAVAILABLE = {
    "json-tree-nested-object",
    "json_arrow_implicit_root_path_array_negative_idx",
    "json_arrow_shift_implicit_root_path_array_negative_idx",
}
# A comment can occur between the test body and its expectation.
CASE = re.compile(r"^test ([^\n{]+)\{\s*([\s\S]*?)^\}\s*(?:#[^\n]*\s*)*^expect([^{\n]*)\{", re.M)


def queries(text, *, errors=False):
    # Only the grammar of the pinned files. Let SQLite recognize quoted semicolons.
    for m in CASE.finditer(text):
        name, sql, expectation = (s.strip() for s in m.groups())
        if ("error" in expectation) != errors or not re.match(r"(?i)^(select|with)\b", sql):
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


def refused(result):
    return (result.returncode == 1 and not result.stdout and result.stderr.startswith("rattlesql: ")
            and bool(result.stderr.removeprefix("rattlesql: ").strip()))


def compare_rows(rows, expected, sql):
    actual = [tuple(field(x) for x in row) for row in rows]
    wanted = [tuple(field(x) for x in row) for row in expected]
    if actual == wanted:
        return "match"
    # Conservative on the frozen sample. Even an inner ORDER BY, a comment,
    # or a quoted "limit" keeps the strict comparison. Never ignore duplicates.
    if not re.search(r"(?i)\b(order|limit|offset)\b", sql) and Counter(actual) == Counter(wanted):
        return "different order"
    return "different result"


def compare(result, expected, sql):
    if refused(result):
        return None
    result.check_returncode()
    if result.stderr:
        raise ValueError("unexpected diagnostics")
    status = compare_rows(map(json.loads, result.stdout.splitlines()), expected, sql)
    if status == "different result":
        raise ValueError("different rows, types or order")
    return status


def run_query(oracle, path, suite, name, sql):
    try:
        expected = oracle.execute(sql).fetchall()
    except sqlite3.Error as exc:
        raise ValueError(f"SQLite {sqlite3.sqlite_version} cannot run {suite}/{name}") from exc
    return check_cli(path, suite, name, sql, expected)


def check_cli(path, suite, name, sql, expected):
    result = subprocess.run([BINARY, path, sql], capture_output=True, text=True, timeout=10)
    try:
        matched = compare(result, expected, sql)
    except Exception as exc:
        raise ValueError(f"{suite}/{name} · {sql}\n{result.stderr}") from exc
    return matched, result.stderr.strip()


# These Turso suites have their own small setups. Keep every positive
# single read with a named setup, regardless of current engine support.
NAVIGATION = {
    "lag_lead": (38, "702f7ec7af95cc6eb126b230d73b94e36ba155fa73d10667fcf41502090c81a4"),
    "first_last_value": (21, "762fc1d0a12b0e61913cc6a9e4bae50787613c32751822998409631b30625770"),
    "nth_value": (23, "8e3e41acf6319299445addf59445dec31094226718ff5723c26c2aea445b8921"),
}


FRAMES = {
    "rows_frame": (46, "95e53fae71dcac70af01d42d3134877dc153b45579cfa0c540c198beb3f8ee3b"),
}

# Distinguish a bad start from a bad end, even for a frame with
# two expressions. A generic syntax error must never pass either test.
FRAME_ERRORS = {
    "rows-end-cannot-be-unbounded-preceding": 'near "PRECEDING": syntax error',
    "rows-start-cannot-be-unbounded-following": 'near "FOLLOWING": syntax error',
    **dict.fromkeys((
        "rows-start-current-end-preceding", "rows-start-following-end-preceding",
        "rows-start-following-end-current",
    ), "unsupported frame specification"),
    **dict.fromkeys((
        "rows-column-offset-rejected", "rows-negative-literal-offset", "rows-non-integer-offset",
        "rows-null-start-offset", "rows-non-numeric-text-start-offset", "rows-overflow-literal-offset",
        "rows-negative-unary-offset", "rows-negative-binary-offset",
    ), "frame starting offset must be a non-negative integer"),
    **dict.fromkeys((
        "rows-end-column-offset-rejected", "rows-negative-end-offset",
        "rows-null-end-offset", "rows-non-integer-end-offset",
    ), "frame ending offset must be a non-negative integer"),
}


# Require the intended SQLite error. A broken fixture must fail the run.
INVALID = {
    "compound-select-orderby": (4, "1st ORDER BY term does not match any column in the result set"),
    "first_last_value": (3, "misuse of window function "),
    "nth_value": (12, "second argument to nth_value must be a positive integer"),
}


def check_invalid(db, path, suite, name, sql, *, expected=None):
    try:
        # Some position errors surface only after earlier rows have been fetched.
        db.execute(sql).fetchall()
    except sqlite3.OperationalError as exc:
        if expected is None:
            expected = FRAME_ERRORS[name] if suite == "rows_frame" else INVALID[suite][1]
        if not str(exc).startswith(expected):
            raise ValueError(f"unexpected SQLite error for {suite}/{name}: {exc}") from exc
    else:
        raise ValueError(f"SQLite accepted invalid query {suite}/{name}")
    result = subprocess.run([BINARY, path, sql], capture_output=True, text=True, timeout=10)
    if not refused(result):
        raise ValueError(f"{suite}/{name} expected a diagnostic without rows, got {result!r}")
    return result.stderr.strip()


def window_suites(folder, suites, verbose):
    scores = {}
    for suite, (size, digest) in suites.items():
        url = f"tursodatabase/turso/{PIN}/sqlite/conformance/sqlite-sqltests/window/{suite}.sqltest"
        text = source(url, digest).read_text(encoding="utf-8")
        setups = dict(re.findall(r"^setup (\w+) \{\n([\s\S]*?)^}", text, re.M))
        lines = text.splitlines()
        hits = {}
        names = set()
        errors = list(queries(text, errors=True))
        invalid = {name for name, _, _ in errors}
        if suite == "rows_frame":
            if invalid != FRAME_ERRORS.keys():
                raise ValueError("changed ROWS error selection")
        elif len(errors) != INVALID.get(suite, (0, ""))[0]:
            raise ValueError(f"changed error selection for {suite}")
        for name, line, sql in [*queries(text), *errors]:
            directive = lines[line-2].strip() if line > 1 else ""
            if not directive.startswith("@setup "):
                continue
            if name in names:
                raise ValueError(f"duplicate case {suite}/{name}")
            names.add(name)
            setup = setups[directive.split()[1]]
            path = folder / f"{suite}-{line}.db"
            # Only these hash-verified setup blocks write, each in a
            # fresh disposable file. The read itself uses two closed-file readers.
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                # Initialize UTF-8 metadata even when the setup only sets a pragma.
                db.executescript("CREATE TABLE seed(x); DROP TABLE seed;")
                db.executescript(setup)
            before = fingerprint(path)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                if "PRAGMA temp_store=FILE;" in setup:
                    db.execute("PRAGMA temp_store=FILE")
                if name in invalid:
                    matched = None
                    diagnostic = check_invalid(db, path, suite, name, sql)
                else:
                    matched, diagnostic = run_query(db, path, suite, name, sql)
            if fingerprint(path) != before:
                raise ValueError(f"changed snapshot for {suite}/{name}")
            if matched == "different order":
                raise ValueError(f"{suite}/{name} returned a different row order")
            if matched:
                hits[name] = line
            if verbose:
                print(f"{suite}/{name} · {matched or diagnostic}")
        if len(names) != size + len(errors) or not invalid <= names:
            raise ValueError(f"selection changed for {suite}")
        scores[suite] = {"queries": size, "matches": hits}
        note = f" · {len(errors)} invalid queries checked separately" if errors else ""
        print(f"{suite:16} {len(hits):3}/{size}{note}")
    return scores


def selected(suite, size, digest):
    url = f"tursodatabase/turso/{PIN}/sqlite/conformance/sqlite-sqltests/{suite}/default.sqltest"
    text = source(url, digest, cache_name=f"{suite}.sqltest").read_text(encoding="utf-8")
    batch = list(queries(text))
    if suite == "json":
        if not UNAVAILABLE <= {name for name, _, _ in batch}:
            raise ValueError("changed JSON exclusions")
        batch = [row for row in batch if row[0] not in UNAVAILABLE]
    if len(batch) != size or len({name for name, _, _ in batch}) != size:
        raise ValueError(f"selection changed for {suite}")
    return batch


def measure(path, verbose, suites=SUITES):
    before = fingerprint(path)
    scores = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as oracle:
        oracle.execute("PRAGMA trusted_schema=OFF")
        for suite, (size, digest) in suites.items():
            batch = selected(suite, size, digest)
            hits = {}
            reordered = []
            for name, line, sql in batch:
                matched, diagnostic = run_query(oracle, path, suite, name, sql)
                if matched:
                    hits[name] = line
                    if matched == "different order":
                        reordered.append(name)
                if verbose:
                    print(f"{suite}/{name} · {matched or diagnostic}")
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
    samples = parser.add_mutually_exclusive_group()
    samples.add_argument("--extra", action="store_true", help="run the separate expression, window and JSON sample")
    samples.add_argument("--navigation", action="store_true", help="run the window value and offset suites")
    samples.add_argument("--frames", action="store_true", help="run the separate ROWS frame suite")
    args = parser.parse_args()
    if args.extra and sqlite3.sqlite_version_info < (3, 46):
        raise SystemExit("The extra sample needs SQLite 3.46+ with JSON support")
    if args.navigation:
        suites, sample, suffix = NAVIGATION, "navigation", "-navigation"
    elif args.frames:
        suites, sample, suffix = FRAMES, "frames", "-frames"
    elif args.extra:
        suites, sample, suffix = EXTRA, "extra", "-extra"
    else:
        suites, sample, suffix = SUITES, "queries", ""
    score = ROOT / "site" / f"{sample}.json"
    size = sum(n for n, _ in suites.values())
    with TemporaryDirectory() as folder:
        if args.navigation or args.frames:
            scores = window_suites(Path(folder), suites, args.verbose)
        else:
            path = Path(folder) / "sample.db"
            snapshot(path)
            scores = measure(path, args.verbose, suites)
    count = sum(len(row["matches"]) for row in scores.values())
    print(f"SQLite {sqlite3.sqlite_version} · {count}/{size} matched · {size-count} refused")
    current = {"pin": PIN, "suites": scores}
    if score.exists():
        previous = json.loads(score.read_text())
        if previous["pin"] != PIN or previous["suites"].keys() != scores.keys():
            raise ValueError("changed pin or suite list requires a separate baseline")
        for suite, old in previous["suites"].items():
            if old["queries"] != scores[suite]["queries"]:
                raise ValueError(f"changed sample size for {suite}")
            lost = old["matches"].keys() - scores[suite]["matches"].keys()
            if lost:
                raise ValueError(f"{suite} lost matches: {sorted(lost)}")
    if args.record:
        score.write_text(json.dumps(current, indent=2) + "\n")
    elif not score.exists() or previous != current:
        raise SystemExit(f"Review changed matches and run make dialect{suffix}-record")


if __name__ == "__main__":
    main()
