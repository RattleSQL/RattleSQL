# ![RattleSQL](.github/rattlesql.png)

**Our long-term goal is a drop-in replacement for SQLite.** Switch drivers,
keep your files and SQL, and get the same answers even after a crash.

**v0.2.1 is read-only.** RattleSQL runs a subset of `SELECT` without calling SQLite.
Use trusted, closed UTF-8 [snapshots](docs/cli.md#make-a-snapshot) in rollback mode.
No writes, locking or WAL replay.

## Try it

[Try the demo](https://rattlesql.dev/#demo) or unpack the
[v0.2.1 SDK preview](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.1)
on Linux x86-64 with AVX2. From its directory, run

```sh
./rattlesql moons.db \
  'SELECT * FROM moons
   WHERE id = 128'
# [128,"Titan","Saturn"]
```

Experimental [C, Python and Node.js drivers](examples/preview.md) require glibc 2.34+.

## Can one bit invent a row?

Another file holds only Titan, ID **−1**. Search for `id = -129`.

| Reader | ID it reads | Query result |
| --- | ---: | --- |
| Checked | −1 | No rows |
| Drops one bit | −129 | **Titan** |

A test checks one ID. [Rattle](https://github.com/anthropics/rattle), Anthropic’s programming language,
checks a proof that our decoder reads the right value and length for
**every valid encoding**. That’s formal verification. The compiler rejects the faulty code.

[Flip the bit](https://rattlesql.dev/#proof) · [Proof](docs/varint.md) · [Crash experiment](https://rattlesql.dev/#crash)

## SQLite compatibility

<!-- reads -->
Matches on [24 fixed reads](docs/features.md) · **1 → 15 → 24** through v0.2.1. [Explore the queries](https://rattlesql.dev/coverage.html#releases)

![v0.1.0 1/24, v0.2.0 15/24, v0.2.1 24/24, main 24/24, Turso 0.8.4 24/24, SQLite 24/24](.github/reads.svg)

One sample database. Reads only.
<!-- /reads -->

[Coverage](https://rattlesql.dev/coverage.html) · [Page reads](.github/page-map.svg) · [CLI](docs/cli.md) · [SDK](bindings/README.md) · [Roadmap](PLAN.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)
