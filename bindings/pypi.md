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
