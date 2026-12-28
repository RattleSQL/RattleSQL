# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

**Where we can lead.** Reads already match SQLite on hundreds of queries, but no application can save anything.
Others have more SQL. A commit whose crash safety is proved is something we have not seen elsewhere, and the
[order of our writes](docs/transactions.md#any-commit-any-power-cut) now is. Go deep on that one path until
someone can save a row with it. Then widen.

**How we choose what to widen.** Let real applications tell us. Hundreds of hand-picked queries matched SQLite while
v0.2.1 opened only 51 of the 116 tables that seven common tools create. One run of those tools showed it. Shadow mode
does the same for every query. An application keeps running on SQLite, RattleSQL answers beside it, and we rank
what it refused or got wrong. Users risk nothing, and "drop-in" becomes a number they can measure themselves.

## Now

**M16 is active.** Change one row in a file SQLite made and keep it through a crash.
Spend roughly 70% on that write path, 20% on proofs and [the Rattle Foundation](docs/foundation.md) and 10% on
wrong answers. Add SQL syntax only when an application, an issue or the shadow list needs it, and name which.
[v0.2.2](docs/release.md) is read-only. Keep the [writer](writer/README.md) and [crash tests](docs/transactions.md)
on disposable files. Existing-file and receipt modes remain restricted to the canonical items fixture
until journal recovery, same-size updates and locking pass and the owner approves a release.

**Next action.** Rebuild one rowid leaf for a shorter or longer unindexed text value that still fits.
Start in [update.rt](src/update.rt) and [test_update.py](transactions/test_update.py). Preserve the other cells,
check the free space and refuse overflow or a split. Compare typed rows, integrity and untouched pages with
SQLite on disposable copies. Kill at every step and compare both repairs with make crash-test crash-verify.

**Queue.** When the next action is done, move the top item up and make it concrete. Split anything too big for
one run. Add a discovery where it belongs in the order. Skip an item only if it is blocked, and say by what.

1. Build shadow mode in Python, outside the engine. `import rattlesql.shadow as sqlite3` returns SQLite's answer every
   time. It also runs each SELECT on a private copy and records same, refused or different. Compare values, types and
   column names, and order only under ORDER BY. An error in the shadow must never reach the application. Reports hold
   query shapes and counts, never values, and stay on the machine. Test it on a live WAL database, since a serialized
   copy is refused until `PRAGMA journal_mode = DELETE` runs on it. Test uncommitted changes and reuse of a copy.
2. Run Django's own tests through it in a container. Commit the ranked list with versions, counts and the command.
   Count queries that call Python functions separately. Fix every different answer first, then the refusal that
   blocks the most queries. Add SQLAlchemy and Wagtail next. Repeat the run before each release.
3. Allow an indexed column by editing that index in the same commit. Keep the other refusals.
4. Take SQLite's locks around that update. Return busy to a live SQLite reader or writer, and let it win.
   Recheck the change counter under the lock. Extend make cursor-demo and test_existing.py.
5. Offer it from Python as an experimental call on an existing file. Prepare v0.3 and ask the owner to release it.
6. Add v0.2.2 to the [release comparison](tools/release_compare.py) with the digests in docs/release.md. Compare all
   36 application requests, page visits and memory with the earlier releases, then update features.py and the
   replay on coverage.html.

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
- v0.7. Switch real applications by changing their driver. Start with those where shadow mode refused nothing and
  found no difference. Compare migrations, query results, errors, latency and peak memory on identical inputs.
  Publish a reproducible compatibility matrix.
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
  - Python is [on PyPI](https://pypi.org/project/RattleSQL/). Pilot its DB-API and npm. Test upgrades on supported
    platforms before declaring a stable ABI. Prioritize Rust, Go and other SDKs by demonstrated demand.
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

- [ ] M16. Transactions beyond the fixed fixture.
  - [Repeated splits](docs/transactions.md#repeated-index-splits) matched across 2,048 restarts and two boundaries.
    Keep [35 resize faults and 28 interrupted queue faults](docs/transactions.md#failed-system-calls).
  - [Named SQL scripts](docs/transactions.md#a-job-queue-with-a-named-index) cover 67 stops on a jobs queue.
    [Shared priorities](docs/transactions.md#tied-priorities) cover 73 more. Both drivers read the interrupted split.
    [DESC](docs/transactions.md#descending-priorities) adds 51 stops. Keep writes disposable until release review.

- [ ] M17. Track compatibility and performance across releases. [Comparisons](docs/checks.md#releases-and-comparisons).

## How to iterate

- Pick the smallest end-to-end example that changes a user's result or closes a proof gap.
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
