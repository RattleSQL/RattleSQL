# Embed the reader

The [Rattle library](../src/lib.rt) exposes typed rows. These experimental
C, Python and [Node.js](node/README.md) adapters use it in process.
The engine has no SQLite dependency.
[Download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.4.0) the SDK preview
for Linux x86-64 with AVX2 and glibc 2.34+, or build it from source.

```sh
make bindings-test
make corpus
PYTHONPATH=bindings python3 - <<'PY'
import rattlesql

db = ".local/corpus/Chinook_Sqlite.sqlite"
sql = "SELECT TrackId, Name, UnitPrice FROM Track WHERE TrackId = ?"
print(rattlesql.query(db, sql, [1]))
PY
```

The result is `[(1, 'For Those About To Rock (We Salute You)', 0.99)]`.
Use a [closed, trusted snapshot](../docs/cli.md). No locking, WAL playback
or writes. Keep paths stable. Each path reader checks for a journal at
the supplied name and the resolved symlink target. Files with multiple
hard links are [refused](../docs/release.md#compatibility-with-main).
The Python module loads `bazel-bin/bindings/librattlesql.so`
by default. Set `RATTLESQL_LIB` to an absolute path to use a different build.

## Install from PyPI

`pip install rattlesql` installs the latest Python driver published on PyPI. See its [page](pypi.md) for an example and
the limits. It needs Linux x86-64 with AVX2, glibc 2.34+ and Python 3.10+.

## Install from npm

Run `npm install rattlesql` on Linux x86-64 with AVX2, glibc 2.34+ and Node.js 22+.
The [example](node/npm.md) reads a closed SQLite file and returns integers as JavaScript `bigint` values.

## Offline preview

The v0.4.0 preview includes the checked CLI, a SQLite backup helper, a
sample database and all three drivers. The APIs and ABI may change.
These packages keep their own development versions and need no registry.

```sh
url=https://github.com/RattleSQL/RattleSQL/releases/download/v0.4.0
name=rattlesql-sdk-preview-linux-x86_64
curl -fLO "$url/$name.tar.gz"
curl -fLO "$url/$name.tar.gz.sha256"
sha256sum -c "$name.tar.gz.sha256"
tar -xzf "$name.tar.gz"
cd "$name"
sha256sum --quiet -c SHA256SUMS
./rattlesql moons.db 'SELECT * FROM moons WHERE id = 128'
```

The result is `[128,"Titan","Saturn"]`. The standalone executable needs
Linux x86-64 with AVX2. Open the included [guide](../examples/preview.md)
to try the same lookup in another language. The adapters need glibc 2.34+.
To build from source, run `make preview`. The archive goes into `.local/dist/`.
You need the [toolchain](../CONTRIBUTING.md#development-loop), C11 and C++17 compilers,
pkg-config, binutils, Python 3.10+ with venv and pip 22.3+, and Node 22+
with npm. The build downloads pinned dependencies on first use.

The build compares the library
bytes across the C kit, wheel and npm archive, runs each client on
the extracted snapshot and checks the original files again. The runtime
matrix has covered all five lookups on CPython 3.10–3.14 with Node 22.14 and
24.22. A package with stale library bytes fails assembly.

The build compares both headers, the Python and Node sources and all
[license files](../tools/package.py) against the checkout. It checks
x86-64 ELF headers, shared library dependencies and search paths.
Neither native library requires a glibc symbol newer than 2.34 in the
tested builds. AVX2 is a [toolchain requirement](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md).

### Running on glibc 2.34

The extracted CLI returned Titan for a bound ID. The C11, C++17,
CPython 3.10.22 and Node 22.14.0 examples each matched
SQLite on all five lookups under AlmaLinux 9.9 with glibc 2.34. This
includes Triton’s 57-bit ID and a missing name containing SQL syntax.
Compilation and package installation ran on Debian 13 with glibc 2.41.
The [runtime test](../tools/preview_runtime.py) runs each lookup in a
fresh read-only container with networking disabled. It shares the host
CPU and kernel.

To repeat it after `make preview`, supply a portable CPython
directory containing `bin/python3` and a Node distribution containing
`bin/node` and `bin/npm`. Both must run on the host and in the image.
Use a local Docker daemon. Only the initial image pull needs the network.

```sh
docker pull almalinux@sha256:4af44be4e5e2a369bec919a213a7c372207f5532f33fff29634ea272ec85b46e
PYTHONPATH=examples python3 tools/preview_runtime.py /path/to/python /path/to/node
```

## C and C++ kit

Run `make bindings-kit` with C11 and C++17 compilers, binutils and
pkg-config. The command builds a local archive and checksum. On Linux
x86-64 with AVX2 and glibc 2.34+, extract the kit and try a [lookup](C.md).

```sh
cd .local/dist
kit=rattlesql-c-0.0.0-dev.2-linux-x86_64
sha256sum -c "$kit.tar.gz.sha256"
tar -xzf "$kit.tar.gz"
cd "$kit"
```

The kit includes a header, shared library, pkg-config file, notices and
the [example](lookup.c). The packaging test compiles the example in both
languages outside the checkout, relocates it and checks the loaded library,
Unicode names, duplicate matches, signed IDs and missing files.

## Local wheel

Run `make bindings-wheel` with the pinned toolchain, binutils, Python 3.10+
and pip 22.3+. The target builds and tests an experimental wheel locally.
Use a fresh environment on Linux x86-64 with AVX2 and glibc 2.34+.
The Linux wheel tag alone cannot check the CPU or glibc version.

```sh
python3 -m venv .local/demo-env
.local/demo-env/bin/python -m pip install --no-index .local/wheels/rattlesql-0.0.dev2-*.whl
.local/demo-env/bin/python -c 'import rattlesql; print(rattlesql.__file__)'
```

The [installer test](installed.py) runs in a new virtual environment outside
the checkout. It reads a file and an image, cancels a query and checks the
library path and loaded modules before uninstalling. The same wheel passed
on CPython 3.10 through 3.14. Set `RATTLESQL_PYTHON` to an absolute path
to test another interpreter. The wheel includes the C header, shared
library, Python module and license notices.

## SQLAlchemy on a backup

The [v0.4.0 wheel](https://pypi.org/project/RattleSQL/0.4.0/) registers
`sqlite+rattlesql`. SQLAlchemy stays optional.
In an environment with SQLAlchemy 2.1.10 and the wheel, try a
[closed backup](../docs/cli.md#make-a-snapshot) of a database with a
`moons` table.

```python
from sqlalchemy import create_engine, text

engine = create_engine("sqlite+rattlesql:///snapshot.db")
with engine.connect() as db:
    print(db.execute(text("SELECT name FROM moons WHERE id = :id"), {"id": 128}).one())
engine.dispose()
```

Use three slashes for a relative path or four before an absolute Linux
path. Keep the file and directory unchanged from the first call through
the last fetch. The driver reopens the file per statement and closes
the connection when the session releases it. Commit and rollback end
read scopes. They provide no transaction isolation. Writes, migrations,
in-memory databases, URL options and `executemany` are unsupported.
The dialect compiles named SQLAlchemy binds to positional arguments.
For raw SQL use question marks and a tuple. The native adapter rejects a
mapping to avoid binding its keys as values.

[Optuna and order reports](../docs/applications.md#can-optuna-find-the-best-trial-on-a-backup)
exercise the driver with SQLite connections blocked in the candidate process.
Use the original SQLite URL to resume normal work.

The v0.4.0 wheel includes `rattlesql-snapshot app.db` to take a
private backup with SQLite in a separate process. Use the printed path
with the native driver. Install the optional `[optuna]` extra to get
the pinned dependencies for [rattlesql-study](../docs/applications.md#check-your-own-settings).
Use `--list` to discover study names and `--study NAME --json` to export
all feasible winners of one single-objective study. With [`--compact`](../docs/applications.md#ten-thousand-trials),
v0.3.2 loads parameters separately for each winner. v0.4.0 batches up to 128 winners.
Use `--pareto` to
[compare two objectives](../docs/applications.md#when-is-a-larger-model-worth-it).

## Django on a backup

Install `rattlesql[django]==0.3.2` for Django 6.0.11 and use
`ENGINE = "rattlesql.django"` in a separate report process. Set `NAME`
to an absolute path to a private, unchanging backup. Keep autocommit on.
[Try the article example](../docs/applications.md#next-and-previous-articles)
with `make article-report`. The backend uses Django's SQLite compiler
and field converters over native read-only cursors. It imports SQLite
without opening a SQLite connection. The ORM converts publication dates
to datetimes. A raw cursor returns the stored text. With parameters, use
plain `%s` slots and a list or tuple. No migrations, writes, row locks,
atomic blocks or database management. Keep the original backend for those.

## Upgrading the preview

Run `make preview-upgrade` on Linux x86-64. The test downloads the
[v0.2.0 SDK](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.0),
verifies its SHA-256 digest and installs the Python and Node packages
offline. It upgrades both packages in place to a local build from `main`.
Each check starts a fresh process. Restart your application after upgrading.

Both driver versions run the [16 Chinook queries](../site/catalogue.json)
with both engines. Each combination checks column names and typed rows
against SQLite with buffered and streaming reads, by path and byte image.

Which upgrade adds a feature? Both driver versions can read a stored view,
add a day to February 28 and follow [graph edges](../docs/cli.md#following-edges) with the current
library. With the v0.2.0 library both drivers reject those queries before
returning columns or rows.

What if SQLite crashes while renaming an artist and an album? The test
flushes both edits to a disposable Chinook copy. Kill SQLite before commit
and the drivers refuse the file until SQLite recovers it. All 16 results
then match the original. Kill SQLite just after commit and four results
change, including the join that returns both names.

What changes when you swap the engine? This query reads 65,537 events.
One event has a missing number. Pass `[1, 50000, 10000]`.

```sql
SELECT n BETWEEN ? AND ? AS fits, count(*) AS events,
       count(*) FILTER (WHERE n <= ?) AS early
FROM events GROUP BY 1 ORDER BY 1;
```

With the v0.2.0 engine, both driver versions reject the query with
`RSQL_SQL` before sending column names. With the current library,
both versions match SQLite on the column names and all three rows.

```text
[null,1,0]
[0,15536,0]
[1,50000,10000]
```

The test also covers eight text ranges on ascending and descending indexes.
Two records share the highest title, including an embedded NUL. Their IDs
are the smallest and largest signed 64-bit integers.

```sql
SELECT id, max(title) AS winner FROM titles INDEXED BY by_title
WHERE title BETWEEN ? AND ?;
```

On the ascending index, the current engine picks the largest ID.
Add `count(*)` and it picks the smallest, just like SQLite. The released
engine rejects these queries before delivering columns. Both engines
still return each record by ID. Node preserves both IDs as `bigint`.

The test also stops a count after six pages, then throws from a progress
callback. Both drivers preserve the original exception and report
65,537 on the next count.

The published Python wheel is `0.0.dev1` and the Node package is
`0.0.0-dev.1`. Local builds use `0.0.dev2` and `0.0.0-dev.2`.
The [C check](C.md#upgrading-from-v020) runs a client built with each
header against both libraries. Before installation the test checks each
bundled library byte for byte.
After removal it checks that both snapshots are unchanged.
All ten pairings of CPython 3.10–3.14 and Node 22.14 or 24.22 passed on Linux x86-64.

### Two readers, one commit

An app starts reading Chinook before an album is renamed. Its SQLite
backup still shows *For Those About To Rock We Salute You*. A fresh
reader sees *Live session*. Both answers are correct. The first reader
holds its original view and blocks a full checkpoint.

### When does a new title count?

Run `make wal-catalogue` to kill a SQLite process during a second rename
on a disposable copy. SQLite 3.46.1 and 3.53.1 both wrote 28 more frames
to the write-ahead log (WAL) before commit. Those frames contained
“Encore session”. Only the next frame made the title visible.

| Chinook capture | WAL bytes | Recovered album title |
| --- | ---: | --- |
| First commit | 16,512 | Live session |
| Second edit on disk | 131,872 | Live session |
| Second commit | 135,992 | Encore session |
| Copy missing the last byte | 135,991 | Live session |
| Copy with one bit flipped in the last byte | 135,992 | Live session |

The last two rows use damaged copies of the second commit. On all five
inputs, RattleSQL’s offline checkpoint matched SQLite byte for byte.
The checked CLI matched all 16 queries on each SQLite backup. This test
covers process crashes and simulated damage. Power loss is outside its scope.

### A rollback that leaves bytes behind

In a second run, SQLite rolls back the “Encore session” edit to a
savepoint, then renames the album “Studio session”. Releasing the
savepoint leaves the outer transaction open. Kill the writer then
and the title is still “Live session”.

| Stop or copy | WAL bytes | Recovered album title |
| --- | ---: | --- |
| After RELEASE | 115,392 | Live session |
| After COMMIT | 115,392 | Studio session |
| Copy ending at the new commit | 41,232 | Studio session |

The log stayed the same size. SQLite reused space for the commit
and left 18 old frames at the end. Removing those frames from a
test copy made no difference to either checkpoint or any of the
16 query results. These measurements used an eight-page cache
for the savepoint runs on SQLite 3.46.1 and 3.53.1.

**Open discrepancy with a three-page cache.** On this fixture,
the 3.46.1 writer reported a successful commit but restart returned
“Live session”. The 3.53.1 writer produced “Studio session”.
Both SQLite versions and offline RattleSQL replay agreed on each
captured log. The cause is unresolved. This separate check fails
if the replacement is missing. Run it after `make wal-catalogue`
with the Python interpreter linked to the SQLite version of interest.

```sh
RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions \
  PYTHONPATH=transactions python3 tools/wal_catalogue.py --tiny-cache
```

To compare two builds, pass the path to a second Python interpreter.
Each reader gets a fresh database and WAL without a shared-memory file.
The command checks all eight checkpoints and exits with an error if
any restart loses the replacement, even when the replay bytes agree.

```sh
RATTLESQL_TX=bazel-bin/transactions/transactions PYTHONPATH=transactions \
  python3 tools/wal_cross.py /usr/bin/python3
```

Add `--small` to replace Chinook with two rows, one artist and one
album. The same writers and readers produced these results on restart.
Each column counts the four writer/reader pairs that kept “Studio session”.

| Starting database | Eight cache pages | Three cache pages |
| --- | ---: | ---: |
| Two rows (12,288 bytes) | 4/4 | 4/4 |
| Chinook (1,007,616 bytes) | 4/4 | 2/4 |

The small fixture does not reproduce the discrepancy. It differs in
schema and data as well as size, so this comparison cannot isolate a cause.

### Stop and retry a query

`make preview-upgrade` repeats 16 Chinook queries on 71 snapshots in
Python and Node. A separate test keeps each driver running on the same
file through two crashes. SQLite does all writes and recovery.

| What happened | What the application sees |
| --- | --- |
| Writer killed after flushing uncommitted changes | Open fails before the first column or row |
| SQLite recovers the file | Original artist and album |
| Writer killed at a [blocked commit](../docs/transactions.md#when-a-commit-returns-busy) | Open fails again, even though the database bytes never changed |
| SQLite retries both edits and commits | AC/DC (live) and Live session |
| SQLite rolls back a rename to the original titles | Both edits remain visible |
| SQLite commits that rename | All 16 results return to their original values |

Four queries change after the retry. The other twelve must stay identical.
Each step checks both buffered and streaming calls across all four driver
and library combinations.

### Can a missing journal turn NULL into text?

Yes. In the [notes experiment](../transactions/upgrade_cases.py), note 1
has a stored NULL in `label`. SQLite starts dropping that column and
flushes the rewritten records before commit. The schema page still
declares the column with the default `'雪''s'`.

| What SQLite opens | Integrity check | `SELECT label FROM notes WHERE id=1` |
| --- | --- | --- |
| A private copy of the database alone | ok | `雪's` |
| The original with its journal, after recovery | ok | NULL |
| A separate committed drop | ok | No such column |

Keep the journal beside the database. A byte image taken during a write
cannot tell a driver that recovery is pending. Only SQLite opens the
detached control in this test.

`make preview-upgrade` checks eight stages with the published v0.2.0 SDK
and local builds. Each Python and Node process stays alive across recovery,
a retry that adds the column, its removal and independent crash controls.
It checks saved images again after later changes. C tests both headers
against both libraries in fresh processes. On both interrupted paths all
pairings must return `RSQL_OPEN` before any callback for columns or rows.

On closed copies, the current library reads both schema queries and the
three notes, including the signed 64-bit rowid limits. The released library
reads the original table and the table after the drop. It returns `RSQL_SQL`
for the schema queries and for reads requiring the new default. The
[storage checks](../docs/transactions.md#indexed-notes) compare the
recovered bytes before either driver retries.

### When is it safe to retry?

The same Python and Node processes stay open while SQLite switches the
file to WAL mode. We rename the album twice, once on each side of a
[TRUNCATE checkpoint](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/tests/integration/wal/test_checkpoint.rs#L167-L210).

| SQLite action | Main file alone | SQLite with its log | RattleSQL |
| --- | --- | --- | --- |
| Commit first rename | Original title | Live session | Refuses path |
| Checkpoint, leaving a zero-byte log | Live session | Live session | Refuses path |
| Commit second rename | Live session | Encore session | Refuses path |
| Close the last connection | Encore session | Encore session | Refuses path and image |
| Reopen a reader and try DELETE mode | Encore session | Switch returns busy | Refuses path |
| End the read transaction but keep the connection | Encore session | Still busy | Refuses path |
| Close the reader and retry on the same SQLite connection | Encore session | Switch succeeds | Reads Encore session |

SQLite 3.46.1 and 3.53.1 both needed the reader to close. We checked
the live edits on separate SQLite copies with and without the log. The drivers never
receive detached bytes from a live database. After conversion, all 16
queries match the second commit on the same path and its new image.
A copy saved before WAL mode still gives the original answers.

### Competing edits

Fifty-six snapshots follow [competing catalogue edits](../docs/wal.md#when-a-retry-needs-a-new-snapshot)
from a stale read through a retry and restart. Killing the second writer
[before or after commit](../docs/wal.md#kill-the-retry-writer) changes which title survives.
The tests follow [a new writer’s edit](../docs/wal.md#can-another-writer-take-over)
through restart and [WAL reuse](../docs/wal.md#one-new-frame-60-old-ones).
After [two edits](../docs/wal.md#two-commits-on-the-same-page), each driver
must match the older reader on a truncated copy and the newer reader on restart.
At [both checkpoint stops](../docs/wal.md#one-frame-checkpointed-zero-bytes-changed),
a restart with the complete log must recover the second edit, even when
the [first edit changed the artist](../docs/wal.md#same-checkpoint-count-different-file).
For [damaged logs](../docs/wal.md#one-byte-decides-which-title-survives), both drivers
read SQLite’s recovered backup and must match the first reader on all 16 queries.

For the two-album query, each driver stops at the
column names, stops after one row, then raises an exception in the row
callback on a third run. The caller must receive that same exception.
Retrying must return both albums in order with SQLite’s values and types.
The checks cover paths and byte images.

### Replacing a snapshot

Suppose a catalogue refresh arrives after you stop reading the first
album. Which title will you see when you retry?

| Source | First album on retry |
| --- | --- |
| Saved bytes | Retry remaster II |
| Closed WAL-mode file at the same path | `RSQL_OPEN` before any columns or rows |
| Standalone backup at the same path | Retry remaster III |
| Missing path | `RSQL_OPEN` before any columns or rows |
| Original file restored | Retry remaster II |

`make preview-upgrade` runs four pairs of recovered Chinook backups in
Python and Node. After cancellation, each driver gets a closed WAL-mode
copy of the new catalogue, then a standalone backup with the same rows.
All files have the same size and modification time. Both drivers reject
the WAL-mode path and bytes, then return both albums from the backup
with SQLite’s values and types. No process restart is needed.

What if a refresh renames `Album.Title` to `Label`? The same test uses
SQLite to rename the column in four private copies. The old query fails
with `RSQL_SQL` before any callbacks. Both drivers read `Label` and
report the new header for `SELECT *`. Restoring the original file makes
`Title` work again. Saved bytes retain their own schema.

In Python, a failed `execute` clears that cursor’s rows and column names.
A separate cursor keeps its original column names and buffered rows.

The engine on `main` also reads [older rows after ADD COLUMN](../docs/cli.md#reading-rows-written-before-add-column).
On a separate Chinook copy, the upgrade check adds columns with no default,
`DEFAULT NULL` and `DEFAULT (NULL)`. Both drivers read NULLs on the untouched
album. On the updated album they distinguish integer 0 and the text `'NULL'`
from SQL NULL. Two more columns use the signed 64-bit limits as defaults.
The original album returns both limits. The edited album returns NULL
and zero. With `label TEXT DEFAULT 'O''Brien 🎵'`, both drivers return
`O'Brien 🎵` on the original album and SQL NULL on the edited one.
The same test reads `X'00FF80'` and `X''` as Python `bytes` and Node
`Buffer` values, then binds the three bytes to find the untouched album.
The checks cover paths and saved bytes.
The v0.2.0 engine still rejects short records.

Replace only standalone snapshots between calls. Keep a byte image if
several queries need the same version. The reader takes no locks.

Both drivers refuse live paths even with a zero-byte WAL.
After SQLite closes, the WAL disappears but the database header still
specifies WAL mode. Both drivers reject the path and byte image with
`RSQL_OPEN` before returning columns or rows.

Use SQLite to [make a snapshot](../docs/cli.md#make-a-snapshot). Copying
the database alone passed `integrity_check` here and lost both renames.

### Crash recovery during an upgrade

A transfer starts with 70 credits on Titan and 30 on Europa. Move 40
credits, kill the writer and open the file. A copy missing its journal
can pass SQLite’s integrity check with **60, 100 or 140 credits**.

Keep the journal beside the database. `make preview-upgrade` tests all
[12 stops in the demo](https://rattlesql.dev/?cut=debit#crash) and three
SQLite crashes. At 11 stops a journal exists. Every C, Python and Node
pairing returns `RSQL_OPEN` before delivering columns or rows and leaves
both files unchanged. SQLite performs the final recovery.

| Last completed step | Titan after recovery | Europa after recovery |
| --- | ---: | ---: |
| SQLite flushed the debit or both updates | 70 | 30 |
| RattleSQL wrote the debit or synced both updates | 70 | 30 |
| Recovery restored just Titan before a second crash | 70 | 30 |
| RattleSQL deleted the journal to commit | 30 | 70 |

At two early stops SQLite leaves a draft journal in place. The drivers
still refuse the path. Use SQLite’s backup API to get a clean snapshot.
The test reads all 15 outcomes from clean paths, including those two
backups. Python and Node also read the closed images.

Never pass a detached database image to a reader
when a journal may be needed. [Experiment](../docs/transactions.md#a-second-crash-during-recovery)

## Local upgrades

To repeat the [upgrade test](../tools/binding_upgrade.py), build the last
[integer-only packages](https://github.com/RattleSQL/RattleSQL/commit/585941e)
in a separate directory. Use a checkout with that revision in its history.
The builds need the toolchain and pinned dependencies. Installation is offline.

```sh
base=$(mktemp -d)
git archive 585941e97ca931dc72942722daccd796ae4f435ae1e779fa3b39321f245aada9 | tar -x -C "$base"
make -C "$base" bindings-wheel bindings-node
RATTLESQL_PREVIOUS="$base/.local" make bindings-upgrade
```

Only supply packages you trust. Two local builds used the same dev0 version.
The test checks the old driver source digests, compares the two old libraries
and inspects the Node bridge with `nm` before it loads the old code.
It installs both previous packages
in a temporary directory. It runs the old Python module and compiled Node
bridge against both versions of the shared library, then upgrades the
packages in place, queries text, BLOB and NULL values, and removes them.
With the new engine, both generations read an integer IN subquery through
a CTE, cancel after the first row, and repeat the query. They also reject
an unknown output. The new drivers check the `RSQL_SQL` error code.
The reverse check puts the old engine under the new drivers. It lacks
`rattlesql_select_v1`. Python raises `ImportError` and Node throws
`ERR_DLOPEN_FAILED` at import. Check `RATTLESQL_LIB` in Python or
`LD_LIBRARY_PATH` in Node if the loader finds another copy of the library.
Each step starts a fresh process. Restart your application after upgrading.

This checks a local upgrade from Python package `0.0.dev0` to `0.0.dev2`
and Node package `0.0.0-dev.0` to `0.0.0-dev.2`. No registry is involved.
The checks passed on CPython 3.10–3.14 and Node 22.14 and 24.22 on Linux x86-64.
Compatibility beyond these reads remains untested.

## Can Python save a row?

The installed package is read-only. On main, `make update-preview` runs
a separate writer on a private, throwaway SQLite file. Try the
[queue demo](../docs/update.md#finish-a-job-on-main) with one table leaf
and one index leaf. Both pages can be reused after the last job finishes.
Keep the change counter with each read. After a [lost reply](../docs/transactions.md#draining-and-refilling-a-queue),
a different job can have the same ID and priority.

## Shadow mode

Which queries can RattleSQL answer for an application that uses SQLite?
Try the opt-in Python module with a disposable application database.
SQLite runs the application, including all writes. The native reader sees only
a private copy. Use the v0.4.0 SDK wheel or a checkout, with Python's
`sqlite3.Connection.serialize` (usually 3.11+). Here is a checkout example.

```sh
make bindings
PYTHONPATH=bindings python3 - <<'PY'
from contextlib import closing
import rattlesql.shadow as sqlite3

with closing(sqlite3.connect(":memory:")) as db:
    db.executescript("CREATE TABLE notes(body TEXT); INSERT INTO notes VALUES ('draft');")
    db.execute("UPDATE notes SET body = ?", ("ready",))
    print(db.execute("SELECT body FROM notes").fetchall())
    db.rollback()
    print(db.execute("SELECT body FROM notes").fetchall())
    print(db.shadow_report())
PY
```

SQLite returns `ready` and then `draft`. The report groups both reads under
`SELECT ? FROM ?`. It keeps counts in memory. No SQL text, identifiers, parameter
values, result rows or error messages are saved to the report. The module sends
nothing over the network.

- **Same** means the names, values and types matched. Without an outer ORDER BY
  it compares multisets, so repeated rows still count. Ties under ORDER BY can
  differ. Use a unique tie breaker for a reproducible order.
- **Different** means both reads finished and at least one comparison failed.
  SQLite's rows and exceptions still reach the caller unchanged.
- **Refused** includes [native errors](#diagnostics), snapshot failures, unsupported
  bindings or conversions, and unfinished reads. Check `reasons` before counting
  engine refusals. Drain the cursor with iteration or `fetchall()`. One `fetchone()`
  that returns a row leaves the result unconfirmed. The wrapper never fetches ahead.
  The `python` flag groups calls to registered functions separately.

The [implementation](rattlesql/shadow.py) observes SELECTs through `execute`,
including WITH queries. Statements inside `executescript` and independent cursor
factories bypass it. Use one connection per thread. It serializes the main database
on each read. Unchanged bytes reuse the last copy. A WAL snapshot is converted
to DELETE mode by SQLite in a private temporary directory, then removed.
Serialization may add page-count statements to SQLite traces. Allow time and memory
for the database and the shadow result. Temporary tables, attached databases,
custom converters and connection-specific SQL settings can make a comparison
inapplicable. This is a diagnostic for trusted inputs.

Run `make bindings-test bindings-wheel` for cursor behavior, live WAL changes,
uncommitted writes and [the installed import](../tools/python_wheel.py). See [SQLAlchemy, Django and Wagtail](../docs/applications.md).

### Which operation failed?

On main, give a task a local variable and label the operations you want
to compare. Use [shadow mode](#shadow-mode) for the connection.

```python
import rattlesql.shadow as shadow

with shadow.task() as report:
    with report.operation("lookup"):
        db = shadow.connect("snapshot.db")
        try:
            db.execute("SELECT name FROM moons WHERE id = ?", (128,)).fetchall()
        finally:
            db.close()
print(report.report())
```

The report groups attempted SELECT comparisons across shadow connections
by `setup`, `lookup`, `load`, `rank`, `aggregate` or `other` (default).
It contains counts and fixed reason codes. It omits query shapes,
identifiers and data. The innermost scope at execution gets the outcome,
even when rows are fetched later. Drain cursors before interpreting
`incomplete`. A failed SQLite statement or an unobserved query is absent.
SQLite still serves every result. [Try the Optuna check](../tools/optuna_report.py).

## Python cursors

```python
from contextlib import closing
import rattlesql

with closing(rattlesql.connect(".local/corpus/Chinook_Sqlite.sqlite")) as db:
    cur = db.execute("SELECT TrackId, Name FROM Track ORDER BY TrackId LIMIT ?", [3])
    print([field[0] for field in cur.description])
    for track_id, name in cur:
        print(track_id, name)
```

`connect(path)` checks the snapshot and reopens it for every statement.
Keep the file unchanged during a query. Rows buffered by an earlier
`execute` keep their original values across [snapshot replacement](#replacing-a-snapshot).
`connect_image(image)` retains
immutable bytes. Neither connection holds a file descriptor between calls.

Use `db.cursor()` to reuse a cursor. Each `execute` buffers all rows, so a
late error leaves no partial result. Iterate, or use `fetchone()`, `fetchmany(n)`
and `fetchall()`. The default batch size is `cursor.arraysize`, initially
one. Zero requests all remaining rows. A negative size is rejected.
`description` has the seven fields used by Python’s sqlite3, including
names for empty results. Closing a connection invalidates its cursors.

This is a single-threaded, read-only subset of Python’s DB-API.
The same [parameter rules](#parameters) apply to cursors and direct queries.

On main, [inspect columns](../docs/cli.md#inspect-table-columns) with
`rattlesql.query(path, "PRAGMA table_xinfo(notes)")`. A cursor exposes
the result names through `description` even for a missing table.

## Parameters

Bind plain `?` parameters in SQL order. On main you can reuse a value by
[numbering its slot](../docs/cli.md#numbered-parameters). For example,
`SELECT ?2,?1,?2` with `[3, "hello"]` returns `[("hello", 3, "hello")]`.
The engine keeps values separate from SQL.

```python
sql = "SELECT ArtistId FROM Artist WHERE Name = ?"
print(rattlesql.query(".local/corpus/Chinook_Sqlite.sqlite", sql, ["AC/DC"]))
# [(1,)]
```

| Python | C tag | Where it works |
| --- | --- | --- |
| `int` | `RSQL_INTEGER` | Signed 64-bit integer comparisons, LIMIT and OFFSET |
| `str` | `RSQL_TEXT` | UTF-8 text equality, inequality, IN lists, LIKE and GLOB |
| `bytes`, `bytearray`, C-contiguous `memoryview` | `RSQL_BLOB` | BLOB equality, inequality and IN lists |
| `None` | `RSQL_NULL` | `column = ?` matches no rows, including rows with NULL |

The reader copies BLOB parameters before the first callback. Pass the buffer as one value
in a sequence, for example `[memoryview(data)[1:5]]`. A strided view must be copied first
with `.tobytes()`. The database image itself still requires immutable `bytes`.

Text and BLOB equality supports TEXT, BLOB or untyped columns with BINARY
collation. A [covering index](../docs/indexes.md#text-and-blob-parameters) can
answer lookups for the key and rowid. Other columns can be fetched from the table by rowid.
Storage classes must match. For example, `b"Titan"` and `"Titan"`
are different, and a zero byte in either value is significant. A [window key](../docs/cli.md#window-collations)
can use NOCASE or RTRIM independently of these lookups. Implicit conversions between
text and numbers and REAL parameters are unsupported.
On main, [`column IS ?`](../docs/cli.md#binding-null) with `None` selects the missing values.
Use the same expression in [SELECT](../docs/cli.md#sorting-by-a-match) for an integer flag.
The CLI accepts `null` for NULL and `text:VALUE` for text.
LIKE ignores ASCII case. GLOB is case sensitive. Both stop at the first zero byte.
`SELECT CAST(? AS INTEGER)` accepts a text or BLOB parameter with a decimal prefix.

## Streaming and direct queries

`query(path, sql, params=())` returns a list of tuples. Values are
`None`, `int`, `float`, `str` or `bytes`. A native error raises
`rattlesql.OperationalError` with a [code](#diagnostics).

`visit(path, sql, on_row, params=())` calls a function for each tuple.
Return `False` from the callback to stop. The result is `True` on completion
or `False` on cancellation. Exceptions from the callback stop the scan and
are re-raised in Python. A later error can follow earlier rows.

Pass `on_columns=callback` to either visit function to get the column names
as a tuple. Successful preparation calls it once, even for an empty result.
It can return `False` to stop before the table scan.

```python
def show(row):
    print(row[0])

path = ".local/corpus/Chinook_Sqlite.sqlite"
rattlesql.visit(path, "SELECT Name FROM Track ORDER BY TrackId LIMIT ?", show, [3], on_columns=print)
```

## Stop a long scan

A count can read thousands of pages before returning a row. Both visit
functions accept `on_progress` to interrupt that work. This example lets
the query visit at most 64 data pages.

```python
done = rattlesql.visit(
    path, "SELECT count(*) FROM Track", print,
    every=8, on_progress=lambda pages: pages < 64,
)
```

The first callback comes after eight visits, just before the ninth. It
runs again before visit 17, and so on. There is no final notification.
Visits include overflow links and exclude the schema. A handler returning
`False` stops execution and makes the visit return `False`. An exception
propagates to the caller. The default interval is one visit when a
callback is supplied. This is cooperative cancellation, with no timeout
on a single read or on opening a file.

## Query bytes in memory

Use `query_image(image, sql, params=())` or
`visit_image(image, sql, on_row, params=())` when you already have a
complete database as Python `bytes`. For example, on Python 3.11+ with
SQLite serialization enabled, try this without creating a file.

```python
import sqlite3
import rattlesql

db = sqlite3.connect(":memory:")
db.executescript("""
    CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT, planet TEXT);
    INSERT INTO moons VALUES (128, 'Titan', 'Saturn');
""")
image = db.serialize()
db.close()

print(rattlesql.query_image(image, "SELECT * FROM moons WHERE id=?", [128]))
# [(128, 'Titan', 'Saturn')]
```

The C equivalent is `rattlesql_query_image_v0`. Both adapters copy the
entire image once per call. Use the path API for large files.
Supply a trusted, consistent snapshot in rollback journal mode. There is
no path to check for a journal. [A file copied during a transfer](../docs/transactions.md)
can pass integrity checks with 60 credits where there should be 100.

## Offset-only reads

On main, SQLAlchemy 2.0.41's SQLite dialect emits `LIMIT ? OFFSET ?` with
`[-1, 2]` for `.offset(2)`. Pass those integers unchanged. Both SDKs run
the [compiled notes query](fixture.py) on a closed file and its byte image.
They compare labels, typed values and order with SQLite, including a page
past the last note. See the [Chinook example](../docs/cli.md#offset-only-reads)
for a second query. These tests replay the SQL directly. They do not install
a SQLAlchemy driver or run schema discovery.

## Diagnostics

Use `error.code` in Python or Node. The C function `rattlesql_select_v1`
passes the corresponding constant to its optional error callback. For
example, `LIMIT NULL` and `LIMIT ?` bound to NULL both fail. The
first is an SQL error and the second is a binding error.

| Code | Where the query failed |
| --- | --- |
| `RSQL_ARGUMENT` | Invalid C arguments, such as a missing row callback |
| `RSQL_OPEN` | Opening the source, checking its header or reading the schema |
| `RSQL_SQL` | Reading the statement, resolving names or planning the query |
| `RSQL_BIND` | Decoding parameters or checking their types, ranges and count |
| `RSQL_READ` | Executing the statement, possibly after earlier rows |

These codes identify stages in RattleSQL. Language-level validation can
raise a local type or range error before the engine runs. Exceptions
raised inside callbacks keep their original type.

## Lifetime and errors

* In Rattle, `Database::open` reads the schema once. `prepare`, `prepare_with`
  and `prepare_typed` produce a reusable statement borrowing the database.
  Preparation copies retained parameters.
  `execute` steps through rows and returns counters. Returning an error
  from the consumer stops traversal. Drop the statement and database
  to release resources. A text or BLOB slice lives only for the callback.
* The [C functions](rattlesql.h) open, prepare, execute and close
  on each call. Keep inputs valid and unchanged throughout. A callback
  borrows a contiguous row of fields. Text is UTF-8 and can contain NUL.
  Copy any retained data before returning. Never unwind, longjmp, free
  engine memory or unload the library. The linker sets NODELETE.
* `rattlesql_select_v0` accepts `RSQL_PATH` or `RSQL_IMAGE`. Its optional
  column callback gets one row of text fields before the data callback.
  `rattlesql_select_typed_v0` adds `rsql_parameter` descriptors and a shared
  byte buffer. Offsets and lengths are checked before opening the database.
  The original integer calls remain available. `rattlesql_select_v1`
  accepts the same typed inputs, a diagnostic with a code, and an optional
  progress callback. Pass `0, NULL` to disable progress.
* Status 0 means completion, 1 indicates an error and 2 means the callback
  stopped the scan. Column, row and progress callbacks can cancel.
  Cancellation never triggers a diagnostic.
  [The C test](test_consumer.c) exercises all three statuses and the layout.

There are no persistent foreign handles, asynchronous interrupts or
transaction APIs. This interface can change.

## What was checked

`make proof-wire` checks the [parameter slice](../wire/src/lib.rt) for every valid
input buffer and every pair of offsets and lengths. A range succeeds exactly
when it fits and returns exactly the requested bytes. At the end of the
buffer, an empty range succeeds. Beyond it, even an empty range fails.

`make mutation` changes the helper to return the right number of bytes
from offset zero. Given `IoTitan`, offset 2 and length 5, this would return
`IoTit` instead of `Titan`. Rattle rejects the change on the contents clause.
This proof assumes a valid input slice. It cannot check a C pointer or
guarantee that the caller keeps its memory alive.

`make verify` checks the native Rattle executable with the engine.
The [foreign adapter](src/lib.rt) is a separate **unproved** target.
Rattle's [foreign call rules](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/abi/ffi/README.md#a-library)
require a different link for this shared object. No verdict covers the
library loaded by Python. Its callers must uphold the C contract.

`make bindings-test` builds the shared library and C consumer and runs
the Python tests. Python and Node share [2,018 parameter and schema cases](fixture.py)
compared with SQLite 3.46 or later, 933 rejected queries and 129 data errors.
For grouped scans, [Python](test_parameters.py) checks the value and type of
each key on 2,376 pages. SQLite can group 1 and 1.0 together and return
either an integer or a float depending on which row supplied an extremum.
For UNION ALL, [Python](test_parameters.py) checks 3,072 pages and 5,000 orders
with mixed storage classes.
It also compares 18,000 JSON queries, 5,000 pairs
of numeric aggregates and 2,048 [filtered pairs](../docs/dialect.md#subtracting-filtered-counts)
on byte images. These include duplicate JSON keys, empty inputs and
groups with only NULL values. [One test](test_reopened.py) kills a separate Rattle writer
at each of the 12 transfer stops. The path API refuses a file with a journal
before returning any rows. After recovery the test checks both balances
against SQLite. It also checks indexed edits, rollback, a second crash
during recovery and a lost reply. Python and Node also read the same
[interrupted index split](../docs/transactions.md#tied-priorities) from files and byte images.
Both check membership and grouped counts after a [descending index](../docs/transactions.md#descending-priorities)
splits and after it shrinks back to one leaf. They check
[22 recovery stops and six partial writes](../docs/transactions.md#interrupted-queue-recovery).
To use the checked writer, run
`make crash-verify` then `RATTLESQL_TX=bazel-bin/transactions/transactions make bindings-test`.

[Python threads](test_overlap.py) and [Node workers](node/overlap.js)
read independent ranges of one closed snapshot. Four calls rendezvous at
the column callback and the first row. Across 16 rounds each takes a
turn cancelling, throwing, running a nested query or reading all rows.
The tests check SQLite results, exception identity and open database
handles after the workers exit. They do not share a cursor or connection
across threads and do not run with a writer.

Use `RATTLESQL_BIN=bazel-bin/rattlesql make bindings-corpus`
after `make verify` to compare both the checked CLI and native Python rows
with SQLite. With both streaming callbacks and cursors, paths and images
matched SQLite 3.53.1 on all 91 SQL statements in the
[corpus](../docs/corpus.md), including names and types.
Physical inspection commands are CLI only. Measure the Linux x86-64 library alone with
`wc -c bazel-bin/bindings/librattlesql.so`.
