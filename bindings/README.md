# Embed the reader

The [Rattle library](../src/lib.rt) exposes typed rows. These experimental
C and Python adapters use it in process. They have no SQLite dependency.
The adapters are available from source on Linux x86-64 with AVX2.

```sh
make bindings-test
make corpus
PYTHONPATH=bindings python3 - <<'PY'
import rattlesql

db = ".local/corpus/Chinook_Sqlite.sqlite"
sql = "SELECT TrackId, Name, UnitPrice FROM Track WHERE TrackId = ?"
print(rattlesql.query(db, sql, [1]))
PY
```

The result is `[(1, 'For Those About To Rock (We Salute You)', 0.99)]`.
Use a [closed, trusted snapshot](../docs/cli.md). No locking, WAL playback
or writes. The Python module loads `bazel-bin/bindings/librattlesql.so`
by default. Set `RATTLESQL_LIB` to an absolute path to use a different build.

## Python

`query(path, sql, params=())` returns a list of tuples. Values are
`None`, `int`, `float`, `str` or `bytes`. A native error raises
`rattlesql.Error`. Parameters accept signed 64-bit integers for each
positional `?` in a predicate or LIMIT. Values never become SQL text.

`visit(path, sql, on_row, params=())` calls a function for each tuple.
Return `False` from the callback to stop. The result is `True` on completion
or `False` on cancellation. Exceptions from the callback stop the scan and
are re-raised in Python. A later error can follow earlier rows.

```python
def show(row):
    print(row[0])

rattlesql.visit(db, "SELECT Name FROM Track ORDER BY TrackId LIMIT ?", show, [3])
```

## Lifetime and errors

* In Rattle, `Database::open` reads the schema once. `prepare` and
  `prepare_with` produce a reusable statement borrowing the database.
  `execute` steps through rows and returns counters. Returning an error
  from the consumer stops traversal. Drop the statement and database
  to release resources. A text or BLOB slice lives only for the callback.
* The [C entry point](rattlesql.h) opens, prepares, executes and closes
  on each call. Pass valid pointer and element-count pairs. A callback
  borrows a contiguous row of fields. Text is UTF-8 and can contain NUL.
  Copy any retained data before returning. Never unwind, longjmp, free
  engine memory or unload the library. The linker sets NODELETE.
* Status 0 means completion, 1 indicates an error and 2 means the callback
  stopped the scan. An optional diagnostic receives errors. Cancellation
  occurs at row boundaries. A count can do substantial work before then.
  [The C test](test_consumer.c) exercises all three statuses and the layout.

There are no persistent foreign handles, asynchronous interrupts or
transaction APIs. This interface can change. It does not implement DB-API.

## What was checked

`make verify` checks the native Rattle executable with the engine.
The [foreign entry point](src/lib.rt) is a separate **unproved** target.
Rattle's [foreign call rules](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/abi/ffi/README.md#a-library)
require a different link for this shared object. No verdict covers the
library loaded by Python. Its callers must uphold the C contract.

`make bindings-test` builds the shared library and C consumer and runs
the Python tests. [One test](test_reopened.py) kills a separate Rattle writer
at each of the 12 transfer stops. The path API refuses a file with a journal
before returning any rows. After recovery the test checks both balances
against SQLite. It also checks indexed edits, rollback, a second crash
during recovery and a lost reply. To use the checked writer, run
`make crash-verify` then `RATTLESQL_TX=bazel-bin/transactions/transactions make bindings-test`.

Use `RATTLESQL_BIN=bazel-bin/rattlesql make bindings-corpus`
after `make verify` to compare both the checked CLI and native Python rows
with SQLite. All 91 SQL statements in the [corpus](../docs/corpus.md)
matched SQLite 3.53.1 including field types. Physical inspection commands
are CLI only. Measure the Linux x86-64 library alone with
`wc -c bazel-bin/bindings/librattlesql.so`.
