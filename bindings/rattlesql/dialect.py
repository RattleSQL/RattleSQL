"""Optional SQLAlchemy dialect for a private, closed, unchanging snapshot."""
import os

from sqlalchemy import exc, pool
from sqlalchemy.dialects.sqlite.base import SQLiteDialect

import rattlesql


class RattleSQLDialect(SQLiteDialect):
    # Follow Turso's import_dbapi switch (third_party/turso/README.md).
    # Use SQLite's compiler without pysqlite's function registration or PRAGMAs.
    driver = "rattlesql"
    # Close buffered cursors when the application releases a connection.
    poolclass = pool.NullPool
    supports_statement_cache = True
    insert_returning = update_returning = delete_returning = False
    supports_multivalues_insert = use_insertmanyvalues = False

    @classmethod
    def import_dbapi(cls):
        return rattlesql

    def __init__(self, dbapi=None, **kwargs):
        # Initialize the SQLite compiler in offline mode. Its DB-API version
        # checks assume a SQLite library, which RattleSQL neither has nor needs.
        if dbapi is not None and dbapi is not rattlesql:
            raise exc.ArgumentError("sqlite+rattlesql requires the RattleSQL driver")
        super().__init__(**kwargs)
        if self.paramstyle != "qmark" or self.native_datetime:
            raise exc.ArgumentError("use positional ? bindings and SQLAlchemy date conversion")
        self.dbapi = dbapi

    def _get_server_version_info(self, connection):
        # No server version. Use table_info for column reflection.
        return ()

    def create_connect_args(self, url):
        path = url.database
        if (not path or path == ":memory:" or path.startswith("file:") or url.query
                or any(v is not None for v in (url.host, url.port, url.username, url.password))):
            raise exc.ArgumentError("use sqlite+rattlesql:///path/to/closed.db without URL options")
        # Preserve symlink/.. traversal. Lexical normalization can open a
        # different database before the native sidecar checks even run.
        return [os.path.join(os.getcwd(), path)], {}

    def get_isolation_level_values(self, dbapi_connection):
        return ["AUTOCOMMIT"]

    def get_isolation_level(self, dbapi_connection):
        # SQLAlchemy reserves this result for actual transaction isolation.
        raise NotImplementedError("RattleSQL has no transaction isolation")

    def set_isolation_level(self, dbapi_connection, level):
        if level != "AUTOCOMMIT":
            raise exc.ArgumentError("RattleSQL has no transaction isolation")

    def reset_isolation_level(self, dbapi_connection):
        # No other mode can be entered.
        dbapi_connection._check()

    def detect_autocommit_setting(self, dbapi_connection):
        return True

    def do_commit(self, dbapi_connection):
        # The ORM ends read scopes on commit/rollback. Each individual
        # statement has already released its file and has no pending writes.
        dbapi_connection._check()

    do_rollback = do_commit

    def do_executemany(self, cursor, statement, parameters, context=None):
        raise rattlesql.ProgrammingError("executemany is unsupported on a read-only snapshot")
