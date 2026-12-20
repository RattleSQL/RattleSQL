# ![RattleSQL](.github/rattlesql.png)

RattleSQL reads SQLite files and runs a subset of `SELECT` without linking
to SQLite. It's written in [Rattle](https://github.com/anthropics/rattle),
a language for proving properties of programs.

[Download v0.1.0 for Linux x86-64 with AVX2](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.1.0)
· [CLI reference](docs/cli.md) · [C and Python preview](bindings/README.md)

**Experimental and read-only.** Use a trusted, closed [UTF-8 snapshot](docs/cli.md#make-a-snapshot)
in rollback journal mode. RattleSQL doesn't lock files, read a WAL or recover a database.

## Try it

On [Linux with the build prerequisites](CONTRIBUTING.md#development-loop), run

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

Use `--tables` to list tables and `--scan moons` to inspect the stored
records. [See why Titan's id appears as null on disk](https://rattlesql.dev/#demo).

## A one-bit error

SQLite can use nine bytes to store a rowid. If a decoder drops the high
bit of the ninth byte, it reads −1 as −129. A query for a missing key
can then return a real row.

[Try the broken decoder](https://rattlesql.dev/#proof) or run `make counterexample`.
Rattle checks the [decoder's value, cursor and truncation behavior](docs/varint.md)
for every input and starting offset. We check SQL behavior separately
by [comparing results with SQLite](docs/corpus.md).

## Page reads

On an 8,192-row table, a full scan read all 224 pages. A lookup by rowid
read three, including the schema. [Reproduce the trace](docs/measurements.md).

![The scan reads all 224 pages. The lookup reads only pages 1, 2 and 116.](.github/page-map.svg)

The development branch also supports [covering indexes](docs/indexes.md),
`WITHOUT ROWID` scans and [skipping large BLOBs](https://rattlesql.dev/#reads).
The [roadmap](PLAN.md) includes writes, crash recovery and language drivers.

[Contributing](CONTRIBUTING.md) · [Turso credits](third_party/turso/README.md) · [MIT license](LICENSE)
