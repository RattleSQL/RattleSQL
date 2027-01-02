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

**M60 is next.** Keep a queue usable after a rejected batch. Start the v0.5 transaction work on a
private disposable file. Keep the ordinary CLI and both language packages read-only.

**Next action.** In [test_batch.py](transactions/test_batch.py), submit two edits to an existing
canonical items file. Make the second conflict, then retry with a free key on the same inode.
Use the [locked edit protocol](transactions/src/main.rt) from Python and a separate Node process.

**Acceptance.** Compare both clients with SQLite after refusal, explicit rollback and commit.
Check the counter, complete rows, both scans and integrity. Require unchanged bytes and no journal on
refusal. Run `make crash-test crash-verify` and record the client commands in [checks](docs/checks.md).

**Queue.** Prioritize a reproducible application failure over an example.

1. Interrupt both clients at each sync. Recover from the saved receipt after losing a reply.
2. Inject failed writes and competing locks. Check that a second writer cannot see a partial batch.

## What stays on hold

**More storage cases.** Keep the [one-byte root miss](docs/transactions.md#rotating-five-leaves)
as a refusal until a workload needs a deeper index. Rerun `make crash-test power-test fault-test update-preview`
when widening writes. Preserve [the commit order proof](docs/transactions.md#any-commit-any-power-cut).

**Shipping writes.** The [v0.4.0](docs/release.md) CLI and SDK are read-only. Keep the writer out of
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
  [v0.4.0](docs/release.md#checks-for-v040) covers this for the disposable queue with one priority index.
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
- [x] M29. [Run Optuna directly](docs/applications.md#can-optuna-find-the-best-trial-on-a-backup) with one URL change.
- [x] M30. [Remove a job](docs/transactions.md#removing-the-middle-job) after enqueue and reprioritization.
- [x] M31. [List every winning setting](docs/applications.md#which-settings-should-i-keep) when trials tie.
- [x] M32. [Select one study by name](examples/best_trial.py) on a backup shared by several experiments.
- [x] M33. [Rebuild a classifier under 64 KiB](docs/applications.md#which-model-fits-in-64-kib) from an Optuna backup.
- [x] M34. [Drain and refill a queue](docs/transactions.md#draining-and-refilling-a-queue) after a lost reply.
- [x] M35. [Export Django articles and restore them in SQLite](docs/applications.md#can-django-restore-the-export).
- [x] M36. [Compare accuracy and size](docs/applications.md#when-is-a-larger-model-worth-it) with two objectives.
- [x] M37. [Check a running study](docs/applications.md#can-training-continue-during-the-report) from the wheel.
- [x] M38. [Recover Optuna 4 settings](docs/applications.md#can-i-read-an-older-optuna-study) without migration.
- [x] M39. [Check 10,000 trials](docs/applications.md#ten-thousand-trials) with fewer parameters in memory.
- [x] M40. [Restore shared tags and empty links](docs/applications.md#can-django-restore-the-export) through Django.
- [x] M41. [Prefetch four Django tags](docs/applications.md#fetch-a-page-of-tags-in-two-queries) in two reads.
- [x] M42. [Share space between table leaves](docs/transactions.md#when-the-table-leaf-is-full) as an index grows.
- [x] M43. [Fetch 200 tied settings in two batches](docs/applications.md#ten-thousand-trials).
- [x] M44. [Add job 355 and grow both trees](docs/transactions.md#when-the-table-leaf-is-full).
- [x] M45. [Read filtered tags in two queries](docs/applications.md#fetch-a-page-of-tags-in-two-queries).
- [x] M46. [Compare settings after resuming](docs/applications.md#can-i-compare-trials-after-changing-the-search-space).
- [x] M47. [Grow from empty through both root splits](docs/transactions.md#from-empty-to-372-jobs).
- [x] M48. [Remove a promoted priority](docs/transactions.md#draining-a-multi-page-queue) without losing ties.
- [x] M49. [Drain and refill 355 jobs](docs/transactions.md#draining-a-multi-page-queue) in 32 KiB.
- [x] M50. [Create a named indexed queue](writer/README.md#start-an-indexed-queue) in RattleSQL.
- [x] M51. [Widen an integer priority](docs/transactions.md#changing-the-size-of-a-priority) through a root split.
- [x] M52. [Move a job with a long description](docs/transactions.md#changing-the-size-of-a-priority).
- [x] M53. [Alternate writers on a fresh queue](docs/transactions.md#one-queue-two-writers).
- [x] M54. [Verify the v0.4 queue and nine former refusals](docs/transactions.md#nine-queue-edits).
- [x] M55. [Insert job 532](docs/transactions.md#when-the-table-leaf-is-full) and split between untouched leaves.
- [x] M56. [Finish a long job](docs/transactions.md#finishing-a-long-job) and reuse the overflow chain.
- [x] M57. [Give each priority one owner](docs/transactions.md#one-job-per-priority) across both writers.
- [x] M58. [Refill a queue with descriptions](docs/transactions.md#refilling-a-queue-with-descriptions) in 36 KiB.
- [x] M59. [Read every job in priority order](docs/indexes.md#all-jobs-in-priority-order) after each edit.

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
