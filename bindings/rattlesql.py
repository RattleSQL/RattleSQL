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
_query = _lib.rattlesql_query_v0
_query.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t, c.POINTER(c.c_int64),
                   c.c_size_t, c.c_size_t, _Row, _Diagnostic]
_query.restype = c.c_int32
_query_image = _lib.rattlesql_query_image_v0
_query_image.argtypes = _query.argtypes
_query_image.restype = _query.restype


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


def visit(path, sql, on_row, params=()):
    """Deliver owned Python tuples. Return False if on_row explicitly returns False."""
    return _visit(_query, os.fsencode(path), sql, on_row, params)


def visit_image(image, sql, on_row, params=()):
    """Visit a complete SQLite image. The caller is responsible for consistency."""
    if type(image) is not bytes:
        raise TypeError("expected a complete SQLite snapshot as bytes")
    return _visit(_query_image, image, sql, on_row, params)


def _visit(native, source, sql, on_row, params):
    sql = sql.encode("utf-8")
    params = tuple(params)
    for param in params:
        if type(param) is not int:
            raise TypeError("only signed integer parameters are supported")
        if not -(1 << 63) <= param < (1 << 63):
            raise OverflowError("parameter outside the signed 64-bit range")
    args = (c.c_int64 * len(params))(*params)
    failure = None

    @_Row
    def receive(_context, fields, count):
        nonlocal failure
        try:
            return int(on_row(tuple(_copy(fields[i]) for i in range(count))) is False)
        except BaseException as exc:
            # ctypes cannot propagate exceptions out of a C callback.
            failure = exc
            return 1

    @_Diagnostic
    def report(_context, data, length):
        nonlocal failure
        try:
            failure = Error(c.string_at(data, length).decode("utf-8"))
        except BaseException as exc:
            failure = exc

    status = native(source, len(source), sql, len(sql), args, len(params), 0, receive, report)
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
