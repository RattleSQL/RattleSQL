"""Smoke test inside an isolated environment. No source-tree imports."""
from contextlib import closing
from importlib.metadata import distribution
from pathlib import Path
import sys

import rattlesql

dist = distribution("rattlesql")
assert dist.version == sys.argv[1]
package = Path(rattlesql.__file__).resolve().parent
assert package.is_relative_to(Path(sys.prefix).resolve())
assert Path(rattlesql._lib._name).resolve() == package / "librattlesql.so"
assert (package / "rattlesql.h").is_file()
# Repacked older wheels can predate this optional dialect.
if (package / "dialect.py").is_file():
    point, = dist.entry_points.select(group="sqlalchemy.dialects", name="sqlite.rattlesql")
    assert point.value == "rattlesql.dialect:RattleSQLDialect"
    assert "sqlalchemy" not in sys.modules
if (package / "study.py").is_file():
    point, = dist.entry_points.select(group="console_scripts", name="rattlesql-study")
    assert point.value == "rattlesql.study:main" and callable(point.load())
    django = (package / "django/base.py").is_file()
    assert set(dist.metadata.get_all("Provides-Extra")) == ({"optuna", "django"} if django else {"optuna"})
    assert len(dist.requires) == (3 if django else 2) and all("extra ==" in req for req in dist.requires)
    assert not {"django", "optuna", "sqlalchemy"} & sys.modules.keys()
if (package / "snapshot.py").is_file():
    point, = dist.entry_points.select(group="console_scripts", name="rattlesql-snapshot")
    assert point.value == "rattlesql.snapshot:main"
    assert "rattlesql.snapshot" not in sys.modules
files = {str(path) for path in dist.files}
for name in ("LICENSE", "LICENSE-APACHE", "third_party/turso/LICENSE.md", "third_party/runtime/rattle/NOTICE"):
    assert any(path.endswith(".dist-info/licenses/" + name) for path in files)

path = Path("snapshot.db")
original = path.read_bytes()
for connect, source in ((rattlesql.connect, path), (rattlesql.connect_image, original)):
    with closing(connect(source)) as db:
        cur = db.execute("SELECT id,name FROM moons WHERE id=?", [128])
        assert [col[0] for col in cur.description] == ["id", "name"]
        assert cur.fetchall() == [(128, "Titan")]
        assert db.execute("SELECT count(*) FROM moons").fetchone() == (2,)
        assert db.execute("SELECT id FROM moons WHERE name=?", ["Titan"]).fetchone() == (128,)
        for param in (b"Titan", None):
            assert db.execute("SELECT id FROM moons WHERE name=?", [param]).fetchone() is None
assert not rattlesql.visit(path, "SELECT * FROM moons", lambda row: False)
assert path.read_bytes() == original
assert "sqlite3" not in sys.modules and "libsqlite" not in Path("/proc/self/maps").read_text()
print(f"Python {sys.version.split()[0]} · path, image and cancellation passed without SQLite loaded")
