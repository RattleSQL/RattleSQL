# Window functions, frames and peer groups

- Resolve window inputs against source names, never output aliases. Include hidden keys in `select_fields` and charge the
  materialized rowid and every result against the sort limit. Compare resolved partition and order
  keys, including the boundary between them, directions and NULL placement. Reset each accumulator
  on a new partition. Row numbers advance within ties. Apply WHERE before computing the window and apply
  DISTINCT to the projected tuple in window order before the final ORDER BY and LIMIT. Test which
  of INTEGER 1 and REAL 1.0 survives. Hidden window results never enter aliases or ordinals.
  Resolve ordinary arithmetic operands against the input. Project them even if hidden.
  For two window operands, keep both slots through the last pass. Expose only the left slot to SQL.
  Match both operands when scheduling repeated ORDER BY expressions. Check ties in window_pairs.
  Carry the declared collation through direct projections. Keep explicit COLLATE in window key identity
  even when the comparator is unchanged. Merging passes can change ties across an intervening order.
  Use the same comparator for sorting, partition boundaries
  and peer equality. Keep DISTINCT, extrema and index checks independent. Run test_window_collation.
  Apply scalar functions after all passes. Charge both the selected cell and the transformed text to the
  same budget. Compare repeated and hidden ORDER BY calls in test_window_inspection and make windows.
  Apply arithmetic after all passes and before DISTINCT. Preserve REAL affinity, operand order and parameter
  positions when comparing a repeated ORDER BY expression. Run test_window_math_columns and make windows.
  For CASE in navigation functions, bind both branches but read only the selected branch. Cache the
  condition per sorted position and test it on the target, even when the current row falls outside
  the frame. A selected NULL never triggers the missing-row default. Check test_window_case_budget.
  Reserve predicate argument parameters, then FILTER, then OVER. Bind against source columns or grouped keys.
  Preserve 0 and NULL separately in window operands. Charge private fields to the sort budget and truncate
  before projection. Run `test_window_predicate_limits` and check multiple passes with hidden ORDER BY slots.
  Keep one inclusion decision per sorted row and aggregate. Guard arrivals, departures and extrema
  with it, never the frame bounds. Check test_filter_departure and both pinned rows-filter cases.
  With no GROUP BY, a regular aggregate still supplies one group on empty input. Validate HAVING before
  checking projected windows for nested aggregates. Consult only the last matching named definition.
  Keep bare columns out of window inputs. Compare empty and discarded groups in test_scalar_window.
  When GroupInputs removes window slots, remap aggregate FILTER targets, transforms and their hidden
  operands. Leave FILTER predicates on source columns. Never reuse a modified result for a raw window
  input. Check test_summary_filters and test_summary_formulas. Remap HAVING to group cells and ORDER BY
  to the combined row after adding hidden inputs. Run windows in the surviving group buffer, then
  DISTINCT on visible positions. Check the type of equal INTEGER and REAL keys after MIN/MAX.
  Group by resolved keys and effective frame before merging adjacent equal traversals. Preserve
  original output slots. Apply stable sorts from the innermost pass out. A repeated ORDER BY
  expression, ordinal or alias can move a projected result inside another pass. Check both
  directions with test_order_by_reused_window and the interleaved cases in tools/windows.py.
  With DISTINCT keep the projection in the outer pass while preserving the inner tie order.
  Resolve the frame per function. Advance ROWS before each row, RANGE and GROUPS before each peer
  group, and whole partitions once at their first row. Ranking ignores the frame. For moving ROWS
  convert the inclusive end before clipping to the partition. Check an empty frame at both ends.
  COUNT, SUM, AVG and TOTAL can remove values. Advance both edges once. Remove before adding
  to avoid transient overflow. With two FOLLOWING bounds advance through the initial gap in frame
  order. Keep REAL promotion even across an empty frame. Reset at partition boundaries only.
  Compare signed extremes in test_inverse_integer_limits and rerun `make window-scale`.
  Use the same byte conversion on entry and exit. Check promotion across NULL gaps in test_moving_text
  and compare frame widths with `make window-text-scale`.
  For sliding MIN/MAX keep candidate positions in window order. A later equal value replaces
  the previous one only when the start is bounded. Keep the first tie with UNBOUNDED PRECEDING.
  Check both storage classes, NULLs and copied payload limits in test_moving_extrema and
  test_moving_extreme_payload. Never copy a value just to retain a candidate.
  Use partition-relative peer offsets for PERCENT_RANK and CUME_DIST. NTILE can split ties.
  Derive buckets from positions. Never allocate based on a query's bucket count.
  Keep ROWS offsets in the arithmetic subset of scalar.rt even inside parentheses. Reject function calls,
  JSON arrows and LIKE. Range check integral REAL values before conversion. Check test_constant_frame_offsets
  and binding error codes for the same bad literal and parameter. Keep huge two-FOLLOWING widths out of SQLite 3.45.
  LAG and LEAD read the value from the target, offsets and defaults from the current row.
  Bind both sides of every hidden calculation in select_fields. Preserve REAL affinity on each.
  Bound offsets before signed arithmetic and keep SQLite's one-row LAG lookahead.
  Copy defaults only for a missing row. Check a stored NULL separately in tests/test_window.py.
  Frame positions count from one, including NULLs. Validate NTH_VALUE on the current row.
  Evaluate both operands of the value expression on the chosen row. Select hidden fields for each
  navigation input. Count literal copies too. Run test_frame_expressions and test_frame_parameter_budget.
  When LIMIT trims lookups, keep the complete frame visible. OFFSET still evaluates skipped rows.
  Reuse group::Running and charge repeated TEXT and BLOB copies. Compare both orderings, NULLs and tied
  keys in `tests/test_window.py` and `make windows`.
  Keep the indexed album and the full catalogue in `make catalogue`. Resolve named windows after
  WHERE and HAVING. Use the last matching declaration and retain the exact quote delimiters.
  SQLite 3.45 to 3.53 treat `w` and `"w"` as different window names. Test each spelling.
