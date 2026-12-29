# Scalar types, column arithmetic, affinity and function results

- [Scalar expressions](scalar.rt) retain INTEGER versus REAL and SQLite's operator-specific text
  conversions. Test new operators against both operand orders in [the matrix](../tests/test_constants.py).
  In WHERE and ON, check source columns and output aliases before reading TRUE or FALSE as literals.
  In IS predicates only an unshadowed Boolean keyword tests truth. A bound 1 tests equality. Preserve
  false versus unknown inside NOT. Compare test_identity and test_identity_pages across SQLite versions.
  Share the match budget across wildcard retries and GLOB set scans. Verify both signs and malformed sets
  against SQLite. Keep LIKE's ASCII folding separate from GLOB. Share the operation across projection,
  grouping and filters. Compare the escape, pattern, operator and negation before sharing a group key.
  Keep an omitted escape distinct from ESCAPE NULL. Check test_like_escape_matrix in tests/test_sql.py.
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
