"""Exercise the installed Django adapter after reading the article backup."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from django.core.exceptions import ImproperlyConfigured
from django.db import NotSupportedError, OperationalError, ProgrammingError, connection

import rattlesql


def check(path):
    from lookup.models import Article

    expect = TestCase().assertRaises
    with expect(NotSupportedError):
        Article.objects.select_for_update().first()

    for key, value in (("NAME", ":memory:"), ("NAME", "relative.db"), ("NAME", "file:uri"),
                       ("OPTIONS", {"init_command": "SELECT 1"}), ("AUTOCOMMIT", False),
                       ("ATOMIC_REQUESTS", True)):
        clone = connection.copy("invalid")
        clone.settings_dict[key] = value
        with expect(ImproperlyConfigured):
            clone.ensure_connection()
        assert clone.connection is None

    # SQLite's own creation helpers can remove files. Only exercise these
    # refusals on a disposable copy with a private test database name.
    with TemporaryDirectory() as folder:
        target = Path(folder) / "copy.db"
        original = Path(path).read_bytes()
        target.write_bytes(original)
        db = connection.copy("readonly")
        db.settings_dict["NAME"] = target
        db.settings_dict["TEST"]["NAME"] = str(target)
        db.force_debug_cursor = True
        with db.cursor() as cursor:
            assert isinstance(db.connection, rattlesql.Connection)
            assert isinstance(cursor.cursor, rattlesql.Cursor)
            sql = "SELECT %s, '%%s', 'A''%s', '?'"
            value = "' OR 1=1 --"
            cursor.execute(sql, [value])
            assert cursor.fetchone() == (value, "%s", "A'%s", "?")
            # DEBUG must not query SQLite for substituted parameter text.
            assert db.queries[-1]["sql"] == sql
            cursor.execute("SELECT '%%s'")
            assert cursor.fetchone() == ("%%s",)
            for query, params in (("SELECT %(v)s", {"v": 1}), ("SELECT ?, %s", [1, 2]),
                                  ("SELECT %s1", [1]), ("SELECT %s", [1.5])):
                cursor.execute("SELECT 1")
                with expect(ProgrammingError):
                    cursor.execute(query, params)
                assert cursor.description is None and cursor.fetchone() is None
            cursor.execute("SELECT 1")
            with expect(NotSupportedError):
                cursor.executemany("SELECT %s", [(1,)])
            assert cursor.description is None and cursor.fetchone() is None
            for query in ("CREATE TABLE extra(n)", "BEGIN", "PRAGMA user_version=1"):
                with expect(OperationalError) as error:
                    cursor.execute(query)
                assert error.exception.__cause__.code == "RSQL_SQL"
        assert db.is_usable() and db.get_autocommit()
        for action in (db.rollback, db.savepoint, lambda: db.set_autocommit(False),
                       db.creation.create_test_db, lambda: db.creation.clone_test_db("2"),
                       db.creation.destroy_test_db):
            with expect(NotSupportedError):
                action()
        assert db.get_autocommit() and db.is_usable()
        db.close()
        assert list(target.parent.iterdir()) == [target] and target.read_bytes() == original
