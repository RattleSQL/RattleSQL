"""Time only generated, private Optuna fixtures."""
import json
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter_ns


def command(root, python, path, env, case, driver):
    # Start the timer outside Python. Both processes run the same command
    # body, including imports, study discovery, tie checks and JSON output.
    start = perf_counter_ns()
    result = subprocess.run([python, "-I", root / "report_cost.py", driver, path, "--json"],
                            cwd=path.parent, env=env, capture_output=True, timeout=120, check=True)
    elapsed = perf_counter_ns() - start
    print(f"{case} {driver}: whole command {elapsed/1e6:.2f} ms, peak {int(result.stderr)} KiB", flush=True)
    return json.loads(result.stdout)


def profile(url, case):
    # Untimed capture after the end-to-end run. Never record SQL or values
    # from the user's command. Compare file and image on the same reads.
    import rattlesql
    from sqlalchemy import Engine, event
    from optuna_report import answer, load

    study = load(url)
    answer(study, case)
    reads = []

    def collect(conn, cursor, sql, params, context, many):
        reads.append((sql, params))

    event.listen(Engine, "after_cursor_execute", collect)
    try:
        answer(study, case)
    finally:
        event.remove(Engine, "after_cursor_execute", collect)
    assert len(reads) == 7 and "ORDER BY CASE" in reads[0][0]
    path = Path("study.db")
    image = path.read_bytes()

    def measure(batch):
        values = []
        for _ in range(41):
            start = perf_counter_ns()
            rows = [rattlesql.query(path, sql, params) for sql, params in batch]
            middle = perf_counter_ns()
            memory = [rattlesql.query_image(image, sql, params) for sql, params in batch]
            end = perf_counter_ns()
            assert rows == memory
            values.append((middle - start, end - middle))
        return [round(statistics.median(v) / 1000, 1) for v in zip(*values[1:])]

    return {"open": measure([("SELECT name FROM sqlite_schema LIMIT 0", ())]),
            "rank": measure(reads[:1]), "followups": measure(reads[1:])}


def count_reads(native):
    from sqlalchemy import Engine, event

    if native:
        import rattlesql

    counts = dict(statements=0, selects=0, parameters=0)

    @event.listens_for(Engine, "before_cursor_execute")
    def observe(conn, cursor, sql, parameters, context, many):
        if native:
            assert conn.dialect.dbapi is rattlesql and isinstance(cursor, rattlesql.Cursor)
        kind = sql.split(None, 1)[0].upper()
        assert kind in ("PRAGMA", "SELECT") and not many
        counts["statements"] += 1
        counts["selects"] += kind == "SELECT"
        counts["parameters"] += kind == "SELECT" and "trial_params" in sql.lower()

    return counts


if __name__ == "__main__":
    import runpy

    driver = sys.argv.pop(1)
    native = driver == "sqlite+rattlesql"
    assert native or driver == "sqlite"
    attempts = []
    if native:
        def refuse_sqlite(event, args):
            if event == "sqlite3.connect":
                attempts.append(event)
                raise AssertionError("SQLite connection in the native export")

        sys.addaudithook(refuse_sqlite)
    counts = {}
    if sys.argv[1] == "--count":
        sys.argv.pop(1)
        counts = count_reads(native)
    if native:
        runpy.run_module("rattlesql.study", run_name="__main__")
    else:
        # Only this temporary, generated control can open a SQLite connection.
        runpy.run_path(str(Path(__file__).with_name("control.py")), run_name="__main__")
    assert not attempts
    peak = next(line for line in Path("/proc/self/status").read_text().splitlines() if line.startswith("VmHWM:"))
    print(peak.split()[1], *counts.values(), file=sys.stderr)
