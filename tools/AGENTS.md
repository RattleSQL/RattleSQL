# Local tools and experiment runners

- `setup` pins the community compiler and optional Bazel. Keep binaries and caches in `.local/`.
  Verify hashes before executing downloads. Preserve the local `RATTLE_HOME` override.
- `foundation` checks a separate [preview](../CONTRIBUTING.md#rattle-foundation-preview).
  Use the compiler and sources from the same release. Run `make foundation-check` on the committed tree.
- `build` skips proofs. `bazel` runs checked targets. Pass `--writer` for the fresh-image CLI and `--transactions` for the
  crash experiment. Keep dependencies and entry points aligned with
  [the Makefile](../Makefile). Test cold setup for pin changes and warm rebuilds for dependency changes.
  Stage fast binaries under .local/ and rename after success. Parallel SDK and crash tests can rebuild
  the same transaction binary. A failed build must leave the previous executable in place.
  Finish comparisons against bazel-bin/rattlesql before rebuilding changed sources. Bazel can remove
  that path during linking. For a baseline, copy the checked binary under .local/ and set RATTLESQL_BIN.
- `snapshot_demo.py` must show three distinct views of a WAL transaction. Force uncommitted frames
  to spill before taking the first backup. Only SQLite opens the live source. Use child processes
  for extra file descriptors so the writer retains its locks. Run `make snapshot-demo compatibility`.
- `mutation.py` requires a successful baseline and a failure on the intended proof clause.
  Mutate copies. A stale source match, missing compiler or unrelated failure must not pass.
  Each random package has a separate bazel-bin tree. Remove only that run's new output after the build,
  keeping .local/mutation-*.log for diagnosis. Compare bazel-bin/mutation_* before and after make mutation.
  `make counterexample` separately runs two rejected copies without proofs on disposable inputs.
  `make writer-test` runs the separate `--writer` check on a copy of the writer after its baseline.
  `make crash-counterexample` checks the transaction baseline and replays the rejected WAL,
  rollback and sync rules. For just the WAL, run `make wal-counterexample`. Check the named goal,
  [recording](../site/wal.json) and full checkpoint images at all three lengths. Keep only the last
  five bytes of the frame and the optional zero in the recording. Earlier free space can vary by SQLite version.
  Keep the decoder witnesses in sync with [the website](../site/index.html) and the proof documentation.
- `webcheck.py` checks keyboard interaction, narrow screens and shareable replay URLs with Playwright.
  Keep it optional. Use `--releases` to focus on the status table and release replay. Test local files first.
  After Pages deploys, run with `--live` to compare the public bytes against tracked site files before
  replaying the demos. Never request untracked paths.
  Read expected balances from the recorded executions and check the address after each state change.
- `context.py` is a fast, offline check. Keep it usable before toolchain setup. Test both positive and
  negative paths when changing guide discovery or plan compaction.

When a command changes its inputs, output or cost, update the narrowest affected guide and its documented example.

## Checks by workload

Read the notes for the area you change. Keep local details there and shared rules here.

- [Matrix, page reads, window queries, joins and indexes](matrix.md)
- [Chinook, application workloads and recorded results](catalogue.md)
- [Corpus, SQL sample and pinned Turso comparisons](turso.md)
- [Release comparisons, SDK packaging, upgrades and benchmarks](package.md)
- [frameworks.sh](frameworks.sh) installs current packages from the network and runs their code. Use a disposable
  container. Record the versions beside any count, since a new release can change its schema.
