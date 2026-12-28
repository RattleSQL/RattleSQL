# ![RattleSQL](.github/rattlesql.png)

**Our goal is a drop-in replacement for SQLite.** Keep your files and SQL.
Change drivers. Get the same answers, even after a crash.

**Read-only today.** RattleSQL runs a subset of `SELECT` without calling SQLite.
Use trusted, closed UTF-8 [snapshots](docs/cli.md#make-a-snapshot) in rollback mode.
No writes, locking or WAL replay.

## Try it

[Try the demo](https://rattlesql.dev/#demo) or unpack the
[SDK preview](https://github.com/RattleSQL/RattleSQL/releases/latest)
on Linux x86-64 with AVX2. Experimental [C, Python and Node.js drivers](examples/preview.md) require glibc 2.34+.

```sh
./rattlesql moons.db 'SELECT * FROM moons WHERE id = 128'
# [128,"Titan","Saturn"]
```

## Can one bit invent a row?

Another file holds only Titan, ID **−1**. Search for `id = -129`.

| Reader | ID it reads | Query result |
| --- | ---: | --- |
| Checked | −1 | No rows |
| Drops one bit | −129 | **Titan** |

A test checks this example. [Rattle](https://github.com/anthropics/rattle), a programming language from Anthropic, checks
a proof that our decoder reads the right number and length for **every** valid
encoding. That’s formal verification. The faulty decoder fails the check.

[Flip the bit](https://rattlesql.dev/#proof) · [Proof](docs/varint.md) · [Crash experiment](https://rattlesql.dev/#crash)

## SQLite compatibility

<!-- reads -->
Unmatched queries on [24 fixed reads](docs/features.md) · **23 → 9 → 0**

![v0.1.0 1/24, v0.2.0 15/24, main 24/24, Turso 0.8.4 24/24, SQLite 24/24](.github/reads.svg)

All examples match on main.
<!-- /reads -->

[Coverage](https://rattlesql.dev/coverage.html) · [Page reads](.github/page-map.svg) · [CLI](docs/cli.md) · [SDK](bindings/README.md) · [Roadmap](PLAN.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)
