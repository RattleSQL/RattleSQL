# Developing RattleSQL

Start with a small SQLite fixture and the result you expect. A regression test
that shows a difference between the two readers is a useful contribution by itself.

## Picking up work

Start with [the plan](PLAN.md) and [the root guide](AGENTS.md). Run `make context` before installing
the compiler to see the current next step, the relevant guides for local edits and the plan budget.
Pass paths directly to preview a change, for example `python3 tools/context.py wire/src/lib.rt src/format.rt`.
Reader CI checks the guide tree, local links and plan limits. It never rewrites a checkout.

Keep one linked outcome on each completed milestone line. `make compact` removes its attached indented
bullets under Milestones only. Move outstanding work and durable decisions first, then review the diff.
The plan allows up to 600 lines of up to 120 characters each. No diary entries are needed.

## License

Use RattleSQL under [MIT](LICENSE) or [Apache 2.0](LICENSE-APACHE), whichever suits you. What you contribute
is offered under both, unless you say otherwise. Code adapted from Turso stays under
[its MIT license](third_party/turso/LICENSE.md). Releases up to v0.2.1 were published under MIT.

## Development loop

Use Linux x86-64 with AVX2, Bash, Make, GNU coreutils, curl, tar and Python
3.10+ with the standard SQLite module. Crash tests also need libsqlite3.so.0
with the unix VFS and its system call hooks. Use a recent Git with SHA-256 repository support.
The CLI has no Python or SQLite runtime dependency.

