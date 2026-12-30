# CASE, three-valued predicates and membership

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
  For a bare `? = column`, use the column's comparison rules. Keep the original parameter position
  and leave `? = ?` to constant evaluation. Check test_relationship_parameter in tests/test_join.py.
  Compare mixed storage classes at the signed and floating-point boundaries in `tests/test_predicates.py`.
  A NUMERIC column such as DATETIME can compare against BINARY text that stays text. Refuse complete
  numeric spellings and embedded NUL. Use StoredText on scans. An upper text interval alone would skip
  smaller numeric values. Check test_numeric_affinity_text and test_django_get_next_previous_by.
  Avoid rowid pruning under NOT, OR or CASE. A conditional equality cannot drive a join probe.
  Only a required IS or IS NOT DISTINCT FROM can probe NULL keys. Visit every match and charge
  each candidate before residual ON tests. A rowid in an outer join prefix can itself be NULL.
  Keep test_null_matching and test_null_probe_budget in tests/test_join.py.
  Keep CASE jumps forward and local to one predicate program. A selected NULL must skip remaining
  guards. Test this with a later LIKE on BLOB data. Include every guard slot when skipping fields.
  Directly bound IN and NOT IN predicates allow 500 bare parameters for SQLAlchemy batches. Keep the 64-item limit
  for mixed lists, numeric expressions, projections and HAVING. Never shift a deferred binding mask past bit 63.
  Check test_long_in_parameters for rowid, index, join and residual filters.
  For one independent integer IN inside correlated EXISTS, finish the IN scan first. Count qualifying
  rows before deduplication at each level. Only pull required terms out of AND. Reject a second
  correlation, further nesting and an OR spanning the key.
  Run test_wagtail_nested_exists and test_nested_exists_limits_and_nulls in tests/test_join.py.
  Resolve IN subqueries in their own scope. Keep the empty set distinct from a set containing only NULL.
  For uncorrelated text IN, compare, deduplicate and probe with the left column's collation.
  Preserve BLOB storage even in a TEXT column. Count rows and payload before dropping duplicates.
  Run test_membership_collation, test_membership_payload and make membership on both builds.
  For correlated IN, keep NULL membership local to each group. An absent or NULL correlation key
  yields an empty set, even for a NULL left value. Include both columns on each side of a projection.
  For EXISTS, resolve one qualified outer key and treat NULL equality as no witness, even for NOT EXISTS.
  Bind a projected parameter even when testing only existence. LIMIT 1 is per outer row. Applying
  it to the inner scan loses later keys. See test_django_exists. Parentheses around NULL still mean NULL.
  A covering EXISTS needs every entry (including NULL),
  no remaining inner predicates and a complete index. Only rowid counts can use the outer rowid suffix.
  Either index direction works because KeyScan consumes the whole tree. Charge NULLs and duplicates
  before building the set. Report the inner scan first and continue progress into the outer scan.
  Check integer IN before plan_filter moves predicates into table bounds. A lone IS [NOT] NULL on the
  selected key can move to field zero. Count qualifying entries before deduplication. Run test_membership_null_filters.
  Keep an unindexed SQLite reference for NOT IN with NULLs. Even NOT INDEXED can use the descending index.
  Keep count shortcuts off for compound filters on both tree layouts. Test [nested conditions](../tests/test_sql.py).
