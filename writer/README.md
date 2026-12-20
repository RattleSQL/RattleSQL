# Creating a SQLite file

`make writer-test` builds a separate Rattle executable. It takes ordered pairs of
signed rowids and UTF-8 strings, then emits a new SQLite database on stdout.
It accepts no filename. The only table is `items(id INTEGER PRIMARY KEY, value TEXT)`.

This example keeps the image in memory and opens it with Python 3.11+ and
a SQLite build that supports deserialization.

```sh
make writer
python3 - <<'PY'
import sqlite3, subprocess
image = subprocess.check_output(["bazel-bin/writer/writer", "-1", "Io", "128", "Titan"])
db = sqlite3.connect(":memory:")
db.deserialize(image)
print(db.execute("PRAGMA integrity_check").fetchone())  # ('ok',)
print(db.execute("SELECT * FROM items ORDER BY id").fetchall())  # [(-1, 'Io'), (128, 'Titan')]
PY
```

A 4 KiB schema page precedes one 4 KiB table leaf. Large values spill
onto linked pages with 4,092 bytes of payload each. Duplicate or unsorted
keys, a full leaf or an image over 64 MiB fail before output. The operating
system also limits argument sizes. Discard the stream on any error.
There is no transaction, file locking or recovery.

Rattle proves that the space check accepts exactly when a cell and its
two-byte pointer fit. Every integer encoded by [Turso](src/encode.rt) is
decoded again at runtime to check the value and cursor. The [tests](test_writer.py)
compare SQLite and RattleSQL before and after SQLite edits the file.
These checks cover different parts of the format. The complete writer is experimental.
