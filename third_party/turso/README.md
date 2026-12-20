# Turso sources

Copyright 2024 the Turso authors. Distributed under the [MIT license](LICENSE.md).
The upstream revision is [e716c4d73a63](https://github.com/tursodatabase/turso/tree/e716c4d73a63fcca51961b8ecdc1e6e8678685fb).

* [try_read_integer](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/sqlite3_ondisk.rs#L1298-L1318)
  is included verbatim in [record.rt](../../src/record.rt). Rattle's Rust dialect
  accepts the function directly. Our wrapper dispatches on the serial type and
  uses the resulting signed integer. The surrounding error handling is local.
* [payload_overflows](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/sqlite3_ondisk.rs#L2307-L2324)
  keeps the upstream Rust signature and function body in [wire/src/turso.rt](../../wire/src/turso.rt).
  The Rattle annotations specify totality and the exact size, replacing the inline hint.
  Turso includes the four-byte link in a spilling cell. The [checked callers](../../wire/src/lib.rt)
  subtract it and choose distinct thresholds for table leaves and both kinds of index page.
* [is_identifier_start](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/parser/src/lexer.rs#L181-L183)
  is copied in [token.rt](../../src/token.rt). Our tokenizer implements the quote and escape handling
  locally so it can serve both SQL and stored schemas without Turso's macro and AST dependencies.
* [indexed-by-multiple-rows.sql](indexed-by-multiple-rows.sql) takes the duplicate-key setup from
  [indexed_by.sqltest](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/indexed_by.sqltest).
  [Our regression](../../tests/test_index.py) projects the indexed key and rowid since a secondary lookup
  for the remaining table column is outside the current planner.
* The three overflow SQL files contain setup statements from Turso's
  [overflow-column-read.sqltest](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/overflow-column-read.sqltest).
  [Our tests](../../tests/test_turso.py) compare all columns of every row with
  SQLite on a closed file. Turso's queries use additional SQL features and are
  outside this comparison.

Run `python3 tools/turso.py` to compare these excerpts and the license with the
pinned GitHub sources. This optional check downloads text only. The build and
regression tests use the local files and require no Turso installation.
