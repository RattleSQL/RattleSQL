# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

Ship this in small steps. The first release is a dependable read-only CLI. Keep write experiments on
disposable files until locking, atomicity, durability and recovery have independent evidence.

## Now

**M7 is active.** The reader and bindings stay read-only. The [writer](writer/README.md) builds fresh images.
[The transfer demo](docs/transactions.md) kills a Rattle process at 12 points. SQLite rolls back the journal.
Run `make crash-demo`, `make crash-test` or `make crash-verify`. The harness creates its own disposable files.
[The replay](https://rattlesql.dev/#crash) uses measured results checked by the crash suite.
Rattle recovery matches SQLite on the fixture, including 24 kills during rollback. 64 short-write cases pass.
`make fault-test` checks the actual syscall sequence and 65 Linux error injections with strace.
`make power-test` checks 378 modeled power cuts. See [assumptions](docs/transactions.md#power-loss-model).
[Indexed batches](docs/transactions.md#indexed-batches) cover updates, deletes, constraints, growth and shrink.
`make reverse-demo` kills SQLite between cache flushes. Rattle restores the [journal](docs/transactions.md).
[Existing-file checks](transactions/test_existing.py) require exact locked images. Refuse stale plans and rollover.
`make sequence-test` compares 1,024 batches on one file. Both engines agree after 512 interruptions.
[`make crash-counterexample`](docs/transactions.md#the-missing-page) shows why truncation needs undo records.
[Byte model](docs/transactions.md#what-the-checker-establishes) checks contents and length under sync assumptions.
The locked edit path reads its own rows through engine::Database::from_image. See transactions/test_existing.py.
[Receipt recovery](docs/transactions.md#restart-without-the-original-rows) matches SQLite across 512 restarts.
[`make retry-demo`](docs/transactions.md#the-lost-reply) distinguishes both outcomes after a lost reply.
[Flight log](https://rattlesql.dev/flight.html) replays the missing-page counterexample.
[Mixed writers](docs/transactions.md#taking-turns-with-sqlite) alternate 24 commits on the same file.
**Next action.** Review M7 evidence and remaining limits against the milestone. Run the manual Reader workflow
including `make crash-counterexample` and the syscall fault suite. Reconcile the public claims and plan.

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
