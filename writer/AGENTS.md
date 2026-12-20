# Fresh images only

This crate emits a complete new database to stdout. It accepts no paths and never edits files.
Keep it separate from the released CLI and bindings. See [the experiment](README.md) for the input contract.

- Run `make writer-fast-test` while editing. It exercises the same fresh files without proof checking.
  Share only the scripts and images libraries with the transaction harness. Keep parsing and image
  construction in memory. Run `make crash-test` too when a script or encoding change affects replay.
- Run `make writer-test` for the checked writer, then repeat with `RATTLESQL_BIN=bazel-bin/rattlesql` after
  `make proof` to use the checked reader too. The tests must fail on a nonzero writer or reader exit.
- Create files exclusively in temporary directories. Check the schema, integrity and ordered rows using SQLite,
  check the same rows through RattleSQL, then repeat after an edit by SQLite. Close each connection first.
- Pair every new boundary with a regression on both sides. A rejected input must yield no image bytes.
  A failed stdout write can be partial. Always discard the entire result on failure.
- [Source](src/AGENTS.md) owns layout rules. Keep the default tactic in proofs/Lib.antt and no Markdown there.
  When an input or format limit changes, update the examples, assertions and [plan](../PLAN.md) together.
