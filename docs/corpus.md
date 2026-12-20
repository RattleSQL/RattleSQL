# Comparing real files with SQLite

Run `make corpus` for a fast build, or use the checked executable.

```sh
make proof
RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/corpus.py
```

The [runner](../tools/corpus.py) pins two public inputs by revision and SHA-256.
The first run downloads about 14 MB into `.local/corpus/`. Later runs verify
the same cached bytes. The generated databases live in a temporary directory.

| Snapshot | Tables | Stored rows | SQL queries | Raw scans |
| --- | ---: | ---: | ---: | ---: |
| Chinook | 11 | 15,607 | 77 | 11 |
| OurAirports | 1 | 86,582 | 7 | 1 |
| Edge cases | 1 | 4 | 7 | 1 |
| Total | 13 | 102,197 | 91 | 13 |

The checked build matched SQLite 3.53.1 on all rows and queries, plus three
schema inspections. File digests and modification times were unchanged.
Stored rows count each table once, even though both raw and SQL scans visit it.

With `RATTLESQL_BIN=bazel-bin/rattlesql make bindings-corpus`, the same 91
queries also run through the [Python and C adapters](../bindings/README.md).
Streaming callbacks and buffered cursors each read both the path and the
in-memory image. All four combinations matched SQLite 3.53.1 on column
names, field types and values. The runner checks names against the SQLite cursor
even for empty results. Physical scans still run only through the CLI.

`RATTLESQL_BIN=bazel-bin/rattlesql make bindings-node-corpus` repeats the
comparison with the [local Node.js package](../bindings/node/README.md).
On Node 22.14 and 24.22 all 91 queries matched SQLite 3.53.1 on names,
types and values for both files and images. Node compares the buffered
result with the streaming callbacks, including empty results and duplicate
values. The test tags integers, reals
and BLOBs before sending them over JSON so a conversion to an imprecise
number cannot pass unnoticed. It reruns each query with a callback that
stops at the first row. Empty results must finish without a callback.

### Index inspection on main

Both v0.1.0 and v0.2.0 support `--tables`. Version 0.2.0 adds `--index`.
Use [the release comparison](release.md#compatibility-with-main) to run both
CLIs and the two installed drivers on the same snapshots. On the same
inputs the checked reader matched all 41,960 entries across Chinook's 12
indexes and all 86,582 entries in the OurAirports identifier index. The
runner obtains stored column order from SQLite's `PRAGMA index_xinfo`,
including the rowid suffix. It forces a scan of each named index and
compares every field in index order. The 128,542 index entries are counted
separately from the table rows and SQL comparisons above.

## What's in each database?

* [Chinook](https://github.com/lerocha/chinook-database/tree/7f67772503d71ba90f19283c38e93923addb43fa)
  is a sample music shop by Luis Rocha, [MIT](https://github.com/lerocha/chinook-database/blob/7f67772503d71ba90f19283c38e93923addb43fa/LICENSE.md).
  Read the original SQLite file directly. It has foreign keys, bracketed
  names, table-level primary keys and a playlist table with a composite key.
* [OurAirports](https://github.com/davidmegginson/ourairports-data/tree/d1f7235c9ac8b4356cc8626fd2d70604a241a25a)
  publishes airport data in the [public domain](https://github.com/davidmegginson/ourairports-data/blob/d1f7235c9ac8b4356cc8626fd2d70604a241a25a/LICENSE).
  SQLite imports the pinned CSV in source order on 4 KiB pages. The id is an
  INTEGER PRIMARY KEY. Coordinates use REAL, elevation uses INTEGER and
  remaining columns use TEXT. Empty cells become NULL. We add an index on ident.
* A local four-row table on 512-byte pages covers both signed 64-bit limits,
  NULLs, integral and fractional REALs, embedded NUL and newline characters,
  Unicode, empty values and an 8 KiB BLOB spanning multiple overflow pages.

## What does a match mean?

SQLite finishes all writes and closes the writer. For each table the runner
compares a full ordered SELECT, a count, a descending limited projection,
a key hit, a miss, an inclusive limited range and a range count. It checks every
JSON field's value and type, including the difference between 7 and 7.0.
It also compares schema records and raw scans in rowid order. The raw oracle
substitutes NULL for physical rowid aliases and allows a packed integer for
an integral REAL. SQL exposes its logical value, so these comparisons cannot
establish the exact serial type of every field.

Try the source database after `make corpus`.

```sh
db=.local/corpus/Chinook_Sqlite.sqlite
.local/rattlesql "$db" 'SELECT count(*) FROM Track'
.local/rattlesql "$db" 'SELECT TrackId, Name FROM Track WHERE TrackId BETWEEN 1 AND 3 ORDER BY TrackId'
.local/rattlesql "$db" 'SELECT Title FROM Album ORDER BY AlbumId DESC LIMIT 2'
```

These tests exercise the specific schemas and operations above. They do not
establish compatibility with all files, validate a live database, execute
foreign-key checks or test the use of indexes for query planning.
