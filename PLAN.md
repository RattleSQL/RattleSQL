# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

Ship this in small steps. The first release is a dependable read-only CLI. Keep write experiments on
disposable files until locking, atomicity, durability and recovery have independent evidence.

## Now

**M7 is active.** [Single-writer experiments](docs/transactions.md) run only in private temporary directories.
The CLI and bindings stay read-only. Try [two crashes](https://rattlesql.dev/?cut=rollback#crash)
or [the missing page](https://rattlesql.dev/flight.html). Run `make crash-demo reverse-demo retry-demo`.
- `make crash-counterexample` checks both binaries, rollback, resize and the two broken rules.
- `make fault-test power-test` covers 65 syscall errors and 378 [modeled cuts](docs/transactions.md#power-loss-model).
- [100 seeds](docs/transactions.md#100-seeds) matched SQLite on all 51,200 restarts with and without prior rows.
- [Mixed writers](docs/transactions.md#taking-turns-with-sqlite) alternate on one file. No concurrent writes.
- `make bindings-test` checks [application reads](bindings/test_reopened.py) after crashes and recovery.
- Only the transfer and validated indexed images are supported. Recovery needs known inputs or a receipt.
  The [byte model](docs/transactions.md#what-the-checker-establishes) assumes honest syncs and correct replay.

**Next action.** Check the [full Reader run](https://github.com/RattleSQL/RattleSQL/actions/runs/50586103209).
Check the milestone against the evidence. Review the image API in [bindings](bindings/README.md)
with `make bindings-test bindings-corpus` before starting the driver pilot.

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
