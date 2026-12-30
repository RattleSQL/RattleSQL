"""Django 6 SQLite query compilation and field conversion over RattleSQL."""
import os
import re

from django.core.exceptions import ImproperlyConfigured
from django.db import NotSupportedError
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.sqlite3.base import DatabaseWrapper as SQLite
from django.db.models.sql.compiler import SQLCompiler
from django.utils.asyncio import async_unsafe

import rattlesql


class _Database:
    # DatabaseErrorWrapper examines every PEP 249 exception. Use Django's
    # classes for categories the native DB-API doesn't raise.
    from rattlesql import Binary, DatabaseError, Error, OperationalError, ProgrammingError
    from django.db.utils import DataError, IntegrityError, InterfaceError, InternalError, NotSupportedError


def _unsupported(*args, **kwargs):
    raise NotSupportedError("RattleSQL supports only autocommit reads on a closed snapshot")


# Don't inherit the SQLite client's executable or its test database code.
# In particular, the latter can unlink a database on the local filesystem.
class _Management:
    def __init__(self, connection):
        pass

    runshell = create_test_db = clone_test_db = destroy_test_db = _unsupported
    test_db_signature = set_as_test_mirror = setup_worker_connection = _unsupported


class _Features(SQLite.features_class):
    minimum_database_version = None
    max_query_params = 500
    supports_transactions = uses_savepoints = can_release_savepoints = False
    can_clone_databases = can_rollback_ddl = can_defer_constraint_checks = False
    supports_update_conflicts = supports_update_conflicts_with_target = False
    can_return_columns_from_insert = can_return_rows_from_bulk_insert = can_return_rows_from_update = False
    # Avoid Django's transaction-based SQLite JSON feature probe.
    supports_json_field = False


class _Select(SQLCompiler):
    def as_sql(self, *args, **kwargs):
        # Django normally omits FOR UPDATE on SQLite. Never suggest we locked a row.
        if self.query.select_for_update:
            _unsupported()
        return super().as_sql(*args, **kwargs)


class _Operations(SQLite.ops_class):
    def compiler(self, compiler_name):
        if compiler_name == "SQLCompiler":
            return _Select
        if compiler_name == "SQLAggregateCompiler":
            return super().compiler(compiler_name)
        _unsupported()

    def last_executed_query(self, cursor, sql, params):
        # Django's SQLite debug formatter runs another query to quote parameters.
        return sql


# With parameters, Django doubles literal percent signs. Translate only
# unquoted %s slots, never inserting a value into SQL. Doubled quote escapes
# form adjacent quoted tokens. Reject mixed styles and %s1 becoming ?1.
_TOKEN = re.compile(r"""'[^']*'|"[^"]*"|`[^`]*`|\[[^\]]*\]|--[^\n]*|/\*.*?\*/|%%|%s[0-9]?|%\(|\?""", re.S)


def _translate(match):
    token = match[0]
    if token == "%s":
        return "?"
    if token.startswith(("?", "%(", "%s")):
        raise rattlesql.ProgrammingError("use positional %s placeholders")
    return token.replace("%%", "%")


class _Cursor(rattlesql.Cursor):
    def _discard(self):
        # Adapter errors must discard the last result just like native errors.
        self._check()
        self._rows.clear()
        self._description = None

    def execute(self, sql, params=None):
        if params is None:
            return super().execute(sql)
        self._discard()
        if not isinstance(params, (list, tuple)):
            raise rattlesql.ProgrammingError("use a list or tuple of positional parameters")
        values = tuple(int(v) if type(v) is bool else v for v in params)
        return super().execute(_TOKEN.sub(_translate, sql), values)

    def executemany(self, *args, **kwargs):
        self._discard()
        _unsupported()

    callproc = executemany


class DatabaseWrapper(BaseDatabaseWrapper):
    # Reuse Django's SQLite grammar, never its connection setup, transaction
    # operations or driver. Each native execution validates the path anew.
    vendor = "sqlite"
    display_name = "RattleSQL"
    Database = _Database
    data_types = SQLite.data_types
    operators = SQLite.operators
    pattern_ops = SQLite.pattern_ops
    pattern_esc = SQLite.pattern_esc
    client_class = creation_class = _Management
    features_class = _Features
    introspection_class = SQLite.introspection_class
    ops_class = _Operations

    def get_connection_params(self):
        settings = self.settings_dict
        try:
            path = os.fspath(settings["NAME"])
        except TypeError:
            path = None
        if not isinstance(path, str) or not os.path.isabs(path) or "\0" in path:
            raise ImproperlyConfigured("RattleSQL requires an absolute path to a closed backup")
        if not settings["AUTOCOMMIT"] or settings["ATOMIC_REQUESTS"]:
            raise ImproperlyConfigured("RattleSQL requires autocommit reads")
        if any(settings[key] for key in ("OPTIONS", "USER", "PASSWORD", "HOST", "PORT")):
            raise ImproperlyConfigured("RattleSQL takes a local NAME without connection options")
        return {"path": path}

    @async_unsafe
    def get_new_connection(self, conn_params):
        return rattlesql.connect(**conn_params)

    def create_cursor(self, name=None):
        if name is not None:
            _unsupported()
        return _Cursor(self.connection)

    def is_usable(self):
        if self.connection is None:
            return False
        try:
            self.connection.execute("SELECT name FROM sqlite_schema LIMIT 0").close()
        except rattlesql.Error:
            return False
        return True

    def _set_autocommit(self, autocommit):
        if not autocommit:
            _unsupported()

    _commit = _rollback = savepoint = savepoint_rollback = savepoint_commit = _unsupported
    schema_editor = disable_constraint_checking = enable_constraint_checking = check_constraints = _unsupported
