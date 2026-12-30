"""Opt-in comparison on private copies. The application always talks to sqlite3."""
from collections import Counter, defaultdict, deque
from contextlib import closing, contextmanager
from contextvars import ContextVar
from operator import index
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

import rattlesql


def __getattr__(name):
    # Preserve the standard exceptions, adapters, Row and SQLite constants.
    return getattr(sqlite3, name)


# Only tokens from a fixed vocabulary ever reach a report. Discard comments
# and treat identifiers (including quoted ones), bind names and literals alike.
_TOKEN = re.compile(r"""
    \s+ | --[^\n]* | /\*.*?(?:\*/|\Z)
  | [xX]?'(?:''|[^'])*' | "(?:""|[^"])*" | `(?:``|[^`])*` | \[[^\]]*\]
  | [:@$][\w$]+(?:::[\w$]+)*(?:\([^)]*\))? | \?[0-9]*
  | 0[xX][a-fA-F0-9_]+ | (?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9][0-9_]*)(?:[eE][-+]?[0-9_]+)?
  | [\w$]+ | .
""", re.X | re.S)
_WORDS = frozenset("""
    SELECT WITH RECURSIVE DISTINCT ALL AS FROM WHERE JOIN LEFT OUTER INNER CROSS ON USING
    AND OR NOT IN IS LIKE GLOB BETWEEN EXISTS CASE WHEN THEN ELSE END GROUP BY HAVING ORDER
    ASC DESC LIMIT OFFSET UNION EXCEPT INTERSECT OVER PARTITION FILTER COLLATE CAST
    COUNT MIN MAX AVG SUM COALESCE LOWER UPPER LENGTH QUOTE ESCAPE REGEXP
""".split())


def _shape(sql, functions):
    tokens = []
    depth = 0
    ordered = python = False
    verb = None
    previous = ""
    for match in _TOKEN.finditer(sql):
        token = match[0]
        if token.isspace() or token.startswith(("--", "/*")) or token == ";":
            continue
        word = token.upper()
        if not tokens and word not in ("SELECT", "WITH"):
            return None
        if depth == 0:
            if verb is None and word in ("SELECT", "INSERT", "UPDATE", "DELETE", "REPLACE"):
                verb = word
            if word == "BY" and previous == "ORDER":
                ordered = True
        # SQLite implements these infix operators as functions. Django
        # registers regexp() in Python but emits "column REGEXP pattern".
        if word in ("REGEXP", "MATCH", "LIKE", "GLOB") and word in functions:
            python = True
        if token == "(":
            depth += 1
            if previous.strip('"`[]') in functions:
                python = True
        elif token == ")":
            depth -= 1
        tokens.append(word if word in _WORDS or token in "(),.*=<>+-/%&|!~" else "?")
        previous = word
    if verb == "SELECT":
        return " ".join(tokens), ordered, python


def _rollback_image(raw):
    if raw[18:20] != b"\x02\x02":
        return raw
    # Only SQLite sees a live WAL. Change the journal mode on a serialized
    # copy, never on the application connection or its database file.
    with TemporaryDirectory(prefix="rattlesql-shadow-") as tmp:
        path = Path(tmp) / "copy.db"
        path.write_bytes(raw)
        with closing(sqlite3.connect(path, timeout=0)) as copy:
            if copy.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                raise ValueError("could not convert private snapshot")
        return path.read_bytes()


class _Conversion(Exception):
    pass


def _typed(row):
    if type(row) not in (tuple, sqlite3.Row):
        raise _Conversion("custom row factory")
    # Avoid calling application-defined hashes or comparison operators.
    if any(type(value) not in (type(None), int, float, str, bytes) for value in row):
        raise _Conversion("custom converter")
    return tuple((type(value), value) for value in row)


_operation = ContextVar("rattlesql_shadow_operation", default=None)


def _summary(counts):
    reasons = {k: n for k, n in counts.items() if n and k not in ("same", "different")}
    return dict(same=counts["same"], refused=sum(reasons.values()),
                different=counts["different"], reasons=reasons)


class _Task:
    def __init__(self):
        self._counts = defaultdict(Counter)

    @contextmanager
    def operation(self, name):
        """Group reads as setup, lookup, load, rank, aggregate or other."""
        if type(name) is not str or name not in ("setup", "lookup", "load", "rank", "aggregate", "other"):
            raise ValueError("unknown shadow operation")
        token = _operation.set(self._counts[name])
        try:
            yield
        finally:
            _operation.reset(token)

    def report(self):
        """Return detached counts with fixed categories and no query shapes."""
        return [dict(operation=name, **_summary(c)) for name, c in self._counts.items() if c]


@contextmanager
def task():
    """Track SELECT comparisons across shadow connections in the current context.

    Name the task locally. Only the innermost operation counts each read.

        with shadow.task() as best_trial:
            with best_trial.operation("rank"):
                winner = study.best_trial
        print(best_trial.report())

    Unlabelled reads count as "other". Drain cursors before interpreting results.
    """
    current = _Task()
    with current.operation("other"):
        yield current


def _record(counters, outcome, delta=1):
    for counter in counters:
        counter[outcome] += delta


