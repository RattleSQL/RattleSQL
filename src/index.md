# Bound keys, index scans, rowid probes and streaming groups

- For [an indexed edit](update.rt), compare every key and signed rowid with the table, including
  one real entry per root separator. DESC reverses only the column. Preserve the root on an ordinary crossing.
  After pairs, try three children around the destination. Charge both promotions and any outside
  replacement to the root. Remove the donor exactly once. Test both directions and the one-byte
  miss in [test_index_update.py](../transactions/test_index_update.py). Keep the old left link on split.
  Repair an emptied child with its neighbor toward the destination. On merge remove the old separator,
  fix the next link and adjust the destination slot before splitting. If both pairs overflow,
  try rotating through up to five children. Retain the old occupancies and charge each replacement
  to the final parent. Test both edges in test_singleton.py. For INSERT there is no donor.
  Reserve table, index and overflow pages in one pass to avoid aliasing. Remap the encoder's
  temporary chain links. Test two trunks in test_index_insert.py and reuse in test_insert_overflow.py.
  Parse write targets with Tokens::sql_name before discarding quotes. NULL and CURRENT_DATE can name
  quoted columns but are constants in an unquoted WHERE. Test both forms in test_index_delete.py.
  Repack a resized priority through the same integer encoder as the index. An overflowing row
  permits only a local, same-width integer overwrite after checking the chain in test_overflow_priority.py.
  For UNIQUE check the column without its rowid suffix, even for promoted keys. Only the same
  row can retain its key. Refuse possible incoming foreign keys on UPDATE. A NULL schema SQL
  value requires the exact queue declaration and matching autoindex name. See test_index_unique.py.
  For DELETE require exactly one table and its index. An incoming foreign key in another
  table may impose additional work. Check the physical row, including the rowid placeholder and
  optional description, and both sides of every rowid bound. A scan alone misses a bad point seek.
  Release both trees' retired pages and the complete description chain together. See test_delete_overflow.py.
  Before freeing or taking a page, count every free and live page exactly once. Follow overflow even on
  index dividers and skipped columns through the final zero. Test aliases in test_index_ownership.py.
- Keep bound text and BLOB bytes owned by the statement. Compare only within a storage class under
  BINARY collation. Check index collation too. Reuse each spilled probe across both boundaries and
  output without weakening the repeated-page guard. Run `make bindings-test bindings-indexes`.
  Only text_span() identifies a seekable BINARY text interval. In filters, stored BLOBs sort above its upper bound.
  Use filter_range on scans and range_truth for projections. Pass both local and spilled keys to text_position.
  An upper bound alone starts at empty TEXT. For a pair, exclude the whole equal run on each strict side.
  Only pair adjacent required AND terms on the same column before plan_filter remaps slots. Preserve both
  operators and the residual stack. Check test_required_text_bounds, test_paired_text_pages and make text-seeks.
  A spilled range hit can differ from both bounds. Keep the matching row until emission and charge its bytes
  across all active pages. Test test_text_interval, test_text_interval_budget and test_text_probe_progress.
  Combine the two comparisons before NOT, including one NULL endpoint. Check test_text_ranges and test_text_range_pages.
- [Index pages](index.rt) store entries on both levels. Emit interior records between children.
  Use `wire::index_payload` on both levels. Keep WITHOUT ROWID records in primary-key-first order
  for `--index`. Remap SQL projections, filter positions and REAL affinity together. Never infer a hidden
  rowid on a WITHOUT ROWID table. Check [index cases](../tests/test_index.py) and `make corpus`.
- Only turn strict inequalities into adjacent integers for physical rowids. Ordinary INTEGER columns may
  contain fractions or text. Retain REAL affinity on covering projections, even for IS NOT NULL.
  Use both interval endpoints across interior pages. Retain explicit index rejection and compare `NOT INDEXED`,
  `INDEXED BY` and the automatic choice with `make indexes`. See [the planner limits](../docs/indexes.md).
- A secondary key declared DESC still has an ascending rowid suffix. Track declared direction on
  Covering and Lookup, including individual IN probes. Walk backwards for key ASC, rowid DESC.
  For a forced ordered KeyScan keep NULLs and remap only direct key and rowid projections.
  SQLite ignores DESC before schema format 4. Refuse walks that depend on it before seeking
  or emitting rows. Unordered membership reads still work. Check test_ordered_legacy_index.
  Do not equate a one-item IN with BETWEEN for tie direction. Check test_single_key_tie_direction,
  test_descending_ranges, test_descending_text_bounds and descending_pages in make indexes.
  Keep the declared direction through conjunct_index, buffered_index and ordered_summary.
  Scalar scans walk forward and validate ties before filtering. Run test_unordered_descending_summary.
