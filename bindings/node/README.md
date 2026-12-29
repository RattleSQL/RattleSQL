# Query a SQLite snapshot from Node.js

The experimental package reads trusted, closed UTF-8 snapshots in rollback
journal mode. It uses the Rattle reader in process. It cannot write, recover
a journal, read a WAL or lock a live database. Keep paths stable.
Files with multiple hard links are refused.

On Linux x86-64 with glibc 2.34+, AVX2 and Node.js 22+, run `npm install rattlesql`.
The [npm package](https://www.npmjs.com/package/rattlesql) includes the native reader and
TypeScript declarations. Try the [self-contained example](npm.md).

## Build from source

To test the development version on the same platform, run `make bindings-node`
in the RattleSQL checkout. Use Node 22+ with npm, Python 3.10+ and a C
compiler. The build downloads pinned Node headers once. It installs and
tests a private package in a temporary directory before staging it locally.

In a separate application directory, install the resulting archive.

```sh
npm install --offline --ignore-scripts /path/to/RattleSQL/.local/node/rattlesql-0.0.0-dev.2.tgz
```

For example, use the Chinook database from `make corpus`.

```js
const { query } = require('rattlesql');
const result = query('Chinook_Sqlite.sqlite',
  'SELECT TrackId, Name FROM Track WHERE TrackId=?', [1n]);

console.log(result.columns); // [ 'TrackId', 'Name' ]
console.log(result.rows);    // [ [ 1n, 'For Those About To Rock (We Salute You)' ] ]
```

Rows are arrays so duplicate column names survive. Every SQLite INTEGER
becomes a JavaScript `bigint`. REALs are numbers, BLOBs are copied to
Buffers and text preserves embedded NULs.

On main, `query(path, "PRAGMA table_xinfo(notes)")` returns
[column metadata](../../docs/cli.md#inspect-table-columns). A missing table
still returns the field names in `columns`.

On main, [numbered parameters](../../docs/cli.md#numbered-parameters) can reuse a value.
For example, `SELECT ?2,?1,?2` with `[3n, 'hello']` gives one row, `['hello', 3n, 'hello']`.

Bind signed 64-bit bigints or safe integers for integer predicates and LIMIT.
For equality, inequality and IN lists you can also pass a string, a Uint8Array (including Buffer)
or `null`. Text and BLOBs compare byte for byte within their storage class
on TEXT, BLOB or untyped columns with BINARY collation. An ascending
index can supply the key and rowid or locate other columns in the table. `= ?` with `null`
matches no rows. On main, [`IS ?`](../../docs/cli.md#binding-null) with `null` selects the missing values.
In [SELECT](../../docs/cli.md#sorting-by-a-match) the flag is `1n` or `0n`.
REAL parameters and implicit type conversions are unsupported.

```js
const artist = query('Chinook_Sqlite.sqlite',
  'SELECT ArtistId FROM Artist WHERE Name=?', ['AC/DC']);
console.log(artist.rows); // [ [ 1n ] ]
```

`queryImage(bytes, sql, params)` takes a complete snapshot as a Uint8Array
or Buffer. Both snapshots and BLOB parameters accept `Uint8Array` slices from
other JavaScript contexts such as `node:vm`. Only the bytes in the slice
are read. Only use bytes known to be consistent. No sidecar is visible
to the image API. The native bridge copies inputs to keep them valid
even if a callback detaches the original buffer. The reader takes its own
copy of an image. Use a path for large files.

`query` and `queryImage` return the complete result after a successful scan.
The reader groups up to 128 rows per handoff to Node. One batch holds at
most 1,024 fields and 32 KiB of text and BLOBs. A larger row travels alone.
The final result still has to fit in memory. Run `make bindings-bench` to
compare collecting rows individually with batched delivery.

## Read one row at a time

```js
const { visit } = require('rattlesql');
const complete = visit('Chinook_Sqlite.sqlite',
  'SELECT TrackId, Name FROM Track ORDER BY TrackId',
  row => { console.log(row); return false; });
console.log(complete); // false
```

`visit` and `visitImage` take a row callback, then optional parameters and
an optional column callback. The column callback runs before the first
row, even on an empty result. Returning `false` from either callback
cancels execution. Throwing propagates the same exception. A later error
can follow earlier rows.

For a long scan, pass a progress handler as the last argument. This
count stops before the 65th data page, even if it has yet to emit a row.

```js
const done = visit('Chinook_Sqlite.sqlite',
  'SELECT count(*) FROM Track', console.log, [], undefined,
  { every: 8, onProgress: pages => pages < 64 });
```

The handler runs before the next visit after each multiple of `every`.
This counts overflow links and excludes the schema. There is no final
notification. Returning `false` cancels execution.

Engine errors carry a string `code`. Check `RSQL_OPEN` for snapshot errors,
`RSQL_SQL` for statement errors, `RSQL_BIND` for parameters and `RSQL_READ`
for failures during execution. Local argument checks can throw a TypeError
or RangeError before execution.

Calls are synchronous and block the event loop. Each query starts a
reader thread. For streaming calls it waits while Node copies each row
and runs the callback. This avoids entering V8 on Rattle’s callback stack.
Use synchronous callbacks only.

Run `make preview-upgrade` to test the [published SDK](../README.md#upgrading-the-preview)
against the current library. The test installs both drivers offline, substitutes
the other engine in a new process and checks 16 Chinook queries, 65,537
events and eight text ranges. Tied titles exercise both signed 64-bit
limits as `bigint` through buffered and streaming reads. The same process
also checks [eight notes migration stages](../README.md#can-a-missing-journal-turn-null-into-text).
It replays saved images after adding and dropping a column. Only closed
snapshots are safe to pass to `queryImage`.

For a [local upgrade](../README.md#local-upgrades), use the integer-only
package built at 585941e. The test loads its compiled bridge with the new
library, checks rows and cancellation on paths and images, then installs
the new package. Loading the new package with the old engine must fail
at import with `ERR_DLOPEN_FAILED`.

## Checks

The local installation test passed on Node 22.14 and 24.22. It checks the
same SQLite fixture as Python and C, both signed integer limits, empty
values, overflow, cancellation and callback failures. It checks 2,016 parameter and schema
cases against SQLite 3.46 or later, 934 rejected queries and 129 data errors before comparing
all 12 transfer crash outcomes after independent SQLite and RattleSQL
recovery. The [queue test](../../docs/transactions.md#tied-priorities) also
checks a page of tied jobs across a split, including the entry in the index root.
A descending index adds membership and grouped counts across a split and a merge,
including [22 recovery stops and six partial writes](../../docs/transactions.md#interrupted-queue-recovery).
Set `RATTLESQL_TSC` to the absolute path of `tsc` for the strict
TypeScript consumer test. The declarations were checked with TypeScript 5.9.3.
Four worker threads also read one closed snapshot for 16 rounds. The test
synchronizes their callbacks, cancels one scan, throws in another and
checks the remaining results and open handles.

Run `make bindings-node-corpus` to compare the installed package against
SQLite on all 91 queries over Chinook, OurAirports and the edge cases.
This command also tests stopping at the first row on both sources.

After upgrading a local archive, restart the process to load the new
native module. The previous integer-only package also passed read tests
with this version of the shared library. If the loader picks up the
older integer-only engine, `require('rattlesql')` throws
`ERR_DLOPEN_FAILED` before a query runs. Check `LD_LIBRARY_PATH` for
another copy of `librattlesql.so`.

The C adapter and Node module are unproved. The API may change.
