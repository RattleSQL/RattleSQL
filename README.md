# ![RattleSQL](.github/rattlesql.png)

**Rebuilding SQLite in [Rattle](https://github.com/anthropics/rattle), Anthropic’s language for formal verification.**

Our goal is an embedded database that reads, writes and recovers SQLite files,
with machine-checked proofs for the storage code.

**v0.2.0 is read-only.** RattleSQL runs a subset of `SELECT` on SQLite snapshots
without calling SQLite. Use the CLI or experimental C, Python and Node.js drivers.

## Find Titan

[Try](https://rattlesql.dev/#demo) the browser demo or
[download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.0) the SDK preview
for Linux x86-64 (AVX2, glibc 2.34+). Run the included [example](examples/preview.md).

```sh
./rattlesql moons.db \
  'SELECT * FROM moons WHERE id=128'
# [128,"Titan","Saturn"]
```

Use a trusted, closed UTF-8 [snapshot](docs/cli.md#make-a-snapshot)
in rollback journal mode. The reader cannot lock files or replay a WAL.

## Three pages out of 224

On an [8,192-row table](docs/measurements.md#checking-the-counters-against-linux),
a rowid lookup reads the schema, the root and one leaf.

![Full scan reads 224 pages. Rowid lookup reads pages 1, 2 and 116.](.github/page-map.svg)

## Can one bit invent a row?

Drop one bit from a nine-byte rowid and `-1` becomes `-129`.
A query for a missing key returns Titan.
[Try](https://rattlesql.dev/#proof) the broken decoder. Rattle [checks](docs/varint.md)
both the decoded value and where the next field starts.

## Kill the writer

Titan sends Europa 40 credits. Kill the experimental writer after the debit
and the database alone passes `integrity_check` with **40 credits missing**.
Reopen it with its journal and SQLite restores all 100.

[Try](https://rattlesql.dev/#crash) a different crash point.
The [experiment](docs/transactions.md) uses disposable files.

[SQL coverage](https://rattlesql.dev/coverage.html) · [CLI](docs/cli.md) · [SDK](bindings/README.md) · [Roadmap](PLAN.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)
