# Grouping, DISTINCT, aggregate filters and HAVING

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
  Summary::Distinct shares a dictionary across scalar counts on each physical argument. Test FILTER
  before moving any field. Each output owns a bit in hits, including hidden measures. Only charge
  rows with new qualifying non-NULL values. Resolve numeric and collation ties after selecting those bits.
  Check test_scalar_distinct_stream, test_scalar_distinct_limits and make summaries.
  CountRows uses one dictionary per key position. Keep label IDs separate from integers,
  text separate from BLOBs, and repeated physical slots in only the first dictionary. Move the first
  occurrence after charging the whole row. Restore it at its original position before sorting.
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
  Append keys before stepping either scan. Use GROUP BY order for bucket digits. Map hidden and repeated
  keys back by slot. Check all nine combinations in test_streaming_flag_pairs and run test_flag_pair_pages.
  Count every group row before FILTER. Store a separate measure for each filtered count, including
  hidden operands. Preserve the grouping direction for ties and pass observed groups through complete.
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
