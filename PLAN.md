# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

Ship this in small steps. The first release is a dependable read-only CLI. Keep write experiments on
disposable files until locking, atomicity, durability and recovery have independent evidence.

## Now

**M1 is active.** Prove the complete SQLite varint decoder and demonstrate a failing implementation.
**Next action.** Show suffix independence and build a counterexample demo against the [decoder](wire/src/lib.rt).
[Byte-level tests](tests/test_varint.py) now pin the behavior through `--varint HEX [OFFSET]`.
Start with `make test` and [the current contracts](wire/src/lib.rt). Run `make proof-wire` while iterating.
The reader now uses nine finite stages checked against the [mathematical model](wire/specs/Lib.antt).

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

The direction includes a reader, a writer and language bindings. M1 and the read-only first release come
first. The sequence after v0.1, the binding languages and the acceptance details are working proposals.

- [x] M0. Read real SQLite files and check storage primitives. [Evidence](docs/measurements.md)

- [ ] M1. Demonstrate a complete checked varint decoder.
  - Scope the theorem over the input slice and starting cursor. Use a mathematical value and consumed length
    independent of the implementation. On success advance by exactly one to nine bytes. On truncation return
    an error at the end of the slice. A start already beyond the end fails without advancing.
  - Preserve the current first-terminating-byte rule. Bytes one through eight contribute seven bits each.
    Byte nine contributes all eight bits, even with its high bit set. Leave signed interpretation to the caller.
    Compare [SQLite section 1.6](https://sqlite.org/fileformat2.html#b_tree_pages) with Turso's read_varint.
    Record differences in treatment of malformed inputs before changing the current reader's behavior.
  - Prove termination, safe indexing, exact value and exact next cursor. Show trailing bytes cannot affect a
    successful decode. Include an invalid starting offset. Distinguish decoding from canonical encoding checks.
  - Route payload lengths, rowids, serial tags and interior keys through the checked implementation.
    Trace callers in [tree.rt](src/tree.rt) and [record.rt](src/record.rt). Avoid a parallel demo decoder.
  - Demonstrate both a ninth-bit fault and a new cursor or early-termination fault. Each deliberate mutation
    must fail at its intended clause. Show the input, expected result and incorrect outcome in a short example.
  - Exit when `make verify mutation` reproduces the checked behavior and negative controls, including all
    nine lengths and signed key extremes. Link the contract and runnable example in the README.

- [ ] M2. Ship v0.1 as a dependable read-only CLI for common SQLite snapshots.
  - Start with real, redistributable examples. Pick a small application database and a larger public dataset.
    Pin their sources or generators. Record licensing, snapshot preparation and representative user queries.
  - Run schema discovery, raw inspection, projection, counts, point queries, ranges and ordered limits on both.
    Use results to prioritize common schema gaps such as quoted identifiers, constraints or type declarations.
    Never ignore syntax that changes column meaning. Prefer clear rejection when faithful execution is missing.
  - Match SQLite on the published query corpus, including NULLs, BLOBs, Unicode and large signed integers.
    Keep unsupported cases visible. Test truncated pages, missing tables, sidecars and partial-output errors.
  - Document the supported file modes, SQL subset, JSON encoding, stderr, exit status and snapshot recipe.
    Demonstrate that reads leave input files untouched. Test a clean install and the documented commands.
  - Exit when the supported corpus, `make verify mutation`, scale checks and the demo pass on the release
    candidate. Publish reproducible results and known limitations. Keep the release scope read-only.

- [ ] M3. Reduce unnecessary page reads and make resource use predictable.
  - Start with [Turso's overflow fixtures](tests/test_turso.py). Avoid fetching unselected overflow values.
    Measure projected and full reads with identical answers for the selected columns.
  - Measure peak memory for long scans, deep trees and oversized records. Account for the visited-page set.
    Retain corruption detection when trading memory for work. Record remaining limits.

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
