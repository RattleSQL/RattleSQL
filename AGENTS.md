# Working on RattleSQL

RattleSQL reads SQLite files in Rattle. SQLite defines compatibility, Turso supplies reusable code and
regressions, and Rattle checks the contracts we actually state. Keep the engine independent of SQLite.

## Start here

1. Run `git status -sb` and `make context` at the root. Read [the plan](PLAN.md) through the active milestone.
   The user's current request takes priority. Preserve concurrent work and inspect incoming commits before pushing.
2. Read guides from the root down to each directory you will edit. The nearest guide refines its parents.
   `python3 tools/context.py src/tree.rt wire/src/lib.rt` lists the relevant guides for a cross-cutting task.
3. Start each feature with Turso's [pinned implementation and regression](third_party/turso/README.md).
   Try self-contained Rust directly. For code tied to its pager, VM or macros, port the algorithm and fixture.
   Explain any departure beside the source link. Keep the MIT notice and check the local caller against SQLite.
4. Start with a failing example or a precise contract. Compare with SQLite on a disposable, closed snapshot.
   [Development setup](CONTRIBUTING.md) covers cold builds. Keep `.local/` between runs and out of searches.

## Change the guidance as you work

Apply this review on every change without waiting for someone to request documentation.

- Identify the assumption that changed and who depends on it. Update the implementation, callers, tests,
  proof statements and public claims together where affected. Search the old symbol or rule across tracked files.
- When a decision changes how the next contributor should work, replace the stale rule in the narrowest guide.
  Write the condition, action, reason and a check or example. Move shared rules up one level instead of copying.
- Every run reads the guides on its path, so each line costs every later run. Before adding one, look for one to
  remove. `make context` names guides over 16 KB. Leave out what a named test already enforces.
- When a failure exposed a blind spot, preserve the smallest regression. Add guidance only if a future agent
  could still repeat the mistake despite the test. Promote mechanical rules to a check when practical.
- Add a short guide when creating a source directory. On moves, move responsibility and repair links.
  Retire obsolete advice. Keep session logs, speculative preferences, transient errors and secrets out of guides.
- Update [PLAN.md](PLAN.md) when scope, dependencies, the next step, a blocker or acceptance evidence changes.
  Leave one concrete next action, its files and a way to check it. Record unresolved questions as such.
  Below it keep an ordered queue. Take the top item next and keep the order unless one is blocked.
  Put finished work in [checks](docs/checks.md) beside the test that protects it, never in the plan.
  Keep the plan within 240 lines and 120 characters per line. At 200 lines or milestone close, move lasting context
  to its owner, keep linked outcomes, run `make compact`, and review the diff. Never infer user approval
  from a milestone or passing test.
- Before handing off, review the diff against the guides, run `make context`, and report what passed and
  what remains unverified. No rule changed is a valid outcome. Avoid edits that merely acknowledge a review.

## Public writing

Write for a person deciding whether to try RattleSQL. Lead with the goal, what ships today and one
way to try it. State limits beside the claim. Use ordinary language and short links such as “Try”.
Read the page aloud. Cut any sentence that could describe any database.

**Keep the root README a one-minute read.** Aim for 250 words or fewer outside its generated blocks.
`make context` flags drift. Before adding anything, decide what it replaces. Releases and milestones never
change its prose. Status comes from [progress.json](site/progress.json) through `make status`.

- Show impact with a specific question, a surprising result and a way to reproduce it. Pick a small
  example someone can remember. Keep the version and comparison clear.
- Use the banner and a legible visual that explains a result. Check it at phone and desktop widths.
  Give it meaningful alt text. Verify numbers against the linked measurement before changing them.
- Put comparisons, setup details and longer demos in docs or on the site. Keep build history, agent
  context and proof diagnostics out of public introductions. Avoid link lists and feature dumps.
- Keep the [read comparison](docs/features.md) scoped to its 24 examples.
  Update its chart with `make features-record` when results change. Review the named differences,
  then run `make features`. Keep the SQL and fixture fixed across releases. Never infer a parity percentage.

## Where to work

- [Engine](src/AGENTS.md) owns the CLI, file reader and SQL. [Wire](wire/AGENTS.md) owns pure contracts.
- [Writer](writer/AGENTS.md) owns fresh images only. Keep its tests and binary separate from the CLI.
- [Transactions](transactions/AGENTS.md) owns disposable crash experiments and SQLite recovery checks.
  [Disk](transactions/disk/AGENTS.md) owns the proof of the commit order. Run `make disk-proof`.
- [The Foundation page](docs/foundation.md) records what we and the compiler's maintainers offered each other.
- [Bindings](bindings/AGENTS.md) owns the unproved C entry points, public header and Python consumer.
  Keep their proof status separate from the native engine and test both paths after interface changes.
- [Tests](tests/AGENTS.md), [examples](examples/AGENTS.md) and [tools](tools/AGENTS.md) own reproducibility.
- [Third-party material](third_party/AGENTS.md) owns licenses and pins. [Docs](docs/AGENTS.md) owns evidence.
- [GitHub](.github/AGENTS.md) covers shared assets and workflows. The same project owns rattlesql.dev.
  This guide covers `site/` because Pages publishes that entire directory. Preserve the existing brand, domain,
  font license and Open Graph preview. Check both narrow and wide layouts, keyboard controls and live links.
  The home page states the goal and installs the latest release, so its copy stays the same between releases.
  Record what changed in [progress.json](site/progress.json), then run `make status`. It feeds the one status
  table on the site and in the README. Mark a cell
  2 for yes, 1 for partly or a prototype, 0 for not yet, and tie every level to a test or contract in docs.
  Keep scene.js decorative. The page has to work with its still image, without WebGL and with reduced motion.
  Confirm Pages deployment for site changes. See [browser checks](CONTRIBUTING.md#website). DNS and social settings need no changes for ordinary releases.
- This file governs root build files and `proofs/`. Only AnTT files belong in Rattle's `proofs/` and `lemmas/`
  trees. Keep their instructions in the owning crate's guide. Root `proofs/Lib.antt` supplies the executable's
  default tactic. Check it with `make verify` and review the exact goal before changing proof automation.

## Choose checks proportionate to the change

- `make test` builds the fast, unproved binary. Add `make matrix` for query or storage behavior.
- `make proof-wire` isolates storage contracts. Run `make verify mutation` for proof and contract changes.
  Only the checked build establishes the stated properties. Preserve the distinction in every public claim.
- Use `make demo`, `make trace` or `make scale` for their corresponding examples and measurements.
- The root Makefile, Bazel targets and [CI workflow](.github/workflows/reader.yml) need to agree on commands,
  dependencies and binary paths. Run `make check-graph` before committing Bazel changes. Check both
  build paths after changing source layout or toolchain. For engine visibility include the bindings
  and transactions packages and exercise the actual consumers with `make bindings-test crash-verify`.
