# RattleSQL CLI

Use a **trusted, closed, standalone SQLite 3 file**. The reader opens it
read-only and performs no locking, checkpoint, repair or recovery. It cannot
tell whether another process has the file open. Avoid live and hostile files.
Keep the original separate and work with a disposable copy.

## Make a snapshot

Use SQLite's backup API to include committed WAL data. This example opens
`app.db` read-only and creates a fresh output file in the current directory.
It sets rollback mode only on that output. If opening the source fails, let
the application or SQLite recover it before trying again. Never delete sidecars
to bypass the reader's checks.

```sh
python3 - <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

with NamedTemporaryFile(dir=".", suffix=".db", delete=False) as f:
    snapshot = f.name
source = Path("app.db").resolve().as_uri() + "?mode=ro"
with closing(sqlite3.connect(source, uri=True)) as src, closing(sqlite3.connect(snapshot)) as dst:
    src.backup(dst)
    if dst.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
        raise RuntimeError("could not prepare a rollback-mode file")
    if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise RuntimeError("SQLite found a problem in the snapshot")
print(snapshot)
PY
```

Use the printed path in place of `snapshot.db`. Leave it untouched until
RattleSQL exits. Supported inputs use UTF-8, rollback journal mode and
power-of-two page sizes from 512 to 65,536 bytes. The header command can
inspect other encodings. The reader rejects visible `-wal` and `-journal`
sidecars and WAL-mode headers. These guards cannot establish consistency.
Open the snapshot by its original name. A symlink or a second hard link
can hide the journal from v0.1.0.

On main, the CLI and drivers check for sidecars at both the supplied name
and a symlink’s resolved target. They refuse a file with multiple hard
links because the journal could be beside a different name. Use a fresh
backup instead of removing links. Keep the directory and file names
unchanged during the read. Byte images have no path to check.

## Inspect and query

```sh
rattlesql --version
rattlesql snapshot.db
rattlesql snapshot.db --tables
rattlesql snapshot.db --schema
rattlesql snapshot.db --scan Track
rattlesql snapshot.db 'SELECT Name, TrackId FROM Track WHERE TrackId = 1'
rattlesql snapshot.db --stats 'SELECT * FROM Track ORDER BY rowid DESC LIMIT 3'
rattlesql snapshot.db 'SELECT count(*) FROM Track WHERE rowid BETWEEN 1 AND 100'
```

The first file command prints page size, page count, usable bytes per page
and the numeric encoding. The other file commands write UTF-8 JSON Lines.

| Command | One array per row in stdout |
| --- | --- |
| `--tables` | Table name and root page, in schema order. Includes internal tables. Listing is independent of query support. |
| `--schema` | Schema rowid, type, name, table name, root page and stored SQL |
| `--scan TABLE` | Rowid followed by stored fields, including the physical NULL for an INTEGER PRIMARY KEY alias |
| `--index NAME` (main) | Physical index fields or a WITHOUT ROWID record, with no synthetic rowid |
| `SELECT ...` | Logical values in projection order. A missing key returns no lines. A count of zero returns `[0]`. |

On main, try `rattlesql snapshot.db --index IFK_TrackAlbumId` on Chinook.
It returns [AlbumId, rowid] pairs. Index entries can live on interior pages
as well as leaves. An index on a rowid table stores its rowid last. A
WITHOUT ROWID table stores its primary key first and the other columns in
declaration order. An index on that table appends missing primary key fields.
This inspection mode follows physical order, including descending keys. It
does not reconstruct logical column order or apply affinities.

Pass the whole statement as a single argument. On main, use `?` for
a signed integer bound or LIMIT, then supply the corresponding values
as separate arguments in order. Missing or extra parameters are errors.
Negative LIMIT values are rejected. For example, on Chinook run

```sh
rattlesql snapshot.db 'SELECT Name FROM Track WHERE TrackId BETWEEN ? AND ? LIMIT ?' 1 20 5
```

The parser binds these integers directly without splicing text into SQL.
Named parameters, strings and general expressions are unsupported. Keywords and identifiers fold
ASCII case. Names allow double quotes, backticks and square brackets. Double
an embedded quote or backtick. UTF-8 identifiers are supported.

```text
SELECT ( * | count(*) | column [, column ...] ) FROM table [INDEXED BY name | NOT INDEXED]
  [WHERE key = n | WHERE key BETWEEN a AND b]
  [ORDER BY key [ASC | DESC]]
  [LIMIT nonnegative_integer] [;]
```

Ordering keys are `rowid`, `oid`, `_rowid_` or a column aliasing the rowid.
A declared name shadows the corresponding built-in. Use signed 64-bit
decimal integers. BETWEEN includes both bounds. ORDER BY controls traversal
direction. Specify it when order matters. LIMIT applies to output rows,
so `SELECT count(*) FROM t LIMIT 1` still counts the whole table.

The [schema parser](../src/schema.rt) recognizes a subset of rowid tables.
It handles common sized types, REAL affinity, inline and table primary keys,
simple UNIQUE, NOT NULL, COLLATE and foreign key declarations. Only exact
INTEGER primary keys alias the rowid. Inline `INTEGER PRIMARY KEY DESC`
is an exception. Composite primary keys use separate fields.

On main a WHERE key can also be a column declared exactly INTEGER or
without a declared type. The [covering index path](indexes.md) can also
order by that column with an optional rowid tie breaker. Use `INDEXED BY`
to require a particular eligible index.
A table scan decodes the predicate field even when it is omitted from the
output. Use `NOT INDEXED` after the table name to request a table scan for
these predicates. SQLite can store REAL, NULL, TEXT and BLOB values in an
ordinary INTEGER column. A bounded integer range includes fractional numbers
between its endpoints and excludes nonnumeric storage classes.

[WITHOUT ROWID tables](indexes.md#without-rowid-is-a-different-layout) support
scans, projections, counts, numeric filters and ordering by the leading
primary key on main. There is no hidden rowid. Secondary seeks and explicit
collation overrides in primary-key terms are unsupported on these tables.

On main, the reader skips stored column and table `CHECK` expressions
when reading a schema. It never evaluates those constraints.

Unsupported SQL cases include views as query sources, generated
columns, DEFAULT clauses, query expressions, joins, general filters and
general sorting. Use `--scan` for physical inspection of a rowid table whose
DDL is unsupported. Neither scans nor queries constitute an integrity check.

## Consume results safely

* NULL maps to JSON null. Signed integers are exact decimal tokens. Use a
  lossless parser for values beyond JavaScript's safe integer range.
* A finite REAL has a decimal point or exponent. Infinite values use
  `{"real":"Infinity"}` or `{"real":"-Infinity"}`. Text uses JSON escapes.
  BLOBs use lowercase hexadecimal, for example `{"hex":"00ff"}`.
* Diagnostics go to stderr. `--stats` adds one line per tree with its root,
  distinct pages visited and records decoded. Counts can skip record bodies.
  On main, visiting a four-byte overflow link counts as one page. Projections
  need not read the rest of that page or any unneeded suffix of a chain.
* Exit 0 means the command succeeded. A normal CLI error exits 1. Treat
  **any nonzero status as failure and discard all output**. A later page or
  an output device can fail after complete rows have already been written.

For low-level debugging, `rattlesql --varint HEX [OFFSET]` prints one object
with an unsigned value and the next byte offset. Truncation is a valid probe
result with `null` and a failure cursor. See [the decoder proof](varint.md).
