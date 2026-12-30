# ![RattleSQL](.github/rattlesql.png)

[![PyPI](https://img.shields.io/pypi/v/rattlesql?label=PyPI&color=e8743b)](https://pypi.org/project/RattleSQL/)
[![Tests](https://img.shields.io/github/actions/workflow/status/RattleSQL/RattleSQL/reader.yml?branch=main&label=tests)](https://github.com/RattleSQL/RattleSQL/actions/workflows/reader.yml)
[![License](https://img.shields.io/badge/license-MIT_or_Apache_2.0-blue)](#try-it)

**The formally verified drop-in replacement for SQLite.** Keep your files, your SQL and your app.
Swap the engine for one whose rules are checked by mathematical proof, so they hold even for the
inputs nobody thought to test.

<!-- today -->
> **In development.** Python can recover winning Optuna settings and export linked Django records from a private SQLite backup. The separate experimental writer can add, move and remove jobs in a disposable queue. SQLite handles recovery.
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

As of v0.3.2, 30 December 2026. [See what’s behind each answer](https://rattlesql.dev/#progress).
<!-- /progress -->

## Try it

Copy your app’s database, then let RattleSQL read the copy. You need Linux on x86-64 with AVX2.

```sh
pip install rattlesql
```

```python
import sqlite3
import rattlesql

copy = sqlite3.connect("copy.db")
sqlite3.connect("app.db").backup(copy)
copy.execute("PRAGMA journal_mode = DELETE")
copy.close()

print(rattlesql.query("copy.db", "SELECT name FROM sqlite_schema WHERE type = 'table'"))
```

For the command line, C or Node.js, get the [SDK](https://github.com/RattleSQL/RattleSQL/releases/latest) and its [examples](examples/preview.md).

See the [SQL guide](docs/cli.md), [roadmap](PLAN.md) and [contributing guide](CONTRIBUTING.md).
SQLite disagrees? [Tell us](https://github.com/RattleSQL/RattleSQL/issues).
Licensed under [MIT](LICENSE) or [Apache 2.0](LICENSE-APACHE).
