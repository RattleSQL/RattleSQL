"""Experimental in-process RattleSQL queries. No SQLite or subprocess dependency."""
import ctypes as c
import os
from pathlib import Path

_DEFAULT = Path(__file__).resolve().parents[1] / "bazel-bin/bindings/librattlesql.so"


class Error(Exception):
    """The native engine rejected or could not finish the query."""


class _Field(c.Structure):
    _fields_ = [("tag", c.c_uint32), ("integer", c.c_int64), ("real", c.c_double),
                ("data", c.c_void_p), ("len", c.c_size_t)]


_Row = c.CFUNCTYPE(c.c_int32, c.c_size_t, c.POINTER(_Field), c.c_size_t)
_Diagnostic = c.CFUNCTYPE(None, c.c_size_t, c.c_void_p, c.c_size_t)
_lib = c.CDLL(os.environ.get("RATTLESQL_LIB", str(_DEFAULT)))
_PATH, _IMAGE = 0, 1
_select = _lib.rattlesql_select_v0
_select.argtypes = [c.c_uint32, c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t,
                    c.POINTER(c.c_int64), c.c_size_t, c.c_size_t, _Row, _Row, _Diagnostic]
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


def visit(path, sql, on_row, params=(), *, on_columns=None):
    """Deliver owned Python tuples. Return False if on_row explicitly returns False."""
    return _visit(_PATH, os.fsencode(path), sql, on_row, params, on_columns)


def visit_image(image, sql, on_row, params=(), *, on_columns=None):
    """Visit a complete SQLite image. The caller is responsible for consistency."""
    if type(image) is not bytes:
        raise TypeError("expected a complete SQLite snapshot as bytes")
    return _visit(_IMAGE, image, sql, on_row, params, on_columns)


def _visit(kind, source, sql, on_row, params, on_columns):
    if not callable(on_row) or (on_columns is not None and not callable(on_columns)):
        raise TypeError("expected callable row and column callbacks")
    sql = str.encode(sql, "utf-8")
    params = tuple(params)
    for param in params:
        if type(param) is not int:
            raise TypeError("only signed integer parameters are supported")
        if not -(1 << 63) <= param < (1 << 63):
            raise OverflowError("parameter outside the signed 64-bit range")
    args = (c.c_int64 * len(params))(*params)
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

    @_Diagnostic
    def report(_context, data, length):
        nonlocal failure
        try:
            failure = Error(c.string_at(data, length).decode("utf-8"))
        except BaseException as exc:
            failure = exc

    columns = callback(on_columns) if on_columns is not None else _Row()
    status = _select(kind, source, bytes.__len__(source), sql, len(sql), args, len(params), 0,
                     columns, callback(on_row), report)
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
