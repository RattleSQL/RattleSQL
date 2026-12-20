# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

Ship this in small steps. The first release is a dependable read-only CLI. Keep write experiments on
disposable files until locking, atomicity, durability and recovery have independent evidence.

## Now

**M12 is active.** The CLI, C library, Python and Node remain read-only. Keep the M8 ABI under test.
The pathless [writer](writer/README.md) and [SQL recovery demo](docs/transactions.md#one-query-two-answers)
share a parser. Only disposable tests can persist a transaction.

**Next action.** Speed up the [first track list](docs/dialect.md#ordered-track-lists). On Chinook,
ten tracks cost 58 pages and 3,503 decoded records. For grouped reads with one equality, reuse the
secondary rowid lookup in `src/sql.rt`. Preserve hidden aggregate inputs, input order and NOT INDEXED.
Compare both paths with SQLite in `tests/test_group.py`. Run `make verify indexes catalogue workloads dialect`.

Run `make test matrix dialect` for reads. [The 358 reads](docs/dialect.md) compare one closed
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
  [121 binding cases](bindings/fixture.py) also compare integer, text, BLOB and NULL parameters on both sources.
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
  - [Upgrade CI](https://github.com/RattleSQL/RattleSQL/actions/runs/50621313393) passed both load orders.
    The foreign adapter is unproved. Write APIs still need real transactions and a compatibility policy.

- [x] M9. All 12 single-table requests in the CLI and both drivers. [Page counts](docs/dialect.md#music-catalogue)

- [x] M10. All 16 catalogue requests match SQLite. [Python and TypeScript measurements](docs/music.md)

- [x] M11. [SQL comparison](docs/dialect.md) matched 244/358 pinned statements and all 36 application queries.

- [ ] M12. Generalize isolated writes.
  - [Fresh SQL scripts](writer/README.md#create-a-table-and-insert-rows) create a named table and insert
    explicit integer keys with nullable text. SQLite integrity, schema, edits and both readers must agree.
  - Keyed updates and deletes run in statement order. The two readers agree with SQLite on 50 generated
    scripts of 100 operations each, before and after a SQLite edit.
  - The [unique index](writer/README.md#create-a-unique-index) checks conflicts when built and on each
    subsequent change. The fixed items schema requires one index leaf and aborts on constraint errors.
  - [SQL recovery](docs/transactions.md#one-query-two-answers) agrees byte for byte after 12 stops.
    `make crash-verify` also covers named tables, indexed growth and shrinkage, and interrupted rollback.
  - [Column functions](docs/cli.md#column-functions-on-main) now work on a table or derived source.
    [Repeated keys, USING and cross joins](docs/dialect.md#join-checks) match SQLite in 1,050 checks.
    Ordered aggregates return three more [catalogue lists](docs/dialect.md#ordered-track-lists)
    in the CLI, Python and Node. Measure and reduce avoidable scans.
    Keep `make catalogue workloads dialect` fixed. Use new fixtures to test beyond the published workloads.

- [ ] M13. Interoperability and concurrency.
  - Add WAL replay and checkpoints, concurrent readers and mixed-engine lock tests in measured steps.
    Start with a committed WAL prefix and a torn tail. Keep uncommitted frames out of reader results.
    Compare snapshots with SQLite backup and test lock contention across independent processes.
    Maintain a public map of compatibility, verified contracts and remaining assumptions by release.

- [ ] M14. Application transactions and driver stability.
  - Require recovery, locking, durability and mixed-engine evidence before any application writes.
  - Revisit M8 with an explicit ABI policy and migration tests across supported runtimes. Exercise commit,
    rollback, busy errors and cancellation through the same small application in Python and Node.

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
