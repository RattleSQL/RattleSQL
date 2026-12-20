# Working on RattleSQL

RattleSQL reads SQLite files in Rattle. SQLite defines compatibility, Turso supplies reusable code and
regressions, and Rattle checks the contracts we actually state. Keep the engine independent of SQLite.

## Start here

1. Run `git status -sb` and `make context` at the root. Read [the plan](PLAN.md) through the active milestone.
   The user's current request takes priority. Preserve concurrent work and inspect incoming commits before pushing.
2. Read guides from the root down to each directory you will edit. The nearest guide refines its parents.
   `python3 tools/context.py src/tree.rt wire/src/lib.rt` lists the relevant guides for a cross-cutting task.
3. Find the narrowest existing test and the caller. Before writing a new feature, check the equivalent Turso
   helper and regression at the [pinned revision](third_party/turso/README.md). Try self-contained Rust directly.
   If dependencies dominate, reuse its fixture or algorithm. Keep provenance and the MIT notice.
4. Start with a failing example or a precise contract. Compare with SQLite on a disposable, closed snapshot.
   [Development setup](CONTRIBUTING.md) covers cold builds. Keep `.local/` between runs and out of searches.

## Change the guidance as you work

Apply this review on every change without waiting for someone to request documentation.

- Identify the assumption that changed and who depends on it. Update the implementation, callers, tests,
  proof statements and public claims together where affected. Search the old symbol or rule across tracked files.
- When a decision changes how the next contributor should work, replace the stale rule in the narrowest guide.
  Write the condition, action, reason and a check or example. Move shared rules up one level instead of copying.
- When a failure exposed a blind spot, preserve the smallest regression. Add guidance only if a future agent
  could still repeat the mistake despite the test. Promote mechanical rules to a check when practical.
- Add a short guide when creating a source directory. On moves, move responsibility and repair links.
  Retire obsolete advice. Keep session logs, speculative preferences, transient errors and secrets out of guides.
- Update [PLAN.md](PLAN.md) when scope, dependencies, the next step, a blocker or acceptance evidence changes.
  Leave one concrete next action, its files and a way to check it. Record unresolved questions as such.
  Keep the plan within 600 lines and 120 characters per line. At 480 lines or milestone close, move lasting context
  to its owner, keep linked outcomes, run `make compact`, and review the diff. Never infer user approval
  from a milestone or passing test.
- Before handing off, review the diff against the guides, run `make context`, and report what passed and
  what remains unverified. No rule changed is a valid outcome. Avoid edits that merely acknowledge a review.

## Public writing

The README and website are for someone deciding whether to try the engine. Lead with the goal and
what works today. Keep inline links to a word or short phrase, leaving the sentence in plain text.
State limitations near the claim. Keep build history, internal milestones,
proof diagnostics and contributor instructions in their own documents. Link to evidence instead of copying
each new result into the introduction. When adding a feature, cut stale or redundant text in the same pass.
Prefer ordinary language. Read the page aloud and remove any sentence that could describe any other project.

## Where to work

- [Engine](src/AGENTS.md) owns the CLI, file reader and SQL. [Wire](wire/AGENTS.md) owns pure contracts.
- [Writer](writer/AGENTS.md) owns fresh images only. Keep its tests and binary separate from the CLI.
- [Transactions](transactions/AGENTS.md) owns disposable crash experiments and SQLite recovery checks.
- [Bindings](bindings/AGENTS.md) owns the unproved C entry points, public header and Python consumer.
  Keep their proof status separate from the native engine and test both paths after interface changes.
- [Tests](tests/AGENTS.md), [examples](examples/AGENTS.md) and [tools](tools/AGENTS.md) own reproducibility.
- [Third-party material](third_party/AGENTS.md) owns licenses and pins. [Docs](docs/AGENTS.md) owns evidence.
- [GitHub](.github/AGENTS.md) covers shared assets and workflows. The same project owns rattlesql.dev.
  This guide covers `site/` because Pages publishes that entire directory. Preserve the existing brand, domain,
  font license and Open Graph preview. Check both narrow and wide layouts, keyboard controls and live links.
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
