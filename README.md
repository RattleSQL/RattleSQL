# ![RattleSQL](.github/rattlesql.png)

**Rebuilding SQLite in [Rattle](https://github.com/anthropics/rattle), a programming language from Anthropic.**

**v0.2.0 is read-only.** The CLI and experimental C, Python and Node.js drivers
run a subset of `SELECT` on SQLite files without calling SQLite.

Our goal is an embedded database with proofs for reads, writes and crash recovery.

## Can one bit invent a row?

A test file contains only Titan, ID `-1`. Drop one bit and
`WHERE id = -129` returns Titan. [Try](https://rattlesql.dev/#proof) it.

SQLite packs row IDs into one to nine bytes. Rattle [checks](docs/varint.md)
our proof that the decoder gets the value and length right for every encoding.
Rattle rejects the broken decoder.

## Query the sample database

[Try](https://rattlesql.dev/#demo) the browser demo or
[download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.0) the SDK preview
for Linux x86-64 (AVX2, glibc 2.34+). [Setup](examples/preview.md)

```sh
./rattlesql moons.db \
  'SELECT * FROM moons WHERE id=128'
# [128,"Titan","Saturn"]
```

Use a trusted, closed UTF-8 [snapshot](docs/cli.md#make-a-snapshot)
in rollback journal mode. The reader cannot lock files or replay a WAL.

## Three pages out of 224

A [rowid lookup](docs/measurements.md#checking-the-counters-against-linux)
among 8,192 rows reads the schema, root and one leaf.

![Full scan reads 224 pages. Rowid lookup reads pages 1, 2 and 116.](.github/page-map.svg)

## Kill the writer

Titan sends Europa 40 credits. Kill the experimental writer after the debit
and the database alone passes `integrity_check` with **40 credits missing**.
Reopen it with its journal and SQLite restores all 100.

[Try](https://rattlesql.dev/#crash) a different crash point.
The [experiment](docs/transactions.md) uses disposable files.

[SQL coverage](https://rattlesql.dev/coverage.html) · [CLI](docs/cli.md) · [SDK](bindings/README.md) · [Roadmap](PLAN.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)
