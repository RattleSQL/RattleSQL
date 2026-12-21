"""Run in a fresh interpreter after each install and library substitution."""
from importlib.metadata import version
import json
from pathlib import Path
import sys

import rattlesql

expected, mode, *probe = sys.argv[1:]
assert version("rattlesql") == expected
package = Path(rattlesql.__file__).resolve().parent
assert package.is_relative_to(Path(sys.prefix).resolve())
library = (package / "librattlesql.so" if mode in ("old", "new") else Path(mode)).resolve()
assert Path(rattlesql._lib._name).resolve() == library
assert str(library) in Path("/proc/self/maps").read_text()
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
        case = json.loads(Path("groups.json").read_text())
        names = []
        if probe == ["released"]:
            try:
                visit(source, case["sql"], lambda row: False, case["params"], on_columns=names.append)
            except rattlesql.OperationalError as exc:
                assert exc.code == "RSQL_SQL" and not names
            else:
                raise AssertionError("expected v0.2.0 to reject a projected range")
        else:
            assert probe == ["current"]
            answers = []
            assert visit(source, case["sql"], answers.append, case["params"], on_columns=names.append)
            assert names == [tuple(case["columns"])]
            assert [list(row) for row in answers] == case["rows"]
            assert all(x is None or type(x) is int for row in answers for x in row)
