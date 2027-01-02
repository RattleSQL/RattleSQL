# Add, move or remove a job in a SQLite queue

**Experimental write support for throwaway files only.** The CLI, SDK and
Python wheel are read-only. The update preview adds a separate writer process.
It is for Linux x86-64 with AVX2, glibc 2.34+, Python 3.10+ and a C compiler.
Use a local filesystem with SQLite's usual POSIX locks and reliable syncs.

**Use SQLite for schemas containing a [byte-order mark](#byte-order-marks-in-stored-sql).**
The v0.3.2 preview can update the wrong column and leave an index inconsistent.
The v0.4.0 preview refuses ambiguous declarations before writing.

**Use v0.3.2 or newer for the examples below.** The v0.3.0 and v0.3.1 writer
previews misread `WHERE NULL=2` as a key lookup on a table whose primary key
is named `"NULL"`. They update row 2 where SQLite updates nothing. The v0.3.2
writer refuses the ambiguous statement. Quote the key as `WHERE "NULL"=2`
to select row 2 deliberately.

From the checkout, `make update-demo` runs the example with the fast writer.
`make update-preview` builds the writer with checks enabled and runs an extracted
bundle. It places the archive and digest in `.local/dist/` after the test.
To try the prebuilt version, download the update preview and its checksum from
[the v0.4.0 release](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.4.0).
From the directory containing both files, unpack in a new private directory.

```sh
name=rattlesql-update-preview-linux-x86_64
sha256sum -c "$name.tar.gz.sha256"
work=$(mktemp -d)
tar -xzf "$name.tar.gz" -C "$work"
cd "$work/$name"
sha256sum -c SHA256SUMS
unset RATTLESQL_LIB
export PYTHONPATH="$PWD" RATTLESQL_TX="$PWD/bin/transactions"
python3 -B -S transactions/update_demo.py
```

SQLite creates a 100-job queue and a separate reference copy. The demo moves
one job back and forth between priorities 7 and 3. It checks the same five
reads through SQLite and the Python SDK before the first commit and after
each of 40 commits. Then it runs three more commits for the memory probe.

Four larger queues each run on 20 fresh copies. The demo checks
the same five reads before and after the edits, for 625 SDK comparisons
across all five queues.

- **1,100 jobs.** One index leaf is a byte short. The writer shares
  keys with its neighbor and changes six pages without growing the file.
- **[1,400 jobs](https://rattlesql.dev/coverage.html?jobs=1400&cut=synced#index-split).**
  Moving job 2225 from priority 7448 to 3773 used to add a twelfth page.
  The writer now shares keys across three leaves and stays at eleven.
- **[1,700 jobs](https://rattlesql.dev/coverage.html?cut=synced#index-split).**
  Job 2634 moves from priority 8675 to 3773. Each of the first three
  leaves has eight free bytes. The new entry needs ten, so both the
  writer and SQLite grow the file from 13 to 14 pages.
- **[1,699 jobs](https://rattlesql.dev/coverage.html?jobs=1699&cut=synced#index-split).**
  Delete job 1900 before moving job 2634. The third leaf now has 18
  free bytes. The writer changes seven pages and the file stays at 13.

All test files live in fresh temporary directories.

## Finish a job on main

Can a worker finish the last job and reuse the same queue? Run
`make update-demo` or the local archive's `transactions/update_demo.py`.
The first example starts empty. SQLite and RattleSQL alternate
15 commits on a single 12,288-byte file. The queue empties three times.

| Commit | What happened |
| ---: | --- |
| 1–10 | Add jobs 1, 3 and 2. Change priorities, add job 4, cancel job 2 and remove the rest. SQLite deletes the last job. |
| 11–13 | RattleSQL adds job 1 again. SQLite changes its priority from 10 to 3. RattleSQL removes it. |
| 14–15 | SQLite reuses ID 1 at priority 11. RattleSQL removes it again. |

On each closed snapshot, `next_job` returns `(counter, (priority, id))`
for the lowest priority number, breaking ties by the lowest ID.
An empty queue returns `(counter, None)`. Keep that counter with the
decision so the writer can refuse the request if the job is replaced.

A held SQLite lock blocks all eight RattleSQL edits on the first attempt.
Each succeeds after the lock is released. Before the first edit and
after every commit, the SDK checks a table scan, the complete priority
index and the next job against SQLite. That makes 48 reads. The demo
also checks file identity, size, the counter and SQLite integrity.

Call `experimental.delete(path, "DELETE FROM tasks WHERE id=2", expected_counter=token, experimental=True)`
only on the disposable fixture. Use one table with an INTEGER PRIMARY KEY
and an indexed integer priority, and no other schema objects beyond that
one priority index. Keep auto-vacuum off. In v0.3.2 each tree must fit
on one page. In v0.4.0, a [multi-page queue](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#draining-a-multi-page-queue)
can also give pages back as jobs finish. A final TEXT column can hold
a [long description](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#finishing-a-long-job). Deleting the job
returns its overflow pages for reuse. An empty queue keeps both roots. A missing key is refused, even on retry. Quote identifiers
such as `"NULL"`. An unquoted SQL constant in the predicate is refused
even if the table has a column by that name. See the
[recovery checks and lost replies](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#draining-and-refilling-a-queue).

## One change

From the unpacked directory with the environment above, try this smaller case.

```python
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import mkdtemp

import rattlesql
from transactions.experimental import update

tmp = mkdtemp()
print("Private test directory", tmp)
path = Path(tmp) / "transfer.db"
with closing(sqlite3.connect(path)) as db:
    db.executescript("""
        CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER);
        CREATE INDEX queue ON tasks(priority);
        INSERT INTO tasks VALUES (1,7),(2,3),(3,3);
    """)
token = int.from_bytes(path.read_bytes()[24:28], "big")
update(path, "UPDATE tasks SET priority=3 WHERE id=1",
       expected_counter=token, experimental=True)
print(rattlesql.query(path, "SELECT priority,id FROM tasks INDEXED BY queue "
                      "WHERE priority=? ORDER BY priority,id", (3,)))
```

The three jobs now have priority 3. The key includes the rowid, so job 1
comes before jobs 2 and 3 when sorted by priority and id. The example
leaves the private directory for inspection. Discard it after checking
the outcome. Use a closed, trusted snapshot to get the token.
Never open and close a second handle while this Python process holds SQLite
locks. Closing it can release the locks.

## Add a job on main

Use the v0.4.0 update preview or build it with `make update-preview`.
The v0.3.1 archive only supports UPDATE. Job 186 fills
the first index past its limit. [Watch page 5 split](https://rattlesql.dev/coverage.html#root-split).
Drop two temporary tables first to give the writer two free pages.
The index gains two children and the file stays at 28 KiB.

```python
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import rattlesql
from transactions.experimental import insert

base = 2**60
with TemporaryDirectory() as folder:
    path = Path(folder) / "transfer.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA auto_vacuum=NONE")
        db.execute("CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER)")
        db.executemany("INSERT INTO tasks VALUES(?,?)",
                       ((base+i, base+3*i) for i in range(185)))
        db.executescript("""
            CREATE INDEX queue ON tasks(priority);
            CREATE TABLE a(x); CREATE TABLE b(x);
            DROP TABLE a; DROP TABLE b;
        """)
        db.commit()
    before = path.read_bytes()
    insert(path, f"INSERT INTO tasks VALUES({base+185},{base+91})",
           expected_counter=int.from_bytes(before[24:28], "big"), experimental=True)
    print(len(before), path.stat().st_size, rattlesql.query(path, "SELECT count(*) FROM tasks"))
```

Expect `28672 28672 [(186,)]`. The preview accepts one explicit signed
integer rowid and one integer value in that order, with an optional
column list in the same order. Use a two-column table with an INTEGER
PRIMARY KEY and one ordinary BINARY index on the other column, which
must have integer affinity. Existing keys must be integers.
Leave auto-vacuum off. Triggers, CHECK,
REFERENCES, AUTOINCREMENT, additional indexes and partial indexes can
prevent an insert. A repeated rowid is an error. The v0.3.2 preview
requires a non-unique index. In v0.4.0, use [one job per priority](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#one-job-per-priority)
to check a UNIQUE conflict and then reuse a released priority.

**Add a job description in v0.4.0.** On a disposable file containing just this
queue, you can add a final TEXT column to the schema. Supply its value as
a third literal, such as `VALUES(186,7,'worker''s notes')`. Use `NULL` only
when the column allows it. Keep the rowid and priority first, with a single
ordinary or UNIQUE index on priority. Each call inserts one row. The SQL
must fit in a child process argument. The [refill test](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#refilling-a-queue-with-descriptions)
shows how a 9,010-byte description can reuse two pages from a previous job.

**Try a full table leaf in v0.4.0.** Use the v0.4.0 archive and
repeat the example from the start with `VALUES({base-1},{base})`.
The v0.3.2 archive refuses this insert. In v0.4.0, page 3 can share its
rows with page 4 while the index grows. The result is still 186 rows
in 28 KiB. Now repeat that variation with `range(354)` instead of
`range(185)`. Both leaves are full. The writer takes one free page and
spreads 355 jobs over three leaves. The file stays at 36 KiB. See [the recovery test](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#when-the-table-leaf-is-full).

**Start from an empty queue.** In v0.4.0, the [fresh SQL writer](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/writer/README.md#start-an-indexed-queue)
can create the table and index. A full root can split into two children.
If both roots fill on the same job, the writer can reserve all four pages
together. The [growth test](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#from-empty-to-372-jobs)
starts with a SQLite schema and uses only native inserts through job 372.
The separate `make update-preview` demo starts with a RattleSQL schema.

**Try both writers on one file.** From the v0.4.0 checkout, run `make queue-cycle`.
RattleSQL creates a named queue. SQLite and RattleSQL take turns. Draining
372 jobs frees six pages. Putting them back uses all six, keeping the file
at 36 KiB. After creation, each native call commits one row. See [the checks](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#one-queue-two-writers)
for the separate long-description example and the two refused inserts.

## Byte-order marks in stored SQL

SQLite skips U+FEFF at the start of a bare token and keeps it inside quotes.
The v0.3.2 Linux CLI and writer preview treat both spellings as the same name.
To check a database in SQLite, run the following query. It also finds marks
inside quoted text, where they may be intentional.

```sql
SELECT name FROM sqlite_schema WHERE instr(sql, char(65279)) > 0;
```

The [regression](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/transactions/test_edit_names.py)
uses a table with an indexed column named `p` and a second column whose name
starts with U+FEFF. Their values are 4 and 5. Asking for the second column
returns 4 in the released CLI. Setting it to 7 with the preview changes the
pair to (7, 5). SQLite 3.53.1 reports a missing index entry. SQLite alone
produces (4, 7) and passes its integrity check.

In v0.4.0, the reader and writer refuse a mark at a token boundary. Quoted
names still preserve it. A refusal leaves the original file unchanged.
If an older preview touched such a file, compare the rows with a known
good copy. An integrity check alone cannot tell which column was intended.

## What can change

Only a private, owner-only directory with an existing, single-link
`transfer.db` qualifies. Keep the directory and filenames stable. Use UTF-8,
rollback mode, 4,096-byte pages with no reserved bytes and at most 64 MiB.
The child takes a nonblocking exclusive lock and checks the file identity,
sidecars and change counter. The counter detects ordinary intervening commits.
It cannot establish file identity across calls, protect against replacement
or authenticate an image.

For UPDATE, set one field by rowid or its INTEGER PRIMARY KEY alias. Use a literal
integer or text. The v0.3.2 archive requires the same integer width.
In v0.4.0, a [wider integer](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#changing-the-size-of-a-priority)
or a longer string must still fit the table leaf. If the row already
uses overflow, only a same-width integer wholly on the leaf can change.
For an indexed field use one single-column BINARY
index, schema format 4, integer affinity and all integer keys. The v0.3.1
preview requires a single index leaf. The v0.3.2 preview also handles
[a root over multiple leaves](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#moving-an-indexed-key).
A key in the root can stay there, trade places with an adjacent key
or cross other separators. For a distant move the last key of the
left child takes its place. A full destination can share entries with
up to two neighboring leaves. A root entry moving to its full left
child can also take its replacement from the right child.
Moving the last key out of a leaf can merge two leaves, reduce the
index to its root or pass the vacancy across as many as five leaves. [Follow page 14](https://rattlesql.dev/coverage.html#page-reuse)
as one edit frees it and the next puts it back.

Splitting a child needs room in the root. With no free pages the writer can append
one 4,096-byte leaf within the 64 MiB limit. Otherwise it can
[reuse a free page](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#reusing-a-free-page).
Allocation and release require auto-vacuum off. Before using the freelist the writer
checks page ownership across all trees, including unrelated indexes and overflow.
On INSERT a full single-page index can [grow two children](https://rattlesql.dev/coverage.html#root-split)
by reusing or appending pages. In v0.4.0, a full table leaf can share space
with its neighbor or split the pair into three or four leaves.
The [532nd job](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/transactions.md#when-the-table-leaf-is-full)
adds a fourth leaf without disturbing the other end of the queue.
The v0.3.2 preview requires the new row to fit its original table leaf. Indexes deeper than two levels remain outside the preview.
SQLite may pack the same rows more tightly.

The writer scans the table to verify the entire index. Constraints,
triggers, expressions, overflow and other index definitions can block an edit.
This doesn't validate arbitrary or damaged databases. The SQL travels in
the child process arguments. Use synthetic data only.

## If the call stops

- `True` means the child reported a durable commit and exited successfully.
  Only UPDATE can return `False`, when the value was already there.
- `Busy` and `Stale` are subclasses of `Refused`. This attempt made no
  database or journal changes. Let a live transaction finish. Reopen a
  closed snapshot and decide again before trying another edit.
- `OutcomeUnknown` means the reply cannot tell you whether the change stuck.
  Preserve the database and any journal together. Open with SQLite, check
  the rows and run `PRAGMA integrity_check`. Never blindly replay the edit.
  A reader may leave a cold journal in place. Use a SQLite backup to inspect
  a clean copy. The SDK refuses a path with a sidecar.

The crash tests exercise process death. The proof covers the order of
persistence calls under a disk model. Neither establishes general safety
for the SQL editor, the lock implementation, Python or arbitrary storage.
