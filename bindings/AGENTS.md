# Experimental foreign interface

The checked Rattle library owns database behavior. Foreign entry points are unproved. Keep them in this
separate Bazel package and never change a checked target's proof mode to satisfy a binding build.

- Keep the public C header, Rattle exports and Python declarations aligned. Test the same rows with both consumers.
- Treat slices as pointer and length pairs. Borrow rows only inside the callback. Copy retained data before return.
  Keep the library loaded for the life of the process. Link the shared image with nodelete.
- Keep paths and byte images distinct, even when Python receives a bytes path. Never treat a failed open
  as permission to read the file alone. Run `make bindings-corpus` to check both sources on identical data.
- Use the shared parameter cases in `fixture.py` for both Python and Node. Preserve integer-only C calls.
  Put ISO week formats, including bound formats, with the SQLite 3.46+ cases. Older SQLite returns
  NULL for these directives. Run the parameter comparisons with both versions when adding formats.
  Test invalid ranges, bad UTF-8 and unsupported comparisons before either result callback.
  Use GROUP BY positions or unambiguous aliases. Both sample and samples have a column named b,
  so GROUP BY b resolves to the source BLOB even after SELECT expression AS b.
  Use a final ORDER BY with a unique tie breaker to page across tables. For streaming UNION ALL
  order each input inside a subquery. SQLite may use a text index for IN and return the same IDs
  in a different order. Check exact pages, headers, types and cancellation in test_union_progress.
  Keep data-dependent aggregate failures in DATA_ERRORS. Verify RSQL_READ after the column names,
  with no rows delivered for those cases. Streaming queries can still fail after earlier rows.
- Compare typed output with SQLite, including embedded NULs, empty BLOBs and both integer limits.
  Run the callback failure path as well as successful queries. Do not publish a stable API claim.
- `make bindings-test` supplies the isolated writer and test helpers from transactions/.
  Use them only on fresh temporary fixtures. Check refusal with a journal, then compare the
  closed snapshot after independent recovery. Never recover a database inside an adapter.
  For the cold journal in pending_snapshot, require path refusal before callbacks. Compare both
  sources only after SQLite retries the edit and closes the database. Run test_pending_writer.
  In make preview-upgrade, keep the installed driver alive across driver_retry stages on one inode.
  Acknowledge each stage only after both path APIs finish. A fresh process can hide stale results.
  For notes_retry retain only closed images. Recheck earlier headers and typed rows after the column
  disappears. Even a detached file that passes integrity_check can return the wrong label.
  For queue restarts, fork each undo stop from the same synced pair. Check path-only RSQL_OPEN
  before replay and both sources afterwards. Run test_shared_priority_split and make bindings-node.
- Classify failures where they occur. Preserve the distinction between a bad literal and the same
  value bound to a placeholder. Check the shared cases in `fixture.py`. A callback returning false
  cancels without a diagnostic. A thrown exception must survive the trip back to the caller.
- For replacement tests, rename only private closed copies after the callback returns. Compare the same
  path with saved bytes. Keep size and modification time equal. Stage a closed WAL copy between valid
  backups, verify identical SQLite rows, and require no callbacks on rejection before a same-process retry.
  After a schema swap, compare SELECT * headers as well as typed rows. Retry stale names in both directions.
- Keep buffered cursors separate from the streaming API. Publish rows and description only after
  a successful scan. Closing the connection must release buffered rows and invalidate its cursors.
  Test empty results, re-execution and a late read failure with `make bindings-test`. Compare
  [Turso’s cursor cases](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/bindings/python/tests/test_database.py#L318-L398)
  and Python sqlite3 when adding driver methods.
- `make bindings-kit` compiles `lookup.c` as C and C++. Keep the header valid in both languages,
  check the example in `C.md` and ship the matching header with each shared library.
- Use `test_overlap.py` and `node/overlap.js` to test simultaneous independent reads. Synchronize
  inside callbacks so overlap is demonstrated. Check file handles after workers exit. Initialize the
  runtime before comparing descriptor counts because the first native call opens the host executable.
- [Python](rattlesql/AGENTS.md) ships both the native adapter and opt-in shadow comparison.
  Use `make bindings-wheel` to test outside the checkout. Test the native import before loading sqlite3.
- Preserve the original integer ABI through package upgrades. Use the [upgrade test](README.md#local-upgrades)
  after changes to the C layout or package versions. Never swap a loaded native library in place.
- For [Node.js](node/AGENTS.md), share the SQLite producer in `fixture.py` and run `make bindings-node`
  after C ABI changes. Exercise callback exceptions and the installed package on both paths.

Update this guide and the binding reference when ownership, status, build or packaging behavior changes.
