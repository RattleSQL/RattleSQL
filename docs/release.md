# RattleSQL v0.1.0

[Download the release](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.1.0)
for Linux x86-64 with AVX2. Run the following in a new directory.

```sh
url=https://github.com/RattleSQL/RattleSQL/releases/download/v0.1.0
name=rattlesql-v0.1.0-linux-x86_64
curl -fLO "$url/$name.tar.gz"
curl -fLO "$url/$name.tar.gz.sha256"
sha256sum -c "$name.tar.gz.sha256"
tar -xzf "$name.tar.gz"
"./$name/rattlesql" --version
"./$name/rattlesql" --varint 81002a
```

The expected SHA-256 for the 210,095-byte archive is
`3fb6af0aacf00a315fcd722fda628e9cae1e156034e8cee60ac388da72b3cab2`.
The probe returns `{"value":128,"next":2}`. The archive contains a static
native executable, the CLI guide and third-party notices.

Use **trusted, closed, standalone UTF-8 snapshots in rollback journal mode**.
This experimental reader does not lock, write, replay a WAL or recover files.
See the [tagged CLI guide](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/cli.md)
for snapshot preparation, the SQL subset, JSON representation and errors.

## Evidence for this tag

* [Source at 9c7680b](https://github.com/RattleSQL/RattleSQL/tree/v0.1.0)
  and [GitHub's checked build](https://github.com/RattleSQL/RattleSQL/actions/runs/50558317758).
  A separate local build produced a byte-identical archive. The public download
  matched the staged digest. The executable was tested again after extraction.
* The release passed 35 tests, four intentional proof failures, all eight page
  sizes, a million-row workload and the demo. The [public corpus at this tag](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/corpus.md)
  covered 91 SQL comparisons, 13 raw scans and three schema inspections.
  Local comparison used SQLite 3.53.1. GitHub used SQLite 3.45.1.
* The [decoder proof](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/varint.md)
  covers every byte slice and starting offset under the stated model. SQL
  behavior and file I/O have differential tests, with no general equivalence proof.

The main branch continues development. In particular, projection of overflow
columns, compact visited-page tracking and direct index inspection postdate
this release. Use the tagged source to reproduce these release checks.

## Which build does what?

| Capability | v0.1.0 | Main CLI and drivers | Separate experiments |
| --- | --- | --- | --- |
| Read a closed snapshot | CLI | CLI, C, Python and Node | [Backup helper](cli.md#make-a-snapshot) uses SQLite |
| Run a SELECT | [Released subset](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/cli.md) | [36 application queries](dialect.md) across CLI, Python and Node | [358 pinned statements](dialect.md#reproduce) tested with the CLI |
| Create a database | No | No | [Fixed schemas](../writer/README.md) on stdout |
| Edit and roll back | No | No | [Disposable files](transactions.md#reusing-a-database) with exclusive locks |
| Hold a read lock | No | No | [Private indexed fixture](transactions.md#holding-a-read-lock) only |
| Recover a WAL | No | No | [Captured bytes](wal.md) only |

Rattle checks the [varint decoder](varint.md) and selected storage
contracts. The [rollback model](transactions.md#what-the-checker-establishes)
assumes correct sync and replay. The full SQL engine, locking protocol,
WAL recovery and language adapters rely on tests.

## Compatibility with main

Run `make compatibility` on Linux x86-64 with the [preview prerequisites](../bindings/README.md#offline-preview).
It downloads the v0.1.0 archive and the pinned [public inputs](corpus.md)
on first use. Each run checks their SHA-256 digests. The [comparison](../tools/compatibility.py)
uses the published executable, a checked build of main and fresh installations
of the experimental Python wheel and npm package. The two adapters are unproved.
The test uses the executable and [backup helper](../examples/snapshot.py)
extracted from the [offline preview](../bindings/README.md#offline-preview).
Run `make preview` to build it locally. This development archive is separate
from the v0.1.0 download.

| Probe | v0.1.0 CLI | Main CLI | Python and Node |
| --- | --- | --- | --- |
| 91 shared SELECTs | Match | Match | Match on files and images |
| Schema, table list and 13 raw scans | Match | Match | No physical inspection API |
| Physical index inspection | Rejected | 128,542 entries match | No physical inspection API |
| Integer parameter and forced covering index | Rejected | Match | Match |
| Keyed self join and grouped counts | Rejected | Match | Match |
| DELETE, ambiguous self join, unknown column, negative LIMIT | Rejected | Rejected | Rejected |
| WAL header, UTF-16 query, truncated file | Rejected | Rejected | Rejected |
| Closed SQLite backups before and after a WAL commit | Match | Match | Match |
| Visible WAL or rollback journal | Rejected | Rejected | Rejected on paths |
| Linked name hiding a hot journal | Shows 60 | Rejected | Rejected on paths |

A match covers the tested rows, order and value types. Both drivers
also returned the expected column names, even when there were no rows.
The local run used SQLite 3.53.1, CPython 3.12.14 and Node 24.22.3.
The [GitHub run](https://github.com/RattleSQL/RattleSQL/actions/runs/50596302878)
at [728e70a](https://github.com/RattleSQL/RattleSQL/commit/728e70a)
passed on SQLite 3.45.1 and Node 22.23.5.

Two builds of that revision on Debian 13 produced byte-identical previews,
including a clean checkout with no compiled outputs. The Ubuntu runner
produced different library and archive digests. Verify a preview with
the checksum from its own build.

The [backup demo](cli.md#a-commit-still-in-the-wal) checks a writer
with uncommitted pages already in the WAL. With SQLite 3.53.1 and 4 KiB
pages, the WAL grew from 4,152 to 131,872 bytes before the second commit.
All four readers saw two rows in the first backup and three in the next.
None needed to interpret a WAL.

The [page-size test](../tests/test_snapshot.py) repeats the backup across
a commit at all eight page sizes, from 512 to 65,536 bytes. A 256 KiB
BLOB is already committed. A 512 KiB BLOB becomes visible in the second
backup. Both CLIs matched SQLite on all 16 snapshots, including the
smallest and largest signed rowids. To repeat with an extracted binary,
set `RATTLESQL_BIN` to its absolute path and run
`python3 -m unittest discover -s tests -p test_snapshot.py`.

For the [interrupted transfer](transactions.md), the test kills a writer
after the debit. A copy of the file alone shows 30 + 30. All four readers
refuse the original path before emitting a row. The database and journal
keep their original bytes and modification times. SQLite rolls back the
original and the experimental RattleSQL recovery tool restores a separate
copy to identical bytes. All four readers then see 70 + 30.

**Use the original path with v0.1.0.** Opening a symlink or a second
hard link can hide the journal. The same test reproduces the incorrect
30 + 30 through both links in the published executable.

On main, [the reader](../src/pager.rt) checks the supplied name and the
resolved target, matching the [SQLite symlink case](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/upstream/symlink.test#L98-L125).
After recovery the symlink returns 70 + 30. Files with multiple hard links
are refused even when clean. An in-memory image never carries a sidecar
check. Only supply a snapshot that is already consistent.
