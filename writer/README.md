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

## What it writes

Each pair binds the two values in a fixed `INSERT INTO items VALUES (?, ?)`.
The writer bulk loads the rows in signed key order. It accepts no SQL text.
Duplicate or unsorted keys and images over 64 MiB fail before output.
The operating system limits argument sizes and disallows embedded NUL.
Discard the stream on any error. There is no transaction, locking or recovery.

Page one stores the schema. Page two is the table root. Cells pack backward
from the end of each 4 KiB page as the pointer array grows forward.
Large records spill onto linked pages with 4,092 bytes of payload each.
When the next cell cannot fit, the writer starts another leaf. It groups up
to 256 children under each interior page, using the greatest signed rowid of
each left subtree as its separator. The rightmost child has no separator.

## Indexed images

The `--indexed` mode takes triples of ID, rank and text, in any row order.
It builds `items(id INTEGER PRIMARY KEY, rank INTEGER NOT NULL CHECK(rank >= 0),
value TEXT NOT NULL)` and a unique index named `by_rank`. The index stores
a pair of signed integers per row. Each pair uses the shortest SQLite
serial types, including the zero and one constants. The table may split or
spill, but the index must fit in one 4 KiB leaf. A duplicate ID, repeated
rank, negative rank or full index fails before output.

```python
image = subprocess.check_output(["bazel-bin/writer/writer", "--indexed",
                                 "128", "2", "Titan", "-1", "1", "Europa"])
```

The [tests](test_indexed.py) compare the table, the physical index and
a covering query with SQLite, then let SQLite edit the file and repeat.

## What we check

Rattle proves the capacity check accepts exactly when a cell and its
two-byte pointer fit. `make writer-test` also builds a broken copy that
reserves only one byte. The checker rejects it at `room.fits`. Every varint
written by [Turso’s encoder](src/encode.rt) is decoded at runtime to check
the value and cursor.

The [tests](test_writer.py) compare against parameterized inserts in SQLite.
They cover exact fits, overflow chains, all nine rowid widths and the change
from 256 to 257 leaves. The latter produces a three-level table with 261
pages including the schema. Another 48 seeded cases mix short strings, UTF-8
and overflow chains. Both engines read the rows before and after
SQLite inserts another large value. SQLite runs `PRAGMA integrity_check`
at both stages. The tests exercise the whole image. Only the individual
contracts above have proof evidence.