class _Comparison:
    def __init__(self, cursor, image, sql, params, ordered, counts):
        self.counts = counts
        self.ordered = ordered
        self.rows = deque() if ordered else Counter()
        self.matches = False

        def columns(names):
            self.matches = names == tuple(col[0] for col in cursor.description)

        def collect(row):
            if ordered:
                self.rows.append(_typed(row))
            else:
                self.rows[_typed(row)] += 1

        self.cursor_types(cursor)
        if not rattlesql.visit_image(image, sql, collect, params, on_columns=columns):
            raise ValueError("cancelled")

    @staticmethod
    def cursor_types(cursor):
        factory = cursor.row_factory
        if (factory is not None and factory is not sqlite3.Row) or cursor.connection.text_factory is not str:
            raise _Conversion("custom conversion")

    def observe(self, rows, done):
        for row in rows:
            key = _typed(row)
            if self.ordered:
                if not self.rows or self.rows.popleft() != key:
                    self.matches = False
            elif self.rows[key]:
                self.rows[key] -= 1
                if not self.rows[key]:
                    del self.rows[key]
            else:
                self.matches = False
        if done:
            _record(self.counts, "same" if self.matches and not self.rows else "different")
            _record(self.counts, "incomplete", -1)


_DEFAULT = object()


class Cursor(sqlite3.Cursor):
    _pending = None

    def execute(self, sql, parameters=(), /):
        self._pending = None
        result = super().execute(sql, parameters)
        # Never consume a SQLite row early or execute the application's SQL
        # twice. An abandoned or failed comparison stays counted as refused.
        try:
            shape = _shape(sql, self.connection._functions)
            if shape is not None:
                text, ordered, python = shape
                # Capture the task at execute time. A later fetch in another
                # scope must still resolve the original incomplete read.
                counts = (self.connection._counts[text, python],)
                operation = _operation.get()
                if operation is not None:
                    counts += (operation,)
                self._compare(sql, parameters, ordered, counts)
        except Exception:
            # Even a failure classifying the SQL cannot change SQLite's answer.
            pass
        return result

    def _compare(self, sql, params, ordered, counts):
        if type(params) not in (tuple, list) or any(type(v) not in (int, str, bytes, type(None)) for v in params):
            _record(counts, "parameters")
            return
        try:
            image = self.connection._snapshot()
        except Exception:
            _record(counts, "snapshot")
            return
        try:
            self._pending = _Comparison(self, image, sql, params, ordered, counts)
        except rattlesql.OperationalError as error:
            code = error.code
            known = type(code) is str and code in ("RSQL_OPEN", "RSQL_BIND", "RSQL_READ", "RSQL_SQL")
            _record(counts, code if known else "other")
        except _Conversion:
            _record(counts, "conversion")
        except Exception:
            _record(counts, "other")
        else:
            _record(counts, "incomplete")

    def executemany(self, *args, **kwargs):
        self._pending = None
        return super().executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        self._pending = None
        return super().executescript(*args, **kwargs)

    def close(self):
        self._pending = None
        return super().close()

    def _observe(self, rows, done):
        if self._pending is not None:
            try:
                self._pending.cursor_types(self)
                self._pending.observe(rows, done)
            except _Conversion:
                _record(self._pending.counts, "incomplete", -1)
                _record(self._pending.counts, "conversion")
                self._pending = None
            except Exception:
                self._pending = None
            if done:
                self._pending = None

    def _fetch(self, method, *args):
        try:
            return method(*args)
        except StopIteration:
            self._observe((), True)
            raise
        except BaseException:
            # A later fetch after a SQLite error can return an empty list.
            # It must never turn a failed scan into a completed comparison.
            self._pending = None
            raise

    def __next__(self):
        row = self._fetch(super().__next__)
        self._observe((row,), False)
        return row

    def fetchone(self):
        row = self._fetch(super().fetchone)
        self._observe(() if row is None else (row,), row is None)
        return row

    def fetchmany(self, size=_DEFAULT):
        size = self.arraysize if size is _DEFAULT else index(size)
        rows = self._fetch(super().fetchmany, size)
        self._observe(rows, size <= 0 or len(rows) < size)
        return rows

    def fetchall(self):
        rows = self._fetch(super().fetchall)
        self._observe(rows, True)
        return rows


class Connection(sqlite3.Connection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._counts = defaultdict(Counter)
        self._functions = defaultdict(set)
        self._raw = self._image = None

    def _snapshot(self):
        # total_changes misses peer commits, rollback and rollback to savepoint.
        raw = self.serialize()
        if raw != self._raw:
            self._image = _rollback_image(raw)
            self._raw = raw
        return self._image

    def shadow_report(self):
        """Return a detached, JSON-ready list. No file or network output."""
        return [dict(shape=shape, python=python, **_summary(c))
                for (shape, python), c in sorted(self._counts.items())]

    def cursor(self, factory=Cursor):
        return super().cursor(factory)

    def execute(self, sql, parameters=(), /):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, parameters, /):
        return self.cursor().executemany(sql, parameters)

    def executescript(self, sql_script, /):
        return self.cursor().executescript(sql_script)

    def _register(self, name, narg, callback):
        if type(narg) is not int:
            return
        key = str.upper(name)
        if callback is None:
            self._functions[key].discard(narg)
            if not self._functions[key]:
                del self._functions[key]
        else:
            self._functions[key].add(narg)

    def create_function(self, name, narg, func, **kwargs):
        super().create_function(name, narg, func, **kwargs)
        self._register(name, narg, func)

    def create_aggregate(self, name, n_arg, aggregate_class):
        super().create_aggregate(name, n_arg, aggregate_class)
        self._register(name, n_arg, aggregate_class)

    if hasattr(sqlite3.Connection, "create_window_function"):
        def create_window_function(self, name, num_params, aggregate_class, /):
            super().create_window_function(name, num_params, aggregate_class)
            self._register(name, num_params, aggregate_class)

    def close(self):
        self._raw = self._image = None
        return super().close()


def connect(*args, **kwargs):
    # Honor an explicit factory, including the legacy positional spelling.
    if len(args) < 6:
        kwargs.setdefault("factory", Connection)
    return sqlite3.connect(*args, **kwargs)
