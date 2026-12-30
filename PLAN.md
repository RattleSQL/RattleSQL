# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

**First use case.** Before spending another day training a model, can a Python user independently
check which settings won a previous experiment? Run their existing Optuna report on a SQLite backup.
Change one connection URL. Leave the training database alone. Demand for this workflow is still unconfirmed.

**How we choose work.** Fix wrong answers and risks to data first. Then prefer a reproducible user report
or an existing application's blocked task over a new example. Reproduce it on the published package and
on main. Count a workflow once, even when it issues hundreds of SELECTs. Separate setup failures, refusals,
wrong results and unconfirmed results. Tie proofs to a concrete failure and state the assumptions.

## Now

**M29 is active.** Read [Optuna's best trial](docs/applications.md#can-optuna-find-the-best-trial-on-a-backup)
from a closed study through an installed RattleSQL wheel. Change only the database URL in the Python program.
On the five-trial study, main matched 49 of 50 statements in replay. The query that picks the winner failed.
Neither v0.3.1 nor main registers a SQLAlchemy dialect. [Shadow mode](docs/applications.md#same-tests-two-drivers)
serves SQLite's answers. Only a direct run counts.

**Next action.** Turn the five-trial example into a regression in a new `tools/optuna_report.py`.
Pin Optuna 5.1.0 and reuse `tools/sqlalchemy-shadow.lock`. Add `make optuna-report` for a SQLite control and
a candidate in separate processes outside the checkout. Reproduce both blockers.

- Capture Optuna's `ORDER BY CASE` on the join in `tests/test_join.py`. Reduce the `unknown join column`
  error in src/sql.rt and src/join.rt. Compare the original query and bindings with SQLite, including
  finite scores and infinities. Keep the ordering rule Optuna uses.
- Use [Turso's driver switch](third_party/turso/README.md) to guide a read-only dialect in bindings/rattlesql.
  Register it in tools/python_wheel.py. Keep SQLAlchemy optional. First check a simple score report and
  session cleanup. Then run Optuna's own initialization, study lookup and `best_trial` unchanged.
  Run `make bindings-test bindings-wheel optuna-report`. Surface any required write or migration as a blocker.

**Acceptance.** With `sqlite+rattlesql:///study.db`, return trial 2, score 0.1 and settings `{"x": 0.1}`.
Match SQLite on Python types, minimizing and maximizing, incomplete trials and an empty study's error.
Reopen and repeat. Verify every database read used RattleSQL with no SQLite connection or shadow fallback.
Reject writes and unsafe snapshots. Compare file bytes and sidecars before and after. State the exact
Optuna version and supported operations. Keep untested workflows out of compatibility claims.

**Queue.** Move the first item up when the current task passes. If blocked, record why and take the next.

1. Let a user repeat the check on their own study. Try the install from a clean environment, document
   the safe [backup step](examples/snapshot.py), snapshot lifetime, supported studies and return to SQLite.
   Compare time to first result, warm p95 and peak memory with SQLite on identical small and large studies.
   Publish the steps, cost and limits on rattlesql.dev. Record whether anyone independently repeated
   the check and what decision it helped them make. Give their blockers priority over the next example.
2. Try a second application with the same driver. Prefer a reported blocker. Otherwise use the read half
   of SQLAlchemy 2.1.10's examples/association/basic_association.py on an existing order database. Verify
   the complete order, related items, timestamps, discounted purchases and an empty result.
3. Help developers assess their own app locally. Extend [shadow reports](bindings/README.md#shadow-mode)
   to show which operation blocked a named task and why, without recording SQL or values. Verify the fix
   by running the task directly. Try Django's [NOT EXISTS reads](docs/applications.md#most-frequent-native-refusals)
   if they stop the chosen task.
4. Complete a disposable job queue from Python. Enqueue, change priority, remove and reopen jobs
   on one file. Alternate with SQLite and compare both scans, busy handling and recovery at every step.
   Let the first failing operation determine the storage change.

## What stays on hold

**More storage cases.** Keep [test_full_table_leaf](transactions/test_index_insert.py) as the first
redistribution case if enqueue runs out of room. Check the copied table divider and both index allocations.
Try a neighbor before splitting. Keep the [one-byte root miss](docs/transactions.md#rotating-five-leaves)
as a refusal until a workload needs a deeper index. Rerun `make crash-test power-test fault-test update-preview`
when widening writes. Preserve [the commit order proof](docs/transactions.md#any-commit-any-power-cut).

**Shipping writes.** The [v0.3.1](docs/release.md) CLI and SDK are read-only. Keep the writer out of
the Python wheel. Use the separate [preview](docs/update.md) on disposable files and leave recovery to
SQLite. Only canonical items batches support receipt replay. Repeat `make application-shadow` and follow the
[staging guide](CONTRIBUTING.md#stage-a-linux-release) before release. The owner publishes the stable GitHub release.

## SQLite replacement gates

These are proposed release targets. Publish evidence and remaining incompatibilities at each gate.
Passing a finite query set measures that workload alone. Track silent mismatches separately from refusals.

- v0.3. An application reads its pages through the SDK with unchanged SQL and saves one edit in a file that
  SQLite made. The edit changes one row in place, behind an explicit experimental switch. Its commit follows the
  [proved order](docs/transactions.md#any-commit-any-power-cut) under SQLite's locks. Kill it at every step, reopen
  in SQLite and compare every byte that should not have changed. Pin the schema, SQL and bindings. Compare
  values, types, column names, order and empty results. Publish the reproducer, latency, memory and limits.
- v0.4. Create user-defined tables and maintain multi-page indexes across INSERT, UPDATE and DELETE.
  Exercise splits, merges, free pages, constraints and overflow. After each batch, reopen, check integrity
  and edit in SQLite. Reopen in RattleSQL and compare table scans and indexed reads with SQLite.
- v0.5. Commit or roll back single-writer transactions from Python and Node. Kill the writer at each sync,
  inject I/O failures and check that either complete state survives. Require exclusive ownership and recovery.
- v0.6. Test concurrent readers, lock contention and live WAL interoperability with SQLite in both roles.
  Cover checkpoints with held snapshots, restart, busy handling and cancellation.
- v0.7. Extend the early read-only driver switch to complete read/write applications. Use their own setup,
  migrations and queries. Compare results, errors, latency and peak memory on identical inputs. Publish a
  reproducible compatibility matrix with all unsupported steps visible.
- v1.0. Support a documented production workload with a stable API, recovery guarantees, upgrade tests
  and explicit limits. Track full SQLite API, extension and SQL compatibility separately.

Keep the [checks that already pass](docs/checks.md) green. No SQLite fallback in the engine.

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
  - Pilot [Python DB-API](https://pypi.org/project/RattleSQL/) and [Node.js](https://www.npmjs.com/package/rattlesql)
    drivers. Test upgrades before declaring a stable ABI.
    Prioritize Rust, Go and other SDKs by demonstrated demand.
  - [Upgrade CI](https://github.com/RattleSQL/RattleSQL/actions/runs/50621313393) passed both load orders.
    The foreign adapter is unproved. Write APIs still need real transactions and a compatibility policy.

- [x] M9. All 12 single-table requests in the CLI and both drivers. [Page counts](docs/dialect.md#music-catalogue)
- [x] M10. All 16 catalogue requests match SQLite. [Python and TypeScript measurements](docs/music.md)
- [x] M11. [SQL comparison](docs/dialect.md) matches 358/358 pinned statements and all 36 application queries.
- [x] M12. [Fresh SQL scripts](writer/README.md) and [disposable recovery](docs/transactions.md#one-query-two-answers).
- [x] M13. [Offline WAL checkpoints](docs/wal.md) and [mixed readers](docs/transactions.md#holding-a-read-lock).

- [ ] M14. Application transactions and driver stability.
  - [Indexed notes](docs/transactions.md#indexed-notes) cover 73 stops and 63 more with overflow pages.
    Require recovery, locking (`make cursor-demo`), durability and mixed-engine evidence before application writes.
    SQLite reuses overflow pages on six recovered copies. Schema edits survive 24 process stops across 12 copies.
  - [SQLAlchemy offsets](bindings/README.md#offset-only-reads) and [numbered slots](docs/cli.md#numbered-parameters)
    match SQLite on the tested reads. [Schema discovery](docs/cli.md#inspect-table-columns) matches on 24 queries.
    Test Cascabel with a read-only backend once Rattle's ORM lands. Generated data reads remain unsupported.
  - [Transfer](docs/transactions.md#torn-bytes) covers 16 byte mixtures and five omitted syncs.
    [Any commit](docs/transactions.md#any-commit-any-power-cut) keeps the old or new database through a power
    cut on the Foundation's disk model. The [statement](https://github.com/RattleSQL/RattleSQL/issues/4) is a draft.
    [Repair](docs/transactions.md#however-often-the-power-goes) survives any number of kills and power cuts.
    Isolate both [varint failures](docs/varint.md) for [#794](https://github.com/rattle-foundation/rattle/issues/794).
  - [Installed drivers](bindings/README.md#stop-and-retry-a-query) survive SQLite recovery, a blocked commit,
    retry, rollback and [WAL mode changes](bindings/README.md#when-is-it-safe-to-retry). ABI policy remains open.
    [Migrations](bindings/README.md#can-a-missing-journal-turn-null-into-text) cover eight stages in C, Python and Node.

- [ ] M15. Broader SQL on the same snapshots. Paused except for wrong answers and queries that a named
  application needs. [Every check so far](docs/checks.md#sql).

- [x] M16. [Update one indexed row](docs/release.md#checks-for-v030) in a disposable SQLite file.

- [ ] M17. Track compatibility and performance across releases. [Comparisons](docs/checks.md#releases-and-comparisons).

- [x] M18. [Move a leaf key across a two-level index](docs/transactions.md#moving-an-indexed-key) with crash tests.
- [x] M19. [Update root keys and redistribute a full leaf](docs/transactions.md#when-a-leaf-is-full) in place.
- [x] M20. [Move a separator and grow an index](docs/transactions.md#when-the-index-grows) on a disposable file.
- [x] M21. [Balance three leaves](docs/transactions.md#three-leaves) and journal a separate donor.
- [x] M22. [Reuse freelist leaves and trunks](docs/transactions.md#reusing-a-free-page) over consecutive splits.
- [x] M23. [Merge leaves and collapse an index](docs/transactions.md#when-a-page-comes-back) during UPDATE.
- [x] M24. [Check ownership](docs/transactions.md#accounting-for-every-page) across unrelated trees and overflow.
- [x] M25. [Rotate across five leaves](docs/transactions.md#rotating-five-leaves) without consuming a free page.
- [x] M26. [Read adjacent Django articles](docs/applications.md#next-and-previous-articles) with tied dates.
- [x] M27. [Grow an index root](docs/transactions.md#adding-job-186) with zero, one or two free pages.
- [x] M28. [Insert one indexed job](docs/update.md#add-a-job-on-main) through the opt-in Python preview.
- [ ] M29. Read the best trial with Optuna's own API by changing only the database URL.

## How to iterate

- For every milestone, record who can now finish which task, a command to try it, the before and after
  result on the same input, and what still blocks adoption. Separate an example from independent usage.
  Use the fastest relevant feedback loop. Do not turn every edit into a full release rehearsal.
- For new behavior, add a differential test or an explicit rejection case. For risky storage arithmetic,
  prefer a local contract and a counterexample. Recheck the executable after changing proof boundaries.
- A green fast build is useful for iteration. It does not check proofs. Keep checked and observed claims separate.
- The remaining design choices are revisable. Replace a rule if it creates friction without catching mistakes.
  Keep the reason and check close to the code. Keep decisions affecting project scope here.

## Keeping this plan small

- Keep one active milestone, one next action with a check, and an ordered queue of at most seven items.
  Replace them when work advances. Use Git for history. Do not append per-session status reports.
- Put finished work in [checks](docs/checks.md) with the test that protects it. Keep this file for work ahead.
- Keep the plan within 240 lines and 120 Unicode characters per line. Start consolidating near 200 lines.
- To close a milestone, put its outcome and evidence link on the checklist line, mark it done, and move
  any live decisions or unfinished work elsewhere. Run `make compact` and inspect the diff.
  Only indented detail under completed, linked milestones is disposable. Retain the outcome and its evidence.
- Run `make context` after edits. If context is lost, resume from Now and the named test before widening scope.
