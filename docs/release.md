# RattleSQL v0.4.0

[Download v0.4.0](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.4.0)
for Linux x86-64 with AVX2. The CLI, SDK, PyPI and npm readers remain
read-only. Use the [separate writer preview](update.md) on disposable
files only. Drivers require glibc 2.34+ and Python 3.10+ or Node.js 22+.

| Download | Guide | SHA-256 |
| --- | --- | --- |
| [Standalone CLI](https://github.com/RattleSQL/RattleSQL/releases/download/v0.4.0/rattlesql-v0.4.0-linux-x86_64.tar.gz) | [Read a snapshot](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/cli.md) | `76f70c57459681f4f0b9ec87c1760561168a31190157252dffe595279ec9271b` |
| [SDK preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.4.0/rattlesql-sdk-preview-linux-x86_64.tar.gz) | [Use C, Python or Node.js offline](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/bindings/README.md#offline-preview) | `ef445a19c9621ed9bba21920fef631a258e402bd8d03c0a7110914fe1cc0df4f` |
| [Update preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.4.0/rattlesql-update-preview-linux-x86_64.tar.gz) | [Add a job](https://github.com/RattleSQL/RattleSQL/blob/v0.4.0/docs/update.md#add-a-job-on-main) | `6411386343a234b9b0936fd4ca7be8686a1a603858e5553d4482b816de07a908` |

## Checks for v0.4.0

Run `make queue-cycle` from the tag. RattleSQL creates a named queue,
then both engines take turns editing it. The [description test](transactions.md#refilling-a-queue-with-descriptions)
splits both roots, rejects a duplicate priority, drains the queue and
refills it in 36 KiB. The [mixed test](transactions.md#mixed-queue-edits)
compares every row and the ordered index through both engines after
each of 1,080 edits. Run `make crash-verify power-test fault-test` for
the [recovery checks](transactions.md#power-loss-model).

The writer supports a narrow schema, a single priority index up to two
levels deep and one edit per call. SQLite handles recovery. Transactions
from the installed language drivers remain future work.

**Upgrading from v0.3.2.** Use SQLite for schemas with a
[byte-order mark](update.md#byte-order-marks-in-stored-sql) at a token
boundary and for [legacy descending indexes](indexes.md#older-files-with-descending-indexes).
v0.4.0 refuses those ambiguous accesses and the [Boolean alias](cli.md#reading-a-query-result)
that could previously produce a wrong answer.

### Published downloads

[Stage release](https://github.com/RattleSQL/RattleSQL/actions/runs/53224553043)
built the archives on Ubuntu 24.04. With SQLite 3.45.1, the checked
and extracted CLIs each ran 773 tests with three skips. All six public
downloads matched the reviewed draft byte for byte. The standalone
CLI and writer executable matched the local build. The native driver
libraries differed across build hosts. We checked the downloaded C,
Python and Node.js clients and repeated the queue tests with the
packaged reader and writer.

[Release packages](https://github.com/RattleSQL/RattleSQL/actions/runs/53226624405)
repacked the published SDK. The [PyPI](https://github.com/RattleSQL/RattleSQL/actions/runs/53226678638)
and [npm](https://github.com/RattleSQL/RattleSQL/actions/runs/53226678645)
workflows published the read-only drivers.

| Registry | File | SHA-256 |
| --- | --- | --- |
| [PyPI](https://pypi.org/project/RattleSQL/0.4.0/) | `rattlesql-0.4.0-py3-none-manylinux_2_34_x86_64.whl` | `3b61ed8205af803cc68538501b88307bbf4533ac59e659a0b78e10a628b8a491` |
| [npm](https://www.npmjs.com/package/rattlesql/v/0.4.0) | `rattlesql-0.4.0.tgz` | `14fdfd46d90bed4896564c80e1768a49c4ee8b5587af8a0de1feb96f930880ab` |

### Local checks on the release source

[Reader](https://github.com/RattleSQL/RattleSQL/actions/runs/53224342128)
checked [fb1ce59](https://github.com/RattleSQL/RattleSQL/tree/v0.4.0).
With SQLite 3.53.1 on Linux x86-64, the checked CLI and the copy from
the local archive each passed 773 tests. The checked build matched
21,472 joins and 26,310 window queries. Each of the 15 negative
controls failed at its intended proof clause. Run `make verify mutation`.

The [application comparison](applications.md#same-tests-two-drivers)
reproduced 2,193 SQLAlchemy, Django and Wagtail test outcomes under
CPython 3.12.16 and SQLite 3.40.1. SQLite supplied every answer.
Of 9,439 SELECTs, 6,977 matched and 2,462 could not be compared.
No completed comparison differed. Run `make application-shadow`.

On the [10,000-trial backup](applications.md#ten-thousand-trials),
the installed local wheel returned both feasible winners in both
report modes. The full command used 185,160 and 183,932 KiB of peak
RSS, compared with 84,456 and 86,836 KiB for `--compact`. With 128
winners the compact command needed one parameter query. At 129 it
needed two. Run `make long-report` on Linux with CPython 3.12.14
and SQLite 3.53.1. The measurements exclude seeding and backup.

## Previous release · v0.3.2

Check [an Optuna study](applications.md#check-your-own-settings) or
[export Django records](applications.md#can-django-restore-the-export) from a private SQLite backup.
The CLI, SDK and registry packages remain read-only. The separate
[experimental writer](update.md) can add, reprioritize and remove jobs on disposable queues.
It rejects ambiguous bare identifiers that could select the wrong row in the previous previews.

**Check the schema before using v0.3.2.** If the stored CREATE TABLE contains
a [byte-order mark](update.md#byte-order-marks-in-stored-sql), use SQLite.
The CLI can read the wrong column. The separate writer preview can update
that column and leave a stale index. Main refuses the ambiguous declaration.

**Known reader issue.** Avoid `true` and `false` as column names or aliases inside subqueries.
`SELECT true FROM (SELECT 42 AS true)` returns 42 in v0.3.2 and 1 in SQLite.
[Use an explicit name](cli.md#reading-a-query-result) such as `SELECT score FROM (SELECT 42 AS score)`.

[Download v0.3.2](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.3.2) for Linux x86-64 with AVX2.
The drivers require glibc 2.34+, Python 3.10+ or Node.js 22+.
Use a separate CPython 3.12 environment for the tested application extras.
Run `sha256sum -c` on each archive's matching checksum before extracting it.

| Download | Install or try | SHA-256 |
| --- | --- | --- |
| [PyPI](https://pypi.org/project/RattleSQL/0.3.2/#files) | `python -m pip install 'rattlesql[optuna]==0.3.2'` | `7095b2cdf09e37b7dd2c921d1f97c49553f46a3c4f103e60f5820e2d270bb206` |
| [npm](https://www.npmjs.com/package/rattlesql/v/0.3.2) | `npm install rattlesql@0.3.2` | `030fe8604cb9a351d650036e63725483dea9d9ca8e2c38cf46b858d94fcf7183` |
| [Standalone CLI](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.2/rattlesql-v0.3.2-linux-x86_64.tar.gz) | [Read a snapshot](https://github.com/RattleSQL/RattleSQL/blob/v0.3.2/docs/cli.md) | `78ee4c6b7d88f222f6e91975b1692d34fe786897004870615731abfdd14e7360` |
| [SDK preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.2/rattlesql-sdk-preview-linux-x86_64.tar.gz) | [Use C, Python or Node.js offline](https://github.com/RattleSQL/RattleSQL/blob/v0.3.2/bindings/README.md#offline-preview) | `a3a2cb1b0b66dc7cd608f41c4f52dc2a42cc4e1d69a86d43a7f3f951ac6542e9` |
| [Update preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.2/rattlesql-update-preview-linux-x86_64.tar.gz) | [Add a job](https://github.com/RattleSQL/RattleSQL/blob/v0.3.2/docs/update.md#add-a-job-on-main) | `347421b3945719183b6825c70b4bf89c82c791e30758c5928d5efa2af1ae1d5f` |

## Checks for v0.3.2

[Reader](https://github.com/RattleSQL/RattleSQL/actions/runs/52810991461) and [staging](https://github.com/RattleSQL/RattleSQL/actions/runs/52811015622) checked
[169bef1](https://github.com/RattleSQL/RattleSQL/tree/v0.3.2). The checked CLI and its extracted copy
each passed 764 tests locally. GitHub's SQLite 3.45.1 ran 761 and skipped
three that need SQLite 3.46. Both it and local SQLite 3.53.1 matched 21,472 join and 26,310 window
queries. All 15 negative controls failed at their intended proof clauses.
All six public downloads matched the reviewed draft and the staging log.
The standalone CLI and writer binaries matched the local builds byte for byte.
The two build hosts produced different native libraries and npm file modes.
We checked the exported API and found the same reader in all four packages
from each build. The sample database differed only in the header field
that identifies the SQLite version.

[Distribution](https://github.com/RattleSQL/RattleSQL/actions/runs/52815836701) repacked the same SDK for
[npm](https://github.com/RattleSQL/RattleSQL/actions/runs/52815912068) and [PyPI](https://github.com/RattleSQL/RattleSQL/actions/runs/52815911965) with OIDC.
Both registry downloads matched the local repacks of that SDK byte for byte.
Clean installations on Python 3.12 and 3.13 and Node.js 22 and 24 checked typed
results, BLOB views, write refusals and unchanged snapshots.
`npm audit signatures` verified the registry signature and provenance attestation.
A separate installation of both PyPI extras passed `pip check`. The installed
snapshot and study commands returned the two feasible ties in both modes.

The [application tests](https://github.com/RattleSQL/RattleSQL/blob/v0.3.2/docs/applications.md) used pinned inputs. Optuna 5.1.0
recovered both feasible winners from a 4.5.0 database without migration.
Django 6.0.11 exported 14 objects in 28 reads and SQLite restored all eight tag links.
With CPython 3.12.16 and SQLite 3.40.1, the separate shadow run reproduced 2,193
upstream outcomes. Of 9,439 SELECTs, 6,974 matched and 2,465 could not be compared.
No completed comparison differed. SQLite supplied all application answers in that run.

We repeated the [10,000-trial comparison](https://github.com/RattleSQL/RattleSQL/blob/v0.3.2/docs/applications.md#ten-thousand-trials)
from this checkout on Linux x86-64 with Python 3.12.14 and SQLite 3.53.1.
In opposite orders, native peak RSS was 185,868 / 185,464 KiB for the full command
and 85,008 / 83,484 KiB for `--compact`. The respective times were 7.33 / 13.36 s
and 2.52 / 1.13 s. The two tied winners matched across all eight exports.
Load varied on the shared machine. The measurements exclude creating the study and backup.

The separate writer passed 214 transaction tests. Its local recovery checks included
9,786 modeled power cuts and 1,054 injected failures. The update demo compared 205 reads
across 40 commits. [The old wrong-row example](https://github.com/RattleSQL/RattleSQL/blob/v0.3.2/docs/update.md)
now fails before journaling. The packaged reader cannot perform these writes.

## Previous release · v0.3.1

A JavaScript application can pass a `Uint8Array` slice from another context to the
[Node.js reader](../bindings/node/README.md). Both database images and BLOB parameters keep
the slice boundaries. [Python](../bindings/README.md) accepts `bytearray` and C-contiguous
`memoryview` parameters and copies their bytes before returning rows.

Install the **read-only** readers on Linux x86-64 with AVX2 and glibc 2.34 or newer.
Use Node.js 22+ or Python 3.10+. Only the separate experimental update preview can write.
Use it with disposable files and leave recovery to SQLite.

**Known issue in the v0.3.0 and v0.3.1 writer previews.** If the primary key is named `"NULL"`,
`WHERE NULL=2` can update row 2. SQLite changes no rows. We reproduced the wrong update in both
downloaded previews. Use the [v0.3.2 preview](update.md) and quote unusual identifiers.
The CLI, SDK, PyPI and npm readers cannot perform these writes.

| Download | Install or try | SHA-256 |
| --- | --- | --- |
| [npm](https://www.npmjs.com/package/rattlesql/v/0.3.1) | `npm install rattlesql@0.3.1` | `5807af9fdd39d61a0bb28ecac65558006ec13c52324f8db4c52559e13c381e81` |
| [PyPI](https://pypi.org/project/RattleSQL/0.3.1/#files) | `python -m pip install rattlesql==0.3.1` | `84e09b612c1bd5be8f7d0db354e7a05eded85f7e47a53a40337a52884a7e84b8` |
| [Standalone CLI](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.1/rattlesql-v0.3.1-linux-x86_64.tar.gz) | [Read a snapshot](https://github.com/RattleSQL/RattleSQL/blob/v0.3.1/docs/cli.md) | `e69c3b30d4d096b1bb994cfd3c24068b1a41bf9ceaccfa00f23cd3b879c53a54` |
| [SDK preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.1/rattlesql-sdk-preview-linux-x86_64.tar.gz) | [Use C, Python or Node.js offline](../bindings/README.md#offline-preview) | `c144b3a60d0db355900d8d72ad973b87483266a45e929b83eb33a0a517e4b330` |
| [Update preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.1/rattlesql-update-preview-linux-x86_64.tar.gz) | [Move one job](update.md) | `5ea626fad16970764cf4c85a237b3ebf9eceefbeca472b7c072502d0f242087a` |

## Checks for v0.3.1

The [release build](https://github.com/RattleSQL/RattleSQL/actions/runs/52553965718) checked the proofs and negative controls at
[7c666be](https://github.com/RattleSQL/RattleSQL/tree/v0.3.1). Both the checked CLI and the extracted copy passed 740 tests with
three skips. We downloaded all three [archives and checksums](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.3.1)
and verified them against the draft and the build log. The shared reader library, Node bridge and writer
executable are byte-identical to v0.3.0. The extracted queue example matched SQLite 3.53.1 on
205 typed reads across 40 commits.

Publishing the release triggered [both package tests](https://github.com/RattleSQL/RattleSQL/actions/runs/52557933610).
The [npm](https://github.com/RattleSQL/RattleSQL/actions/runs/52558028538) and [PyPI](https://github.com/RattleSQL/RattleSQL/actions/runs/52558028618) jobs published via OIDC.
Both public files matched the local repacks of the draft SDK byte for byte. We tested slices and
write refusals from clean installs on Node.js 22.23.5 and 24.22.3 and CPython 3.12.14 and 3.13.5.
The tests included a multi-byte Python view and a `node:vm` snapshot with padding on both ends.
A fresh `npm install rattlesql@0.3.1` followed by `npm audit signatures` verified the registry
signature and [provenance](https://search.sigstore.dev/?logIndex=4630929817).

On CPython 3.12.16 and SQLite 3.40.1, `make application-shadow` reproduced all 2,193 test outcomes
from [SQLAlchemy, Django and Wagtail](applications.md). Of 9,353 SELECTs, 6,081 matched,
3,272 could not be compared and none differed. SQLAlchemy issued 35 fewer refused queries
than in the v0.3.0 run. The number of matches stayed the same.

## Previous release · v0.3.0

SQLite creates a queue of 100 jobs. RattleSQL moves one job from priority 7 to 3.
Open the database in SQLite and the table and index agree on the new order.

[Download for Linux x86-64](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.3.0) with AVX2.
Choose one archive and the matching checksum. The adapters require glibc 2.34 or newer.

| Archive | What you can try | SHA-256 |
| --- | --- | --- |
| [Standalone CLI](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.0/rattlesql-v0.3.0-linux-x86_64.tar.gz) | [Read a closed snapshot](https://github.com/RattleSQL/RattleSQL/blob/v0.3.0/docs/cli.md) | `d559b345242f1ec62a413842a2c53bdd0c6ee5afc7bbb521541d9cca5f25b79f` |
| [SDK preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.0/rattlesql-sdk-preview-linux-x86_64.tar.gz) | [C, Python and Node.js](../bindings/README.md#offline-preview) | `3c340120707de1b5e2309ec79f2fc810cf93fc746cb82fbf050fb3c17e5eb294` |
| [Update preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.3.0/rattlesql-update-preview-linux-x86_64.tar.gz) | [Move one job](update.md) | `00d05c95cfc9895183d51f678a125001d2f15031deb0f9ec806c5eca1a9525a5` |

**Only the separate update preview can write. Use throwaway files.** The Python call requires
`experimental=True` and the expected change counter. The example needs Python 3.10+ and a C compiler.
The indexed edit requires a single index leaf and a replacement integer of the same encoded width.
Leave recovery to SQLite. The CLI, SDK and Python wheel remain read-only.

## Checks for v0.3.0

All three archives come from [b8811a8](https://github.com/RattleSQL/RattleSQL/tree/v0.3.0).
The [CLI build](https://github.com/RattleSQL/RattleSQL/actions/runs/52509971769) checked proofs and
negative controls. The checked CLI and the extracted CLI each passed 740 tests with three skips
on SQLite 3.45.1. The [SDK build](https://github.com/RattleSQL/RattleSQL/actions/runs/52513575664)
reproduced the CLI. The [writer build](https://github.com/RattleSQL/RattleSQL/actions/runs/52513897812)
reproduced both earlier archives and their checksums. We verified all six public downloads
and ran the extracted examples again.

The [queue demo](transactions.md#a-python-queue) matched SQLite 3.53.1 on 205 typed reads across 40 commits.
On a shared Intel Xeon Platinum 8370C running Linux 6.18.64 and Python 3.12.14, the public download
took 39.50 ms per commit at the median and 106.92 ms at the 95th percentile, including process startup.
Three more writer processes peaked at 1,476, 1,476 and 2,492 KiB, excluding Python.
These timings vary with host load. See the [measurement method](transactions.md#a-python-queue).

At 12 stops on each of two fixtures, SQLite recovered the exact old or new file.
The [disk model](transactions.md#any-commit-any-power-cut) proves the order of persistence calls.
Correct edits, locks and recovery on a real filesystem still depend on tests.

The [shadow adapter](../bindings/README.md#shadow-mode) lets SQLite serve an application while
RattleSQL checks its reads. With a local build of the tagged source, `make application-shadow`
reproduced all 2,193 SQLite 3.40.1 test outcomes across SQLAlchemy, Django and Wagtail.
Of 9,388 SELECTs, 6,081 matched, 3,307 could not be compared and none differed.
Compared with the [earlier sample](applications.md), SQLAlchemy had four more SQL refusals.
The number of matches stayed the same.

The [wheel job](https://github.com/RattleSQL/RattleSQL/actions/runs/52516873279/job/162476193581)
checked that repackaging for PyPI preserved the SDK runtime byte for byte, then ran the
[Python example](../bindings/pypi.md) in a clean environment. We also repacked the public SDK
locally and ran that example and the [shadow example](../bindings/README.md#shadow-mode) on
CPython 3.12.14 and 3.13.5. Both reported two matching reads across a rollback.

The [published PyPI wheel](https://pypi.org/project/RattleSQL/0.3.0/#files) matched that repack byte for byte
(SHA-256 `e9dd05bf3112916f603fc20265cadef45707fec4e37938e112e22a2839e4dbb1`).
We downloaded it from PyPI and repeated both examples in fresh environments on both Python versions.
Install the read-only driver with `python -m pip install rattlesql==0.3.0`.

The [npm tarball](https://www.npmjs.com/package/rattlesql/v/0.3.0) matched the
[staged package](https://github.com/RattleSQL/RattleSQL/actions/runs/52544070811) byte for byte
(SHA-256 `5c62017fd23892d8a963144fc7000ce59d8a325d8539293cf66fd4343a445769`).
We installed it with scripts disabled and checked file and image queries, 64-bit integers,
cancellation and write refusals on Node.js 22.23.5 and 24.22.3. The [example](../bindings/node/npm.md)
returned Titan. TypeScript 5.9.3 checked the declarations in strict mode and `npm audit signatures`
verified the registry signature and provenance. Install with `npm install rattlesql@0.3.0`.

## Previous release · v0.2.2

[Download](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.2.2) for Linux x86-64 with AVX2.
The standalone CLI runs directly on a closed SQLite snapshot. The experimental
[SDK preview](../bindings/README.md#offline-preview) adds C, Python and Node.js,
a sample database and [offline examples](../examples/preview.md). The adapters
need glibc 2.34 or newer. Their APIs and ABI may change.

For Python alone, run `pip install rattlesql`. [PyPI](https://pypi.org/project/RattleSQL/) has the same library
and module as the SDK, under the release's version. Only the package name, tag and description differ.

```sh
url=https://github.com/RattleSQL/RattleSQL/releases/download/v0.2.2
name=rattlesql-v0.2.2-linux-x86_64
curl -fLO "$url/$name.tar.gz"
curl -fLO "$url/$name.tar.gz.sha256"
sha256sum -c "$name.tar.gz.sha256"
tar -xzf "$name.tar.gz"
"./$name/rattlesql" --version
```

The CLI prints `RattleSQL 0.2.2`. Try the following in the unpacked SDK directory.

```sh
./rattlesql moons.db 'SELECT name FROM moons ORDER BY id LIMIT -1 OFFSET 2'
# ["Titan"]
# ["Triton"]
```

v0.2.1 refused this query. See the [SQL guide](https://github.com/RattleSQL/RattleSQL/blob/v0.2.2/docs/cli.md)
for supported syntax and limits.

Use trusted, closed UTF-8 snapshots in rollback journal mode. This release is read-only.
It checks both ends of a symlink for sidecars and refuses files with multiple hard links.
It cannot lock a live file, apply a WAL or recover an interrupted write.

## Checks for v0.2.2

Seven tools created their own databases with [this script](../tools/frameworks.sh). We read every
table with both releases and compared all 755 rows with SQLite 3.46.1.

| Created by | v0.2.1 | v0.2.2 |
| --- | ---: | ---: |
| Django 6.0.11 with Wagtail 8.1.1, allauth, Celery Beat and REST framework | 18/78 | 78/78 |
| Optuna 5.1.0 | 13/13 | 13/13 |
| Laravel 13.49.0 | 9/10 | 10/10 |
| Rails 8.1.4.1 | 7/8 | 8/8 |
| Sequelize 6.37.8 | 2/3 | 3/3 |
| SQLAlchemy 2.1.10 | 0/2 | 2/2 |
| Peewee 4.5.5 | 2/2 | 2/2 |

v0.2.1 refused a table for a type name it didn't know, a numeric default outside an INTEGER column,
`CURRENT_TIMESTAMP`, a deferred foreign key or a name written as a string. Reading a whole table says
nothing about the other queries that these applications send.

The [CLI build](https://github.com/RattleSQL/RattleSQL/actions/runs/52393662628) checked the proofs and ran
739 tests on the checked executable, then again on the extracted download, with SQLite 3.45.1. Three
tests need SQLite 3.46 and were skipped. The [SDK build](https://github.com/RattleSQL/RattleSQL/actions/runs/52396442870)
reproduced the CLI archive byte for byte and compared C, Python and Node.js with SQLite. Both used
[c508059](https://github.com/RattleSQL/RattleSQL/tree/v0.2.2). We then downloaded all four files, installed the
Python and Node.js drivers offline and read the Django database through each.
The [PyPI upload](https://github.com/RattleSQL/RattleSQL/actions/runs/52405611810) repacked that wheel. We installed it from
PyPI on CPython 3.10, 3.13 and 3.14. On 3.13 we ran the README example on live databases with and without a WAL.

| Download | SHA-256 |
| --- | --- |
| [CLI](https://github.com/RattleSQL/RattleSQL/releases/download/v0.2.2/rattlesql-v0.2.2-linux-x86_64.tar.gz) | `01021c7eebf40675c5540cab6bbe58ca0472aa66b5fa4843ceb76fc114ec396f` |
| [SDK preview](https://github.com/RattleSQL/RattleSQL/releases/download/v0.2.2/rattlesql-sdk-preview-linux-x86_64.tar.gz) | `ab643ea3ea99119ac548dd1b326480e7ae1d233383f79de327d7ad2d81af2ebc` |
| [PyPI wheel](https://pypi.org/project/RattleSQL/0.2.2/#files) | `cc288956858386cd57b709e836ac9d37e6c04c49390b78c22db599f49ffaf39d` |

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

The eight Linux releases ran the same SQL on the same snapshots.
**Every release since v0.2.0 matched SQLite on all 36 requests.** v0.1.0
matched four lookups and refused the other 32 before returning any rows.

| Application | v0.1.0 | v0.2.0 | v0.2.1 | v0.2.2 | v0.3.0 | v0.3.1 | v0.3.2 | v0.4.0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Chinook](../site/catalogue.json) | 3/16 | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |
| [Issue tracker](../site/workloads.json) | 1/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 |
| [Airport directory](../site/workloads.json) | 0/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 |

These are application examples. For a wider SQL sample, see the
[358 Turso queries](dialect.md#reproduce).

Run `make release-compare` on Linux x86-64 with AVX2, glibc 2.34+, a C compiler,
pkg-config, Python with pip and venv, Node.js and npm. The test verifies the
fifteen archive digests and installs all seven SDKs offline. The v0.1.0 CLI predates
parameters, so all eight CLIs get SQL literals. SQLite gets the original bound
request. A mismatch in value, type or order fails the test. A second pass uses
parameters through the CLI, Python and Node.js for each SDK release. Both
drivers also check column names and run from paths and byte images.
The records for [v0.2.0](../tools/v0.2.0-work.json), [v0.2.1](../tools/v0.2.1-work.json),
[v0.2.2](../tools/v0.2.2-work.json), [v0.3.0](../tools/v0.3.0-work.json), [v0.3.1](../tools/v0.3.1-work.json),
[v0.3.2](../tools/v0.3.2-work.json) and [v0.4.0](../tools/v0.4.0-work.json)
preserve rows, page visits and records decoded per request. Every counter matched from v0.2.1 through v0.4.0.
The 16 Chinook requests visited 192 pages in total, the issue tracker 62
and the airport directory 17,895. Repeated visits count each time.
The [live results](https://rattlesql.dev/coverage.html) track the current reader.

### Page visits and memory

The [Linux probe](../tools/peak.c) takes the median of three fresh CLI
processes per query. Peak resident memory includes the executable.
Page visits exclude the schema. All eight releases visited the same number of table pages
on each query. Peak memory varies from process to process, even for the same binary.

| Query | Page visits | v0.1.0 peak KiB | v0.2.0 peak KiB | v0.2.1 peak KiB | v0.2.2 peak KiB | v0.3.0 peak KiB | v0.3.1 peak KiB | v0.3.2 peak KiB | v0.4.0 peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Chinook track 1 | 2 | 308 | 1,600 | 2,280 | 2,144 | 2,276 | 2,148 | 2,272 | 2,220 |
| Event 999,999 | 5 | 160 | 1,600 | 2,280 | 2,144 | 2,148 | 2,212 | 2,272 | 2,220 |
| Count all events | 204,076 | 2,184 | 1,772 | 2,280 | 3,012 | 3,020 | 3,008 | 2,272 | 2,156 |

This run of `make release-compare` used SQLite 3.53.1, Linux 6.18.64 and an
AMD EPYC 9V74. The [event table](../tools/footprint.py) has one
million rows on 512-byte pages. All eight CLIs counted cells without decoding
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

| Capability | v0.1.0 | v0.2.x to v0.4.0 and main readers | Separate experiments |
| --- | --- | --- | --- |
| Read a closed snapshot | CLI | CLI, C, Python and Node | [Backup helper](cli.md#make-a-snapshot) uses SQLite |
| Run a SELECT | [Released subset](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/cli.md) | [36 application queries](dialect.md) across CLI, Python and Node | [358 pinned statements](dialect.md#reproduce) tested with the CLI |
| Create a database | No | No | [Named queues](../writer/README.md#start-an-indexed-queue) from the source checkout |
| Edit and roll back | No | No | [One-row edits](update.md) with SQLite recovery on disposable files |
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
run `make compatibility` from the corresponding release tag with an SDK.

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

Since v0.2.0, [the reader](../src/pager.rt) checks the supplied name and the
resolved target, matching the [SQLite symlink case](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/upstream/symlink.test#L98-L125).
After recovery the symlink returns 70 + 30. Files with multiple hard links
are refused even when clean. An in-memory image never carries a sidecar
check. Only supply a snapshot that is already consistent.
