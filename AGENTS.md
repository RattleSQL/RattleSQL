# RattleSQL contributor notes

- The read-only CLI is Rattle. Python creates disposable SQLite fixtures, runs
  the binary and checks the results. Keep the CLI independent of SQLite.
- Before implementing a SQLite feature, look for the corresponding Turso
  code and regression case. The pinned revision and paths live in
  `tools/turso.py`. Try isolated Rust functions in the Rust dialect first.
  Keep upstream license and source links with copied material. Reuse test
  setup SQL even when a whole module would pull in unrelated dependencies.
- SQLite's file format and observed behavior are the compatibility reference.
  Close the writing connection before launching RattleSQL. Cover unsupported
  syntax and malformed inputs as well as successful queries.
- Use `make test` for the edit loop, `make matrix` for scans and seeks,
  `make scale` for a million rows, and `make trace` to cross-check reads.
  `make demo` runs the README example.
- The fast binary skips proofs. Run `make proof-wire` while editing contracts,
  then `make verify mutation` to check the full executable and negative controls.
  Keep `.local/` between runs. Avoid searching the compiler and Bazel caches.
  The installed Rattle guide is in `.local/toolchain/rattle/docs/GUIDE.md`.
- Separate checked contracts from empirical claims. Tie numbers to a command,
  fixture and SQLite version. Keep README examples and docs in sync with output.
