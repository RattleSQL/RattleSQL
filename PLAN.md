# RattleSQL plan

Build a useful SQLite reader in Rattle. Test observable behavior against SQLite. Prove the properties that
matter most when a wrong byte, offset or key would silently change a result.

## Now

**M1 is active.** Prove the complete SQLite varint decoder and demonstrate a failing implementation.
**Next action.** Pin the cursor behavior in [format.rt](src/format.rt) with tests for every encoded length,
truncated prefixes, nonzero starts and untouched suffixes. Then move the shared decoding loop into wire.
Start with `make test` and [the current contracts](wire/src/lib.rt). Run `make proof-wire` while iterating.
The proof needs to cover the loop used by the reader. The existing digit and append contracts cover one step.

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
- The website is independently maintained. Leave site content, Pages deployment and DNS to its owner.

## Milestones

M1 and the read-only first release are the agreed priorities. The acceptance details are working targets.
Adjust the order within each milestone as evidence arrives. Later milestones are proposals.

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

- [ ] M5. Decide the next public interface from demonstrated demand.
  - Evaluate a stable embedded reader and a wider SQL front end against the corpus and consumer needs.
    Prototype the smallest reusable Turso parser boundary before committing to a parser rewrite.
  - Revisit writes separately. They require an explicit locking, durability and crash-recovery design.
    Do not extend read-only guarantees to live databases or mutation paths.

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
