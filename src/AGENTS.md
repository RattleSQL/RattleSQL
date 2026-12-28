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
- Keep generated expressions restricted to metadata in schema.rt. Accepting them in columns()
  would misalign physical slots. Number cid after filtering and pk before remapping WITHOUT ROWID.
  Preserve SQL defaults separately from decoded values. Run test_table_metadata and test_notes_resize.
- Apply Bounds.missing only to absent trailing fields in tree.rt after validating the physical row.
  Carry the rules through joins and index probes independently of projection. Never replace a stored NULL.
  Check defaults against the declared type and parse the sign with the magnitude for i64::MIN.
  Use Tokens.literal for text and Tokens.blob_literal for BLOBs. Charge decoded bytes against
  one table budget and copy only selected values. Quoted NULL and names starting with non-ASCII spaces can be text.
  Run test_added_columns and make preview-upgrade.
- Record projected names from the logical schema before remapping slots for an index or WITHOUT ROWID.
  Validate every qualifier against the visible table alias. An AS label can change ORDER BY resolution,
  but a qualified key must always refer to a source column. Check both cases against SQLite.
  Bind SELECT outputs before exposing their labels to filters. For WHERE, GROUP BY and HAVING, source
  names win and an ambiguous source stays ambiguous. ORDER BY prefers the first matching output.
  Check both rules with duplicate labels and hidden rowids in `tests/test_predicates.py`.
  Parse NULL placement separately from ASC or DESC. Count bare NULL toward the term limit and skip
  it before name resolution. For streamed sorts, show why the key excludes NULL or selects only NULLs.
  Resolve ORDER BY collation on the logical column before remapping to storage. Stream a leading
  primary key only with matching collation. For secondary probes include mixed TEXT in open bounds
  and IN lists. Never copy a result collation to GROUP BY. Run test_order_collations and make indexes.
  Parse postfix ISNULL and NOTNULL before accepting implicit output names. A repeated window in
  ORDER BY introduces no alias. Check test_implicit_window_alias and test_window_null_tests.
  Keep the original COUNT expression spelling. Use [column tests](../bindings/test_columns.py)
  and `make bindings-corpus` to compare names even when a statement emits no rows.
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
- Keep length and octet_length distinct in computed keys. Only text length stops at NUL.
  Use result_numeric_call for derived filters so REAL checks and column visibility survive.
  Run test_derived_lengths and test_filtered_page_stops_after_last_match.
- Apply REAL affinity before testing typeof on a compact integer in a physical record.
  Derived filters see the projected cell, including NULL from outer joins. Keep the label
  BINARY regardless of input collation. Check test_storage_filters.
- A [derived source](derived.rt) exposes the written name of an explicit column, including a rowid synonym.
  Bind outer references only to those outputs. Count emitted rows, never scan hits. Compare an inner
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
  Run test_recursive_graph_depth_ties and test_recursive_graph_node_priority.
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
  Bind CTEs in declaration order and report page visits in scan order, even if the join reverses them.
  Test a stop on the second root in `bindings/test_progress.py`.
  Propagate Flow::Done through both B-trees and repeated probes after counting the last delivered row.
  Reserve errors for failures and cancellation. Test the final callback and statistics in `make bindings-test verify`.
- Skip stored CHECK expressions only inside balanced parentheses. Respect quoted delimiters and comments.
  Never skip a trailing clause that can change field layout, such as a generated column.
- Parse placeholders as tokens, never by string replacement. Keep the signed limits and the exact bind
  count consistent across consumers. A quoted question mark is an identifier. Test [both cases](../tests/test_sql.py).
- [Scalar expressions](scalar.rt) retain INTEGER versus REAL and SQLite's operator-specific text
  conversions. Test new operators against both operand orders in [the matrix](../tests/test_constants.py).
  In WHERE and ON, check source columns and output aliases before reading TRUE or FALSE as literals.
  In IS predicates only an unshadowed Boolean keyword tests truth. A bound 1 tests equality. Preserve
  false versus unknown inside NOT. Compare test_identity and test_identity_pages across SQLite versions.
  Share the match budget across wildcard retries and GLOB set scans. Verify both signs and malformed sets
  against SQLite. Keep LIKE's ASCII folding separate from GLOB. Share the operation across projection,
  grouping and filters. In a group key compare the pattern, operator and negation before sharing a slot.
  Select both physical slots for stored patterns, including the right side of an outer join.
  Use sql::row_pattern for both stored and derived CONCAT patterns. Resolve just the column
  in the caller so the 64 arguments and parameter order stay consistent. Check test_derived_concat_patterns.
  Share filter::match_pattern with derived filters. Pass its nullable integer to Test::truth
  so IS NULL and = 0 stay distinct. Check test_derived_pattern_calls.
  Check test_derived_patterns for byte length, work, BLOBs and UNKNOWN under NOT.
  Preserve NULL in a direct match. CONCAT skips it. Charge the entire pattern before allocation.
  Verify both argument orders, including NULL and an unclosed set, with `tests/test_functions.py`.
