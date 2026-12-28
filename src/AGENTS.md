# Reader and CLI

Follow a query from `main.rt` through [the library](lib.rt), `sql.rt` and `tree.rt`.
Only `main.rt` and `output.rt` belong to the CLI. Keep console I/O and JSON Lines framing in the CLI.
The separate fresh-image writer shares `Tokens` for its scripts. Keep lexical behavior aligned
with stored DDL and SELECT. Exercise all three with `make test writer-fast-test`. Preserve the engine's Bazel constant evaluation setting
for the [Turso continuation table](../third_party/turso/README.md#parser-experiment).
`schema.rt` maps declarations to physical columns. A snapshot in `pager.rt` supplies pages.
`format.rt` and `record.rt` interpret bytes, then `output.rt` writes JSON Lines.

- A prepared statement borrows its database. A callback borrows one row of typed cells. Do not retain
  slices beyond the callback or turn cancellation into success. Return traversal statistics to the caller.
  For new modules keep the crate split in [Bazel](../BUILD.bazel) and [the fast build](../tools/build) aligned.
- Read only trusted, closed UTF-8 rollback-mode snapshots. Sidecar checks cannot replace locking.
  Keep read-only opens. Check both the supplied path and resolved symlink target before reading.
  A second hard link can hide a journal, so reject multiple links. Preserve the hot-journal tests in
  `make compatibility`. Never edit the input to make it readable.
- `Database::from_image` owns complete bytes. The caller must obtain a consistent snapshot. In the
  transaction harness, never open another handle by path while holding a lock. Exercise both sources
  with `make test matrix crash-test` and keep the same header parser and page bounds.
- Page numbers start at one. Page 1 has a 100-byte prefix. Cell offsets are page-relative and reserved
  bytes reduce usable space. Validate lengths before slicing. Detect repeated pages, including overflow.
- Run progress callbacks before the next data visit after each interval. Include overflow links.
  Keep schema traversal outside the count. Verify early cancellation with `make bindings-indexes`
  and the damaged child in `bindings/test_progress.py`.
- Validate all serial types and widths before skipping any field's bytes. Fetch ranges in physical order,
  including a spilled header. A four-byte link counts as a visit. Unvisited suffixes are outside the check.
  Count distinct visited pages separately from bitmap groups. Test cycles across 64-page boundaries.
  Exercise both sides of a large value with `make projection` and [Turso tests](../tests/test_turso.py).
- Route every varint through format.rt and [wire](../wire/src/lib.rt). Only the caller decides when an
  unsigned result represents a signed rowid. Test the cursor with `--varint HEX [OFFSET]`.
- Compare signed rowids. Interior separators include their left child's upper key. Retain the rightmost child.
  Test both directions, an empty range, missing keys and both i64 extremes after traversal changes.
- Raw scans preserve physical NULLs. SQL restores INTEGER PRIMARY KEY aliases and REAL affinity.
  Handle a declared column shadowing rowid. Reject unsupported syntax instead of silently ignoring it.
- Results stream on stdout. Use `output::send` to propagate write failures. Diagnostics and per-tree stats
  belong on stderr. A late error can follow rows. Check [the CLI contract](../docs/cli.md) when changing output.
  Use cell counts for COUNT(*) on rowid intervals. A non-key table filter must decode the predicate.
  Keep decoded and matched counts distinct. Reset OFFSET on each execution and skip only after filters.
  LIMIT and OFFSET apply to the aggregate output. In comma syntax the offset binds first.
- For a parser or output change, update help, [query tests](../tests/test_sql.py), examples and README as needed.
  For a storage change, trace assumptions through [wire](../wire/AGENTS.md), then run `make test matrix`.
  Check [Turso provenance](../third_party/turso/AGENTS.md) before editing the imported integer decoder.

When a boundary changes, replace its rule here and add the smallest input distinguishing old and new behavior.

## Engine notes by topic

Read the notes for the area you change. Keep local details there and shared rules here.

- [Stored defaults, generated columns and field layout](schema.md)
- [Projection names, parameters, compound queries and ordering](projection.md)
- [Window functions, frames and peer groups](window.md)
- [Derived sources, common table expressions and recursion](derived.md)
- [Scalar types, column arithmetic, affinity and function results](scalar.md)
- [Date and time functions](time.md)
- [JSON values, paths and traversal](json.md)
- [CASE, three-valued predicates and membership](filter.md)
- [Bound keys, index scans, rowid probes and streaming groups](index.md)
- [Join binding, evaluation and probe limits](join.md)
- [Grouping, DISTINCT, aggregate filters and HAVING](group.md)
