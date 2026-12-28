# ![RattleSQL](.github/rattlesql.png)

**The formally verified drop-in replacement for SQLite.** Keep your files, your SQL and your app.
Swap the engine for one whose rules are checked by mathematical proof, so they hold even for the
inputs nobody thought to test.

<!-- today -->
> **In development.** The latest release answers queries on SQLite files that nothing else has open. Writing, crash recovery and sharing exist as prototypes that only touch throwaway files.
<!-- /today -->

**[rattlesql.dev](https://rattlesql.dev)** explains it with demos you can break.

## Why proof?

This line finds the middle of a list. Java shipped it, and it was wrong for
[about nine years](https://research.google/blog/extra-extra-read-all-about-it-nearly-all-binary-searches-and-mergesorts-are-broken/).

```java
int mid = (low + high) / 2;
```

Past a billion entries the sum overflows. Every smaller test passes. [Break it yourself](https://rattlesql.dev/#why).

RattleSQL needs a middle too. [Rattle](https://github.com/anthropics/rattle), Anthropic’s programming
language, checks a proof that ours is right for **every** pair of numbers.

## What if the power goes out?

![Titan and Europa hold 100 credits. A power cut halfway through a payment leaves 60. Reopening the database undoes the payment and brings back 100.](.github/power-cut.svg)

Our write order always leaves the old data, the new data or everything needed to undo the change.
[That’s proved](docs/transactions.md#any-commit-any-power-cut) for every commit our prototype can plan,
on a model of a Linux disk. [Pull the plug](https://rattlesql.dev/#crash).

## How close is it?

<!-- progress -->
| What SQLite does | Works | Matches SQLite | Proved |
| --- | --- | --- | --- |
| **Open SQLite files** | ◐ Partly | ● Yes | ◐ Partly |
| **Find rows quickly** | ● Yes | ● Yes | ◐ Partly |
| **Answer SQL** | ◐ Partly | ◐ Partly | ○ Not yet |
| **Save changes** | ◐ Partly | ◐ Partly | ○ Not yet |
| **Survive a crash** | ◐ Partly | ◐ Partly | ◐ Partly |
| **Share a file** | ◐ Partly | ◐ Partly | ○ Not yet |
| **Write-ahead log** | ◐ Partly | ◐ Partly | ◐ Partly |
| **Use it from your code** | ◐ Partly | ◐ Partly | ○ Not yet |
| **Everything else SQLite does** | ○ Not yet | ○ Not yet | ○ Not yet |

As of v0.2.2, 28 December 2026. [See what’s behind each answer](https://rattlesql.dev/#progress).
<!-- /progress -->

## Try it

Unpack the SDK from the [latest release](https://github.com/RattleSQL/RattleSQL/releases/latest)
on Linux x86-64 with AVX2.

```sh
./rattlesql moons.db 'SELECT * FROM moons WHERE id = 128'
# [128,"Titan","Saturn"]
```

It includes [C, Python and Node.js drivers](examples/preview.md). Work on a
[copy](docs/cli.md#make-a-snapshot) of your data.

See the [SQL guide](docs/cli.md), [roadmap](PLAN.md) and [contributing guide](CONTRIBUTING.md).
SQLite disagrees? [Tell us](https://github.com/RattleSQL/RattleSQL/issues).
Licensed under [MIT](LICENSE) or [Apache 2.0](LICENSE-APACHE).