- For quote and hex, apply REAL affinity before formatting even for computed sort and group keys.
  Compare the physical source with the logical grouping column after mapping it to storage. Keep
  test_grouped_literal on WITHOUT ROWID. Test numeric spelling with test_literal_numbers on old and
  new SQLite before widening the range. Embedded zeros end quoted text but survive in hex.
- [Time](time.rt) returns NULL for malformed timestamps. Reject unsupported precision, clock reads and
  modifiers explicitly. Compare test_time_matrix with old and new SQLite before widening the range.
  Parse strftime formats before column arguments and keep them in key identity. Check test_strftime across year zero.
  At hour 24, %d, %e, %m, %Y-%m, %F and %Y-%m-%d retain days 1 through 28 while %w and %u follow the instant.
  Share %F with %Y-%m-%d. Keep differently padded fields and %p versus %P distinct in grouping keys.
  Check test_strftime_display_fields for noon and hour 24 before and after a zero shift.
  Keep February 28 in a non-leap year and bare 24:00 in test_strftime_calendar_inputs. The latter
  displays January 2 but uses January 1 at hour 24 as the ordinal anchor. Pin both Turso differences.
  Keep January 28 and 29 side by side in test_strftime_days. A nonzero offset forces UTC conversion.
  For %j, %W and %U count days from January 1 at the same clock time. Keep the hour-24 cases in
  test_strftime_ordinal. Compare %U and ISO week labels only with SQLite 3.46 or later.
  Use Thursday for both ISO year and week. Retain the clock when counting days to Thursday.
  Check 2015-01-04 24:00 against 2015-01-05 00:00 in test_strftime_iso.
  Parse numeric time functions through scalar::numeric_clock. Keep the output in Key::NumericTime
  for grouping. For julianday, normalize hour 24 and divide integer milliseconds from noon once.
  Check test_julianday for REAL output at noon and the adjacent milliseconds.
  Keep the explicit input base in grouping keys. With 'julianday', parse complete numeric strings
  and return NULL for date text instead of attempting the usual date fallback. Run test_julian_modifier
  and keep the year 9999 overflow separate from matches in tools/turso_compare.py.
  With auto on text, keep the written date separate from the instant used for weekdays. Preserve
  None versus Some(0) in input shifts so an explicit zero normalizes hour 24. Check test_auto_text.
  Resolve auto per integer row before applying any shift. Days 0 through 5373484 take priority
  over Unix seconds. Check both cutoffs and mixed storage errors in test_auto_integer.
  For auto on REALs, choose the unit before rounding. Reject Unix input at 5373484.5 and outside
  the Julian interval. Keep the rounding guard and check test_auto_real_julian at midnight.
  Keep Unix seconds distinct from Julian days. Check the integer range before adding the epoch.
  Exercise both i64 extremes in test_unixepoch_modifier. For auto and unixepoch, check the full
  decimal token before parsing integer text. Distinguish overflow (NULL) from unsupported fractions
  and exponents (errors) in test_integer_text_timestamps.
  Use clock_offset for time, datetime, unixepoch and strftime. Bound counts before scaling.
  For datetime with subsec alone, retain the written date even after day 28. A shift or nonzero zone
  forces conversion. Check February 30 and leap day at hour 24 in test_subsec.
  Pass both the normalized day and clock to render_calendar after a shift. Check test_strftime_calendar_shifts.
  Keep ShiftedClock separate from ClockLabel even at zero. Check test_strftime_clock_shifts for hour 24.
  Keep the output format and offset in the grouping key. Check test_time_offsets.
  Preserve the difference between an omitted modifier and zero days. Shift the UTC instant before
  checking the result range. Keep test_datetime_days for hour 24 and both Julian boundaries.
  Keep date and datetime distinct from strftime in key identity. Both pad the year magnitude after the sign.
  Check test_unixepoch_dates for the last second of year -0001 and grouping across UTC midnight.
  Keep the Unix shift in the key for both clock and calendar formats. Apply it before choosing the day.
  Check test_shifted_unix_dates and shifted_limits in tools/turso_compare.py for out-of-range results.
  Share render_calendar between text and Unix inputs. Check disputed_century against the March-based
  year of January 1, using Thursday’s year for ISO weeks. Keep test_unix_calendar_century.
  Refuse conflicting negative century conversions in both. Check test_datetime_negative_century.
  Share epoch_seconds with unixepoch(). Keep INTEGER and REAL keys distinct from %s text in grouping,
  ordering and numeric filters. Parse the modifier before numeric bounds, including derived columns.
  Check test_unixepoch_integer and test_unixepoch_offsets. For explicit Unix input, validate the
  integer before shifting and the result afterward. Keep test_unixepoch_then_shift for both edges.
  Normalize hour 24 before rendering %s. Without subsec, drop fractions before subtracting the epoch so the last
  millisecond of 1969 returns text "-1". Keep %s distinct from %S in test_strftime_epoch_seconds.
  With subsec, compute signed integer milliseconds before dividing once or formatting the magnitude.
  Check -0.001 and the REAL type of 0.0 in test_fractional_epoch.
  Carry milliseconds separately through whole-second shifts. For %f, check Julian rounding at each
  half millisecond. For whole seconds only the last half millisecond of the second matters.
  Keep test_strftime_milliseconds and test_strftime_fraction_digits across midnight and the Unix epoch.
  Share render_clock with time() for strftime clock fields. Keep %M (minutes) separate from %m (months).
  Parse the format before the value and unixepoch after it, including lag offsets. Keep the modifier
  in grouping keys to distinguish Unix seconds from Julian days. Check test_strftime_unixepoch.
  Keep the day and clock together through offset conversion. At hour 24 only explicit dates can retain
  days 1..28. Compare bare 24:00 with January 28 and 29 in test_strftime_timestamp.
  Compare %R and %T on SQLite 3.46+ in test_time_matrix and keep non-midnight events in clock_reports.
  Route bare date() and day offsets through clock_reading. Check test_date_clock_inputs.
  Apply whole-day shifts before checking the Julian range.
  Parse column shifts before filter bounds and keep the shift in key identity. Zero days still normalizes hour 24.
  For period starts preserve written ISO fields until a nonzero zone forces UTC. Check test_date_periods.
  Validate a bare clock before resetting it to 2000-01-01. A Julian input loses its clock at midnight,
  which can precede Julian zero. Check the final date after day shifts in test_date_period_inputs.
  Check the next month before subtracting one day. December 9999 returns NULL in test_current_month_end.
  Match the offset unit to its anchor. Year shifts start in January even for December inputs.
  Reject negative target years where SQLite versions disagree. Check test_month_offsets and test_year_offsets.
  For month offsets subtract the displayed seconds and day minus one before shifting. Check test_month_end.
  Convert day and subday offsets to seconds before weekday selection. Check the intermediate range
  before advancing. Keep test_date_clock_weekday for shifts across midnight in either direction.
  Reject negative intermediate years for this chain. SQLite versions disagree in test_date_payment_terms.
  Compute weekday from the normalized UTC day, including same-day matches. Check test_date_weekday.
  A leading weekday on a bare clock uses its written hour even with a zone. A preceding zero-day shift
  forces UTC conversion. Keep both cases and the disputed Julian anchor in test_date_day_inputs.
  Keep the displayed hour separate for unmodified hour 24. Check test_date_timestamps and test_date_timestamp_shifts.
  Check test_date_matrix and test_date_days for leap centuries, short months and both Julian limits.
  Share text_filter_call between table and derived WHERE so both compare HH:MM:SS with BINARY ordering.
  Check test_derived_time_filters for midnight ranges, bound offsets and invalid inputs.
  Keep constant calls in the scalar evaluator. Bare time predicates test the numeric hour and preserve NULL.
