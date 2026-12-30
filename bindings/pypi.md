# RattleSQL

RattleSQL reads SQLite database files without using SQLite. The engine is written in Rattle, a language
that can check proofs about the code. This package is an early, read-only preview.

```python
import sqlite3
import rattlesql

db = sqlite3.connect("moons.db")
db.executescript("CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT);"
                 "INSERT INTO moons VALUES (128, 'Titan');")
db.close()

print(rattlesql.query("moons.db", "SELECT name FROM moons WHERE id = ?", [128]))
```

It prints `[('Titan',)]`.

- It needs Linux on x86-64 with AVX2, glibc 2.34 or newer and Python 3.10 or newer.
- Give it a closed copy of a database you trust. It can't lock a file that an application is using, read a
  WAL or save changes. Python's `sqlite3.Connection.backup` makes a safe copy of a live database. If the
  application uses a WAL, run `PRAGMA journal_mode = DELETE` on the copy too.
- It refuses SQL that it doesn't support. The [guide](https://github.com/RattleSQL/RattleSQL/blob/main/docs/cli.md)
  lists what works.
- The proofs cover parts of the engine. They don't cover this Python adapter or all of SQL.
- The Python API may change.

For BLOB parameters, pass `bytes`, a `bytearray` or a C-contiguous `memoryview`
inside the parameter list. The driver copies the selected bytes and returns BLOBs as `bytes`.

## Recover settings from an Optuna study

In a separate Python 3.12 environment, use the optional extra to install Optuna 5.1.0
and SQLAlchemy 2.1.10. The first command after installation uses SQLite to make
a private backup, including committed changes in the WAL. Keep that copy closed
and unchanged. Pick the exact name of a single-objective study from the list.

```sh
python -m pip install 'rattlesql[optuna]==0.3.2'
copy=$(rattlesql-snapshot study.db) && rattlesql-study "$copy" --list
rattlesql-study "$copy" --study "model-A" --json
```

The report includes tied winners, their parameters and constraints. For two objectives,
use `--pareto --json`. Keep the output private. See the
[examples and limits](https://github.com/RattleSQL/RattleSQL/blob/main/docs/applications.md#check-your-own-settings).
Training and migrations still require SQLite.

For a separate Django 6.0.11 report process, install `rattlesql[django]==0.3.2`.
Set `ENGINE` to `rattlesql.django` and `NAME` to the absolute path of a closed backup.
See the [tested queries](https://github.com/RattleSQL/RattleSQL/blob/main/docs/applications.md#next-and-previous-articles).

## Compare your queries

With Python 3.11+ and `sqlite3.Connection.serialize`, try
`import rattlesql.shadow as sqlite3` on a disposable database. SQLite still
runs the application and handles writes. RattleSQL reads a private copy.
After fetching the rows, call `db.shadow_report()` for counts of matches,
differences and queries it couldn't compare. See the
[shadow guide](https://github.com/RattleSQL/RattleSQL/blob/main/bindings/README.md#shadow-mode)
for limits. The experimental writer is a separate download.

See [rattlesql.dev](https://rattlesql.dev) for progress and
[GitHub](https://github.com/RattleSQL/RattleSQL) for the source and issues.
