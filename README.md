# ![RattleSQL](.github/rattlesql.png)

**Rebuilding SQLite from scratch in [Rattle](https://github.com/anthropics/rattle), Anthropic’s language for formal verification.**

The goal is an embedded database that reads, writes and recovers SQLite files,
with machine-checked storage guarantees and [drivers for popular languages](PLAN.md).

Today, RattleSQL is an experimental, read-only engine. Give it a database created
by SQLite. It finds the table in `sqlite_schema`, walks its B-tree and runs a
subset of `SELECT` without calling SQLite. It returns rows as JSON Lines.

We [compare results with SQLite](docs/measurements.md) and use [Rattle contracts](wire/src/lib.rt)
to prove specific properties of the file reader. [Break the decoder in your browser](https://rattlesql.dev/#proof).

## Try it

[**Download v0.1.0 for Linux x86-64 with AVX2**](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.1.0)
or [verify the archive](docs/release.md). The checked executable runs without
SQLite or Python. The [CLI guide](docs/cli.md) explains how to prepare a snapshot.

### Build the demo from source

On Linux x86-64 with AVX2, Bash, Make, curl, GNU coreutils, tar and Python 3.10+ with SQLite installed, run

```sh
git clone https://github.com/RattleSQL/RattleSQL.git
cd RattleSQL
make demo
```

The demo uses Python's SQLite module to write a temporary database, closes
the connection and runs the native reader. Watch what happens to Titan's ID.

```console
$ rattlesql observatory.db --scan moons
[1,null,"Io","Jupiter"]
[127,null,"Europa","Jupiter"]
[128,null,"Titan","Saturn"]
[72057594037927936,null,"Triton","Neptune"]

$ rattlesql observatory.db 'SELECT * FROM moons WHERE id = 128'
[128,"Titan","Saturn"]
```

Why the `null`? An `INTEGER PRIMARY KEY` aliases the rowid. SQLite stores that
key separately and leaves a NULL in the record. The raw scan shows both.
The query reads the table definition and puts the key back in the right column.

The first build downloads a [pinned community Rattle toolchain](tools/setup).
The fast build skips proofs. To use your own compiler or run the checker,
see [development](CONTRIBUTING.md).

## Try a real database

`make corpus` downloads a music store and an airport dataset. On these
**102,193 rows**, the checked reader matched SQLite for every table, from
individual tracks to international airport names and coordinates.
[See the datasets, checks and caveats](docs/corpus.md).

```sh
make corpus
.local/rattlesql .local/corpus/Chinook_Sqlite.sqlite 'SELECT count(*) FROM Track'
# [3503]
# On main, inspect the physical index entries too
.local/rattlesql .local/corpus/Chinook_Sqlite.sqlite --index IFK_TrackAlbumId > track-index.jsonl
```

## What does one lookup cost?

For a table of 8,192 rows in a 224-page database, the lookup found its row
on **page 116**. It read the file header, schema page 1, root page 2 and that leaf.

![The scan reads all 224 pages. The lookup reads only pages 1, 2 and 116.](.github/page-map.svg)

| Query on the same 4 KiB fixture | Rows returned | Table pages | File reads | Bytes read |
| --- | ---: | ---: | ---: | ---: |
| `SELECT id, name, price FROM sample` | 8,192 | 223 | 225 | 917,604 |
| Same query with `WHERE id = 0` | 1 | 2 | 4 | 12,388 |

`make trace` checks these reads with Linux `strace`. Byte counts include the
separate 100-byte header read and the schema. The OS can serve them from cache.
These figures measure I/O requested by RattleSQL on one fixture.

Across **all eight SQLite page sizes**, `make matrix` checked **65,536 scanned rows**,
**256 point lookups** and **128 range queries** against SQLite, including absent
keys and both extremes of signed 64-bit rowids.

On a separate **one-million-row** file, `make scale` checked six queries against
SQLite. A lookup visited 3 table pages. A descending range returned 1,000 rows
from 28 table pages. `count(*)` counted all one million leaf entries without
decoding a single record body. [Full results and methodology](docs/measurements.md).

### What if the table is never opened?

On main, a [covering index](docs/indexes.md) returned 124 matches from
**4 index pages**. A forced scan of the same 131,072 rows visited **2,987
table pages**. `make indexes` checks both paths against SQLite and verifies
which root the planner used.

### How much of a BLOB can a query skip?

On main, `SELECT title` next to a 4 MiB BLOB needed **8,292 bytes** from
the file. Reading a field *after* the BLOB needed **16,484 bytes**. Each
intermediate overflow page contributed just its four-byte link. The full
row took 4,206,692 bytes. These are file reads on one fixture, including
the header and schema. [Explore the trace](https://rattlesql.dev/#reads) or [reproduce the trace and peak memory measurements](docs/measurements.md#skipping-a-4-mib-blob).

## What the checker knows

**Can one bit invent a row?** SQLite writes a single moon with id `-1`.
Ask for id `-129`. A reader that drops the high bit of the ninth varint
byte returns Titan. The checked reader and SQLite return nothing.

| Bytes | Checked decoder | Rejected change |
| --- | --- | --- |
| `ff ff ff ff ff ff ff ff ff` | Rowid −1 | Rowid −129 |
| `81 00 2a` | Two integers, 128 and 42 | Two integers, 128 and 0 |

[Replay the failures](https://rattlesql.dev/#proof) or run both broken copies locally.

```sh
make counterexample  # Check the real build, reject two faults, replay them in isolation
make verify          # Run SQLite comparisons on the checked executable
make mutation        # Require rejection on six specific contracts
```

Rattle checks the [production decoder](wire/src/lib.rt) for **every input
slice and starting offset** against a [mathematical model](wire/specs/Lib.antt).
The contract covers termination, bounds, value, the next offset and truncated
inputs. A [separate theorem](wire/proofs/Lib.antt) proves bytes outside the
consumed interval cannot change a successful result.

[Read the proof walkthrough](docs/varint.md) for the exact scope and trust
assumptions. Other checked helpers cover page sizing, field assembly, search
midpoints, local placement and [overflow intervals](docs/measurements.md#overflow-arithmetic). Full SQL equivalence remains open.

## Bring a database

Use a **trusted, closed, UTF-8 snapshot in rollback journal mode**. The reader
doesn't acquire SQLite locks, replay journals or read a WAL. Work on a disposable
copy. It is experimental and unsuitable for production or hostile files.

```sh
.local/rattlesql data.db
.local/rattlesql data.db --tables
.local/rattlesql data.db --schema
.local/rattlesql data.db --scan events
.local/rattlesql data.db --stats 'SELECT name FROM events WHERE rowid = 42'
.local/rattlesql data.db 'SELECT * FROM events ORDER BY rowid DESC LIMIT 10'
```

The SQL subset supports simple rowid tables, projections, `count(*)`, rowid
equality and inclusive `BETWEEN` ranges, rowid ordering and nonnegative limits. On main, pass integer parameters
after the SQL, as in `rattlesql data.db 'SELECT name FROM events WHERE rowid = ?' 42`.
Main also supports [numeric filters, covering indexes and WITHOUT ROWID scans](docs/indexes.md).
Names can use UTF-8, double quotes, backticks or square brackets. Rows stream
to stdout, so check the exit status before using the output. See the
[CLI guide](docs/cli.md) for snapshot preparation, supported schemas and JSON types.
Use `--scan` to inspect stored records when the schema syntax exceeds the
[parser's subset](src/schema.rt). For example, the two bytes `CA FE` appear as `{"hex":"cafe"}`.

## Where this goes

The [roadmap](PLAN.md) goes from a read-only CLI through index traversal,
an embeddable API, a writer and crash recovery. A future driver should be able to commit a transaction in
RattleSQL and open the same file in SQLite. Python and JavaScript are the
first proposed bindings.

[Contributing](CONTRIBUTING.md) | [CI](https://github.com/RattleSQL/RattleSQL/actions/workflows/reader.yml) | [SQLite file format](https://sqlite.org/fileformat2.html) | [MIT license](LICENSE)

RattleSQL is an independent project. We reuse [Turso’s MIT-licensed
integer decoder, overflow helper, identifier rule and four test setups](third_party/turso/README.md).
Rattle compiles the Rust decoder unchanged and checks [the overflow helper](wire/src/turso.rt)
with its original function body.