| Command | Purpose |
| --- | --- |
| `make build` | Compile to `.local/rattlesql` without checking proofs |
| `make demo` | Create and inspect a small database |
| `make snapshot-demo` | Read [two SQLite backups](docs/cli.md#a-commit-still-in-the-wal) across a WAL commit |
| `make test` | Run the file-format, query and rejection tests |
| `make matrix` | Compare 8 full scans, 256 key lookups and 128 ranges with SQLite |
| `make optuna-report order-report` | Run [two reports](docs/applications.md#can-optuna-find-the-best-trial-on-a-backup) from an installed wheel with CPython 3.12. The manual Reader run includes both. |
| `make optuna-bench` | Compare whole JSON exports, warm p95 and peak RSS in both orders on five and 1,000 trials |
| `make long-report` | Compare [memory and latency](docs/applications.md#ten-thousand-trials) for 10,000 completed trials with CPython 3.12 |
| `make article-report` | Follow [Django links between articles](docs/applications.md#next-and-previous-articles) from an installed wheel |
| `make digits-report` | Rebuild a [scikit-learn classifier](docs/applications.md#which-model-fits-in-64-kib) from the installed report |
| `make music` | Measure the [four screens](docs/music.md) in Python and TypeScript on Linux with `tsc` |
| `make catalogue` | Compare the [music catalogue](docs/dialect.md#music-catalogue) in the CLI, Python, Node and SQLite |
| `make workloads` | Check [issues and airport searches](docs/dialect.md#issue-tracking-and-airport-searches) in all three readers |
| `make turso-compare` | Run [three engines](docs/dialect.md#three-engines) on 450 bound requests, 358 reads and 63 compound queries |
| `make turso-extra` | Compare typed rows on a separate [568 reads](docs/dialect.md#second-sample), including 470 JSON cases |
| `make dialect` | Compare [358 read queries](docs/dialect.md) with SQLite and check every previous match |
| `make dialect-navigation` | Compare [82 window queries](docs/dialect.md#window-navigation) on fresh snapshots |
| `make dialect-frames` | Compare [46 ROWS queries](docs/dialect.md#rows-frames) and check 17 invalid frames |
| `make dialect-extra` | Compare [568 more queries](docs/dialect.md#second-sample) with SQLite 3.46+ and JSON support |
| `make corpus` | Fetch pinned Chinook and OurAirports data and [compare every table](docs/corpus.md) |
| `make scale` | Create a million-row file and check 14 queries against SQLite |
| `make summaries` | Compare [grouped](docs/measurements.md#two-groups) and scalar summaries of a million rows in the CLI, Python and Node |
| `make text-seeks` | Check six [text ranges](docs/indexes.md#ten-out-of-a-million) on the same million rows in all three clients |
| `make json-reads` | Compare [eight separate JSON calls](docs/measurements.md#eight-json-paths) with one multi-path call |
| `make reverse-demo` | Kill SQLite between cache flushes and recover with RattleSQL using Linux libsqlite3.so.0 |
| `make crash-demo` | Kill a [transfer](docs/transactions.md) at 12 checkpoints and let SQLite recover |
| `make crash-replay` | Capture 18 transfers and four queue states and [reopen them offline](docs/transactions.md#replay-offline) with Python |
| `make crash-test` | Exercise contention, interrupted transactions and clean commit with fast builds |
| `make retry-demo` | Retry a [lost reply](docs/transactions.md#the-lost-reply) on each side of the commit point |
| `make sequence-test` | Compare 1,024 [indexed batches](docs/transactions.md#a-thousand-transactions-on-one-file) with SQLite |
| `make power-test` | Check 378 modeled power cuts during transfer, file growth, shrink and rollback |
| `make fault-test` | Inject disk-full, busy and I/O failures in both directions with Linux strace |
| `make crash-counterexample` | Replay the missing page, early journal deletion and lost WAL commit |
| `make crash-sql` | Stop [between table and index writes](docs/transactions.md#one-query-two-answers) |
| `make wal-readers` | Hold [two snapshots](docs/wal.md#two-readers-one-file) across a checkpoint and reuse the log |
| `make wal-checkpoint` | Kill SQLite at [96 page writes and resizes](docs/wal.md#kill-the-checkpointer) and compare both recoveries |
| `make wal-counterexample` | Replay [a deleted row](docs/wal.md#the-row-that-came-back) using a rejected WAL reader |
| `make wal-demo` | Compare an [interrupted SQLite WAL](docs/wal.md) with RattleSQL’s offline replay |
| `make crash-verify` | Repeat the crash suite with checked Rattle executables |
| `make writer-fast-test` | Round-trip fresh images from SQL scripts and argument lists without proof checks |
| `make writer-test` | Create [fresh images](writer/README.md) and compare both readers before and after SQLite edits |
| `make bindings-test` | Test the [C and Python adapters](bindings/README.md) on SQLite and recovered snapshots (needs cc) |
| `make preview` | Build and run the [offline preview](bindings/README.md#offline-preview) with the checked CLI and three drivers |
| `make compatibility` | Compare the [release](docs/release.md#compatibility-with-main), checked main and installed preview |
| `make bindings-kit` | Compile and relocate the [C and C++ example](bindings/C.md) with pkg-config |
| `make bindings-wheel` | Build, install and remove the [local Python wheel](bindings/README.md#local-wheel) in a fresh venv |
| `make bindings-node` | Build and test the local [Node.js package](bindings/node/README.md) with Node 22+ and npm |
| `make bindings-upgrade` | Test [local upgrades](bindings/README.md#local-upgrades) with `RATTLESQL_PREVIOUS` |
| `make preview-upgrade` | Upgrade the [v0.2.0 drivers](bindings/README.md#upgrading-the-preview) and test both engines |
| `make bindings-indexes` | Trace [text and BLOB lookups](docs/indexes.md#text-and-blob-parameters) with Linux strace |
| `make bindings-bench` | Measure [streaming queries](docs/measurements.md#streaming-through-the-drivers) in Python and Node |
| `make bindings-node-corpus` | Check the installed Node.js package against SQLite on all 91 queries |
| `make bindings-corpus` | Compare CLI, path and in-memory queries with SQLite on the public data |
| `make window-scale` | Widen [moving aggregate frames](docs/measurements.md#moving-counts) across 65,536 rows |
| `make window-text-scale` | Compare [moving sums](docs/measurements.md#summing-text) on integers, text and BLOBs |
| `make window-predicate-scale` | Compare [true and known counts](docs/measurements.md#counting-true-values) |
| `make window-filter-scale` | Exclude every third input with [FILTER](docs/measurements.md#filtering-each-frame) |
| `make windows` | Compare [26,310 window queries](docs/dialect.md#longest-tracks) with SQLite |
| `make joins` | Compare [21,472 joins](docs/dialect.md#join-checks) on eight schema pairs with SQLite |
| `make indexes` | Compare covering seeks, automatic planning and forced table scans |
| `make membership` | Check both scans and peak RSS at the [subquery limit](docs/measurements.md#correlated-subqueries) |
| `make footprint` | Measure CLI peak RSS on Linux with cc and SQLite dbstat |
| `make projection` | Compare full and projected overflow reads with Linux strace |
| `tools/frameworks.sh DIR` | Let Django, Rails, Laravel and others create databases, then compare them with `tools/frameworks.py` |
| `make trace` | Check the reader's file calls with Linux strace |
| `make disk-proof` | Check the [commit order proof](docs/transactions.md#any-commit-any-power-cut) in seconds. Also runs on an Apple silicon Mac |
| `make check-graph` | Check Bazel dependencies for all four consumers without compiling them |
| `make proof-wire` | Check just the storage library and its dependencies |
| `make proof` | Produce the checked executable at `bazel-bin/rattlesql` |
| `make verify` | Run tests and the matrix on the checked executable |
| `make foundation-check` | Test committed HEAD with the [Rattle Foundation preview](#rattle-foundation-preview) |
| `make mutation` | Require rejection of ten broken storage and parameter rules |
| `make counterexample` | Replay [two rejected decoders](docs/varint.md) on actual inputs |

The [setup script](tools/setup) pins an unofficial prebuilt compiler from
[rattle-tools](https://github.com/rattle-tools/rattle-toolchain/releases/tag/v0.1.0).
It checks the archive and compiler SHA-256 digests. These checks pin the
downloaded content. You still have to trust its publisher and Rattle's
[trusted base](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md).
To use a compiler you built, set `RATTLE_HOME` to the absolute path of an
[upstream checkout](https://github.com/anthropics/rattle) containing
`rattle/build/rattle`. Remove `.local/rattlesql` when changing compilers.

Bazel 9.3.1 downloads only for the checked targets. Budget several minutes
and substantial memory for the first standard library check. The compiler,
Bazel state and downloaded modules stay under `.local/`. Keep this directory
between runs. Set `JOBS=2` to limit concurrent Bazel actions. The upstream
language guide is available locally at `.local/toolchain/rattle/docs/GUIDE.md`.

## Rattle Foundation preview

Run `make foundation-check` to try [Preview 4](https://github.com/rattle-foundation/rattle/releases/tag/v0.1.0-preview.4)
on Linux with Git, xz and a C compiler. The ISO week comparisons need Python linked
to SQLite 3.46 or newer. Check with `python3 -c 'import sqlite3; print(sqlite3.sqlite_version)'`.
The command builds a temporary copy of the committed tree under `.local/`.
Local edits, the default compiler and release packages stay separate.
The [workflow](.github/workflows/foundation.yml) runs weekly, on demand and on pull requests
that change the toolchain or build files.

The check runs the SQLite tests with both the fast and checked CLI, replays the
[two decoder faults](docs/varint.md) and tests the bindings, writer and crash recovery.
The C adapter remains unproved. For a new preview, update the [release pin](tools/foundation)
and archive digest together with the source commit and compiler digest from `BUILD-INFO.md`.

## Website

With Python Playwright and Chromium installed, run `python3 tools/webcheck.py`.
It serves only `site/` on a temporary loopback port and checks keyboard
navigation, layout and shared links at five viewport widths. Use
`--releases` to check status, releases and the queue replays. The script
uses system Chromium when available, otherwise Playwright's installed
Chromium. The engine build has no browser dependency.

After the Pages workflow finishes, run `python3 tools/webcheck.py --live`
to compare each tracked file in `site/` with the public response, then
replay the demos. If a file differs, check the deployed commit and allow
time for cached responses to expire.

## Follow a query

1. The [CLI](src/main.rt) opens a [Database](src/lib.rt) that owns the [snapshot](src/pager.rt)
   and schema. Its prepared statements deliver typed cells. Only the consumer formats them.
2. [sql](src/sql.rt) resolves a query against [stored DDL](src/schema.rt) using the [tokenizer](src/token.rt).
3. [tree](src/tree.rt) follows table cells, signed separator keys and overflow links.
4. [format](src/format.rt) and [record](src/record.rt) decode fields using
   [wire](wire/src/lib.rt). [output](src/output.rt) emits JSON Lines.

Keep SQL compatibility claims tied to differential tests. For a new contract,
review the mathematical statement separately from the implementation. Run
`make verify mutation` after changes to the wire library. The regular GitHub
Actions job runs the fast build, SQLite comparisons and Bazel dependency checks. Manually launching
the Reader workflow on GitHub also requests the full proof checks and
relocates the C and C++ kit. It compares the [pinned SQL](docs/dialect.md) and three application
workloads with SQLite. It builds the [older packages](bindings/README.md#local-upgrades) separately
and tests both library load orders. It compares the published CLI, checked main and installed Python and
Node packages with SQLite on the same snapshots. It uses the extracted executable and backup helper.
It also checks fresh files against SQLite, repeats the crash suite with checked executables and
replays both crash counterexamples.

## Reusing Turso

Start at the [pinned sources](third_party/turso/README.md). For file-format
changes, look for a helper in `core/storage/sqlite3_ondisk.rs` and regressions
in `sqlite/conformance/sqlite-sqltests`. Compile a candidate helper in the Rust
dialect, run the checked build, and compare it with SQLite. Keep the license
notice, revision and source check current when copying code. Run
`python3 tools/turso.py` to verify the pinned excerpts.

For features tied to Turso's async pager, AST, VM or proc macros, isolate
the algorithm and adapt its smallest regression. Record which dependency
or SQLite behavior required a change. For example, [index balancing](docs/transactions.md#when-a-leaf-is-full)
takes Turso's divider accounting and passes the new pages to our journal.
The overflow fixtures use recursive CTEs to write data. SQLite can
execute those writes. The reader can query [bounded integer series](docs/cli.md#recursive-integer-series).

## Stage a Linux release

Use a clean checkout with the pinned toolchain. Set the version in
[src/main.rt](src/main.rt). Keep development builds distinguishable from
the last tag. Run `make context verify mutation` and `make package`.
Packaging takes its executable from the checked Bazel target. It writes a
tarball and SHA-256 file under `.local/dist/` with the CLI guide, optional
SQLite backup helper, MIT license, Turso license and Rattle runtime notices.

For a final check, extract the version being staged into a new temporary
directory and exercise the actual binary. Substitute the intended version.

```sh
name=rattlesql-v0.2.1-linux-x86_64
stage=$(mktemp -d)
(cd .local/dist && sha256sum -c "$name.tar.gz.sha256")
tar -xzf ".local/dist/$name.tar.gz" -C "$stage"
RATTLESQL_BIN="$stage/$name/rattlesql" make test matrix demo corpus scale trace
```

Check the version, paths and notices in the archive. Verify a fresh clone
can reproduce the documented examples. After publication, download the
assets again and compare their digests with the staged files. Keep release
evidence tied to the tagged source. A rebuild with another toolchain can
change executable bytes.

The manual [Stage release workflow](.github/workflows/stage.yml) can also
build and attach the two files to an empty draft. Create the draft with
`--target` set to the full 64-character commit on main. Dispatch from main
with that revision and version tag. Choose `complete=true` to check all three archives in one run.
It verifies the earlier downloads before attaching each subsequent pair. Leave `sdk` and `update` off.
For just the CLI, leave all three options off. To add drivers separately, dispatch again with
the same inputs and `sdk=true`. The second run builds and tests the SDK and
requires the draft to contain only the matching CLI and checksum. Neither
run publishes the release or replaces an asset.

For an SDK preview run `make preview compatibility` from the same revision.
Keep `rattlesql-sdk-preview-linux-x86_64.tar.gz` and its checksum together.
Verify the CLI bytes against the standalone archive before attaching both
preview files to the draft. Check all four downloads again after publication.
Run `PYTHONPATH=examples python3 tools/check_release.py` on the release
checkout to check staging, then pass the download directory as its argument
to compare all four files and retest the extracted clients. Keep the package
versions independent of the CLI tag.

For the experimental writer, run `make update-preview` on that same revision after the SDK.
Keep the writer in its own archive, `rattlesql-update-preview-linux-x86_64.tar.gz`, with its
checksum. Run `PYTHONPATH=examples python3 tools/check_release.py --update` before attaching
the pair. Add the download directory as an argument to check all six files from the draft and
again after publication. Alternatively, dispatch the same workflow with `update=true` and
`sdk=false` after staging the SDK. It reproduces all four earlier files before attaching
the writer and its checksum. The [update example](docs/update.md) uses only disposable files.

After publication, pin the published digests in [the release comparison](tools/release_compare.py).
Run `make release-compare` against the public archives before updating [the measurements](docs/release.md#comparing-releases).
Native drivers, package metadata and the SQLite version in the sample file can vary by build host.
For an Actions build, use the SHA-256 from the staging job and verify the downloaded clients.

## Publish the read-only packages

Publishing a stable GitHub release authorizes **both** registry uploads. Before publishing, verify
the draft, its full commit on main, its SDK and the two trusted publishers below. The owner
(`uburuntu`, GitHub ID `6163085`) clicks **Publish release** on the reviewed draft. A repository
`GITHUB_TOKEN` can suppress the release event. Drafts and prereleases do not distribute packages.

[Release packages](.github/workflows/distribute.yml) checks the tag and release against the event,
verifies the SDK digest, checksum and manifest, then repacks both readers without compiling.
It tests clean installs and the examples before either upload can start. The writer stays separate.
The [npm](.github/workflows/npm.yml) and [PyPI](.github/workflows/pypi.yml) workflows run from main.
Each [checks](.github/workflows/verify-package.yml) the source run, public release and registry
before handing a single file to a job with OIDC and no checkout. Matching uploads are skipped.
Stop and investigate if the same version has different bytes. For a transient failure, rerun the
affected workflow on the original event. Check both registries after publication.

**Rehearsal.** This manual dispatch can only verify. It never requests a publishing token.

```sh
gh workflow run distribute.yml --ref main -f version=v0.3.2
```

Check all three runs in [Actions](https://github.com/RattleSQL/RattleSQL/actions). Both verify jobs
should match the [published digests](docs/release.md) and both publish jobs should be skipped.
Rehearsing an old tag with changed registry metadata can legitimately produce different bytes.

**Trusted publishers.** Keep both [environments](https://github.com/RattleSQL/RattleSQL/settings/environments)
restricted to the branch `main` with no tags. The owner authorizes both uploads by publishing the stable
release. PyPI trusts `RattleSQL/RattleSQL`, `pypi.yml`, environment `pypi`. The npm package trusts the
same repository, `npm.yml`, environment `npm`, with **Allow npm publish**. Leave **Allow npm dist-tag** off.
Neither workflow needs a registry secret.

These settings [published v0.3.1](docs/release.md#checks-for-v031). Leave working publishers in place.
If one needs replacing, a [new npm publisher](https://docs.npmjs.com/trusted-publishers/) needs its
first successful publish within two days. Allow time for registry caches to refresh before checking
`npm view rattlesql version` and installing both drivers in fresh directories.

For an offline check of the release rules and package contents, run
`PYTHONPATH=examples:tools python3 -m unittest test_distribution test_npm_package`.
