# ![RattleSQL](.github/rattlesql.png)

**Rebuilding SQLite in [Rattle](https://github.com/anthropics/rattle), Anthropic’s language for formal verification.**

Our goal is an embedded database that reads, writes and recovers SQLite files,
with machine-checked storage guarantees and drivers for popular languages.

Today, RattleSQL is an experimental, read-only engine. It walks SQLite’s
B-trees and runs a subset of `SELECT` without calling SQLite. Across 13 tables
and 102,197 rows, it matched SQLite on all 91 [test queries](docs/corpus.md).

## Try it

[Download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.1.0) v0.1.0 for Linux x86-64 with AVX2.
Use a trusted, closed UTF-8 [snapshot](docs/cli.md#make-a-snapshot) in rollback journal mode.
RattleSQL doesn’t lock files, read a WAL or recover a database.

To build the demo on Linux, check the [prerequisites](CONTRIBUTING.md#development-loop) and run

```sh
git clone https://github.com/RattleSQL/RattleSQL.git
cd RattleSQL
make demo
```

SQLite creates a temporary database and closes it. RattleSQL opens the
file and prints one JSON array per row.

```console
$ rattlesql observatory.db 'SELECT * FROM moons WHERE id = 128'
[128,"Titan","Saturn"]
```

[Try](https://rattlesql.dev/#demo) the raw scan in your browser. Why is Titan’s ID
`null` in the stored record?

## Kill the writer

An experimental writer moves 40 credits from Titan to Europa. Kill it
after the debit and the database alone shows 60 credits. It even passes
`integrity_check`. Reopen it with the rollback journal and SQLite restores
all 100.

[Try](https://rattlesql.dev/#crash) the replay or run [`make crash-demo`](docs/transactions.md)
to kill a real process at 12 points. The experiment uses temporary files.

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

The development branch also supports [covering indexes](docs/indexes.md),
`WITHOUT ROWID` scans and skipping large [BLOBs](https://rattlesql.dev/#reads).
You can try the experimental [bindings](bindings/README.md) in C and Python.

[CLI](docs/cli.md) · [Roadmap](PLAN.md) · [Contributing](CONTRIBUTING.md) · [Turso](third_party/turso/README.md) · [MIT](LICENSE)