- [JSON reads](json.rt) use an explicit stack. Only json() and json_pretty() normalize input through Document.
  Only consume jsonb(x) directly inside those renderers. Check both closing parentheses and preserve
  a column named jsonb. Run test_render_jsonb_limits before adding a consumer that could expose a BLOB.
  json_pretty returns plain text. Test grouping before and after formatting in tools/catalogue.py.
  Charge every byte of indentation and test depth with test_pretty_limits on SQLite 3.46 and 3.53.
  Keep json_valid, arrows (even -> '$'), edits and direct table reads strict. Test json_each(json(?)) and
  rejected raw inputs in test_normalize and test_normalize_limits. Keep syntax failures separate from
  unsupported inputs and resource limits. Only json_valid turns malformed text into 0. Validate the entire
  document even after a match or a NULL path. Keep the first duplicate key even when its child is absent.
  Unquote only the selected scalar. Preserve escapes, duplicate keys and number spelling in a container.
  Charge bytes before appending. A group key can own text, including in a subquery. Fill the scratch vector
  before borrowing its results. Exercise malformed tails and the shared output budget in tests/test_json.py.
  Join consecutive -> paths only while the intermediate results retain JSON spelling. Stop at ->>.
  Use 1 for an array index and '$.1' for an object member. Reject all-digit shorthand labels. SQLite
  3.45 treats them as indexes and 3.46 as names. Compare test_arrows with both versions.
  A path bit identifies an argument position, even for duplicate requests. Retire a matched child only
  in its parent frame. Keep requested containers and descendants independent. Test 16 and 17 paths,
  repeated large fragments and malformed suffixes. Check equal page visits in `make json-reads`.
  For JSON edits, resolve each path against the previous result. Remove the key and preceding comma
  or the following comma for a first child. Validate the entire document even for misses and root removal.
  Share the lookahead budget across edits. Test nested arrays with commas in strings and [#-1].
  Track missing children only in a frame whose path bit remains set. A matched scalar consumes that bit.
  Evaluate path values with the enclosing depth, byte allowance and subtype. Validate the final combined depth.
  For merge patch, apply duplicate labels sequentially. Index decoded labels but emit original spellings.
  Keep arrays atomic and validate both inputs before processing their members. Check test_patch_limits.
  For json_each and json_tree, distinguish SQL NULL (no rows) from JSON null (one scalar row). Check empty headers,
  quoted fullkey spelling and limits before LIMIT. Preserve all eight visible columns in order.
  For node IDs include original label widths, skipped siblings and all ancestor headers.
  Check test_node_offsets on SQLite 3.45+ and test_parent_links with duplicate names. Avoid storing
  offsets for nodes outside the selected subtree or for grandchildren of json_each.
  In json_tree compare first and later children as starting rows. SQLite can use '$' as the parent
  path of a later child. Test tree depth and total repeated text before changing materialization.
  SQLite may flatten a JSON table subquery and keep the JSON subtype of value. Test nested containers
  through a projection and a CTE before allowing JSON aggregates. See test_each_requests and test_tree_limits.
  Compare the function, encoded values and all path steps before sharing a group key. For outer calls, bind paths
  before FROM subqueries and after CTE definitions. Test both orders and [the edit matrix](../tests/test_json.py).
  Share the JSON encoder between scalar and grouped values. Scalar JSON_OBJECT labels include zero
  bytes. JSON_GROUP_OBJECT keys stop at the first zero. Exercise both in bindings/fixture.py.
  Preserve only the selected arm's JSON subtype through CASE and COALESCE. A subquery clears it.
  For a constant JSON_GROUP_ARRAY, reserve its parameters before WHERE and evaluate only an included row.
- Parse skipped CASE and COALESCE branches for syntax and parameter positions. Skip their computations.
  Distinguish a selected NULL from an unmatched CASE. Test the fallback and no-fallback paths through bindings.
  Preserve the signed minimum through parentheses. Reject unsupported comments before tokenizing minus.
  Only the end of a read statement accepts trailing line comments. Never skip to SQL on a later line.
  Check VALUES width and types on every row. A literal-to-rowid join can deduplicate probes, never
  input rows. Test NULLs, missing keys, progress and track order with `make bindings-test catalogue`.
- Keep UNKNOWN through NOT, AND and OR. Only TRUE passes WHERE. An empty IN list is false even for
  NULL. Keep correlated membership standalone until it too can return UNKNOWN. Test both layouts.
  Resolve both operands of column comparisons in the source scope. Bind physical fields once,
  preserving a hidden rowid and each side's REAL affinity. Keep both operands even in COUNT(*).
  Compare mixed storage classes at the signed and floating-point boundaries in `tests/test_predicates.py`.
  Avoid rowid pruning under NOT, OR or CASE. A conditional equality cannot drive a join probe.
  Only a required IS or IS NOT DISTINCT FROM can probe NULL keys. Visit every match and charge
  each candidate before residual ON tests. A rowid in an outer join prefix can itself be NULL.
  Keep test_null_matching and test_null_probe_budget in tests/test_join.py.
  Keep CASE jumps forward and local to one predicate program. A selected NULL must skip remaining
  guards. Test this with a later LIKE on BLOB data. Include every guard slot when skipping fields.
  Resolve IN subqueries in their own scope. Keep the empty set distinct from a set containing only NULL.
  For uncorrelated text IN, compare, deduplicate and probe with the left column's collation.
  Preserve BLOB storage even in a TEXT column. Count rows and payload before dropping duplicates.
  Run test_membership_collation, test_membership_payload and make membership on both builds.
  For correlated IN, keep NULL membership local to each group. An absent or NULL correlation key
  yields an empty set, even for a NULL left value. Include both columns on each side of a projection.
  For EXISTS, resolve one qualified outer key and treat NULL equality as no witness, even for NOT EXISTS.
  Keep bare NULL distinct from a quoted column. A covering EXISTS needs every entry (including NULL),
  no remaining inner predicates and a complete index. Only rowid counts can use the outer rowid suffix.
  Either index direction works because KeyScan consumes the whole tree. Charge NULLs and duplicates
  before building the set. Report the inner scan first and continue progress into the outer scan.
  Check integer IN before plan_filter moves predicates into table bounds. A lone IS [NOT] NULL on the
  selected key can move to field zero. Count qualifying entries before deduplication. Run test_membership_null_filters.
  Keep an unindexed SQLite reference for NOT IN with NULLs. Even NOT INDEXED can use the descending index.
  Run test_integer_membership_indexes, test_membership_limits and test_descending_membership_progress.
  Keep count shortcuts off for compound filters on both tree layouts. Test [nested conditions](../tests/test_sql.py).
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
- Compute column arithmetic after restoring rowids and REAL affinity. For a pair of columns,
  carry both affinity flags through computed_slot and remap both physical inputs. Match both operands
  in order and the operator before sorting a compound query. Check test_arithmetic_pages. For constants
  include operand order, storage class and REAL bits in Key::same. Keep the probe for a leading number
  separate from a signed aggregate. Check for an operator before treating a number as an ordinal or
  NULL as a tie. Test bound positions, aliases and repeated expressions in test_numeric_key_pages.
  For outer projections share leading_column and scalar::calculation with table reads. The incoming
  cells already have logical types. Check test_derived_arithmetic_pages and the pinned dependency chain.
  Share bound_arithmetic between sort keys and predicates. Distinguish (x+y)>0 from (x+y>0) and
  reserve -> and ->> for JSON. Remap both Fields in Step::Arithmetic with Step::Columns. Keep
  SQL UNKNOWN until the final truth test. Run test_numeric_predicate_pages and test_arrows.
- For mod() use binary64 remainder. Keep % on SQLite's integer path. Resolve both fields before streaming
  and use physical slots for the second field, including WITHOUT ROWID. Only an index containing both can
  cover the projection. Include the divisor when comparing sort keys. Keep either implicit rowid as None
  in a filter until remap_filter assigns its index or window slot. Test both plans in test_mod_filter_fields.
- For [column functions](function.rt), fill owned results before borrowing text for the callback.
  Parse an integer format once, before scanning rows. Share integer_value with CAST. NULL prints as
  zero. Preserve sign flag order and test padding against both SQLite versions in test_integer_format_flags.
  Table COALESCE and IFNULL bind all parameters and validate the column even after a known constant.
  A default can borrow the statement's bytes through the callback. Check empty text and BLOBs separately
  from NULL in `tests/test_functions.py` and `make bindings-test catalogue`.
  Keep scratch space local to each row and projection. Check `length` before NUL versus `upper`
  across NUL, and compare names in the shared driver fixture. Charge computed text before copying.
  Projected NULL tests inspect the storage class after outer join padding. Bind them without a
  collation or affinity check. Compare IS NULL with IS NOT NULL in the same group in test_null_flags.
  Parse IS operands in SQL order and bind them after FROM. Reuse Test::accepts_cell for projected flags.
  With a column on the right, bind both fields with comparison_fields. Preserve NULL for ordinary
  comparisons. Keep the right slot through PairOp, including on a covering index, and compare
  test_comparison_flags and test_column_flag_pages before changing physical selection.
  For a literal or parameter, bind CompareValue after FROM. Promote only the compact REAL input.
  Keep RHS parameters as integers even above 2^53. Use test_numeric_flags and test_numeric_flag_pages
  to check both layouts and independent cutoffs. Check error codes on an empty scan in bindings/fixture.py.
  Share list_values and list_truth with WHERE. Preserve a parameter bit per IN item until binding,
  including bit 63. Empty lists decide before a NULL input, and a hit wins over NULL anywhere in the list.
  Check test_list_flags, test_list_flag_pages and the mixed literal/parameter failures in bindings/fixture.py.
  For projected BETWEEN keep each value with its binding origin until FROM. Lower Key::Between to Key::Range
  in bind_comparison. Use numeric_span for numbers, TextSpan or TextBound for ordered BINARY text.
  Share range_truth with filters, including NULL under NOT. Run test_text_range_flags and test_text_flag_pages.
  Bind plain derived flags against the inner domains with result_flags. Grouped projections already
  use bind_select. Check test_range_flags and test_range_flag_pages for both paths and unknown endpoints.
  Only the NULL form can use the two-bucket early stop. Compare independent parameters in test_identity_flag_pages.
  For GROUP BY, ORDER BY and DISTINCT, keep computed keys' physical inputs selected. Reserve the
  old rowid slot before appending results. Count them in the sort budget. Only share a key when the
  source, operation and typed operand match. Use a table lookup for indexed computed sorts.
  Promote a projected key only when the order or DISTINCT needs it. Finish the last join before
  appending keys. The final sort width can exceed the joined width. Check test_sort_calculated_keys,
  test_null_flags_join and both layouts in test_null_flags.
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
- For [joins](join.rt), resolve names against every source before physical remapping. Restore primary
  keys into their declared slots. Keep each scan's visited-page set separate and the progress count
  continuous. Never move a WHERE filter to the nullable input of a LEFT JOIN without also proving
  that missing rows remain correct. Test `WHERE right.key IS NULL`, duplicate references and self joins.
  For RIGHT and FULL track matches by right input position after ON, before WHERE. A later join can
  null out an entire prefix, even after an empty INNER step. Keep the right input complete and leave
  WHERE on the final row. Charge unmatched rows to both budgets. Test early stops in test_progress.py.
  A joined SELECT can read an index and its table. Include both in the next input's progress offset
  and retain each root in traversal order. Check test_indexed_join_inputs and test_indexed_join_progress.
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
  primary key or carry a NULL. Never binary search it by ID. Charge pairs and copied bytes across
  steps, including failed ON candidates. Test cancellation on the third and fourth scans.
  For substring joins, resolve both slots before swapping sides. Compute each key once per input row,
  charge both sides before emitting pairs and keep duplicates stable. Compare NUL and Unicode positions
  in test_text_slice_join and enforce the common payload limit in test_join_slice_budget.
  Include ASCII case conversion when comparing slice keys. Group by both LOWER and UPPER in one query.
  For an offset join, check every adjusted prefix key or the smallest physical right rowid for
  underflow before emitting rows. Invert with checked subtraction without negating the signed minimum.
  If the right shift might underflow, a probe can hide the offending row. Keep the full scan.
  Compare both directions and a NULL prefix with test_offset_probes and test_offset_join_boundaries.
- Keep [grouping](group.rt) and sorting on the same SQLite comparator. Separate scalar empty input
  from an empty grouping, handle NULL per function and check integer overflow. Group and aggregate before OFFSET.
  Match group membership by slot, independent of COLLATE. Inherit declarations only on terms with
  no explicit override, before remapping physical slots. Use sort::collated in same()
  so run boundaries agree with sorting. Only merge exact repeats before sorting. Preserve the first
  spelling on ties and guard index shortcuts until scan order is known. Check test_declared_group_collations,
  test_declared_group_index and test_declared_group_limit. One NOCASE or RTRIM group can contain
  several BINARY DISTINCT values. Deduplicate qualifying representatives per argument after FILTER.
  Preserve the declared argument collation in Groups.distinct_order, including hidden outputs.
  Use distinct_by for buffered and weighted counts. A GROUP BY override must never replace it.
  Check test_explicit_group_distinct, test_collated_distinct_counts and test_collated_distinct_limits.
  Summary::Distinct shares a dictionary across scalar counts on each physical argument. Test FILTER
  before moving any field. Each output owns a bit in hits, including hidden measures. Only charge
  rows with new qualifying non-NULL values. Resolve numeric and collation ties after selecting those bits.
  Check test_scalar_distinct_stream, test_scalar_distinct_limits and make summaries.
  CountRows uses one dictionary per key position. Keep label IDs separate from integers,
  text separate from BLOBs, and repeated physical slots in only the first dictionary. Move the first
  occurrence after charging the whole row. Restore it at its original position before sorting.
  Check test_dual_label_counts, test_dual_label_limits and test_mixed_label_counts.
  Use physical GROUP BY order, independent of projection. Tag integers separately from REAL bits.
  Collapse signed zeros only in the lookup key. Keep the first row unchanged for numeric ties.
  Check test_real_group_counts and test_real_group_limit before changing count_component.
  Store each COUNT(column) once per physical argument slot, including hidden
  measures. Preserve both keys, derive rowid counts from weight and sum counters across numeric ties.
  Evaluate each FILTER on the original row before replacing fields. Use independent counters per
  output, including hidden ones. Allow one DISTINCT slot outside the physical grouping keys.
  Use Positions<3> only for two different grouping slots plus that extra argument. Keep the argument
  last so pending lookups span exactly one group. Check test_two_keys_distinct_tracks and
  test_two_keys_distinct_budget. Sort by group only, then deduplicate qualifying argument values
  under their own collation. Sum weights for ordinary non-NULL argument counts. Keep all-NULL groups.
  For a filtered non-key DISTINCT argument, combine rejected non-NULL rows per exact group spelling.
  Keep NULL separate. Promote COUNT_PENDING in place on the first hit and charge the payload then.
  An unfiltered DISTINCT on that slot disables pruning, even in HAVING. Test group_distinct_sparse_filters
  and group_distinct_late_payload in test_group.py, plus test_sparse_distinct_progress in bindings.
  Check test_group_distinct_track_limits, test_unindexed_distinct_key_ties, test_unindexed_nullable_counts
  and test_unindexed_filter_budget for the 16-filter cutoff.
  Check test_unindexed_count_mixed_keys, test_unindexed_pairs, make summaries and footprint.py --groups.
  DISTINCT keeps the first representation of equal values. Restore scan order before checks on
  running sums or pagination. Deduplicate each aggregate input independently in its group.
  Resolve the selector before remapping slots. Only visible plain columns may take a representative
  row. Keep hidden keys and grouped windows strict. Compare test_bare_columns on both SQLite versions,
  including empty scalar input and a hidden MIN/MAX. Scan order can decide ties.
  For || bind the hidden key separately from the aggregate. Test alias and hidden forms, NULL
  propagation and the shared text budget. Run test_aggregate_label_numbers on old and new SQLite
  before changing REAL formatting limits. A speculative parse must leave parameter positions intact.
  FILTER skips plan_filter. On WITHOUT ROWID map plain comparisons to physical fields in FilterSource::bind.
  Computed tests already use physical fields. Check both key directions in test_filter_primary_layout.
  For FILTER, qualify the original rows before DISTINCT. Never share a filtered result with an unfiltered
  HAVING or ORDER BY term. When a filtered extremum has no inputs keep the first key. Compare storage
  types in test_filter_matrix and test_filtered_extremum_key against both SQLite versions.
  Charge each GROUP_CONCAT separator and value before appending. Use the non-NULL input count
  to decide whether to emit a separator. An empty string still counts as one input.
  JSON aggregates include NULL values and produce [] or {} on empty input. Reject NULL object keys
  because SQLite 3.46 and 3.53 disagree. Compare exact strings, including duplicate keys, escape
  spelling and embedded zeros. Charge each encoded byte before appending in `group.rt`.
  Bind inner JSON paths, FILTER and outer paths in that order. Reuse the group's compact text for
  json() only after checking total depth. Charge any new extraction against the same output budget.
  Keep binary aggregate names inside json() only. Empty raw aggregates changed type between SQLite versions.
  Only an immediate JSON consumer sees the subtype. Keep ->> plain even for arrays. In DISTINCT compare
  extracted SQL values, retaining the first qualifying row's subtype and order fields. Test '[1]' vs [1]
  in test_distinct_json_elements and reject REALs before deduplication. Bound retained keys and output.
  Bind all JSON_OBJECT fields before planning index access. Select each stored slot, then remap every
  field on a covering lookup. Compare rowid, WITHOUT ROWID and joined inputs in test_json_records.
  Keep each aggregate's separator or object key and order columns. In Groups::inputs reuse one scratch vector,
  filter before DISTINCT, then sort the surviving positions. Check for unsupported REAL list values before
  DISTINCT can hide one side of a 1 vs 1.0 tie. Test conflicting directions in the same SELECT.
  An explicit GROUP BY suppresses the empty group even if all keys are constant strings.
  CASE around an aggregate still evaluates that aggregate for every group. Bind WHEN as a hidden key or
  numeric aggregate. Test overflow on the unused branch and charge only the selected fallback copy.
  Hidden aggregate and group fields belong after visible outputs. Include them in memory limits,
  never in column metadata, ORDER BY positions or DISTINCT. Apply HAVING before pagination.
  Keep constants in written order. Bind them before WHERE and test leading subtraction on count(*).
  Use sql::projections for physical and derived inputs. Keep the second aggregate hidden through binding.
  Carry its FILTER to the final hidden slot. Test independent FILTER parameters on both operands and
  overflow on a filtered sum in test_mod_aggregates and bindings/fixture.py.
  Keep the lone count(*) shortcut with a sign or constant. For repeated counts and literal labels,
  bind all hidden inputs before choosing count_only. Apply the single output page once, then calculate
  labelled results within one copy budget. Check test_labelled_counts, test_labelled_count_pages,
  test_labelled_count_budget and make scale. For other summaries, stream only
  for numeric aggregates and resolved rowid extrema. In Summary::Ordered count one non-NULL key per run
  and FILTER. Check key and rowid order before WHERE, then reset seen even on a rejected first
  entry. Keep one summary for an empty scan. Use test_ordered_distinct_summary, test_unordered_group_index,
  test_distinct_summary_pages and test_distinct_summary_progress. For a scalar summary, DISTINCT comparison
  bits span all key runs and probes. Test test_mixed_index_summary and test_mixed_summary_pages.
  Drop DISTINCT from COUNT only on a bound physical rowid with a single visit per row. Keep joins,
  derived rows and stored keys separate. Recheck sorted probe deduplication before extending access paths.
  Never turn ordered counts into count_only. They still validate order and apply index_where.
  Check test_distinct_rowid_scope, test_distinct_rowid_pages and test_unordered_group_index.
  Keep the two bits in first_flag private to each aggregate and group, after FILTER. Sharing the evaluated flag
  must never consume a sibling's first match. Test test_distinct_comparisons and test_streaming_summary.
  A literal takes no input. Reserve its output and apply it once, even on an empty table.
  For MIN/MAX of the rowid compare signed IDs across key runs, after each FILTER.
  Use the index entry's second field or the table row's id. Test test_summary_rowid_bounds and
  test_summary_rowid_pages. For forced key ranges keep group_index covering. Lookup expects monotone rowids.
  Keep planner and reducer eligibility together in Test::extremum_range. Use text_span for BINARY text.
  Lower-only text comparisons can include BLOBs. Check test_forced_text_extrema and test_text_range_extrema.
  Summary::Range retains the first row of the first and current key runs. Update the last signed suffix
  even on ties, before FILTER. Each RangeFilter keeps its first qualifying tie for the winning key.
  Refund only the replaced key from the shared payload budget. Charge repeated output copies separately.
  Test all-rejected filters and bare columns in test_range_filter_winners and test_filtered_range_payload.
  Run test_range_summary_single_tie, test_range_summary_payload, make indexes summaries.
  Check both directions with test_forced_range_extrema and test_extrema_across_index_pages. A lone
  unfiltered extremum can reverse ties. Adding COUNT restores file order. Limit the input only
  after saving the output page. Check test_forced_extrema_stop_at_endpoint and test_extremum_endpoint_progress.
  Qualify each input once per measure, then share Groups::complete
  for expressions, HAVING and window slots. Check test_streaming_summary and make summaries.
  Stream one or two computed flags with the same numeric aggregates and per-group rowid bounds.
  In group_field allow numeric HAVING on MIN/MAX only after resolving the rowid slot. Keep a filtered
  alias separate from a raw aggregate. Give each direct FILTER in HAVING and ORDER BY a private slot
  before searching for raw matches. Bind its source without SELECT aliases. Check test_hidden_filters
  and test_hidden_filter_pages. Preserve the repeated filtered extremum check for tied group keys.
  Preserve aggregate discovery order for tied keys (1 and 1.0). Bind parameters in SQL order but
  visit projection, ordering and window extrema before hidden HAVING extrema in group::selector.
  Within each window pass SQLite takes the keys first, then arguments in reverse call order. Keep pass
  boundaries until selector inputs are recorded. Check test_hidden_extremum_key and test_hidden_extremum_pages.
  Bind both HAVING aggregate operands with group_field, remap both through group_slot before windows,
  then compare the finished values. Check test_having_pairs and test_having_pair_pages.
  Compile HAVING to forward branches. Only patch unfinished exits in the current group or AND chain.
  NOT swaps connectors and asks each leaf for FALSE. Use Test::truth so NULL proves neither outcome.
  Bind label operands before opening a Boolean group. Keep BETWEEN's AND inside condition. Check
  test_having_parentheses, test_having_nesting_limits, test_having_truth_tables and test_having_alternative_pages.
  SQLite 3.46 folds an empty list before choosing a key. Keep 3.53 semantics for hidden aggregates.
  Compare test_hidden_empty_list and test_having_mixed_keys on both versions before changing selection.
  Apply NULL tests after calculation and before pagination.
  Check test_having_rowid_bounds, test_having_rowid_pages, test_having_null and test_having_null_pages.
  Consume the AND inside HAVING BETWEEN with range_test. A known miss can make NOT BETWEEN true
  despite a NULL endpoint. Check test_having_ranges and test_having_range_pages.
  Use numeric_test for HAVING even on rowid extrema. Enable Boolean literals only when neither source
  columns nor aliases shadow TRUE or FALSE. Check test_having_truth_errors and test_having_numeric_truth.
  IS TRUE tests nonzero, IS ? with 1 tests exactly one. Compare bound IS with = in test_having_identity_pages.
  Bind a HAVING key only if its logical slot occurs in GROUP BY. Check source names before fallback aliases.
  Reuse an unmodified key or add a hidden one. Check test_having_group_keys and test_having_group_key_pages.
  INTEGER affinity still allows text and BLOB storage. Reject it in HavingValue::read before arithmetic.
  For HavingKey::Text require BINARY and check TEXT or NULL on read. Keep the list_values binding mask
  in text_key_test to distinguish BLOB literals from bad parameters, even at item 64. Check test_having_text_keys,
  test_having_text_key_errors and test_having_text_key_pages.
  A missing MIN passes NOT IN ().
  Check test_having_lists, test_having_list_errors and test_having_list_pages.
  Append keys before stepping either scan. Use GROUP BY order for bucket digits. Map hidden and repeated
  keys back by slot. Check all nine combinations in test_streaming_flag_pairs and run test_flag_pair_pages.
  Count every group row before FILTER. Store a separate measure for each filtered count, including
  hidden operands. Preserve the grouping direction for ties and pass observed groups through complete.
  Check test_streaming_flags, test_streaming_flag_measures and test_grouped_flag_pages.
  Charge every copy within a subquery row, then discard its budget. See test_summary_copy_budget.
  Parse both signed operands with filtered_operand. Keep parameters in lexical order and validate
  the alias only after the pair. Compare test_filtered_pairs and test_arithmetic_preserves_count_shortcut.
  Apply each sign to its own numeric aggregate before arithmetic or comparison. Preserve the raw fields separately
  for ordering. A sign on the signed minimum must promote to REAL. Compare count shortcuts, mixed
  storage and overflow against SQLite. ORDER BY an alias or position sees the computed value.
  ORDER BY the original aggregate needs a separate raw slot. Check both directions and empty input.
  Keep calculated sort keys after visible columns. Never reverse a sort to replace a negative factor,
  which would also reverse NULL placement. Test the signed minimum and repeated keys.
  For SUM, AVG and TOTAL, convert after FILTER and DISTINCT. Keep original cells for sibling functions.
  Test integer-looking text, a partial prefix and the same bytes in a BLOB with test_numeric_text_matrix.
  Reject integer text followed by a zero byte. SQLite 3.46 and 3.53 disagree on the result type.
  Until the first REAL, keep AVG and TOTAL within the same exact integer range. Check their different
  empty results. Count compact integers in REAL columns as REAL. Split large integer inputs on either
  side of that transition and preserve scan order. Compare cancellation in `tests/test_group.py`.
  NUMERIC and DECIMAL support numeric bounds. Check column comparisons separately for affinity.
  Round bounds only for physical rowid seeks. Compare back before stepping, especially near ±2⁵³ and ±2⁶³.
  SQLite can disagree between lookup and scan for equality to the REAL minimum rowid. Refuse that case,
  including IN and projected rowid aliases, but keep integer equality and range scans.
  Round only after computing the average. Cover ties of both signs and ordering by the raw average.
  Check all HAVING conditions before DISTINCT. Compare the eighth and ninth terms in `tests/test_group.py`.
  Charge text computed from aggregates against the group budget. For HAVING aliases check the result
  type after applying the function. A wrapped outer COUNT(*) projects its single cell after streaming.
  For other aggregates over a subquery, finish the inner window before HAVING or pagination. Compare [boundary cases](../tests/test_group.py) and column names.
- Results stream on stdout. Use `output::send` to propagate write failures. Diagnostics and per-tree stats
  belong on stderr. A late error can follow rows. Check [the CLI contract](../docs/cli.md) when changing output.
  Use cell counts for COUNT(*) on rowid intervals. A non-key table filter must decode the predicate.
  Keep decoded and matched counts distinct. Reset OFFSET on each execution and skip only after filters.
  LIMIT and OFFSET apply to the aggregate output. In comma syntax the offset binds first.
- For a parser or output change, update help, [query tests](../tests/test_sql.py), examples and README as needed.
  For a storage change, trace assumptions through [wire](../wire/AGENTS.md), then run `make test matrix`.
  Check [Turso provenance](../third_party/turso/AGENTS.md) before editing the imported integer decoder.

When a boundary changes, replace its rule here and add the smallest input distinguishing old and new behavior.
