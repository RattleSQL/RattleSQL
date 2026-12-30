"""Experimental in-process RattleSQL queries. No SQLite or subprocess dependency."""
from collections import deque
from collections.abc import Mapping
import ctypes as c
import os
from pathlib import Path
from weakref import WeakSet

# SQLAlchemy uses the DB-API constructor for bound LargeBinary values.
Binary = memoryview

_MODULE = Path(__file__).resolve()
_DEFAULT = _MODULE.with_name("librattlesql.so")
if not _DEFAULT.is_file() and (_MODULE.parents[1] / "BUILD.bazel").is_file():
    _DEFAULT = _MODULE.parents[2] / "bazel-bin/bindings/librattlesql.so"


class Error(Exception):
    """Base class for RattleSQL errors."""


class DatabaseError(Error):
    """A query, source or cursor operation failed."""


class OperationalError(DatabaseError):
    """The native engine rejected the snapshot or could not complete a query."""

    def __init__(self, message, *, code=None):
        super().__init__(message)
        self.code = code


class ProgrammingError(DatabaseError):
    """Invalid use of a cursor, connection or parameter."""


class _Parameter(c.Structure):
    _fields_ = [("tag", c.c_uint64), ("integer", c.c_int64),
                ("offset", c.c_size_t), ("len", c.c_size_t)]


class _Field(c.Structure):
    _fields_ = [("tag", c.c_uint32), ("integer", c.c_int64), ("real", c.c_double),
                ("data", c.c_void_p), ("len", c.c_size_t)]


_Row = c.CFUNCTYPE(c.c_int32, c.c_size_t, c.POINTER(_Field), c.c_size_t)
_Progress = c.CFUNCTYPE(c.c_int32, c.c_size_t, c.c_size_t)
_Diagnostic = c.CFUNCTYPE(None, c.c_size_t, c.c_uint32, c.c_void_p, c.c_size_t)
_CODES = {1: "RSQL_ARGUMENT", 2: "RSQL_OPEN", 3: "RSQL_SQL", 4: "RSQL_BIND", 5: "RSQL_READ"}
_lib = c.CDLL(os.environ.get("RATTLESQL_LIB", str(_DEFAULT)))
_PATH, _IMAGE = 0, 1
try:
    _select = _lib.rattlesql_select_v1
except AttributeError as exc:
    raise ImportError("Incompatible RattleSQL library: missing rattlesql_select_v1") from exc
_select.argtypes = [c.c_uint32, c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t,
                    c.POINTER(_Parameter), c.c_size_t, c.c_char_p, c.c_size_t,
                    c.c_size_t, _Row, _Row, _Diagnostic, c.c_size_t, _Progress]
_select.restype = c.c_int32


def _copy(field):
    if field.tag == 0:
        return None
    if field.tag == 1:
        return field.integer
    if field.tag == 2:
        return field.real
    if field.tag in (3, 4):
        data = c.string_at(field.data, field.len)
        return data.decode("utf-8") if field.tag == 3 else data
    raise Error(f"unknown field type {field.tag}")


def visit(path, sql, on_row, params=(), *, on_columns=None, on_progress=None, every=1):
    """Deliver owned Python tuples. Return False if on_row explicitly returns False."""
    return _visit(_PATH, os.fsencode(path), sql, on_row, params, on_columns, on_progress, every)


def visit_image(image, sql, on_row, params=(), *, on_columns=None, on_progress=None, every=1):
    """Visit a complete SQLite image. The caller is responsible for consistency."""
    if type(image) is not bytes:
        raise TypeError("expected a complete SQLite snapshot as bytes")
    return _visit(_IMAGE, image, sql, on_row, params, on_columns, on_progress, every)


def _bind(params):
    # Iterating a mapping would silently bind its keys to positional slots.
    if isinstance(params, (str, bytes, bytearray, memoryview, Mapping)):
        raise TypeError("pass parameters as a sequence of values")
    params = tuple(params)
    args = (_Parameter * len(params))()
    payload = bytearray()
    for i, value in enumerate(params):
        if value is None:
            continue
        if type(value) is int:
            if not -(1 << 63) <= value < (1 << 63):
                raise OverflowError("parameter outside the signed 64-bit range")
            args[i] = _Parameter(1, value, 0, 0)
        elif type(value) in (str, bytes, bytearray, memoryview):
            if type(value) is memoryview and not value.c_contiguous:
                raise TypeError("expected a C-contiguous BLOB parameter")
            # len(view) counts elements. Copy the selected bytes before computing offsets.
            data = value.encode("utf-8") if type(value) is str else bytes(value)
            args[i] = _Parameter(3 if type(value) is str else 4, 0, len(payload), len(data))
            payload.extend(data)
        else:
            raise TypeError("expected int, str, bytes, bytearray, memoryview or None as parameter")
    return args, bytes(payload)


