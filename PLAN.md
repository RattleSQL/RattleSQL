# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

Ship this in small steps. The first release is a dependable read-only CLI. Keep write experiments on
disposable files until locking, atomicity, durability and recovery have independent evidence.

## Now

**M11 is active.** Expand read compatibility and reduce unnecessary scans. Keep M8's experimental
[drivers](bindings/README.md) working through each change. Revisit ABI stability after the next two workloads.

**Next action.** Check the first manual Reader run with the expanded SQL and upgrade jobs.
Verify the pinned v0 packages and both load orders before closing M11. Keep ABI guarantees experimental.
Scope the next steps for read compatibility, M8 and isolated M12 work from those results.

Run `make test matrix dialect` while iterating. [The 358 reads](docs/dialect.md) compare one closed
snapshot with SQLite. For new matches run `make dialect-record` and review the named changes.
Test new syntax beyond those cases with small fixtures. Retain the [91 corpus checks](docs/corpus.md).
Keep proofs focused on arithmetic and storage invariants. No SQLite fallback in the engine.

## Current interfaces

The C API accepts paths and complete byte images. Column names arrive before scanning, even for empty results.
- `make preview` tests the [offline bundle](bindings/README.md#offline-preview) in `.local/dist/`.
  It includes the checked development CLI, SQLite backup helper and the demo snapshot. C, Python
  and Node ship the same library. The published v0.1.0 archive is separate.
  The extracted bundle passed five lookups on all ten CPython 3.10–3.14 and Node 22/24 pairs.
  The build checks ELF dependencies, glibc symbol versions, headers, sources and notices.
  [AlmaLinux 9.9](bindings/README.md#running-on-glibc-234) with glibc 2.34 passed all four clients.
  The read-only containers share the build host's CPU and kernel. Installation ran on Debian 13.
- `make bindings-kit` builds a [C and C++ kit](bindings/README.md#c-and-c-kit) with pkg-config metadata.
  The extracted example loads its bundled shared library after relocation.
- [Python cursors](bindings/README.md#python-cursors) buffer one result. Use `visit` for streaming.
  `make bindings-test bindings-wheel` checks callbacks, cleanup, 12 crash outcomes and an isolated install.
  The local wheel passed on CPython 3.10–3.14. No registry release.
- [Node.js and TypeScript](bindings/node/README.md) use synchronous callbacks. Keep V8 on the Node thread.
  `make bindings-node` tests a local npm install, the same SQLite fixture and the 12 transfer stops.
- [Local upgrades](bindings/README.md#local-upgrades) test the last integer-only drivers against the new
  shared library, then the current packages in fresh processes. Set `RATTLESQL_PREVIOUS` to reuse old builds.
  New drivers reject the old engine on import. Node must resolve native symbols before the first query.
- `make bindings-corpus bindings-node-corpus` compares [91 queries](docs/corpus.md) with SQLite.
  [102 binding cases](bindings/fixture.py) also compare integer, text, BLOB and NULL parameters on both sources.
  [BINARY equality](docs/indexes.md#text-and-blob-parameters) can use a covering index.
  `make bindings-indexes` compares the Linux read traces with scans. No non-binary text comparisons.
  [Parameter slices](bindings/README.md#what-was-checked) have checked bounds and contents.
  Foreign pointer validity and the lifetime of the buffer remain caller responsibilities.

Keep [M7 writes](docs/transactions.md) isolated to disposable transfer and validated indexed fixtures.
Recovery needs a known input or a receipt. The byte model assumes correct sync and replay. No WAL.
[Try](https://rattlesql.dev/?cut=rollback#crash) two crashes or [the missing page](https://rattlesql.dev/flight.html).
Use `make crash-replay` to [reopen 18 captured files](docs/transactions.md#replay-offline) with another SQLite.
Keep `make crash-counterexample fault-test power-test` working when touching shared storage code.

[Driver measurements](docs/measurements.md#streaming-through-the-drivers) compare batched queries with callbacks.
[Progress callbacks](bindings/README.md#stop-a-long-scan) can cancel an aggregate before it emits a row.
Both drivers expose [error codes](bindings/README.md#diagnostics) from the v1 callback. Keep v0 working.
Four [Python threads](bindings/test_overlap.py) and [Node workers](bindings/node/overlap.js) exercise
independent reads with synchronized callbacks. No shared cursors or live writers.

Use `make compatibility` for the [release comparison](docs/release.md#compatibility-with-main).
It verifies the v0.1.0 archive before running both CLIs and installed drivers on identical inputs.

Main checks both ends of a symlink and refuses files with multiple hard links. Keep the linked-path
negative control in `tools/compatibility.py`. A second name hides a hot journal from v0.1.0.

The [SQLite backup helper](examples/snapshot.py) prepares closed inputs. `make snapshot-demo`
shows a committed row missing from a bare file copy and excludes a pending change in the WAL.
Use `make compatibility` to compare the two backups across both CLIs and installed drivers.

Manual [Reader runs](.github/workflows/reader.yml) build the integer-only packages at 585941e separately.
Verify both driver sources, the old bridge imports and both load orders. The dev0 version alone is ambiguous.
The [local upgrade](bindings/README.md#local-upgrades) now tests subqueries, cancellation, reuse and errors.

## Start from zero

- Read [AGENTS.md](AGENTS.md) and the guides for the paths you will edit. Run `make context` to check the plan.
- `make demo` shows a real database written by SQLite, closed, then read by the Rattle executable.
  [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, the compiler pin, build modes and experiment commands.
- [The reader](src/AGENTS.md) handles trusted, closed UTF-8 snapshots in rollback journal mode.
  It streams JSON Lines, seeks signed rowids in either direction, reads overflow and counts leaf slots.
  No locking, recovery, WAL, writes, general SQL or equivalence proof. Keep those limits visible.
- SQLite is the behavior reference. Consult [Turso](third_party/turso/README.md) before porting functionality.
  Reuse isolated Rust helpers and SQL fixtures. Preserve licenses. Keep the executable free of SQLite.
- [Recorded measurements](docs/measurements.md) distinguish logical page counters from file reads.
  Use them to detect regressions. They make no latency guarantee.
- The website at [rattlesql.dev](https://rattlesql.dev) ships from site/ through GitHub Pages.

## Milestones

The direction includes a reader, a writer and language bindings. The sequence after v0.1, the binding
languages and the acceptance details are working proposals.

- [x] M0. Read real SQLite files and check storage primitives. [Evidence](docs/measurements.md)

- [x] M1. Check the complete varint decoder and replay two failures. [Proof and demo](docs/varint.md)

- [x] M2. Ship the v0.1.0 read-only CLI for SQLite snapshots. [Release and evidence](docs/release.md)

- [x] M3. Project overflow fields and compact cycle checks. [I/O and memory](docs/measurements.md)

- [x] M4. Seek covering indexes and scan WITHOUT ROWID tables. [Queries and evidence](docs/indexes.md)

- [x] M5. Extract the typed Rattle core and prototype a C API with Python. [Scope and evidence](bindings/README.md)

- [x] M6. Bulk load new SQLite files with overflow and B-tree splits. [Round trips and limits](writer/README.md)

- [x] M7. Commit and recover single-writer fixtures. [Protocol, tests and limits](docs/transactions.md)

- [ ] M8. Stabilize the application API and ship language drivers.
  - Exercise real transactions, typed parameters, error propagation, resource cleanup and cancellation
    through a shared binding conformance suite. Prove ownership boundaries where Rattle can express them.
  - Pilot Python DB-API and JavaScript/TypeScript packages. Test installation and upgrades on supported
    platforms before declaring a stable ABI. Prioritize Rust, Go and other SDKs by demonstrated demand.

- [x] M9. All 12 single-table requests in the CLI and both drivers. [Page counts](docs/dialect.md#music-catalogue)

- [x] M10. All 16 catalogue requests match SQLite. [Python and TypeScript measurements](docs/music.md)

- [ ] M11. Broader SQL compatibility.
  - [Secondary lookups](docs/indexes.md#looking-up-columns-outside-the-index) stream on a fixed key.
    `make indexes` checks both trees. Ten album tracks cost four data visits, down from 58.
    Heathrow takes six visits, down from 2,977. [Three airport codes](docs/indexes.md#looking-up-several-keys)
    take 18 visits. The ordered IN matrix checks 900 results across three page sizes.
  - [LEFT JOIN](docs/cli.md#joining-tables-on-main) covers both key orientations and NULL extension.
  - [DISTINCT](docs/cli.md#removing-duplicates-on-main) covers tuples and aggregate arguments.
    Test group-local duplicates, ordinal keys and bounded integer averages with `tests/test_group.py`.
  - [Constant expressions](docs/cli.md#constant-expressions-on-main) work in SELECT, WHERE and pagination.
    `tests/test_constants.py` compares 7,412 arithmetic expressions plus named edge cases.
  - IN lists and REAL columns accept [typed filters](docs/cli.md#tables-and-filters).
    `make dialect` matches 214 of 358. Two unordered matches have a different sequence.
  - [Group orders](docs/cli.md#grouping-and-totals-on-main) accept hidden keys and aggregates.
    A single HAVING comparison filters by count, integer sum or bounded average.
    GROUP_CONCAT and STRING_AGG skip NULLs and charge separators against the output budget.
  - Column arithmetic covers a numeric column and one constant. Integer IN subqueries run once.
    Keep NULL, empty set, duplicate and size checks in `tests/test_join.py`.
  - [Derived tables and CTEs](docs/cli.md#reading-a-query-result-on-main) stream to an outer projection
    or row count. Test metadata, cancellation and reuse with `make bindings-test bindings-node`.
  - Passed the 180-match target. [Two additional workloads](docs/dialect.md#issue-tracking-and-airport-searches)
    measure 10/10 issue requests and 10/10 airport requests through the CLI, Python and Node. Run `make workloads`.
    Report refusals, mismatches and unsupported schemas. Avoid optimizations tied to test names.
  - Revisit M8 stability and upgrades with the resulting query and error surface.

- [ ] M12. Generalize isolated writes.
  - Start with schema creation and insert, update and delete on disposable databases. Round-trip each
    with SQLite and preserve constraints, index maintenance and interrupted transaction evidence.
  - Gate application writes on separate recovery, locking, durability and mixed-engine tests.

- [ ] M13. Interoperability and concurrency.
  - Add WAL replay and checkpoints, concurrent readers and mixed-engine lock tests in measured steps.
    Maintain a public map of compatibility, verified contracts and remaining assumptions by release.

## How to iterate

- Pick the smallest end-to-end example that changes a user's result or closes a proof gap.
  Use the fastest relevant feedback loop. Do not turn every edit into a full release rehearsal.
- For new behavior, add a differential test or an explicit rejection case. For risky storage arithmetic,
  prefer a local contract and a counterexample. Recheck the executable after changing proof boundaries.
- A green fast build is useful for iteration. It does not check proofs. Keep checked and observed claims separate.
- The remaining design choices are revisable. Replace a rule if it creates friction without catching mistakes.
  Keep the reason and check close to the code. Keep decisions affecting project scope here.

## Keeping this plan small

- Keep one active milestone, one next action and a check under Now. Replace them when work advances.
  Link durable evidence in docs or tests. Use Git for history. Do not append per-session status reports.
- Keep the plan within 600 lines and 120 Unicode characters per line. Start consolidating near 480 lines.
- To close a milestone, put its outcome and evidence link on the checklist line, mark it done, and move
  any live decisions or unfinished work elsewhere. Run `make compact` and inspect the diff.
  Only indented detail under completed, linked milestones is disposable. Retain the outcome and its evidence.
- Run `make context` after edits. If context is lost, resume from Now and the named test before widening scope.
