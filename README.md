# ![RattleSQL](.github/rattlesql.png)

**Rebuilding SQLite in [Rattle](https://github.com/anthropics/rattle), a programming language from Anthropic.**

**v0.2.0 is read-only.** The CLI and experimental C, Python and Node.js drivers
run a subset of `SELECT` without calling SQLite.

Our goal is an embedded database with proofs for reads, writes and crash recovery.

## Can one bit invent a row?

A file contains only Titan, ID `-1`. Drop one bit and
`WHERE id = -129` returns Titan. [Try](https://rattlesql.dev/#proof) it.

SQLite packs row IDs into one to nine bytes. Rattle [checks](docs/varint.md)
our proof that the decoder gets the value and length right for every encoding.

## Query the sample database

[Try](https://rattlesql.dev/#demo) the demo or
[download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.0) the SDK preview
for Linux x86-64 (AVX2, glibc 2.34+). [Setup](examples/preview.md)

```sh
./rattlesql moons.db \
  'SELECT * FROM moons WHERE id=128'
# [128,"Titan","Saturn"]
```

Use a trusted, closed UTF-8 [snapshot](docs/cli.md#make-a-snapshot)
in rollback journal mode. The reader cannot lock files or replay a WAL.

## How close are we to SQLite?

<!-- reads -->
Unmatched queries on [24 fixed reads](docs/features.md) · **23 → 9 → 3**

![v0.1.0 1/24, v0.2.0 15/24, main 21/24, Turso 0.8.4 24/24, SQLite 24/24](.github/reads.svg)

Open on main · View, Recursive CTE, Date arithmetic
<!-- /reads -->

## Kill the writer

Titan sends Europa 40 credits. Kill the experimental writer after the debit
and the file passes `integrity_check` with **40 credits missing**.
Reopen it with its journal and SQLite restores all 100.

[Try](https://rattlesql.dev/#crash) another crash point on [disposable files](docs/transactions.md).

[Coverage](https://rattlesql.dev/coverage.html) · [Page reads](.github/page-map.svg) · [CLI](docs/cli.md) · [SDK](bindings/README.md) · [Roadmap](PLAN.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)
