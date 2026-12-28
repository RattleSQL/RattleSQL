# RattleSQL v0.2.1

[Download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.1) for Linux x86-64 with AVX2.
The standalone CLI runs directly on a closed SQLite snapshot. The experimental
[SDK preview](../bindings/README.md#offline-preview) adds C, Python and Node.js,
a sample database and [offline examples](../examples/preview.md). The adapters
need glibc 2.34 or newer. Their APIs and ABI may change.

```sh
url=https://github.com/RattleSQL/RattleSQL/releases/download/v0.2.1
name=rattlesql-v0.2.1-linux-x86_64
curl -fLO "$url/$name.tar.gz"
curl -fLO "$url/$name.tar.gz.sha256"
sha256sum -c "$name.tar.gz.sha256"
tar -xzf "$name.tar.gz"
"./$name/rattlesql" --version
```

The CLI prints `RattleSQL 0.2.1`. Try the following in the unpacked SDK directory.

```sh
./rattlesql moons.db "SELECT date('2024-02-28','+1 day')"
# ["2024-02-29"]
```

v0.2.0 refused this query. [Compare all 24 examples](https://rattlesql.dev/coverage.html#releases)
or see the [SQL guide](https://github.com/RattleSQL/RattleSQL/blob/v0.2.1/docs/cli.md)
for supported syntax and limits. Try `SELECT name FROM moons ORDER BY id LIMIT -1 OFFSET 2`
on the same database. SQLite skips two rows and returns Titan and Triton.
v0.2.1 rejects the negative limit, even when passed as a parameter.

Use trusted, closed UTF-8 snapshots in rollback journal mode. This release is read-only.
It checks both ends of a symlink for sidecars and refuses files with multiple hard links.
It cannot lock a live file, apply a WAL or recover an interrupted write.

## Checks for v0.2.1

The extracted CLI passed 728 tests, all eight page sizes and the
[million-row workload](measurements.md#a-million-rows). It matched SQLite 3.53.1
on all [24 fixed reads](features.md), up from 15 in v0.2.0. On the
[358 Turso reads](dialect.md#reproduce), 355 matched in order. Three queries
without `ORDER BY` returned the same rows in a different order. v0.2.1 refused
none of the 358, down from 19 in v0.2.0.

An additional regression checks [which type survives a tie](https://github.com/RattleSQL/RattleSQL/issues/1)
when `GROUP BY` reads a descending index. For the two equal keys `3.0` and `3`,
the ascending query returns the integer `3` as SQLite does.

The [CLI build](https://github.com/RattleSQL/RattleSQL/actions/runs/52313134470)
used [49c72f8](https://github.com/RattleSQL/RattleSQL/commit/49c72f86f9c07edd5a85d48a7b522e4aff51ffb4573e02cfdf5a49306dd93c8b).
The [SDK build](https://github.com/RattleSQL/RattleSQL/actions/runs/52314178200)
used [177c63f](https://github.com/RattleSQL/RattleSQL/tree/v0.2.1) and
reproduced the same CLI archive byte for byte. The only changes between
those revisions concern the driver tests. Two queries use ISO week formats
that SQLite added in 3.46. Older SQLite versions return NULL for them.
The [shared fixture](../bindings/fixture.py) compares those queries on 3.46 and later.

The [release checks](../CONTRIBUTING.md#stage-a-linux-release) also compare the
guides, licenses and sample results. C, Python and Node.js matched SQLite
on five lookups each. Both downloads contain the same executable.
The two public archives and their checksum files matched the staged files byte for byte.

| Download | SHA-256 |
| --- | --- |
| [CLI](https://github.com/RattleSQL/RattleSQL/releases/download/v0.2.1/rattlesql-v0.2.1-linux-x86_64.tar.gz) | `8585a7464dd8e004bb010212125ad89c4a1362183b53bd845f545d88270a11c6` |
| [SDK preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.2.1/rattlesql-sdk-preview-linux-x86_64.tar.gz) | `488ae75c6151ba9c1e19137fab669877b7360969129eadcfc214f19ce6da4293` |

## Checks for v0.2.0

The extracted CLI passed 283 tests, the eight page sizes and a million-row
[workload](measurements.md#a-million-rows). The CLI, Python and Node.js
matched SQLite 3.53.1 on 36 [application queries](dialect.md#music-catalogue).
The separate [Turso sample](dialect.md#reproduce) matched 339 of 358 reads.
Three of the matches returned the same rows in a different order. The
remaining 19 queries were refused.

The SDK preview contains the same CLI. Its C, Python and Node examples
matched SQLite on five lookups, including a missing moon and a rowid
larger than JavaScript’s largest safe integer. The [build checks](../CONTRIBUTING.md#stage-a-linux-release)
compare the packaged executables, guides, licenses and checksums.

The [CLI](https://github.com/RattleSQL/RattleSQL/actions/runs/50695890716)
and [SDK](https://github.com/RattleSQL/RattleSQL/actions/runs/50697079301)
were built from [a95c245](https://github.com/RattleSQL/RattleSQL/tree/v0.2.0).
Both archives contain the same checked executable. The public downloads
matched the SHA-256 digests from the two builds.

| Download | SHA-256 |
| --- | --- |
| CLI | `958533ab59876d5a3066755a1a108235066316bad11cd521007eaf91d51443db` |
| SDK preview | `b0a7acd2571e6bccf668418bdbec35afd50cb782665ee3905b4c04e1d5426d63` |

## Comparing releases

The three Linux releases ran the same SQL on the same snapshots.
**v0.2.0 and v0.2.1 both matched SQLite on all 36 requests.** v0.1.0
matched four lookups and refused the other 32 before returning any rows.

| Application | v0.1.0 matches | v0.2.0 matches | v0.2.1 matches |
| --- | ---: | ---: | ---: |
| [Chinook](../site/catalogue.json) | 3/16 | 16/16 | 16/16 |
| [Issue tracker](../site/workloads.json) | 1/10 | 10/10 | 10/10 |
| [Airport directory](../site/workloads.json) | 0/10 | 10/10 | 10/10 |

These are application examples. For a wider SQL sample, see the
[358 Turso queries](dialect.md#reproduce).

Run `make release-compare` on Linux x86-64 with AVX2, glibc 2.34+, a C compiler,
pkg-config, Python with pip and venv, Node.js and npm. The test verifies the
five archive digests and installs both SDKs offline. The v0.1.0 CLI predates
parameters, so all three CLIs get SQL literals. SQLite gets the original bound
request. A mismatch in value, type or order fails the test. A second pass uses
parameters through the CLI, Python and Node.js for both SDK releases. Both
drivers also check column names and run from paths and byte images.
The counters for [v0.2.0](../tools/v0.2.0-work.json) and [v0.2.1](../tools/v0.2.1-work.json)
preserve the rows, page visits and records decoded for each release.
The [live results](https://rattlesql.dev/coverage.html) track the current reader.

### Page visits and memory

The [Linux probe](../tools/peak.c) takes the median of three fresh CLI
processes per query. Peak resident memory includes the executable.
Page visits exclude the schema. The three releases visited the same number
of table pages on each query. v0.2.1 used more memory than v0.2.0 on this host.

| Query | Page visits | v0.1.0 peak KiB | v0.2.0 peak KiB | v0.2.1 peak KiB |
| --- | ---: | ---: | ---: | ---: |
| Chinook track 1 | 2 | 296 | 1,644 | 2,984 |
| Event 999,999 | 5 | 168 | 1,644 | 2,984 |
| Count all events | 204,076 | 2,216 | 1,772 | 2,984 |

This run of `make release-compare` used SQLite 3.53.1, Linux 6.18.64 and an
Intel Xeon Platinum 8573C. The [event table](../tools/footprint.py) has one
million rows on 512-byte pages. All three CLIs counted cells without decoding
records. Memory depends on the host and which executable pages become resident.

The [earlier run](https://github.com/RattleSQL/RattleSQL/blob/v0.2.1/docs/release.md#page-visits-and-memory)
compared v0.1.0 and v0.2.0 on an AMD EPYC 9V74.

## Previous release · v0.1.0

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

### Evidence for v0.1.0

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

Use the v0.1.0 tag to reproduce these checks. Version 0.2.0 adds projection of
overflow columns, compact visited-page tracking and direct index inspection.

## Which build does what?

| Capability | v0.1.0 | v0.2.x and main | Separate experiments |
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
uses the v0.1.0 executable, a checked build of main and fresh installations
of the experimental Python wheel and npm package. The two adapters are unproved.
The test uses the executable and [backup helper](../examples/snapshot.py)
extracted from the [offline preview](../bindings/README.md#offline-preview).
Run `make preview` to build the current branch locally. To repeat a release comparison,
run `make compatibility` from the corresponding v0.2.x tag.

| Probe | v0.1.0 CLI | Main CLI | Python and Node |
| --- | --- | --- | --- |
| 91 shared SELECTs | Match | Match | Match on files and images |
| Schema, table list and 13 raw scans | Match | Match | No physical inspection API |
| Physical index inspection | Rejected | 128,542 entries match | No physical inspection API |
| Integer parameter and forced covering index | Rejected | Match | Match |
| Keyed self join and grouped counts | Rejected | Match | Match |
| Negative LIMIT | Rejected | Match | Match |
| DELETE, ambiguous self join, unknown column | Rejected | Rejected | Rejected |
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
30 + 30 through both links in the v0.1.0 executable.

In v0.2.x and on main, [the reader](../src/pager.rt) checks the supplied name and the
resolved target, matching the [SQLite symlink case](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/upstream/symlink.test#L98-L125).
After recovery the symlink returns 70 + 30. Files with multiple hard links
are refused even when clean. An in-memory image never carries a sidecar
check. Only supply a snapshot that is already consistent.
