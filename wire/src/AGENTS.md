# Contracts in lib.rt

Read the [parent guide](../AGENTS.md) and search for `wire::` in the reader before changing a signature.

- `page_size` expands the raw sentinel. [The header reader](../../src/format.rt) validates legal page sizes.
  `btree_start` distinguishes the page-one prefix. It does not validate a page number.
- `digit` and `append` cover one varint step. Exact arithmetic depends on prefix bounds.
  `varint` composes nine finite stages against [Decodes](../specs/Lib.antt). Preserve the parameter order
  (remaining ordinary positions, prefix bits) and keep the full cursor in the postcondition.
  Run `python3 -m unittest discover -s tests -p test_varint.py` after building.
- `midpoint` bounds a half-open interval. `local_payload` returns local bytes, excluding the four-byte
  overflow pointer. `overflow_stop` returns the exclusive end, never the size of the next chunk.
  Use it for both links and whole pages. Check [the traversal](../../src/tree.rt) when changing these conventions.
- `index_partition` and `index_triple` charge slots in every leaf sum. Exclude promoted records entirely.
  Pass their lengths without slots or links. Include all other dividers at their new sizes. Run test_root_budget.
  For `index_rotation` pass the complete child and parent totals, including all slots and links.
  Only the headers are excluded. Test the final four replacements together in test_chain_parent.
- `freelist_end` returns the exclusive pointer end on 4 KiB trunks. Reject zero before slicing.
  Read all 1,022 slots but leave the last six unused on insert for SQLite compatibility.
- `index_append` checks the exact EOF offset in a nonempty 4 KiB image with room for one page.
  The caller checks page size, freelist and auto-vacuum separately. Run test_update_limit at 64 MiB.
- `parameter_bytes` distinguishes an empty value at the buffer end from a bad range. Keep the exact
  contents in its contract. Returning the same number of bytes from the wrong offset must fail
  `parameter_bytes.selected` in `make mutation`. Foreign memory validity remains a caller duty.
- [Turso's helper](turso.rt) returns an optional size **including** the link. The checked wrappers
  `local_payload` and `index_payload` exclude it. Pass the usable size after subtracting the reserved area.
  After changes run `python3 tools/turso.py` and follow [the pinned source guide](../../third_party/turso/AGENTS.md).
- `wal_frame` includes the 24-byte header. It must accept an exact fit even at the end of the file.
  Keep both directions of the bound. Run `make wal-counterexample` to see the lost commit from
  a strict comparison. Frame salts, checksums and commit markers remain caller responsibilities.
- `journal_action` returns (save old page, write new page). The caller compares whole pages in the
  shared range and visits every page up to the larger size. Save removed pages even when no write
  will touch them. Run `make crash-counterexample` to see why a file-size check alone is insufficient.
- `crash_byte` models one byte on a positive page. All bytes of an image share the sync and unlink
  decision. An untouched page must have equal old and new bytes. Use `make power-test` to compare
  predictions with both engines and `make mutation` to reject unlink before sync. This model assumes
  intact journal records and ideal replay. Keep its scope separate from I/O tests.
- Prefer named clauses that a counterexample can identify. Specify arithmetic independently of machine
  overflow. Pair a boundary case with a neighboring input that would expose an off-by-one error.

Keep this list focused on assumptions a caller could misuse. Replace an entry when a proof closes that gap.