- Only follow secondary rowids with the streaming table cursor when one key fixes their order.
  Cache the table path by parent slot. Count index and table visits separately while keeping one
  repeated-page guard per key. For secondary IN lists, reset the cursor and visited set between keys.
  Carry OFFSET, LIMIT and progress forward. Check each fetched record against its index key.
  A required IS NULL fixes one key. An equality to NULL matches nothing. Normalize IS with a non-NULL
  key only where required_terms allows it. Run test_stale_null_key and test_null_key_pages.
  With one equality and a separate sort, keep the indexed column for stale-key checks and the hidden
  ordering fields. Let the sorter own OFFSET and LIMIT. Run test_sort_after_equality_lookup and
  test_progress_across_index_and_table. Keep fixed-key and rowid streaming independent.
  In plan_filter remap every slot. Intersect only required rowid bounds. In conjunct_index consume
  one required equality and retain the rest of the postfix program, including OR and NOT siblings.
  For text ranges with rowid filters, require count(*) or matching key and rowid order. Use take_index_test
  only once coverage is known. Map the signed suffix to slot 1 with index_rowids and check its type even
  on entries skipped by boundary probes. Allow rowid lists and OR under a total text and ID order or count(*).
  Keep the grouped path conservative because rewrites can change a tied key's storage class.
  Check test_text_range_rowid_pages, test_text_range_bad_suffix and make text-seeks.
  Do not infer a text-only range from GLOB without checking stored types. test_glob_is_not_a_text_interval
  protects against skipping a BLOB that a SQLite build without LIKE_DOESNT_MATCH_BLOBS would match.
  Reject stale keys before testing residuals. Skip OFFSET after residuals, even for count and rowid
  projections. Count every fetched record independently of matches. Check both cases in tools/indexes.py.
  For sorted distinct rowids, keep one cursor and one visited set across hits and misses. A missing
  indexed row is still corruption. Check both directions, adjacent gaps and aliased children in
  `make verify indexes bindings-test scale`. Never reuse a cursor across distinct table aliases.
- Only stream ordinary keys from a complete, ordered (key, rowid) index. Keep the first representation
  of equal numbers unless selector chooses a rowid MIN or MAX. In that case take the key from that endpoint.
  Resolve the rowid slot before folding count(rowid) into count(*). A column called rowid can be nullable.
  Check test_ordered_rowid_bounds and test_ordered_rowid_shadow with both SQLite versions.
  Include every FILTER input when deciding coverage. Remap the key to slot 0 and the rowid to 1
  before evaluating each predicate. A filtered extremum updates the key only when selector picks it.
  Reset each measure on a new key even if the first row fails every filter. Check test_ordered_filters
  and test_ordered_filter_pages, including zero-count groups and a separate HAVING count.
  With GROUP BY k, count(DISTINCT k) is one only after its own first non-NULL match. Keep the group
  even if that never happens. Compare test_distinct_group_key and test_distinct_key_pages.
  For a grouped WHERE, seek only a required key term. Keep rowid tests on Groups across IN probes.
  Check physical order even on rejected entries. Only matches choose a key type or consume OFFSET.
  Rowid IN and equalities under OR can change which type survives a numeric tie. Keep the table path
  for those cases. Run test_ordered_where_fallback, test_ordered_where_pages and test_unordered_group_index.
  Bind comparison arguments with argument_slot, including the second operand and hidden aggregates.
  Select both original fields before choosing the index. Remap either side to the key or signed rowid.
  Clear cached comparison results at each entry. Reset each OrderedMeasure on a new key before its
  FILTER, even for a rejected first input. Two AVG calls can share a comparison but have different
  denominators. SUM(false) is zero and COUNT(false) adds one. Check test_comparison_aggregates and
  test_comparison_aggregate_pages. On a table stream include the extra slots in the width check.
  GroupKeys always has two fields. Use add_flag on those fields instead of appending computed keys.
  A scalar comparison or rowid extremum can use a required WHERE key without count(DISTINCT key). Let take_index_test
  validate the candidate. Prefer an existing rowid interval unless forced. Test test_comparison_summary_intervals,
  test_comparison_interval_pages and compare the first four tracks in make catalogue.
  Reverse the walk when native ORDER BY and declared index direction differ. DESC affects only the key.
  Validate rowid ties by walk direction. Render quote/hex after selecting the representative.
  Seek in physical index order on every page. For IN, order probes by logical key direction and preserve
  the declared index direction in each probe. Check test_descending_group_bounds and test_descending_group_ties.
  Guard mixed numeric ties on table fallback. Keep test_descending_group_table_fallback.
  Check test_ordered_counts,
  test_unordered_group_index and test_ordered_group_progress. Count interior entries in make indexes.
  An explicit COLLATE can change which equal value SQLite reads first. Keep the separate sort.
  Read the final OFFSET after derived::combine, skip after HAVING, and never stop checking the index
  when the page fills. Test adjacent offsets in test_ordered_count_page and test_ordered_count_pages.
  Use GroupKeys for a seek on the grouping column. KeyScan can test rowids for EXISTS or integer IN
  and must still traverse the entire index. Check test_exists_indexes and test_group_probe_progress.
  Keep numeric equality distinct from BETWEEN with equal endpoints. For DESC the latter can select
  a different storage class. Test one IN item and a repeated item in test_ordered_count_ranges.
  For grouped windows, use the innermost pass for index direction. Leave the final sort intact.
  Store every group that passes HAVING, including hidden fields and window slots. Never page or rank
  candidates early. Check test_indexed_window_types and test_indexed_window_limits.
- For grouped equality lookups, select hidden inputs before choosing a covering plan. Remap
  group keys, aggregate operands, FILTER inputs, separators and input order together. Keep the group pagination
  out of the index scan. Run `make catalogue` for the three access paths on Track.AlbumId.
