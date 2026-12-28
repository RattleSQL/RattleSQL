"""Run in a fresh interpreter after each install and library substitution."""
from importlib.metadata import version
import json
import os
from tempfile import TemporaryDirectory
from pathlib import Path
import sys

import rattlesql


def unpack(value):
    if isinstance(value, list):
        if value[0] == "blob":
            return bytes.fromhex(value[1])
        if value[0] == "real":
            return float(value[1])
        assert value[0] == "integer"
        return int(value[1])
    return value


def check_interrupt(visit, source):
    sql = "SELECT count(*) AS total FROM events"
    calls, rows = [], []
    assert not visit(source, sql, rows.append, on_columns=calls.append, every=2,
                     on_progress=lambda pages: calls.append(pages) or pages < 6)
    assert calls == [("total",), 2, 4, 6] and not rows
    reason = RuntimeError("interrupted")

    def fail(_):
        raise reason

    try:
        visit(source, sql, rows.append, every=2, on_progress=fail)
    except RuntimeError as exc:
        assert exc is reason and not rows
    else:
        raise AssertionError("progress exception was lost")
    assert visit(source, sql, rows.append)
    assert rows == [(65537,)] and type(rows[0][0]) is int


def check_album_stop(visit, source, sql, params, columns, expected):
    # album 1 changes across snapshots. The second album proves a retry runs to completion.
    assert len(expected) == 2
    events = []
    assert not visit(source, sql, events.append, params, on_columns=lambda names: events.append(names) or False)
    assert events == [columns]
    events.clear()
    assert not visit(source, sql, lambda row: events.append(row) or False, params, on_columns=events.append)
    assert events == [columns, expected[0]]
    assert tuple(map(type, events[1])) == tuple(map(type, expected[0]))
    events.clear()
    reason = RuntimeError("album callback stopped")

    def fail(row):
        events.append(row)
        raise reason

    try:
        visit(source, sql, fail, params, on_columns=events.append)
    except RuntimeError as exc:
        assert exc is reason and events == [columns, expected[0]]
    else:
        raise AssertionError("lost album callback exception")


def check_probe(case, read, visit, source, engine, *, interrupt=True):
    params = list(map(unpack, case["params"]))
    names, answers = [], []
    statement = case["sql"]
    if case.get("sql_error") or (engine == "released" and not case["shared"]):
        code = case.get("released_error", "RSQL_SQL") if engine == "released" else "RSQL_SQL"
        for run in (lambda: visit(source, statement, answers.append, params, on_columns=names.append),
                    lambda: read(source, statement, params)):
            try:
                run()
            except rattlesql.OperationalError as exc:
                assert exc.code == code and not names and not answers, (statement, exc.code)
            else:
                raise AssertionError(f"expected {engine} to reject {statement}")
        return
    assert engine in ("current", "released")
    expected_rows = [tuple(map(unpack, row)) for row in case["rows"]]
    if interrupt and case.get("name") == "artist albums":
        check_album_stop(visit, source, statement, params, tuple(case["columns"]), expected_rows)
    assert visit(source, statement, answers.append, params, on_columns=names.append)
    assert names == [tuple(case["columns"])], statement
    for actual in (answers, read(source, statement, params)):
        assert actual == expected_rows, (statement, actual)
        assert [tuple(map(type, row)) for row in actual] == [tuple(map(type, row)) for row in expected_rows]


def check_refusal(path, reason, statement, params):
    sources = [(rattlesql.query, rattlesql.visit, path)]
    message = "journal or WAL"
    if reason == "wal-header":
        message = "rollback journal mode"
        sources.append((rattlesql.query_image, rattlesql.visit_image, Path(path).read_bytes()))
    for read, stream, source in sources:
        seen = []
        for run in (lambda: read(source, statement, params),
                    lambda: stream(source, statement, seen.append, params, on_columns=seen.append)):
            try:
                run()
            except rattlesql.OperationalError as exc:
                assert exc.code == "RSQL_OPEN" and message in str(exc) and not seen, (path, exc)
            else:
                raise AssertionError(f"opened {reason} database: {path}")


