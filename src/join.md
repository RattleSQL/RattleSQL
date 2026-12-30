# Join binding, evaluation and probe limits

- For [joins](join.rt), resolve names against every source before physical remapping. Restore primary
  keys into their declared slots. Keep each scan's visited-page set separate and the progress count
  continuous. Never move a WHERE filter to the nullable input of a LEFT JOIN without also proving
  that missing rows remain correct. Test `WHERE right.key IS NULL`, duplicate references and self joins.
  For RIGHT and FULL track matches by right input position after ON, before WHERE. A later join can
  null out an entire prefix, even after an empty INNER step. Keep the right input complete and leave
  WHERE on the final row. Charge unmatched rows to both budgets. Test early stops in test_progress.py.
  A joined SELECT can read an index and its table. Include both in the next input's progress offset
  and retain each root in traversal order. Check test_indexed_join_inputs and test_indexed_join_progress.
  For required EXISTS in a joined WHERE, select the hidden correlation key from the correct source.
  Test for witnesses after NULL extension and before OFFSET. Keep an outer LIMIT 0 from building
  either subquery set. Check test_nested_exists_limits_and_nulls with nullable right keys.
  Append window fields only after the last join and WHERE. Keep joined rowids in the input slots.
  Select hidden arguments, predicates and ordering keys across all inputs. Check the second root in
  test_join_progress_spans_both_trees, and outer joins and derived inputs in test_joined_windows.
  Bind aggregate FILTER against all sources without result aliases. Apply it to the joined row
  after NULL extension and WHERE. Check the three six-minute cutoffs in `make catalogue`.
  For USING and NATURAL, merge only the unqualified key. Preserve a nullable right key through
  qualified references and qualified stars. Keep a duplicate run in right input order and mark ON
  matches before applying WHERE. Compare both primary-key directions and repeated keys with `make joins`.
  Cap right rowid probes at 64 distinct non-NULL IDs. Preserve the full prefix for pairing, including
  duplicate keys and misses. Beyond 64 IDs, take the minimum and maximum over the entire prefix.
  Never prune the right side of RIGHT or FULL joins. Run test_distinct_probes
  and compare the two batch page counts in `make scale`.
  Use filter::required_terms for both ON and WHERE. A sibling OR or NOT leaves a required key intact.
  Never choose a probe inside OR or NOT. Skip programs with CASE jumps. Check test_required_input_equality.
  For WHERE, local_test can keep a non-rowid equality while intersecting required physical rowid
  bounds and integer IN lists. Intersect a later probe with that list. Keep fractional lists as filters.
  Compare test_offset_probes and test_intersected_join_pages, including a nullable right input.
  Skip this optimization across RIGHT or FULL joins. For derived inputs filter after projection and
  LIMIT. Recheck WHERE on the joined row. Run test_required_input_equality and test_join_filter_pages.
  Read residual ON inputs even for count(*). Charge failed candidates. Test ON before copying payloads,
  and add a NULL extension only after every candidate failed ON. Run `make joins catalogue`.
  For each step bind ON against the prefix, then reject bare names shadowed by a later source.
  Keep all future keys selected. A joined prefix has no physical rowid and can repeat any original
  primary key or carry a NULL. Never binary search it by ID. For an INNER link on a declared
  prefix key, index positions of a smaller prefix to probe in right input order. Keep duplicates
  stable and CROSS joins left first. Check test_relationship_order_ties. Recheck every rowid hint
  against a physical key and search on misses. Keep test_rowid_probe_order. Charge pairs and bytes across
  steps, including failed ON candidates. Test cancellation on the third and fourth scans.
  For substring joins, resolve both slots before swapping sides. Compute each key once per input row,
  charge both sides before emitting pairs and keep duplicates stable. Compare NUL and Unicode positions
  in test_text_slice_join and enforce the common payload limit in test_join_slice_budget.
  Include ASCII case conversion when comparing slice keys. Group by both LOWER and UPPER in one query.
  For an offset join, check every adjusted prefix key or the smallest physical right rowid for
  underflow before emitting rows. Invert with checked subtraction without negating the signed minimum.
  If the right shift might underflow, a probe can hide the offending row. Keep the full scan.
  Compare both directions and a NULL prefix with test_offset_probes and test_offset_join_boundaries.
