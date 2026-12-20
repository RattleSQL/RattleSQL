# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

Ship this in small steps. The first release is a dependable read-only CLI. Keep write experiments on
disposable files until locking, atomicity, durability and recovery have independent evidence.

## Now

**M9 is active.** Build the SQL needed to browse a music catalogue. Keep M8's experimental
[drivers](bindings/README.md) working through each change. Defer ABI stabilization until the workload runs.

**Next action.** Add LIMIT with OFFSET and the reversed comma syntax to [sql.rt](src/sql.rt).
Skip matching rows after filtering, before delivery, including covering scans and WITHOUT ROWID tables.
Compare boundaries, descending traversal and aggregate output with SQLite. Then add table aliases and
qualified names, followed by comparisons, boolean expressions and general sorting.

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
  [73 binding cases](bindings/fixture.py) also compare integer, text, BLOB and NULL parameters on both sources.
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

Before closing M8, automate the local upgrade checks in the manual Reader workflow. Build the pinned
[previous packages](bindings/README.md#local-upgrades) separately, keep the current libraries intact
and run `make bindings-upgrade` with `RATTLESQL_PREVIOUS`. Confirm both load orders, error handling
and clean uninstall on the Linux runner before proposing a stable ABI.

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

- [ ] M9. Single-table reads for a catalogue.
  - Freeze a small set of named Chinook queries for search, detail, paging and totals before expanding SQL.
  - Support aliases, parameters, qualified names, text literals, comparisons, AND/OR with NULL, LIKE and
    ordered pagination. Preserve index seeks where eligible. Test error paths and empty result metadata.
  - Compare every single-table case from files and byte images. Use both the CLI and the relevant drivers.
    Report query coverage and pages read separately. Preserve early cancellation and integer precision.

- [ ] M10. Browse a music catalogue with the same SQL in SQLite and RattleSQL.
  - Add inner joins by key, grouped counts and sums, alias ordering and LIMIT after grouping.
  - Walk artist search, album tracks, playlist membership and artist totals from Python and TypeScript.
    Compare typed results with SQLite on the pinned Chinook file. Record the first unsupported operation.
  - Publish a small reproducible example and measure page reads, latency and peak memory for each screen.
    Keep sorts and joins bounded, with a clear error on exhaustion.

- [ ] M11. Broader SQL compatibility.
  - Cover NULL extension in outer joins, DISTINCT, expressions, subqueries, CTEs and non-covering lookup.
  - Target 180 of the pinned 358 reads with zero wrong results. Track two additional application workloads
    separately. Report refusals, mismatches and unsupported schemas. Avoid optimizations tied to test names.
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