def check_replacement(old, new, wal, schema, engine):
    with TemporaryDirectory() as tmp:
        live, staged = Path(tmp) / "music.db", Path(tmp) / "next.db"
        for target, (source, _) in ((live, old), (staged, new)):
            target.write_bytes(Path(source).read_bytes())
            os.utime(target, (1700000000, 1700000000))
        assert live.stat().st_size == staged.stat().st_size
        saved = live.read_bytes()
        case = old[1]
        sql, params = case["sql"], list(map(unpack, case["params"]))
        seen = []
        assert not rattlesql.visit(live, sql, lambda row: seen.append(row) or False, params)
        assert seen == [tuple(map(unpack, case["rows"][0]))]
        # The cancelled call has returned. Replace only the private, closed copy.
        rejected = Path(tmp) / "wal.db"
        rejected.write_bytes(Path(wal).read_bytes())
        os.utime(rejected, (1700000000, 1700000000))
        assert rejected.stat().st_size == len(saved)
        rejected.replace(live)
        check_refusal(live, "wal-header", sql, params)
        assert live.read_bytes() == Path(wal).read_bytes() and set(Path(tmp).iterdir()) == {live, staged}
        check_probe(case, rattlesql.query_image, rattlesql.visit_image, saved, engine, interrupt=False)
        staged.replace(live)
        check_probe(new[1], rattlesql.query, rattlesql.visit, live, engine, interrupt=False)
        check_probe(case, rattlesql.query_image, rattlesql.visit_image, saved, engine, interrupt=False)
        # Reuse identical SQL at the same path, including SELECT * with new headers.
        def verify_schema(key, image):
            for test in schema[key]:
                check_probe(test, rattlesql.query, rattlesql.visit, live, engine)
                check_probe(test, rattlesql.query_image, rattlesql.visit_image, image, engine)

        original = live.read_bytes()
        verify_schema("original", original)
        renamed = Path(schema["file"]).read_bytes()
        assert len(renamed) == len(original)
        for data, key in ((renamed, "changed"), (original, "original")):
            staged.write_bytes(data)
            os.utime(staged, (1700000000, 1700000000))
            staged.replace(live)
            verify_schema(key, data)
            assert live.read_bytes() == data
        for test in schema["changed"]:
            check_probe(test, rattlesql.query_image, rattlesql.visit_image, renamed, engine)
        live.unlink()
        seen.clear()
        try:
            rattlesql.visit(live, sql, seen.append, params, on_columns=seen.append)
        except rattlesql.OperationalError as exc:
            assert exc.code == "RSQL_OPEN" and not seen
        else:
            raise AssertionError("missing snapshot returned cached rows")
        live.write_bytes(saved)
        check_probe(case, rattlesql.query, rattlesql.visit, live, engine, interrupt=False)


expected, mode, *probe = sys.argv[1:]
assert version("rattlesql") == expected
package = Path(rattlesql.__file__).resolve().parent
assert package.is_relative_to(Path(sys.prefix).resolve())
library = (package / "librattlesql.so" if mode in ("old", "new") else Path(mode)).resolve()
assert Path(rattlesql._lib._name).resolve() == library
assert str(library) in Path("/proc/self/maps").read_text()
if len(probe) == 3 and probe[1] == "retry":
    engine, _, manifest = probe
    saved = None
    notes = {}
    while sys.stdin.buffer.read(1) == b"+":
        path, stage, refusal, cases = json.loads(Path(manifest).read_text())
        for case in cases:
            if refusal:
                check_refusal(path, refusal, case["sql"], list(map(unpack, case["params"])))
            else:
                check_probe(case, rattlesql.query, rattlesql.visit, path, engine)
        if not refusal and stage.startswith("notes-"):
            # Revisit the pre- and post-ALTER images after the live schema
            # has changed. Each image must keep its own columns and values.
            notes[stage] = Path(path).read_bytes(), cases
            for image, tests in notes.values():
                for case in tests:
                    check_probe(case, rattlesql.query_image, rattlesql.visit_image, image, engine)
        if stage == "restored":
            saved = Path(path).read_bytes(), cases
        if stage == "converted":
            original, previous = saved
            for image, tests in ((original, previous), (Path(path).read_bytes(), cases)):
                for case in tests:
                    check_probe(case, rattlesql.query_image, rattlesql.visit_image, image, engine)
        print(stage, flush=True)
    sys.exit(0)

if probe and probe[0] in ("hot", "wal-header"):
    reason, statement, *paths = probe
    assert paths
    for path in paths:
        check_refusal(path, reason, statement, [])
    sys.exit(0)

path = Path("test.db")
sql = ("WITH picked AS (SELECT id, name, bytes FROM t WHERE id IN "
       "(SELECT id FROM t WHERE id>=?) ORDER BY id) SELECT picked.* FROM picked")
for read, visit, source in ((rattlesql.query, rattlesql.visit, path),
                            (rattlesql.query_image, rattlesql.visit_image, path.read_bytes())):
    assert read(source, "SELECT name, bytes FROM t WHERE id=?", [128]) == [("Titan", b"\0\xff")]
    if mode != "old":
        try:
            read(source, "WITH q AS (SELECT id FROM t) SELECT missing FROM q")
        except rattlesql.OperationalError as exc:
            if mode == "new":
                assert exc.code == "RSQL_SQL"
        else:
            raise AssertionError("query with an unknown output succeeded")
        columns = []
        assert visit(source, sql, lambda row: False, [42], on_columns=columns.append) is False
        assert columns == [("id", "name", "bytes")]
        assert read(source, sql, [42]) == [(42, None, None), (128, "Titan", b"\0\xff")]
    if mode == "new" or probe:
        for value in ("Titan", b"\0\xff", None):
            column = "bytes" if type(value) is bytes else "name"
            rows = read(source, f"SELECT id FROM t WHERE {column}=?", [value])
            assert rows == ([(128,)] if value is not None else [])

if probe:
    for old, new, wal, schema in json.loads(Path("replacements.json").read_text()):
        check_replacement(old, new, wal, schema, *probe)
    for filename, cases in json.loads(Path("probes.json").read_text()).items():
        path = Path(filename)
        for read, visit, source in ((rattlesql.query, rattlesql.visit, path),
                                    (rattlesql.query_image, rattlesql.visit_image, path.read_bytes())):
            if filename == "test.db":
                check_interrupt(visit, source)
            for case in cases:
                check_probe(case, read, visit, source, *probe)
