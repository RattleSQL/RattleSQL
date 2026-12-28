# Compatibility and regression tests

Use [DatabaseCase](support.py) and a disposable SQLite database. Close every writer before running the CLI.
Use `BINARY` so the same tests exercise both the fast and checked builds. No network or private fixtures.

- Reproduce a mismatch with the smallest real file. Compare ordered results with SQLite and check types when
  relevant. Python equality alone cannot distinguish an integer from an integral float.
- For unsupported syntax, assert the error and absence of unintended output or writes. For late corruption,
  check exit status separately because the reader streams rows. Use a timeout for traversal regressions.
- Keep contract counterexamples in [the mutation tool](../tools/mutation.py). Add a reader-level case when a
  parser or caller could violate a proven helper's premise. Record the boundary in the owning guide.
- Iterate with `make build` and `python3 -m unittest discover -s tests -p 'test_tree.py' -v`.
  Run `make test` across modules. A broader query change also merits `make matrix`.

If a new fixture catches a repeatable class of mistakes, make it easy to reuse in support.py or the matrix.
- A table that won't open matters more than a missing function. When an application's schema fails, add it to
  [test_app_schemas.py](test_app_schemas.py) first. Write the declaration yourself and keep only what matters.
