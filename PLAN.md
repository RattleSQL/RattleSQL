# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

Ship this in small steps. The first release is a dependable read-only CLI. Keep write experiments on
disposable files until locking, atomicity, durability and recovery have independent evidence.

## Now

**M4 is active.** Add measured index access. [v0.1.0](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.1.0)
ships the checked read-only CLI. Main includes projected overflow reads and compact cycle checks.
[Physical index inspection](tests/test_index.py) matches [the public indexes](docs/corpus.md).
[Covering seeks](docs/indexes.md) now match forced table scans for bounded numeric predicates.
**Next action.** Map WITHOUT ROWID physical key order back to declared SQL columns in src/schema.rt.
Test composite and descending primary keys, absent rowids, REAL affinity and explicit rejection in tests/test_index.py.

## Start from zero

- Read [AGENTS.md](AGENTS.md) and the guides for the paths you will edit. Run `make context` to check the plan.
- `make demo` shows a real database written by SQLite, closed, then read by the Rattle executable.
  [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, the compiler pin, build modes and experiment commands.
- [The reader](src/AGENTS.md) handles closed, trusted UTF-8 rowid databases in rollback journal mode.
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

- [ ] M4. Extend access paths where real workloads need them.
  - Compare scans with secondary-index equality and range access on the same snapshots.
    Define ordering, collation, duplicates, NULL and tie breaking before relying on index order.
  - Reuse Turso index regressions. Cover index interior payloads and WITHOUT ROWID separately.
    Require matching results and explain the page counts before enabling each path by default.

- [ ] M5. Extract an embeddable core and prototype a stable API.
  - Separate file access and typed rows from CLI parsing and JSON. Define connection, prepare, bind, step,
    finalize, cancellation, ownership and error semantics. Run the same corpus through CLI and library.
  - Prototype a narrow C ABI with a Python consumer. Measure the Rattle trust boundary, memory ownership
    and packaging cost. Keep interfaces experimental until transactions and error lifetimes are exercised.
  - Spike Turso's parser and AST boundary before growing a general SQL front end. Reuse its conformance cases.

- [ ] M6. Create and round-trip SQLite files in an isolated writer.
  - Start with a fresh database, one table, one page and bound INSERT values. Add overflow, splits and
    allocation in separate increments. Check encoder/decoder round trips and prove page capacity bounds.
  - Have SQLite reopen every generated file, check rows and schema, and run integrity_check. Repeat after
    SQLite edits the file. Reject unsupported features before issuing writes. No editing user databases yet.

- [ ] M7. Deliver single-writer transactions and crash recovery.
  - Define locking and rollback journal semantics before in-place mutation. Add commit, rollback, busy
    handling and recovery with power-loss, disk-full and short-write injection at persistence boundaries.
  - Verify recovery yields a complete old or new state under documented filesystem assumptions.
    Check both engines after failed commits. Extend to UPDATE, DELETE, constraints and secondary indexes.
  - Enable writes on existing files only for validated configurations. Keep WAL and concurrency claims separate.

- [ ] M8. Stabilize the application API and ship language drivers.
  - Exercise real transactions, typed parameters, error propagation, resource cleanup and cancellation
    through a shared binding conformance suite. Prove ownership boundaries where Rattle can express them.
  - Pilot Python DB-API and JavaScript/TypeScript packages. Test installation and upgrades on supported
    platforms before declaring a stable ABI. Prioritize Rust, Go and other SDKs by demonstrated demand.

- [ ] M9. Extend interoperability and concurrency.
  - Add WAL replay and checkpoints, concurrent readers and mixed-engine lock tests in measured steps.
    Expand SQL, planner and migration coverage using recorded application workloads. Document differences.
  - Maintain a public map of compatibility, verified contracts and remaining assumptions by release.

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
