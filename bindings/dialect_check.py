"""Exercise the installed SQLAlchemy dialect on a copy of the five-trial study."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

import sqlalchemy as sa
from sqlalchemy.orm import Session

import rattlesql

REPORT = sa.text("""
SELECT trials.number, trial_values.value
FROM trials JOIN trial_values ON trials.trial_id = trial_values.trial_id
WHERE trials.state = :state ORDER BY trial_values.value LIMIT 1
""")


def check(path, original):
    # Like Turso's test_import_dbapi, check the driver chosen by the URL.
    expect = TestCase().assertRaises
    prefix = "sqlite+rattlesql://"
    for suffix in ("", "/:memory:", "host/db", "/file:db", "/db?uri=true"):
        with expect(sa.exc.ArgumentError):
            sa.create_engine(prefix + suffix)

    engine = sa.create_engine(prefix + "/" + str(path))
    assert engine.dialect.dbapi is rattlesql
    assert engine.dialect.driver == "rattlesql"
    with expect(sa.exc.OperationalError) as error:
        engine.connect()
    assert error.exception.orig.code == "RSQL_OPEN" and not path.exists()

    path.write_bytes(original)
    with Session(engine) as session:
        result = session.execute(REPORT, {"state": "COMPLETE"})
        assert isinstance(result.cursor, rattlesql.Cursor)
        db = result.cursor.connection
        assert result.one() == (2, 0.1)
        session.commit()
        with expect(rattlesql.ProgrammingError):
            db.cursor()
        assert session.scalar(sa.select(sa.literal(b"a\0b"))) == b"a\0b"
        session.rollback()

    with engine.connect() as connection:
        assert connection.default_isolation_level is None
        with expect(sa.exc.ArgumentError):
            connection.execution_options(isolation_level="SERIALIZABLE")
        connection.execution_options(isolation_level="AUTOCOMMIT")
        assert sa.inspect(connection).has_table("trials")
        with expect(sa.exc.ProgrammingError):
            connection.exec_driver_sql("SELECT ?", {"x": 3})
        with expect(sa.exc.ProgrammingError):
            connection.exec_driver_sql("DELETE FROM trials WHERE number = ?", [(1,), (2,)])
        for sql in ("DELETE FROM trials", "CREATE TABLE extra(n)", "PRAGMA user_version=1"):
            with expect(sa.exc.OperationalError) as error:
                connection.exec_driver_sql(sql)
            assert error.exception.orig.code == "RSQL_SQL"
        for suffix in ("-wal", "-journal"):
            marker = path.with_name(path.name + suffix)
            marker.write_bytes(b"pending")
            with expect(sa.exc.OperationalError) as error:
                connection.execute(REPORT, {"state": "COMPLETE"})
            assert error.exception.orig.code == "RSQL_OPEN"
            assert marker.read_bytes() == b"pending"
            marker.unlink()
        assert connection.execute(REPORT, {"state": "COMPLETE"}).one() == (2, 0.1)
    engine.dispose()
    assert path.read_bytes() == original and list(path.parent.iterdir()) == [path]
    # The OS resolves a symlink before "..". Normalizing the string can
    # select a different study with different journal files.
    (path.parent / "nested").mkdir()
    link = path.parent.parent / "link"
    link.symlink_to(path.parent / "nested")
    indirect = sa.create_engine(prefix + "/" + str(link / ".." / path.name))
    with indirect.connect() as connection:
        assert connection.execute(REPORT, {"state": "COMPLETE"}).one() == (2, 0.1)
    indirect.dispose()
    assert "sqlite3" not in sys.modules and "rattlesql.shadow" not in sys.modules


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / "real"
        folder.mkdir()
        check(folder / "copy.db", Path(sys.argv[1]).read_bytes())
    print("Read-only SQLAlchemy report, session cleanup and snapshot refusals passed")
