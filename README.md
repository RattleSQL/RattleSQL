# ![RattleSQL](.github/rattlesql.png)

**Rebuilding SQLite from scratch in [Rattle](https://github.com/anthropics/rattle), Anthropic’s language for formal verification.**

The goal is an embedded SQL database with machine-checked correctness guarantees.

Today, RattleSQL is an experimental, read-only engine. Give it a database created
by SQLite. It finds the table in `sqlite_schema`, walks its B-tree and runs a
subset of `SELECT` without calling SQLite. It returns rows as JSON Lines.

We [compare results with SQLite](docs/measurements.md) and use [Rattle contracts](wire/src/lib.rt)
to prove specific properties of the file reader. [See what the checker knows](#what-the-checker-knows).

## Try it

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

## What the checker knows

The [wire library](wire/src/lib.rt) has **eight total functions**. Their contracts
cover big-endian field assembly, SQLite's 65,536-byte page sentinel, the
first-page offset, varint arithmetic including byte nine, the binary search midpoint
and how much of a record stays on a table leaf.

```sh
make verify      # Build with proof checking, then test that exact executable
make mutation    # Require the checker to reject two deliberately broken copies
```

Changing 65,536 to 65,535 fails at `raw = 1`. Masking the high bit of the
ninth varint byte fails when that byte is `0x80`.
The proofs apply to the stated contracts under [Rattle's trust assumptions](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md).
SQL semantics, complete B-tree traversal and equivalence with SQLite remain open problems.

## Bring a database

Use a **trusted, closed, UTF-8 snapshot in rollback journal mode**. The reader
doesn't acquire SQLite locks, replay journals or read a WAL. Work on a disposable
copy. It is experimental and unsuitable for production or hostile files.

```sh
.local/rattlesql data.db
.local/rattlesql data.db --schema
.local/rattlesql data.db --scan events
.local/rattlesql data.db --stats 'SELECT name FROM events WHERE rowid = 42'
.local/rattlesql data.db 'SELECT * FROM events ORDER BY rowid DESC LIMIT 10'
```

The SQL subset supports simple rowid tables, projections, `count(*)`, rowid
equality and inclusive `BETWEEN` ranges, rowid ordering and nonnegative limits.
Names are unquoted ASCII. Rows stream to stdout, so check the exit status
before using the output.
Use `--scan` to inspect stored records when the schema syntax exceeds the
[parser's subset](src/sql.rt). For example, the two bytes `CA FE` appear as `{"hex":"cafe"}`.

## Where this goes

1. **Read real files.** Follow table and overflow pages, decode all five storage
   classes and compare results with SQLite. This is the current milestone.
2. **Read less.** Range seeks and early limits work today. Next, skip overflow
   reads for unselected columns and measure the savings on wide records.
3. **Prove larger pieces.** Connect individual byte contracts to a complete
   varint decoder, then to record and page bounds.
4. **Broaden compatibility.** Add index B-trees and `WITHOUT ROWID` with
   differential tests before expanding the query language.

[Contributing](CONTRIBUTING.md) | [CI](https://github.com/RattleSQL/RattleSQL/actions/workflows/reader.yml) | [SQLite file format](https://sqlite.org/fileformat2.html) | [MIT license](LICENSE)

RattleSQL is an independent project. We reuse [Turso’s MIT-licensed
integer decoder and three overflow test setups](third_party/turso/README.md).
Rattle compiles the Rust decoder unchanged.
