# Creating a SQLite file

The experimental writer emits a new SQLite database on stdout. It accepts
no filename. Use `make writer-test` for round trips with both readers or
`make writer-fast-test` for the same cases without proof checking.

## Create a table and insert rows

The separate writer on main accepts a short SQL script. This example builds
a database in memory and checks it with SQLite in Python 3.11 or later.

```sh
make writer
python3 - <<'PY'
import sqlite3, subprocess
sql = """
CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT);
INSERT INTO moons VALUES (128, 'Titan'), (42, NULL), (-1, 'temporary');
UPDATE moons SET name = 'Europa' WHERE id = 42;
DELETE FROM moons WHERE id = -1;
"""
image = subprocess.check_output(["bazel-bin/writer/writer", "--sql", sql])
db = sqlite3.connect(":memory:")
db.deserialize(image)
print(db.execute("PRAGMA integrity_check").fetchone())  # ('ok',)
print(db.execute("SELECT * FROM moons ORDER BY id").fetchall())
# [(42, 'Europa'), (128, 'Titan')]
PY
```

Create one table with an INTEGER PRIMARY KEY followed by one TEXT column.
Choose names of 1 to 128 UTF-8 bytes. Quote keywords with double quotes.
The writer rebuilds the stored declaration with quoted identifiers.

* INSERT takes both values in declaration order. Supply a signed 64-bit key
  and a single-quoted string or NULL. Double an apostrophe inside a string.
* UPDATE can replace the text or set it to NULL. UPDATE and DELETE require
  equality on the declared primary key. A missing key leaves the table unchanged.

The script runs in order in memory. A deleted key can be reused. A duplicate
insert fails immediately, even if a later statement would delete the key.
Only after the full script succeeds does the writer build the B-tree from
the remaining rows in signed key order. There is no implicit key allocation,
transaction or update of an existing file. Discard all bytes on any failure.

The [round-trip tests](test_script.py) compare schema and values with a
separate SQLite execution. They include a 600-row input in reverse order
with a 9,500-byte value and 50 generated scripts of 100 operations each.
SQLite checks integrity and inserts an extra row. Both readers then read
the edited file.

## Start an indexed queue

Run these two statements together with `--sql`. On main they produce an
empty 12 KiB queue ready for the [experimental writer](../docs/update.md).

```sql
CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL);
CREATE INDEX "by priority" ON tasks(priority DESC);
```

To start with three jobs, append `INSERT INTO tasks VALUES (7,3),(5,3),(9,-1);`
to the script. In the reader, try this query. Job 5 comes first because
equal priorities use ascending IDs.

```sql
SELECT priority,id FROM tasks INDEXED BY "by priority"
WHERE priority IS NOT NULL ORDER BY priority DESC,id;
```

Use signed 64-bit integers in both columns. You can omit `NOT NULL` from
the declaration. The script still requires integer priorities and one
index. Use `ASC` or omit the direction for lowest priority first.
Use `CREATE UNIQUE INDEX` to reserve one job per priority. The two 3s
above will then fail. Change one before creating the index or the script
emits no image. Updating or deleting a job releases its old priority.

With full-width integers in the [queue test](test_script.py), job 178
needs a second table leaf and job 186 needs a second index leaf. SQLite
checks the file, adds jobs, removes one and changes another priority.
Both readers then check the table and the index again.

## Find notes by owner

The [Rattle ORM proposal](https://github.com/rattle-foundation/rattle/issues/845)
asks for the latest 20 notes belonging to one owner. This example uses the
same columns and ordering. Supply the first three statements to `--sql`,
then run the SELECT on the fresh image with the reader.

```sql
CREATE TABLE notes(id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, body TEXT NOT NULL);
CREATE INDEX by_owner ON notes(owner_id);
INSERT INTO notes VALUES (1,7,'first'), (2,-7,'draft'), (3,7,'latest');

SELECT id,owner_id,body FROM notes WHERE owner_id=7 ORDER BY id DESC LIMIT 20;
```

Owner 7 gets notes 3 and 1 in that order. The index allows repeated owners.
Without a CHECK, the owner can be any signed 64-bit integer. The
[round trip](test_script.py) compares both readers before and after SQLite
changes an owner, deletes a note and inserts two more. The
[recovery test](../docs/transactions.md#indexed-notes) uses disposable
files only. Receipt replay still requires canonical `items`.

## Create a unique index

Use `--sql` to give each job a unique place in a queue. Run this script
in the example above and query `SELECT * FROM jobs ORDER BY priority`.

```sql
CREATE TABLE jobs(pk INTEGER PRIMARY KEY,
    priority INTEGER NOT NULL CHECK(priority >= 0), title TEXT NOT NULL);
INSERT INTO jobs VALUES (1, 20, 'Export'), (2, 20, 'Backup');
UPDATE jobs SET priority = 10 WHERE pk = 2;
CREATE UNIQUE INDEX "queue order" ON jobs(priority);
```

Move the UPDATE below CREATE INDEX and the script fails. SQLite checks
for duplicates when the index is built. From then on, each new priority
must be free. Changing a priority or deleting a row frees its old place.

If two jobs can share a priority, omit the UPDATE and use
`CREATE INDEX "queue order" ON jobs(priority)`. Both jobs survive.
Use `ORDER BY priority, pk` for a predictable order within a tie.
The [round-trip test](test_script.py) checks 1,302 equal keys across
multiple pages, including the smallest and largest signed rowids.

For highest priority first, use `CREATE INDEX "queue order" ON jobs(priority DESC)`.
Equal priorities still sort by ascending primary key. The [recovery test](../docs/transactions.md#descending-priorities)
checks that order when the index splits. On main, read a page with
`SELECT priority,pk FROM jobs WHERE priority>=10 ORDER BY priority DESC,pk LIMIT 20`.
[Reversing both terms](../docs/indexes.md#paging-a-descending-index) walks the same index backwards.

Choose your own table, column and index names within the same 128-byte limit.
Keep the types, NOT NULL constraints and column order. The CHECK is optional. INSERT takes all
three fields. UPDATE can change the priority, the title or both. UPDATE and DELETE select
one primary key. The index is required. Fresh files can span multiple index pages.
The [SQL crash test](../docs/transactions.md#one-query-two-answers) covers splitting
the root and shrinking it back to a leaf. The same transitions work with supplied
rows on a [disposable file](../docs/transactions.md#reusing-a-database).
The [tests](test_script.py) compare a 700-row table and its index in both readers
before and after SQLite edits. The original `items` script still produces
the exact bytes of the equivalent `--indexed` image.

The [crash test](../docs/transactions.md#one-query-two-answers) runs the same SQL
parser in a separate process. It kills the writer between writing the
table and its index, then asks SQLite which row owns a rank.

## Ordered pairs

With no mode flag, the writer takes ordered pairs of signed rowids and
UTF-8 strings for `items(id INTEGER PRIMARY KEY, value TEXT)`.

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
The writer bulk loads the rows in signed key order. This mode accepts no SQL text.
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
serial types, including the zero and one constants. Page three holds either
a leaf or a root pointing to leaves. Each separator in the root owns one
rank and rowid. Its children omit that pair. A duplicate ID, repeated
rank, negative rank or full root fails before output.

With eight-byte ranks and rowids, 185 entries fit on a 4 KiB leaf.
Entry 186 splits the index. The [4,096-row test](test_indexed.py) checks
23 leaves and 22 root entries. SQLite then deletes through the first
separator and reuses its rank. Both readers check every pair again.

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
