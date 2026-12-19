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

Across **all eight SQLite page sizes**, `make matrix` checked **65,536 scanned rows**
and **256 point lookups** against SQLite, including absent keys and both extremes
of signed 64-bit rowids. [Full results and methodology](docs/measurements.md).

## What the checker knows

The [wire library](wire/src/lib.rt) has **seven total functions**. Their contracts
cover big-endian field assembly, SQLite's 65,536-byte page sentinel, the
first-page offset, the special ninth varint byte, the binary search midpoint
and how much of a record stays on a table leaf.

```sh
make verify      # Build with proof checking, then test that exact executable
make mutation    # Change 65536 to 65535 in a temporary copy and require a rejection
```

The checker reports a counterexample for the mutated function at `raw = 1`.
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
equality, rowid ordering and nonnegative limits. Names are unquoted ASCII.
Use `--scan` to inspect stored records when the schema syntax exceeds the
[parser's subset](src/sql.rt). For example, the two bytes `CA FE` appear as `{"hex":"cafe"}`.

## Where this goes

1. **Read real files.** Follow table and overflow pages, decode all five storage
   classes and compare results with SQLite. This is the current milestone.
2. **Read less.** Stop at a limit, seek to ranges and bound the memory needed for a scan.
3. **Prove larger pieces.** Connect individual byte contracts to a complete
   varint decoder, then to record and page bounds.
4. **Broaden compatibility.** Add index B-trees and `WITHOUT ROWID` with
   differential tests before expanding the query language.

[Contributing](CONTRIBUTING.md) | [CI](https://github.com/RattleSQL/RattleSQL/actions/workflows/reader.yml) | [SQLite file format](https://sqlite.org/fileformat2.html) | [MIT license](LICENSE)

RattleSQL is an independent project. [Turso](https://github.com/tursodatabase/turso)
is a useful Rust reference for SQLite compatibility. The reader here is implemented in Rattle.
