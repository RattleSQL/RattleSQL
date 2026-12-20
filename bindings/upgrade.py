"""Run in a fresh interpreter after each install and library substitution."""
from importlib.metadata import version
from pathlib import Path
import sys

import rattlesql

expected, mode = sys.argv[1:]
assert version("rattlesql") == expected
package = Path(rattlesql.__file__).resolve().parent
assert package.is_relative_to(Path(sys.prefix).resolve())
library = (package / "librattlesql.so" if mode in ("old", "new") else Path(mode)).resolve()
assert Path(rattlesql._lib._name).resolve() == library
assert str(library) in Path("/proc/self/maps").read_text()
path = Path("test.db")
for read, source in ((rattlesql.query, path), (rattlesql.query_image, path.read_bytes())):
    assert read(source, "SELECT name, bytes FROM t WHERE id=?", [128]) == [("Titan", b"\0\xff")]
    if mode == "new":
        for value in ("Titan", b"\0\xff", None):
            column = "bytes" if type(value) is bytes else "name"
            rows = read(source, f"SELECT id FROM t WHERE {column}=?", [value])
            assert rows == ([(128,)] if value is not None else [])
