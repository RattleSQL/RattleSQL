# JSON values, paths and traversal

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