def _visit(kind, source, sql, on_row, params, on_columns, on_progress, every):
    if not callable(on_row) or (on_columns is not None and not callable(on_columns)):
        raise TypeError("expected callable row and column callbacks")
    if type(every) is not int or not 1 <= every <= 0xffffffff:
        raise ValueError("expected a positive 32-bit progress interval")
    if on_progress is not None and not callable(on_progress):
        raise TypeError("expected a callable progress handler")
    if on_progress is None and every != 1:
        raise ValueError("every requires on_progress")
    sql = str.encode(sql, "utf-8")
    args, payload = _bind(params)
    failure = None

    def callback(handler):
        @_Row
        def receive(_context, fields, count):
            nonlocal failure
            try:
                return int(handler(tuple(_copy(fields[i]) for i in range(count))) is False)
            except BaseException as exc:
                # ctypes cannot propagate exceptions out of a C callback.
                failure = exc
                return 1
        return receive

    def progress(_context, pages):
        nonlocal failure
        try:
            return int(on_progress(pages) is False)
        except BaseException as exc:
            failure = exc
            return 1

    @_Diagnostic
    def report(_context, code, data, length):
        nonlocal failure
        try:
            message = c.string_at(data, length).decode("utf-8")
            failure = OperationalError(message, code=_CODES.get(code, "RSQL_UNKNOWN"))
        except BaseException as exc:
            failure = exc

    columns = callback(on_columns) if on_columns is not None else _Row()
    observer = _Progress(progress) if on_progress is not None else _Progress()
    status = _select(kind, source, bytes.__len__(source), sql, len(sql), args, len(args),
                     payload, len(payload), 0, columns, callback(on_row), report,
                     every if on_progress is not None else 0, observer)
    if failure is not None:
        raise failure
    if status == 2:
        return False
    if status:
        raise Error(f"unexpected native status {status}")
    return True


def query(path, sql, params=()):
    """Return a list of tuples, discarding partial results on failure."""
    rows = []
    visit(path, sql, rows.append, params)
    return rows


def query_image(image, sql, params=()):
    """Return tuples from a complete snapshot supplied as immutable bytes."""
    rows = []
    visit_image(image, sql, rows.append, params)
    return rows


def connect(path):
    """Validate a closed snapshot. Each statement opens the same path afresh."""
    return Connection(visit, os.path.join(os.getcwdb(), os.fsencode(path)))


def connect_image(image):
    """Validate and retain a complete SQLite snapshot supplied as bytes."""
    return Connection(visit_image, image)


class Connection:
    """Single-threaded read-only cursor factory. No open file between calls."""

    def __init__(self, reader, source):
        # Use the normal engine checks without scanning any table rows.
        reader(source, "SELECT name FROM sqlite_schema LIMIT 0", lambda row: None)
        self._reader = reader
        self._source = source
        self._cursors = WeakSet()

    def _check(self):
        if self._source is None:
            raise ProgrammingError("closed database")

    def close(self):
        for cursor in list(self._cursors):
            cursor.close()
        self._source = None

    def cursor(self):
        self._check()
        return Cursor(self)

    def execute(self, sql, parameters=()):
        return self.cursor().execute(sql, parameters)


class Cursor:
    """Buffer one result. Use visit or visit_image for streaming queries."""
    rowcount = -1
    arraysize = 1

    def __init__(self, connection):
        connection._check()
        self._connection = connection
        connection._cursors.add(self)
        self._closed = False
        self._rows = deque()
        self._description = None

    @property
    def connection(self):
        return self._connection

    @property
    def description(self):
        return self._description

    def _check(self):
        if self._closed:
            raise ProgrammingError("closed cursor")
        self._connection._check()

    def close(self):
        self._closed = True
        self._connection._cursors.discard(self)
        self._rows.clear()
        self._description = None

    def execute(self, sql, parameters=()):
        self._check()
        self._rows.clear()
        self._description = None
        rows, headers = deque(), []
        try:
            self._connection._reader(self._connection._source, sql, rows.append, parameters,
                                     on_columns=headers.append)
        except (TypeError, OverflowError) as error:
            raise ProgrammingError(str(error)) from error
        # An error after the first row must never publish a partial result.
        self._check()
        self._description = tuple((name, None, None, None, None, None, None) for name in headers[0])
        self._rows = rows
        return self

    def fetchone(self):
        self._check()
        return self._rows.popleft() if self._rows else None

    def fetchmany(self, size=None):
        self._check()
        if size is None:
            size = self.arraysize
        if type(size) is not int or size < 0:
            raise ProgrammingError("expected a nonnegative fetch size")
        if size == 0:
            return self.fetchall()
        return [self._rows.popleft() for _ in range(min(size, len(self._rows)))]

    def fetchall(self):
        self._check()
        rows = list(self._rows)
        self._rows.clear()
        return rows

    def __iter__(self):
        self._check()
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row
