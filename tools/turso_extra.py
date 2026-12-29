"""Compare typed rows on the separate expression, window and JSON sample."""
import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import corpus
import dialect
import turso_compare as turso


def report(suite, reader, driver):
    print(f"{suite:10} {reader.total():5}   {reader['match']:5} {reader['different order']:7} {reader['refused']:7}"
          f"   {driver['match']:5} {driver['different order']:7} {driver['different result']:9} {driver['error']:6}")


def compare(path, wheel, verbose):
    dialect.snapshot(path)
    before = corpus.fingerprint(path)
    cases = [(f"{suite}/{name}", sql, []) for suite, pin in dialect.EXTRA.items()
             for name, _, sql in dialect.selected(suite, *pin)]
    answers = turso.replay(wheel, path.read_bytes(), cases)
    scores = {suite: (Counter(), Counter()) for suite in dialect.EXTRA}
    print(f"SQLite {sqlite3.sqlite_version} · pyturso {turso.VERSION} · SQL at {dialect.PIN}")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for (name, sql, _), answer in zip(cases, answers, strict=True):
            if answer[0] != name:
                raise ValueError(f"unexpected Turso case for {name}")
            suite, case = name.split("/", 1)
            expected = db.execute(sql).fetchall()
            status, reason = dialect.check_cli(path, suite, case, sql, expected)
            if len(answer) == 2:
                outcome = "error"
            else:
                _, _, rows = answer
                outcome = dialect.compare_rows(rows, expected, sql)
            reader, driver = scores[suite]
            reader[status or "refused"] += 1
            driver[outcome] += 1
            if verbose:
                detail = answer[1] if outcome == "error" else outcome
                print(f"{name} · CLI {status or reason} · pyturso {detail}")
    if corpus.fingerprint(path) != before or any(path.parent.glob(path.name + "-*")):
        raise ValueError("sample snapshot changed")
    print("Typed rows only. Reordered matches keep all duplicates and require unspecified order.")
    print("                     RattleSQL CLI           pyturso")
    print("Suite      Reads   Match Reorder Refused   Match Reorder Different Errors")
    readers, drivers = Counter(), Counter()
    for suite, (reader, driver) in scores.items():
        report(suite, reader, driver)
        readers.update(reader)
        drivers.update(driver)
    report("Total", readers, drivers)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verbose", action="store_true", help="show each query name and both outcomes")
    args = parser.parse_args()
    if sqlite3.sqlite_version_info < (3, 46):
        raise SystemExit("The extra sample needs SQLite 3.46+ with JSON support")
    with TemporaryDirectory() as folder:
        compare(Path(folder) / "sample.db", turso.pinned_wheel(), args.verbose)
