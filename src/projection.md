# Projection names, parameters, compound queries and ordering

- Record projected names from the logical schema before remapping slots for an index or WITHOUT ROWID.
  Validate every qualifier against the visible table alias. An AS label can change ORDER BY resolution,
  but a qualified key must always refer to a source column. Check both cases against SQLite.
  Bind SELECT outputs before exposing their labels to filters. For WHERE, GROUP BY and HAVING, source
  names win and an ambiguous source stays ambiguous. ORDER BY prefers the first matching output.
  Check both rules with duplicate labels and hidden rowids in `tests/test_predicates.py`.
  Use Tokens::sql_name(true) for the first component of a column reference. SQLite treats
  CURRENT_TIME as a clock expression and t.CURRENT_TIME as a field. Check test_keyword_references.
  Bind each ORDER BY CASE guard to the same input slot. Evaluate on the final row, including an
  outer join's NULL padding. A selected NULL ends the search. Check test_case_sort_key and test_best_trial.
  Parse NULL placement separately from ASC or DESC. Count bare NULL toward the term limit and skip
  it before name resolution. For streamed sorts, show why the key excludes NULL or selects only NULLs.
  Resolve ORDER BY collation on the logical column before remapping to storage. Stream a leading
  primary key only with matching collation. For secondary probes include mixed TEXT in open bounds
  and IN lists. Never copy a result collation to GROUP BY. Run test_order_collations and make indexes.
  Parse postfix ISNULL and NOTNULL before accepting implicit output names. A repeated window in
  ORDER BY introduces no alias. Check test_implicit_window_alias and test_window_null_tests.
  Keep the original COUNT expression spelling. Use [column tests](../bindings/test_columns.py)
  and `make bindings-corpus` to compare names even when a statement emits no rows.
- A literal with FROM never expands like a star. Borrow from the statement for plain projections,
  including subqueries. For ORDER BY aliases, ordinals and DISTINCT keep the calculated value, never
  its placeholder slot. Include the type in key identity. Check test_projection_literals and test_union_pages.
- Resolve numbered slots once in Database.prepare_detailed. Count occurrences in local slices,
  including repeated slots, and preserve raw tokens for column names. Never size an array from
  the digits after a question mark. Check test_numbered_parameters and test_numbered_limits.
- Split compound queries only on top-level set operators. Bind each SELECT with its own parameter slice, even
  after the shared LIMIT is exhausted. Pagination counts emitted rows, never Stats.matched from
  a COUNT scan. Carry visits into joins and membership. Preserve repeated roots and callback errors.
  Check test_union_all, test_union_roots and test_union_progress. Exercise late corruption in both SDKs.
  For a final ORDER BY bind names and collations independently before remapping physical slots. An empty
  SELECT can supply a collation. A literal lets the next declared column choose it. A qualified key
  must name a projected source column. Match a repeated function by source slot and operation, never
  by result text. Keep test_compound_qualifiers, test_compound_calls and test_compound_keys.
  Use input position for heap ties across scans. Check test_union_order and test_union_budget.
  For UNION, INTERSECT and EXCEPT compare complete projected rows with the declared collations
  before sorting or paging. An explicit final COLLATE only affects order. Keep test_set_equality,
  test_set_pages and test_set_limits. SQLite 3.53 can merge pairs in a longer UNION with different
  collations. Guard conflicts on runs of three UNION operators. For mixed statements, only stream
  after the final distinct step. Preserve positions on both the heap and full sort paths, including
  ties with rows from that step. Test an alias and an empty right table in test_mixed_sets.
  Keep the 16-SELECT limit independent of the eight sort keys. When raising it, measure
  tools/footprint.py --compound, reject the first excess term even at LIMIT 0 and test a
  damaged final input through both SDKs. Exercise test_compound_width and make catalogue.
  For a compound in FROM, bind to the first SELECT's names. Keep the full row through set
  comparison and ordering, then project. Only combine pages for plain columns. COUNT(*) consumes
  the inner page, then its own LIMIT can hide the single count. Exercise test_compound_pages,
  test_compound_source, test_union_progress and test_interrupt_before_bad_child.
- Parse placeholders as tokens, never by string replacement. Keep the signed limits and the exact bind
  count consistent across consumers. A quoted question mark is an identifier. Test [both cases](../tests/test_sql.py).
- Keep naturally ordered plans streaming. For [buffered orders](sort.rt), retain the sort keys even
  when absent from the projection, apply pagination after ordering and account for all retained fields.
  Check hard limits before output. Exercise cancellation while collecting rows in `make bindings-test`.
  For ORDER BY with LIMIT, bind the rowid tie breaker before heap insertion and final sorting.
  Use the rowid only for inputs in rowid order. For ranked index groups assign a fresh position after
  HAVING. Compare test_ordered_count_ties and test_ordered_count_payload in both directions.
  Charge retained payload on every replacement.
  Keep negative LIMIT counts distinct from omitted LIMIT for derived filters. Use the largest
  signed count without negating the input. Check test_negative_limits and test_recursive_page_limits.
  Check a growing and a shrinking heap entry, stable ties and offsets in test_sort_limits_and_projection
  and test_top_k_ties. Keep DISTINCT and windows out of the heap.
  For DISTINCT flags, retain the first occurrence and keep scanning for errors and cancellation.
  Drop the source payload only when every projected and ordered slot is a flag. Test repeated keys,
  a late type error and three large BLOBs in test_distinct_flags. Check test_distinct_flag_pages.
  NullPrefix needs exactly two flag values and a unique rowid tie breaker in scan order. Check both
  directions and the fallback prefix before extending it. LIKE can also return NULL. Keep it out.
  Test the last possible preferred row in test_null_sort_prefix and all four orders in `make catalogue`.
