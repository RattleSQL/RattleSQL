# Derived sources, common table expressions and recursion

- Keep length and octet_length distinct in computed keys. Only text length stops at NUL.
  Use result_numeric_call for derived filters so REAL checks and column visibility survive.
- Apply REAL affinity before testing typeof on a compact integer in a physical record.
  Derived filters see the projected cell, including NULL from outer joins. Keep the label
  BINARY regardless of input collation. Check test_storage_filters.
- A [derived source](derived.rt) exposes the written name of an explicit column, including a rowid synonym.
  Bind outer references only to those outputs. Keep the schema qualifier until FROM distinguishes
  a table alias from a CTE. Rename TRUE and FALSE before checking for duplicates. A missed rename
  can replace a boolean literal with a stored value. Check test_derived_boolean_names.
  Count emitted rows, never scan hits. Compare an inner
  COUNT on an empty table with an inner SELECT that returns no rows. Preserve logical comparison
  rules before remapping slots. Count only tokenized placeholders in the inner SELECT. Combine
  nested windows only when no outer filter, count, grouping, sort or DISTINCT changes the result.
  A grouped LIMIT counts groups, never source rows. Pass only visible fields and their comparison
  rules to the next layer. Keep the streaming stop test and the grouped OFFSET case in `test_join.py`.
  Copy borrowed cells only after charging the outer buffer. Sort inner outputs as delivered, with REAL
  affinity already applied. Keep hidden ordering fields outside metadata, DISTINCT and ordinal lookup.
  Resolve a bare ORDER BY alias against outputs first, but bind both arithmetic operands against inputs.
  Consume hidden key parameters between WHERE and LIMIT. Check test_derived_arithmetic_order.
  Parse a complete condition before consuming AND so BETWEEN keeps its upper bound. Distribute NOT
  before linking siblings. Swap jumps and invert leaf polarity together. Require definite false for
  an inverted test, never invert accepts_cell directly. Check test_derived_not for NULLs and nested groups.
  For column pairs, check both affinities with Domain::comparable. Domain::expression accepts numeric
  parameters but has no declared numeric affinity. Keep test_derived_column_comparisons.
  For mixed derived IN lists, bind constants against the left column and compare column items on each row.
  A match after NULL still wins. Negate only the final result. Check test_derived_in_columns.
  Treat a derived column range as one predicate. Combine both comparisons with combine_truth before
  negation so a known miss wins over a NULL endpoint. Check test_derived_column_ranges.
  Borrow text endpoints and keep constant pairs on Test::text_between. Match filter_range for stored
  BLOBs and reject BLOB endpoints. Check test_derived_text_ranges and test_derived_text_bounds.
  Keep test_derived_groups and test_filtered_page_stops_after_last_match. Distinguish (x+?)>? from (x+?>?).
  Check predicate pushdown across every preceding DISTINCT or GROUP BY. Integer and REAL ties can
  disagree under division. Keep test_derived_filter_numeric_ties and test_derived_arithmetic_filter.
  Give each limited inner query a deterministic order in differential tests. SQLite can flatten
  a bare LIMIT into an outer sort and choose another valid subset. Test both LIMIT positions.
  Compare a streaming scan and a sorted window over the same 100 tracks in `make catalogue`.
  Window and grouping plans over a result share the same input width and copy budget. Preserve a
  dummy rowid slot for windows, never expose it. Use emit_sorted for both table and derived windows.
  Bind stored views with no caller parameters through sql::parse on physical tables only. Never recurse
  through derived::prepare. Preserve declared column spelling for views and written spelling for subqueries.
  Run test_stored_views, test_view_boundaries and make bindings-test.
  Classify each independent definition by self-reference, even under WITH RECURSIVE. Use Chain::add
  for each dependent SELECT. Bind its own parameter slice and the preceding definition’s hint.
  Keep three-stage chains linear and separate from two independent inputs. Run test_recursive_chain and
  test_recursive_chain_pages for depth groups, duplicate paths, parameter slices and mixed hints.
  Share recursive_body between joined and standalone CTEs. Joined generators promise integer cells,
  never rowid uniqueness. Revisit result_set before adding other types. Run test_recursive_graph_join,
  test_recursive_join_budget and test_recursive_join_pages.
  Parse materialization hints only where the executor can honor them. Keep outer filters after the
  MATERIALIZED buffer even for a single reference. Attach the hint to the consuming layer and skip
  push_window at that boundary. Run test_standalone_materialized_limit and test_materialized_progress
  alongside test_materialized_input_limit in both join orders.
  When aliases share a buffer, retain fields needed by either side and skip alias-local filter pushdown.
  Combine both projection masks before copying cells. Check test_shared_cte_payload for unused blobs,
  test_recursive_graph_join for right-only ON fields and test_shared_cte_progress for one scan.
  Bind recursive ORDER BY against arm aliases before applying the CTE list to outer names.
  Resolve the step qualifier after FROM. A source alias hides the CTE name. Match literal step
  expressions by operator and operand, never by evaluating separate parameters with equal values.
  Only a one-row queue can ignore direction. Share Priority::pop between preflight and execution.
  Expand every branch from the same row in SQL order before popping again. Resolve each FROM
  alias locally. Tied integers have identical successors. Revisit tie order before adding payloads.
  Keep pending rows bounded independently of visited keys. Run test_recursive_branch_limits and
  test_recursive_branch_pages. Only a single plain UNION ALL term can use arithmetic preflight.
  Clip FIFO chains in seed order at a partial final round. Stream integer MIN/MAX only on the
  direct generator output. A projection may change storage class. Run test_priority_summaries.
  Test test_recursive_fifo_limits and test_recursive_fifo_pages when changing either side.
  Recursive UNION records keys at enqueue, including skipped seeds. Keep the 65,536-key cap
  independent of the work cap. Reuse Recurrence::pop for preflight and replay. Delay the successor
  until the next pop so LIMIT can stop before overflow. Run test_recursive_cycle_pages and
  test_recursive_cycle_limits.
  Resolve declared graph rowid aliases via schema alias metadata. Test inline and table-level DESC
  separately in test_recursive_graph_hierarchy. NULL joins miss, but NULL destinations require a guard.
  Bind other graph endpoints by physical slot. Keep Bounds.missing full width and set Bounds.selected for both
  slots so ADD COLUMN defaults survive projection. Check test_recursive_graph_payload with --stats.
  Normalize graph join order by source name before binding aliases. Validate endpoints in one scan
  before emitting. Keep scanned edges separate from total queue admissions. Use push_edge even for
  a self-loop since pending size never grows. Check test_recursive_graph_visit_budget.
  Mark UNION pairs seen at admission, even for skipped roots. Bound edge checks independently since
  duplicates consume work without a new admission. Run test_recursive_graph_pair_limits.
  FIFO implements ascending depth only for zero-depth roots and unit steps. Use admission order
  for single-key ties. Widen IDs before negation in either position and keep output separate from keys.
  Apply the cutoff to expansion, including skipped parents. Preserve inclusive bounds directly to avoid
  overflow. Reset the token probe before reading a reversed integer. Check test_recursive_graph_depth_bounds
  and test_recursive_depth_pages.
  Expand skipped nodes. Run test_sql -k recursive_graph and test_parameters -k recursive_graph.
  For recursive series, test the current row before adding the step. Check the final value in wide
  arithmetic before callbacks. Count skipped rows toward the generation cap, except when inner
  LIMIT 0 generates nothing. Never rely on an outer LIMIT for termination. Run test_sql -k recursive,
  test_recursive_stop_and_retry and make turso-compare. Keep the generator independent of the sort budget.
  A CTE list renames outputs only after its own clauses bind. Validate width, uniqueness and position
  before the next layer sees the names. Test nested and joined CTEs in tests/test_window.py.
  Resolve outer grouping against the inner result only. No implicit rowid or second application
  of REAL affinity. Keep unreferenced fields out of the retained payload and count every field slot.
  Test both `GROUP BY` levels with the album size query in `make catalogue`.
  Join projected sources after their own filters and limits. Preserve affinity but drop rowid identity.
  Plan their internal joins in a fresh scope. Only the first two outer sources can be derived.
  Consume a derived right side on the first link only. Test test_join_subquery_right and
  test_join_subquery_progress for the following physical scan and cancellation across nested roots.
  Bind CTEs in declaration order and report page visits in scan order, even if the join reverses them.
  Test a stop on the second root in `bindings/test_progress.py`.
  Propagate Flow::Done through both B-trees and repeated probes after counting the last delivered row.
  Reserve errors for failures and cancellation. Test the final callback and statistics in `make bindings-test verify`.
