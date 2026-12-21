# ![RattleSQL](.github/rattlesql.png)

**Rebuilding SQLite in [Rattle](https://github.com/anthropics/rattle), Anthropic’s language for formal verification.**

Our goal is an embedded database that reads, writes and recovers SQLite files,
with machine-checked storage guarantees and drivers for popular languages.

**v0.2.0 reads SQLite snapshots.** It walks the B-trees itself and runs a subset of
`SELECT` without calling SQLite. Join tables, group rows and calculate running totals
from the CLI or the experimental SDK.

The CLI, Python and Node.js matched SQLite on all 36 [queries](https://rattlesql.dev/coverage.html)
across a music catalogue, an issue tracker and an airport directory.
On `main`, RattleSQL matches SQLite on **227 parameterized queries**. Turso 0.8.4 matches 225.
[Try](https://rattlesql.dev/coverage.html#parentheses) removing two parentheses to turn one song into 207, or
[compare](https://rattlesql.dev/coverage.html#count-pages) the two queries that return different rows.
The CLI matches 358 of 358 reads in the first [SQL sample](docs/dialect.md) and 422 of 568 in the second.

## Try it

[Download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.0) for Linux x86-64 with AVX2.
Choose the standalone CLI or the [SDK preview](bindings/README.md#offline-preview).
The preview includes the CLI, a sample database and examples for C, Python and Node.js.
The drivers require glibc 2.34 or newer.

Download the preview and its checksum into the same directory, then run

```sh
name=rattlesql-sdk-preview-linux-x86_64
sha256sum -c "$name.tar.gz.sha256"
tar -xzf "$name.tar.gz"
cd "$name"
./rattlesql moons.db 'SELECT * FROM moons WHERE id = 128'
# [128,"Titan","Saturn"]
```

Use a trusted, closed UTF-8 [snapshot](docs/cli.md#make-a-snapshot) in rollback journal mode.
The reader doesn’t lock files, replay a WAL or recover a database.

[Try](https://rattlesql.dev/#demo) the raw scan in your browser. Why is Titan’s ID
`null` in the stored record?

A separate experimental [writer](writer/README.md#create-a-table-and-insert-rows)
builds a new SQLite file from a script. Insert, update and delete rows
by primary key. The [indexed example](writer/README.md#create-a-unique-index)
shows when a duplicate makes the script fail. The writer takes no filename.

## Kill the writer

Titan sends 40 credits to Europa. Together they have 100.

* Kill RattleSQL after the debit. The file alone shows **60** credits.
* Kill SQLite after both writes, then kill RattleSQL halfway through
  rollback. The file alone shows **140**.

Both copies pass `integrity_check`. Reopen the originals with their
journals and either engine restores **100**.

[Try](https://rattlesql.dev/#crash) one crash or [two](https://rattlesql.dev/?cut=rollback#crash).
Run [`make crash-demo`](docs/transactions.md) or `make reverse-demo` locally
to kill real processes on disposable files. Save the files with
[`make crash-replay`](docs/transactions.md#replay-offline) and reopen them with your own SQLite.

Kill a write between the table and its index. A scan says Titan owns rank 50.
The index says Io. Run [`make crash-sql`](docs/transactions.md#one-query-two-answers)
to see which answer survives.

In a [longer test](docs/transactions.md#100-seeds) of the experimental
writer, SQLite and RattleSQL recovered identical files after all
51,200 interrupted batches.

Change `≤` to `<` in the WAL reader and a deleted row comes back.
[Try](https://rattlesql.dev/wal.html) the last byte of the commit
or run [`make wal-counterexample`](docs/wal.md#the-row-that-came-back).

What if the writer forgets one page? SQLite restores the row and its index
entry, but **4,092 bytes** of a flight log come back as zeros.
[Try](https://rattlesql.dev/flight.html) both writers or run
[`make crash-counterexample`](docs/transactions.md#the-missing-page).

## A one-bit error

SQLite can use nine bytes to store a rowid. If a decoder drops the high
bit of the ninth byte, it reads −1 as −129. A query for a missing key
can then return a real row.

[Try](https://rattlesql.dev/#proof) the broken decoder or run `make counterexample`.
Rattle checks the decoder’s [proof](docs/varint.md) for every input and
starting offset. It covers the decoded value, cursor and truncated inputs.

## Page reads

On an 8,192-row table, a full scan read all 224 pages. A lookup by rowid
read three, including the schema. Run [`make trace`](docs/measurements.md) to see which pages.

![The scan reads all 224 pages. The lookup reads only pages 1, 2 and 116.](.github/page-map.svg)

[Try](https://rattlesql.dev/coverage.html#credits) looking up three songs, their albums
and their artists. Three songs on one AC/DC album take five records.
Pick three different artists and the reader decodes nine.

How many of the last three songs run at least four minutes? [Try](https://rattlesql.dev/coverage.html#filter)
four queries at track 12. `SUM` adds 1 + 0 + 1. `COUNT` includes the zero and gives three.
All four read [the same four pages](docs/dialect.md#counting-long-songs).
[Try](https://rattlesql.dev/coverage.html#albums) the same cutoff by album. Why does the previous album lose a song?

On `main`, Chinook’s first album misses a 40-minute cutoff by **415 milliseconds**.
[Try](https://rattlesql.dev/coverage.html#duration) switching from whole minutes to milliseconds to see which albums fit.

Sort album 85 by composer. The same three tracks take **4 page visits** with the album index and **58** on a full scan.
[Try](https://rattlesql.dev/coverage.html#missing-credits) both plans.

[Track records](https://rattlesql.dev/coverage.html#records) · [Playlists](https://rattlesql.dev/coverage.html#playlist-cuts) · [Spellings](https://rattlesql.dev/coverage.html#spelling) · [Song jumps](https://rattlesql.dev/coverage.html#neighbors) · [Ties](https://rattlesql.dev/coverage.html#ties) · [Sorting](https://rattlesql.dev/coverage.html#limit) · [Indexes](docs/indexes.md) · [BLOBs](https://rattlesql.dev/#reads)

On `main`, the CLI summed [a million IDs](docs/measurements.md#a-million-rows-one-summary) in one scan.
Median peak memory was 1,836 KiB across three Linux runs.

## Embed the reader

Query files or in-memory snapshots from [C and C++](bindings/README.md#c-and-c-kit),
[Python](bindings/README.md#python-cursors) or [Node.js](bindings/node/README.md).
The [examples](examples/preview.md) run offline on Linux with AVX2 and glibc 2.34+.
Driver APIs and binary compatibility may change.

On `main`, bind a [JSON list](docs/cli.md#rows-from-json) of track IDs to one parameter.
Repeat `[54,2,54,9999]` 1,024 times and the reader returns all 4,096 positions
in [three data page visits](docs/dialect.md#a-batch-of-track-ids).

In Chinook, 11 of 275 artists have a self-titled album.
[Try](https://rattlesql.dev/coverage.html#self-titled) moving one condition from
`ON` to `WHERE` to see which artists disappear. The [walkthrough](docs/music.md)
runs four catalogue screens in Python and TypeScript and measures each query.

[CLI](docs/cli.md) · [Roadmap](PLAN.md) · [Contributing](CONTRIBUTING.md) · [Turso](third_party/turso/README.md) · [MIT](LICENSE)
