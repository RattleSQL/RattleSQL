# Move a job in a SQLite queue

**Experimental write support for throwaway files only.** The CLI, SDK and
Python wheel are read-only. The update preview adds a separate writer process.
It is for Linux x86-64 with AVX2, glibc 2.34+, Python 3.10+ and a C compiler.
Use a local filesystem with SQLite's usual POSIX locks and reliable syncs.

From the checkout, `make update-demo` runs the example with the fast writer.
`make update-preview` builds the writer with checks enabled and runs an extracted
bundle. It places the archive and digest in `.local/dist/` after the test.
To try the prebuilt version, download the update preview and its checksum from
[the v0.3.1 release](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.3.1).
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
A build from main also tries the same move on a 1,100-job queue.
One leaf is a byte short. The writer redistributes keys across two
siblings and changes six pages without growing the file. Each of
20 timed attempts starts from the same image. The demo checks five
SDK reads against SQLite before the first change and after each commit.

A third queue on main has 1,400 jobs. Job 2225 moves from priority
7448 to 3773. Its old entry was in the root. The first two leaves
each have eight free bytes and the new entry needs ten. The writer
splits the first leaf and appends one page. On SQLite 3.53.1 the same
change needs no extra page. Compare all five reads on 20 fresh copies
or [stop the writer mid-split](https://rattlesql.dev/coverage.html?cut=synced#index-split).
All test files live in fresh temporary directories.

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

## What can change

Only a private, owner-only directory with an existing, single-link
`transfer.db` qualifies. Keep the directory and filenames stable. Use UTF-8,
rollback mode, 4,096-byte pages with no reserved bytes and at most 64 MiB.
The child takes a nonblocking exclusive lock and checks the file identity,
sidecars and change counter. The counter detects ordinary intervening commits.
It cannot establish file identity across calls, protect against replacement
or authenticate an image.

Set one field by rowid or its INTEGER PRIMARY KEY alias. Use a literal
integer of the same encoded width, or text that fits the existing table leaf.
For an indexed field use one ordinary, non-unique, single-column BINARY
index, schema format 4, integer affinity and all integer keys. The v0.3.1
preview requires a single index leaf. A build from main also handles
[a root over multiple leaves](https://github.com/RattleSQL/RattleSQL/blob/main/docs/transactions.md#moving-an-indexed-key).
A key in the root can stay there, trade places with an adjacent key
or cross other separators. For a distant move the last key of the
left child takes its place. A full destination can share entries with
one neighbor. If a root entry moves into its full left child and the
pair cannot fit, the right child supplies the replacement instead.
Every leaf must stay nonempty.

If that fails, a build from main can append one 4,096-byte index leaf.
The root must have room for the extra entry. Only files with no free
pages and auto-vacuum disabled qualify for growth. The 64 MiB limit
includes the new page. Table splits, deeper indexes, merges and page
reuse are outside the preview. SQLite may pack the same rows more tightly.

The writer scans the table to verify the entire index. Constraints,
triggers, expressions, overflow and other index definitions can block an edit.
This doesn't validate arbitrary or damaged databases. The SQL travels in
the child process arguments. Use synthetic data only.

## If the call stops

- `True` means the child reported a durable commit and exited successfully.
  `False` means the requested value was already there.
- `Busy` and `Stale` are subclasses of `Refused`. This attempt made no
  database or journal changes. Let a live transaction finish. Reopen a
  closed snapshot and decide again before trying another edit.
- `OutcomeUnknown` means the reply cannot tell you whether the change stuck.
  Preserve the database and any journal together. Open with SQLite, check
  the rows and run `PRAGMA integrity_check`. Never blindly replay the update.
  A reader may leave a cold journal in place. Use a SQLite backup to inspect
  a clean copy. The SDK refuses a path with a sidecar.

The crash tests exercise process death. The proof covers the order of
persistence calls under a disk model. Neither establishes general safety
for the SQL editor, the lock implementation, Python or arbitrary storage.
