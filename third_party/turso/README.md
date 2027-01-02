# Turso sources

Copyright 2024 the Turso authors. Distributed under the [MIT license](LICENSE.md).
The upstream revision is [e716c4d73a63](https://github.com/tursodatabase/turso/tree/e716c4d73a63fcca51961b8ecdc1e6e8678685fb).

The [runtime comparison](../../docs/dialect.md#three-engines) runs a separately pinned
[pyturso wheel](https://pypi.org/project/pyturso/0.8.4/). The revision above supplies the test
inputs. The [runner](../../tools/turso_compare.py) verifies both downloads and keeps the wheel
outside RattleSQL packages.

* Turso's [result column naming](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/plan.rs#L155-L162)
  looks through parentheses after resolving aliases. RattleSQL checks tokens for one reference
  before binding it. [The regression](../../tests/test_join.py) adapts the
  [nested name lookup](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/parenthesized-column-reference-name.sqltest#L13-L21)
  to the existing title fixture. Django's [prefetch test](../../tools/article_report.py)
  checks the explicit alias and ordered many-to-many links.
* SQLAlchemy's [DB-API switch](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/bindings/python/turso/sqlalchemy/dialect.py#L102-L106)
  and [import check](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/bindings/python/tests/test_sqlalchemy.py#L57-L63)
  illustrate where to substitute a driver. The [read-only dialect](../../bindings/rattlesql/dialect.py)
  uses SQLAlchemy's SQLite compiler offline. RattleSQL has no SQLite version, function registration or
  write transaction. The [driver test](../../bindings/dialect_check.py) verifies the selected DB-API.
  Separately, the [shadow runner](../../tools/application_shadow.py) changes the backend import on a
  private copy. The upstream test suites come from PyPI.
* Turso binds the [first source](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expand.rs#L139-L170)
  before the [remaining joins](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expand.rs#L202-L235).
  Its [subqueries](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expand.rs#L1156-L1230) have their own scope.
  [RattleSQL](../../src/sql.rt) takes an already bound pair and resolves each later table
  against the preceding sources. Each SELECT takes up to four inputs. Only the first two
  may be named results. [Tests](../../tests/test_join.py) run the three original
  [comma queries](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/join/comma.sqltest)
  on the [unchanged setup](join-comma.sql), then replace the first table with a subquery.
* A [left-deep join](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/join.rs#L668-L676)
  can build a lookup from the [materialized prefix](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/join.rs#L563-L569)
  and drive probes from the next table. [Our join](../../src/join.rt) sorts row positions
  in a smaller prefix for an inner equality on a declared rowid. Sorting preserves duplicate
  keys without Turso's hash table or VM. See test_relationship_order_ties for the observed
  SQLAlchemy order, NULLs and the explicit CROSS case.
* [translate_case_expr](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/translator.rs#L831-L869)
  skips a NULL guard and returns immediately on a match. Our [sort key](../../src/function.rt)
  tests one column in a loop instead of emitting VM branches. [test_case_sort_key](../../tests/test_join.py)
  moves the NULL check from Turso's [outer join](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/left-join-case-iif-null-masking.sqltest#L3-L20)
  to ORDER BY and assigns constant ranks. The same key orders finite and infinite scores in test_best_trial.
* [Turso's operand swap test](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/comparison.rs#L379-L417)
  keeps equality symmetric. Its planner resolves collation and affinity before choosing a key.
  [RattleSQL](../../src/sql.rt) applies that rule only to a bare left parameter and a column.
  The [relationship test](../../tests/test_join.py) uses the order emitted by SQLAlchemy.
* [Type affinity](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/affinity.rs#L176-L211)
  checks for INT before text. [The tests](../../tests/test_types.py) use BIGINT and CHARINT from
  [Turso's comparison](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/affinity.rs#L678-L728)
  with SQLite indexes and mixed stored types. [The schema reader](../../src/schema.rt) keeps its
  substring search and separates affinity from rowid eligibility.
* [is_space](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/affinity.rs#L575-L579) in
  [scalar.rt](../../src/scalar.rt) is copied exactly, including the vertical tab. We adapt
  [apply_numeric_affinity](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/affinity.rs#L611-L624) for the case that leaves text unchanged.
  [Tests](../../tests/test_types.py) reuse [partial numbers](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/affinity.rs#L759-L805)
  beside Django's timestamps. We decline text that would need numeric conversion.
* Turso checks [the insertion slot](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L3507-L3525)
  and tests [reinsertion after deletion](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L13094-L13124)
  against duplicate keys. Its cursor needs a pager. Our [tests](../../transactions/test_index_update.py)
  use SQLite to fragment pages and move a key through ties. The [crossing test](../../transactions/test_index_cross.py)
  keeps promoted entries in the root and packs only the two affected leaves.
* Turso's [overwrite_cell](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L6471-L6569)
  distinguishes a replacement that fits the existing cell. Our [UPDATE](../../src/update.rt)
  retains the whole chain for a local integer of the same width and repacks only unspilled rows
  on a width change. [Overflow tests](../../transactions/test_overflow_priority.py) check both sides
  of the final local byte and adapt the [inconsistent chain case](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L13457-L13486).
* Turso's [free_overflow_pages](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L5675-L5757)
  reads the next pointer before returning a page to the pager. On our [locked snapshot](../../src/tree.rt)
  we collect all links before releasing the chain and any empty children together. The
  [upstream test](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L13344-L13454)
  checks the free count and trunk. Our [queue](../../transactions/test_delete_overflow.py)
  separates two links with an existing trunk and checks reuse by SQLite after recovery.
* [drop_cell](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L11265-L11286)
  frees the old bytes and shifts every later pointer left. For [DELETE](../../src/update.rt)
  we remove the same positions from ordered cells and repack the affected pages. For the last
  cell, [fresh headers](../../writer/src/lib.rt) reset the content offset, first freeblock
  and fragment count. Instead of retaining Turso's cursor, repeat its [table and index seeks](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L14970-L15065)
  after reopening each file. The [middle-row test](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L14830-L14848)
  becomes an [indexed queue](../../transactions/test_index_delete.py) with SQLite recovery.
* Turso checks [NoConflict and the matching rowid](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/emitter/update.rs#L2513-L2568)
  before deleting the old index entry. Our [planner](../../src/update.rt) checks the sorted integer
  keys already validated against the table, including promoted entries. It needs no VM or cursor
  and refuses NULL keys. [Tests](../../transactions/test_index_unique.py) adapt
  [unique-2.3 and unique-2.4](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/upstream/unique.test#L99-L109)
  to a two-level queue and check recovery when a valid change splits the root. For the
  [column constraint](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/upstream/unique.test#L32-L78)
  use two integer fields and verify the autoindex after every edit.
* [Interior deletion](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L7484-L7541)
  takes the last logical entry of the left child to replace a key in the parent.
  [RattleSQL](../../src/update.rt) keeps the child link and removes the donor once. When moving
  into a full left child itself, the mirror operation takes the first entry of the right child.
  [Tests](../../transactions/test_index_update.py) check the exact records and links in both directions.
  For [DELETE](../../transactions/test_delete_tree.py) we retain the inclusive table key as in
  [Turso](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L6615-L6620)
  and check both bounds after replacing an index separator. The
  [empty-child regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L15327-L15410)
  becomes a [355-job drain and refill](../../transactions/test_delete_merge.py).
  Our planner releases pages from both trees through one freelist change.
* [balance_non_root](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4230-L4440)
  gathers siblings with the intervening index record, removes its child pointer and accounts for slots
  as the divider moves. The upstream state machine also operates a pager and allocates pages.
  [Our planner](../../src/update.rt) tries pairs first, then takes Turso's three siblings at the
  left edge, right edge or around the target. It uses prefix sums in memory to find two promotions
  with the least combined movement that also leave room in the parent. The existing
  [commit path](../../transactions/src/update.rt) owns the journal. The [page-count regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/btree-interior-divider-page-size.sqltest#L3-L24)
  becomes a [4 KiB integer index](../../transactions/test_index_update.py) with an exact fit and a one-byte miss.
* For table leaves, Turso [balances cell sizes](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4491-L4578)
  and [copies the new left maximum](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4791-L4807).
  Our [planner](../../src/update.rt) packs cells to the left, then balances from the right.
  It takes the next sibling, or the previous one at the right edge. It reserves any new leaf
  with the index pages, then splices the replacement links into the root. Other children and
  the pair's outer bounds stay in place. Turso's pager maintains the parent cursor instead.
  [Tests](../../transactions/test_index_insert.py) cross a varint width boundary and check both
  signed dividers and every index key after SQLite reopens.
* A longer move repeats [divider demotion](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4350-L4453)
  and [promotion](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4477-L4530) across up to five children. We keep
  the old counts and links and check the [final page budgets](../../wire/src/lib.rt).
  [test_chain_parent](../../transactions/test_singleton.py) grows four separators by one byte each.
* [balance_root](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L5585-L5655) pushes the contents of a full root down one level.
  Our [INSERT planner](../../src/update.rt) combines that step with balancing the children.
  It reserves new children and overflow pages from one snapshot. A table root copies a rowid, an index root
  takes a complete key. [Fresh queues](../../writer/test_script.py) and
  [edits to SQLite queues](../../transactions/test_table_root.py) test these boundaries separately.
  [test_index_insert.py](../../transactions/test_index_insert.py) adapts Turso's
  [padded index and integrity checks](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L15204-L15324) to 185 full-width integer pairs,
  then checks each promoted key against a SQLite table scan.
* To split a leaf, Turso [allocates through the pager](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4618-L4639),
  [fixes the right link](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4710-L4734)
  and [attaches the left page to the new divider](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L4819-L4849).
  [Our split](../../src/update.rt) keeps the old leaf on the left and takes the feasible pivot
  nearest the midpoint. The [full-width test](../../transactions/test_split_chain.py) overfills Turso's
  [three-child window](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L3860-L3890) by one slot.
* Turso [pops empty trunks](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/pager.rs#L6168-L6196)
  and [takes the first leaf](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/pager.rs#L6199-L6258)
  by shifting later pointers left. We apply those changes to the locked image. SQLite can choose
  a different leaf by proximity. The [stale payload regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L15500-L15531)
  fills an old page with 0xAB. [Our test](../../transactions/test_index_reuse.py) reuses it as an
  index leaf and checks that undo restores even the unused bytes.
* Turso's [fill_cell_payload](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L10995-L11166)
  links overflow pages through the pager. Our [encoder](../../writer/src/lib.rt) writes a private
  chain numbered from one. The [planner](../../src/update.rt) remaps those links to reserved pages
  after balancing both trees. The [stale suffix test](../../transactions/test_insert_overflow.py)
  checks the unused tail of the last recycled page and restores it on rollback.
* For an empty child we port the [shallower root](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L5002-L5104)
  and [free_page](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/pager.rs#L5894-L5941)
  to [one indexed move](../../src/update.rt). We combine just two children, clear each freed page and reserve
  six trunk slots for older SQLite. [test_singleton.py](../../transactions/test_singleton.py) adapts
  [test_delete_balancing](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L15326-L15396)
  by moving the last key instead of deleting its row.
* Before taking or returning a page we follow Turso's [integrity walk](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L8737-L8875)
  and [overflow accounting](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L8952-L9069)
  on the snapshot. We check ownership and exact chain length without decoding unrelated records.
  [The chain regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L13457-L13488)
  also covers a spilled [index separator](../../transactions/test_index_ownership.py) here.
* [Subquery planning](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/subquery.rs#L237-L262)
  separates [independent sets](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/subquery.rs#L427-L461)
  from [correlated lookups](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/subquery.rs#L644-L715).
  Our [join](../../src/join.rt) materializes one integer set before collecting witnesses for EXISTS.
  [test_join.py](../../tests/test_join.py) extends the [correlation case](in-correlated-subquery.sql)
  with Wagtail's workflow join, duplicate IDs and NULL. The planner has no general subquery VM.
* [Turso's coverage check](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L9214-L9254)
  counts every gap between disjoint spans. [check_space](../../src/tree.rt) uses a bitmap for the same total.
  In test_adjacent_fragments, SQLite leaves two adjacent two-byte gaps in both the table and the index.
* [Leaf defragmentation](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L10457-L10635)
  moves cells in place via PageContent. [The update test](../../transactions/test_update.py) adapts
  [the three-cell case](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L14032-L14069)
  by deleting the middle row in SQLite and growing the first into the hole. RattleSQL checks the original
  spans and packs into a new page in key order using the writer's existing varint encoder.
* [Comparison::key_use](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/comparison.rs#L135-L150)
  marks an IS probe as null-matching when the other side can be NULL. The [join](../../src/join.rt)
  carries this bit into a sorted lookup. Compare the upstream test at lines 441–451 with
  [test_null_matching](../../tests/test_join.py), including a rowid padded by an earlier join.
* [is_equality_operator](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/constraints.rs#L2299-L2313)
  treats IS as a single seek key, including NULL. [fixed_key](../../src/filter.rt) keeps the NULL
  test distinct from equality with a NULL parameter. Compare the [payload reads](../../docs/indexes.md#missing-keys).
* [translate_binary_expr](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/translator.rs#L669-L683)
  recognizes Boolean keywords before equality. The [projection](../../src/function.rt) applies the
  filter test directly to a borrowed cell. Compare a bound integer 1 with TRUE in test_identity_flags.
* [IS and DISTINCT FROM](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/parser/src/parser.rs#L2468-L2496)
  invert the operator for DISTINCT FROM. [is_negated](../../src/sql.rt) uses that rule directly on tokens
  without constructing Turso's expression tree. Compare all four forms and both Boolean keywords
  in [test_identity](../../tests/test_predicates.py). For numeric HAVING, [test_having_identity](../../tests/test_group.py)
  extends Turso's [constant tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L815-L825)
  to missing aggregate results and exact integer comparisons above 2⁵³.
* [nocase_cmp and rtrim_cmp](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/collate.rs#L293-L310)
  run unchanged in [sort.rt](../../src/sort.rt) on TEXT sort and window keys. NOCASE stops at a shared
  zero byte and breaks the tie by byte length. RTRIM strips only ASCII spaces.
  See lag-lead-nocase-collation-order at line 646 of lag_lead.sqltest and test_window_collation.
* [expr_collation_if_any](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/collate.rs#L1553-L1590)
  looks up the declared collation of a column unless a COLLATE expression overrides it.
  [RattleSQL](../../src/sql.rt) carries the three built-in modes on projected columns and resolves
  window keys without Turso’s expression tree. See first_last_value.sqltest line 269.
  Ordinary ordering follows [the same rules](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/order_by.rs#L199-L212)
  after resolving aliases and output positions. See test_order_collations in tests/test_sql.py.
* [exec_math_binary](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L1198-L1238)
  converts both arguments to binary64 before calling libm fmod. [RattleSQL](../../src/scalar.rt)
  uses Rattle's floating-point remainder after the same numeric conversion. It handles a zero
  divisor as SQL NULL and rejects text and BLOB inputs. See math.sqltest lines 279 and 297.
  The numeric filters use the same arithmetic as projections. Check the constant operands in
  where.sqltest lines 753–781 and the corresponding column cases in test_numeric_predicates.
* [sort-elim-all-eq-order-non-index](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/snapshot_tests/sorting/sorting.sqltest#L207-L213)
  still sorts by title after equality fixes every index column. The single-column version in
  [test_sort_after_equality_lookup](../../tests/test_index.py) checks this with a paged result.
  [RattleSQL](../../src/sql.rt) feeds the matching rows to the sorter in rowid order.
* [order_by_deduplicate_result_columns](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/order_by.rs#L662)
  reuses the sorter entry when a result repeats an ordering expression. [RattleSQL](../../src/sql.rt)
  compares the physical input, operation and typed operands in place of Turso's AST.
  See orderby.sqltest line 289 and test_sort_calculated_keys for repeated columns and calls.
  For subtraction and division, test_numeric_sort_keys also checks the position of the constant.
  [sorter_insert](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/order_by.rs#L444)
  discards rows past LIMIT plus OFFSET by checking the last entry in a temporary index.
  [Our heap](../../src/sort.rt) keeps that entry at the root and breaks ties by scan rowid.
  Compare orderby.sqltest lines 186–239 with test_top_k_ties.
* [is_json5_id_char](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L4832-L4837)
  supplies the ASCII identifier rule for json(). [RattleSQL](../../src/json.rt) checks reserved
  names against SQLite and emits quoted text directly. See the [object cases](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/json/default.sqltest#L4-L31)
  and the json_quote case at line 2473 for the JSON subtype.
* [Whitespace and comments](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L4846-L4915)
  and [hexadecimal integers](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L1625-L1668)
  inform the token reader in json.rt. It normalizes strings and numbers while reading text,
  without a JSONB buffer. Compare json.sqltest lines 32–102 and 3734–3753. Test all four
  line terminators, escapes and unsigned overflow in test_normalize_tokens.
* [Container formatting](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L1261-L1351)
  inserts indentation only for populated containers. RattleSQL uses its token stack and a
  shared byte allowance. Compare the 18 json_pretty reads in json.sqltest lines 115–278
  and the [empty container regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L6795-L6807).
* [jsonb](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/mod.rs#L74-L90)
  caches the parsed document and returns binary data. For a direct text consumer we reuse
  the [conversion tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/json/default.sqltest#L2480-L2615)
  and write the final string in one pass. A standalone binary result is unsupported.
* [json_remove](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/ops.rs#L51-L84)
  applies [paths](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/path.rs#L170-L196)
  in sequence. Turso edits a [JSONB buffer](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L3361-L3385)
  with its own cache and value types. [RattleSQL](../../src/json.rt) keeps the same order on
  strict text and tracks the span of each selected member. The second sample includes
  the removal cases in json.sqltest lines 1960–2002.
* [json_edit](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/ops.rs#L86-L125)
  shares a path loop across three modes. RattleSQL uses those modes with text offsets, recording
  the deepest unmatched child while validating a document. See json.sqltest lines 2258–2349,
  2385–2427 and 2618–2773 for inserts, replacement and missing containers.
* [merge_patch_at](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L3434-L3500)
  applies one member at a time and replaces non-object values as a unit. RattleSQL follows
  the same rules for strict text. It uses an explicit stack of object IDs and indexes live
  occurrences of each label instead of splicing a JSONB buffer. See json.sqltest lines 1672–1953.
* [JsonEachCursor](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/vtab.rs#L208)
  uses Turso's virtual table interface. Its [atom conversion](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/vtab.rs#L756-L789)
  returns NULL for containers. [RattleSQL](../../src/json.rt) reuses the scalar extraction rules
  and feeds bounded rows to the [derived query planner](../../src/derived.rt).
  [Tree traversal](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/vtab.rs#L513-L608)
  saves the parent cursor before descending. Our text reader fills each container on the way back up.
  Compare json.sqltest lines 3045–3297 and 3359–3682.
  [Header boundary tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/json/jsonb.rs#L5241-L5265)
  supply the array sizes for test_node_offsets. We count header bytes without constructing JSONB.
  SQLite checks absolute IDs, including object labels and ancestors outside the selected subtree.
* [split_window_layer](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L298)
  keeps GROUP BY and HAVING inside the window input. Its
  [expression rewrite](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L415)
  lifts aggregate arguments into that input. [RattleSQL](../../src/sql.rt) assigns slots to
  those values and reuses the group buffer. The two grouped navigation cases in the
  [comparison](../../docs/dialect.md#window-navigation) exercise LAG, FIRST_VALUE and LAST_VALUE.
* [Window arguments](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L555-L589)
  move into the source query separately from FILTER. In RattleSQL each predicate
  gets a private cell per input row. A moving frame reads that same 1, 0 or NULL
  on entry and departure. The [BETWEEN example](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/window/default.sqltest#L764)
  runs in `make dialect-extra`.
* [emit_lag_lead_lookup](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L3763)
  guides [offset lookup](../../src/sort.rt). The Rattle reader uses sorted row positions in place
  of Turso's VM registers and ephemeral cursor. It bounds offsets before signed arithmetic.
  It evaluates the offset on the current row, then borrows the destination value or the current
  row's fallback. Only the chosen expression needs a result buffer.
  [split_window_layer](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L182)
  nests calls in declaration order. RattleSQL runs the inner pass first and joins the operands
  by original row position. See lag-lead-arithmetic at line 460 of lag_lead.sqltest.
  [Frame lookup](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L3908)
  uses the current row's NTH_VALUE position. We check it against the frame width before adding the start.
  Turso reads the value from a subquery column. RattleSQL evaluates a single operation on the selected
  row. See first-value-expression-argument and nth-value-expression-argument, each at line 102 in its file.
  [emit_filter_skip](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L3347)
  guards arrivals and departures in Turso's VM. RattleSQL evaluates each predicate once per sorted
  row and reuses the result for both. The pinned rows-filter cases check a skipped 20 leaving a
  two-row sum and count.
  [emit_function_inverse](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L3638)
  guides moving counts, sums and averages. Two indexes in the sorted rows track arrivals and
  departures. [The accumulator](../../src/group.rt) subtracts integers with a range check
  and keeps compensated floating-point state after the first REAL departs. The
  [ROWS cases](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/window/rows_frame.sqltest)
  inspired the trailing, empty and cross-partition checks in [test_window.py](../../tests/test_window.py).
  [The ROWS sample](../../docs/dialect.md#rows-frames) also runs the pinned statements unchanged.
  [is_constant_frame_offset](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L1105-L1226)
  rules out function calls even in unused branches. RattleSQL restricts frame expressions to arithmetic,
  literals and bindings. It checks widths at prepare time, so three empty-input examples remain unsupported.
  Turso’s [moving MIN/MAX index](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L736)
  orders values by insertion sequence on ties. [Its lookup](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/window.rs#L2404)
  picks the last matching entry. RattleSQL uses a deque of positions in the sorted partition.
  A newer equal value outlives an older one, so the older position can be discarded immediately.
  [The comparison](../../docs/dialect.md#window-navigation) fetches the pinned
  [window tests](https://github.com/tursodatabase/turso/tree/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/window)
  for lag_lead, first_last_value and nth_value. Only the SQL and setup are inputs. SQLite supplies results.
* Turso shares the [array and object steps](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L8145-L8255)
  and chooses text or binary at [finalization](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L8624-L8650).
  [RattleSQL](../../src/sql.rt) reuses its text encoder for the immediate JSON consumer.
  [Tests](../../tests/test_group.py) cover both [empty aggregates](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/agg-functions/default.sqltest#L271-L282)
  and nonempty ordered lists. Raw JSONB output is unsupported.
* The [date and time parser](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/functions/datetime.rs#L225-L454)
  supplies the field order and bounds for [time.rt](../../src/time.rt). The upstream clock
  and modifier machinery depends on the VM. The reader handles one deterministic argument,
  including [time cases](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/scalar-functions-datetime.sqltest#L441-L540)
  compared against SQLite in `tests/test_functions.py`.
* [Grouping with COLLATE](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/memory.sqltest)
  supplies the three-row setup and `group-by-key-collate-limit` query in
  `test_explicit_group_collations`. SQLite runs the setup on a disposable file and supplies the expected result.
* [Concatenation](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L1338-L1402)
  and [grouped expressions](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/default.sqltest#L358-L368)
  inform NULL propagation and hidden labels in HAVING and ORDER BY. Compare SQLite text spelling
  independently in `tests/test_group.py`.
* [Integer formatting](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/functions/printf.rs#L31-L174)
  uses Turso's flag order and integer conversion rules. Its formatter depends on VM registers
  and numeric types. [RattleSQL](../../src/function.rt) compiles a single conversion, reuses CAST
  and checks the width and output budget before padding. [Tests](../../tests/test_functions.py)
  include both spellings in [agg-functions](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/agg-functions/default.sqltest#L373-L386).
* When the source is already in group order, Turso [skips the sorter](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/group_by.rs#L145-L163)
  and [compares adjacent keys](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/group_by.rs#L738-L770).
  [OrderedCounts](../../src/group.rt) applies that algorithm directly to index entries. It checks
  rowid order within a run. See the [grouped count](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/default.sqltest#L170-L180)
  and `test_ordered_counts` for LIMIT and typed keys.
  Turso [skips each aggregate step](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/group_by.rs#L836-L875)
  on false or NULL. Our index reader applies the same rule per FILTER without VM registers.
  `test_ordered_filters` checks independent counts and the winning row for filtered extrema.
  `test_hidden_filters` applies separate predicates to the [HAVING and ordering terms](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/default.sqltest#L236-L243)
  even when no aggregate appears in the result.
  Turso's [aggregate arguments](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/aggregation.rs#L435-L453)
  come from a register or an expression. RattleSQL binds a comparison to a computed slot for a
  table scan and evaluates it against the two index fields for ordered groups. Compare both paths
  with SQLite in `test_comparison_aggregates`, including false, NULL and filtered inputs.
  Turso [checks for duplicates](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/aggregation.rs#L355-L366)
  per aggregate using VM instructions. For comparisons, `first_flag` needs just two bits per
  aggregate after FILTER. `test_distinct_comparisons` extends the [DISTINCT aggregate case](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/agg-functions/default.sqltest#L285-L290)
  to NULL and separate filters on the same comparison.
  For `count(DISTINCT key)` on an ordered index, `new_run` uses the adjacent-key
  comparison above. Each filtered count in `Summary::Ordered` remembers whether
  it has already seen a qualifying entry. See `test_ordered_distinct_summary`.
  `test_distinct_group_key` extends Turso’s [grouped count](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/distinct.sqltest#L62-L69)
  with repeated index entries and NULL keys. `OrderedCounts` only needs to remember
  whether a given filter has already counted that group’s key.
  In `test_mixed_index_summary`, the same pass also checks the DISTINCT aggregate
  case on comparisons. The key count resets its marker on each new key. The
  comparison keeps its two bits until the end of the scan.
* [distinct_is_redundant](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/mod.rs#L1295-L1365)
  checks for a single source and a unique argument. Turso works on its planner expressions.
  In [bind_select](../../src/sql.rt) we check the resolved rowid slot per count, so a second
  DISTINCT on the index key still removes duplicates. `test_distinct_rowid_scope` adapts
  [the repeating join](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/distinct.sqltest#L343-L351)
  to compare the two counts and adds a NULL and a derived column named id.
* [emit_ungrouped_aggregation](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/aggregation.rs#L37-L70)
  finalizes accumulators before evaluating result expressions. [RattleSQL](../../src/group.rt)
  uses the same order for streaming scalar summaries. It keeps one running state per numeric
  aggregate in place of VM registers. Check [SUM and AVG](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/agg-functions/default.sqltest#L4-L36)
  and `test_streaming_summary` for typed results and empty inputs.
* [step_min_max](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L9906-L9940)
  replaces the accumulator on the first input or a better value. [Measure::add_rowid](../../src/group.rt)
  specializes this to signed integers without the VM value and collation machinery.
  [test_summary_rowid_bounds](../../tests/test_group.py) puts the
  [5, 3, 10 sequence](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L21297-L21333)
  on three different index keys and checks the result against SQLite.
  Extend Turso’s [HAVING alias](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/default.sqltest#L259-L267)
  case to filtered rowid bounds in `test_having_rowid_bounds`. As in
  [ungrouped aggregation](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/aggregation.rs#L86-L107),
  a false or unknown HAVING condition skips the result. `test_having_null` checks explicit NULL tests
  on the final value, including the [postfix syntax](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L32-L37).
  Turso [evaluates BETWEEN](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/condition.rs#L612-L621)
  before deciding whether to jump. RattleSQL reuses `range_test` on the finished numeric aggregate.
  For BINARY text, `test_text_ranges` extends this to nullable endpoints in WHERE, FILTER and HAVING.
  `Test::TextSpan` compares the borrowed key twice and combines the results with the same
  [AND truth table](../../src/filter.rt) as a pair of conditions before applying NOT.
  Turso's [projection](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/translator.rs#L203-L205)
  uses the same BETWEEN translator. RattleSQL binds the endpoints after FROM, then reuses `range_truth`.
  [test_text_range_flags](../../tests/test_functions.py) moves the interval in Turso's
  [price and name test](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L480-L486)
  to the product names and checks all three outcomes.
  `test_having_ranges` extends [two HAVING conditions](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/default.sqltest#L236-L243)
  with inclusive ranges, negation and missing endpoints. `test_having_pairs` compares the two aggregates
  directly. [Having::Compare](../../src/group.rt) reuses the numeric comparison and NULL rules in
  [ColumnOp](../../src/filter.rt) after both aggregates finish.
  Turso's [OR translation](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/condition.rs#L416-L440)
  lets the right side succeed after a NULL left side. Its [NOT translation](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/condition.rs#L453-L475)
  swaps jump targets while preserving NULL. [HavingStep](../../src/group.rt) uses forward branches and
  swaps AND and OR under NOT. [test_having_parentheses](../../tests/test_group.py) adapts the
  [nested parentheses regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L519-L535)
  to grouped rowids. [test_having_truth_tables](../../bindings/test_parameters.py) compares the five
  binary groupings of four tests and default precedence, with and without NOT, against SQLite.
  Turso's [IsTrue](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L16360-L16392)
  distinguishes a Boolean test from equality to one. Its [exec_boolean_not](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L1331-L1336)
  propagates NULL. RattleSQL reuses the numeric WHERE test on completed aggregates.
  [test_having_numeric_truth](../../bindings/test_parameters.py) compares filtered counts and minima
  against SQLite with and without an index, including NULL and empty inputs.
  Turso [collects group expressions used by HAVING](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/group_by.rs#L420-L447)
  before [filtering the completed group](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/group_by.rs#L1141-L1169).
  RattleSQL reuses the grouped column's slot or adds a hidden key. [test_having_group_keys](../../tests/test_group.py)
  extends the [alias fixture](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/default.sqltest#L259-L267)
  to integer keys on both sides of comparisons with aggregates.
  `test_having_text_keys` adapts the same fixture to nullable text aliases. For BINARY text,
  `text_key_test` takes the comparison domain from the grouped column and checks each list item
  before reading any groups.
  Turso's [IN translation](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/expr/condition.rs#L45-L95)
  emits bytecode. RattleSQL applies `list_truth` directly to the aggregate. `test_having_lists` extends
  the [empty lists](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L308-L316)
  to nullable results and repeated values.
* [BareColumnRowCheck](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/aggregation.rs#L290-L326)
  describes which row supplies plain output columns in an aggregate. The [group buffer](../../src/group.rt)
  keeps one row index, including when a filtered MIN or MAX has no winner. On a numeric tie,
  `test_hidden_extremum_key` checks the storage class against SQLite when HAVING and ORDER BY
  contribute different extrema.
  [Tests](../../tests/test_group.py) extend the [three queries](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/agg-functions/default.sqltest#L213-L229)
  with ties, skipped rows, NULLs and empty input.
* [classify_numeric_arg](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L9373-L9409)
  guides [text and BLOB sums](../../src/scalar.rt). The local parser shares the decimal scanner
  with constant expressions. It bounds decimal precision and rejects ambiguous zero bytes.
  The three text aggregates in [the suite](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/agg-functions/default.sqltest#L11-L57)
  run in `make dialect`.
* [kbn_correction](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L7683-L7689)
  appears verbatim in [group.rt](../../src/group.rt). It recovers the part lost when adding two
  binary64 numbers. The local accumulator adapts the adjacent integer splitting routines for
  SQLite cells, keeps integer overflow checks and rejects non-finite results. [Tests](../../tests/test_group.py)
  cover cancellation, both signed integer extremes and compact REAL storage.
* [exec_quote](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L418-L450)
  and [exec_hex](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L719-L729)
  guide [encoding](../../src/function.rt). RattleSQL reuses the
  [digit table](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L1831-L1845)
  with safe character pushes and checks the output budget first. The VM's number formatters and
  byte search dependencies stay upstream. The [tests](../../tests/test_functions.py) compare a
  restricted range of REALs and distinguish embedded zeros in TEXT from those in BLOBs.
* [exec_round](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L928-L949)
  supplies the binary64 range check and rounding expression in [function.rt](../../src/function.rt).
  The reader implements the default precision only. It dispatches on numeric cells and NULL locally,
  rejects text and BLOB input and returns its own REAL value. [Tests](../../tests/test_group.py)
  cover both signs, ties and the edge of the range.
* [IsNull](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L15362-L15376)
  and [NotNull](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L976-L1001)
  branch on the value in a VM register. Our [column tests](../../src/function.rt) inspect a decoded cell
  and return an integer. Compare scalar keys and atoms in json.sqltest lines 3120–3136.
* [ComparisonOp](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L124-L151)
  supplies the six operator variants in [filter.rt](../../src/filter.rt). Only the enum body is
  copied. The local comparator handles NULL first and uses the same BINARY order as sorting.
* The [AND and OR truth tables](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L1404-L1425)
  guide [filter evaluation](../../src/filter.rt). RattleSQL keeps unknown as `None` on a local
  stack of `Option<bool>` values so NOT preserves it until the final WHERE decision.
* [wildcard_ascii](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L2154-L2200)
  supplies the last-wildcard restart strategy for [LIKE and GLOB](../../src/filter.rt).
  Our adaptation advances by UTF-8 characters, handles zero bytes and limits retries.
  [Escapes](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L2236-L2256)
  take priority over wildcards, even when the escape itself is `%` or `_`. We use one bounded
  UTF-8 matcher for both ASCII and Unicode. The [SQLite comparison](../../tests/test_sql.py) adapts
  [Turso's pattern matrix](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L3802-L3825)
  to 156 texts, 85 patterns and four escapes. Also see [escaped percent](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/like.sqltest#L138-L166).
  [GLOB sets](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/value.rs#L2298-L2357)
  use the same range and negation rules with an explicit byte cursor and work counter.
  [Two GLOB tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/glob/default.sqltest#L21-L35) and
  [four LIKE tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/like.sqltest#L21-L51)
  run on a small local products table with SQLite as the oracle.
* [try_read_integer](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/sqlite3_ondisk.rs#L1298-L1318)
  is included verbatim in [record.rt](../../src/record.rt). Rattle's Rust dialect
  accepts the function directly. Our wrapper dispatches on the serial type and
  uses the resulting signed integer. The surrounding error handling is local.
* [write_varint and write_varint_to_vec](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/sqlite3_ondisk.rs#L1455-L1508)
  are included verbatim in [the isolated writer](../../writer/src/encode.rt). Its wrapper
  checks the value and encoded length at runtime with the Rattle decoder.
* The [integer bounds](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/types.rs#L3506-L3515)
  and [integer match arms](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/types.rs#L3683-L3690)
  appear in [integer.rt](../../writer/src/integer.rt) with local constructors that return
  the tags directly. Only indentation changed in the arms. We omit the surrounding
  ValueRef dispatch and write the low bytes of the big-endian integer locally.
* The two byte-order branches in [checksum_wal](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/sqlite3_ondisk.rs#L2344-L2368)
  appear verbatim in [receipt.rt](../../transactions/src/receipt.rt). The local wrapper omits
  the unused header parameter. Callers supply complete eight-byte words. Receipts on Linux x86-64
  start at zero and pack the two sums into a single integer. [WAL replay](../../docs/wal.md)
  chains the checksum through the header, the first eight bytes of each frame and its page data.
  Tests cover both byte orders. SQLite rollback journals have a separate checksum.
* [payload_overflows](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/sqlite3_ondisk.rs#L2307-L2324)
  keeps the upstream Rust signature and function body in [wire/src/turso.rt](../../wire/src/turso.rt).
  The Rattle annotations specify totality and the exact size, replacing the inline hint.
  Turso includes the four-byte link in a spilling cell. The [checked callers](../../wire/src/lib.rt)
  subtract it and choose distinct thresholds for table leaves and both kinds of index page.
* [is_identifier_start](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/parser/src/lexer.rs#L181-L183)
  is copied in [token.rt](../../src/token.rt). Our tokenizer implements the quote and escape handling
  locally so it can serve both SQL and stored schemas without Turso's macro and AST dependencies.
* [Combining queries](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/union_all.sqltest)
  supplies four SELECTs. [Aggregate pagination](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/compound-select-aggregate-arm-limit.sqltest)
  adds eight. Turso's [simple count](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/select.rs#L2729-L2770)
  counts a B-tree and caches the result. RattleSQL also shares the count across literal labels and
  repeated counts. See test_labelled_counts for pagination and empty input.
  [Compound sorting](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/compound-select-orderby.sqltest)
  supplies 17 more UNION ALL reads and two errors, 23 reads and two errors for UNION, INTERSECT and EXCEPT,
  two mixed statements, eight qualified names, a repeated function, a UNION in FROM and
  two ten-input queries. The sum in union-all-order-by-arithmetic-expression uses both input fields.
  [Resolving the sort key](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/select.rs#L2422-L2466)
  tries each SELECT in order. RattleSQL matches the operation and its source columns in order before
  sorting the projected cells. The [comparison](../../tools/turso_compare.py) runs all 67 cases in the
  CLI, Python and Node. As in [prepare_compound_arms](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/compound_select.rs#L367-L407),
  the final duplicate-removing operator determines which inputs must feed the set.
  The [temporary index](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/compound_select.rs#L405-L489)
  uses the entire result row as its key. [Our index](../../src/sort.rt) stores positions in sorted blocks
  and tracks which SELECT last supplied each key.
  [The tests](../../tests/test_sql.py) compare typed results with SQLite.
  The ordered path uses the [sort keys](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/compound_select.rs#L945-L975)
  and preserves input order for ties. The Rattle heap retains only the prefix needed for a small page.
  The provenance check ignores whitespace and final semicolons. RattleSQL shares a pair of counters
  across row callbacks. Turso uses [VM registers](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/compound_select.rs).
* [EXISTS](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/subquery.rs#L427-L461)
  observes the presence of a row. [Turso's LIMIT 0 tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/unnest-exists.sqltest#L782-L805)
  explain the boundary in [test_django_exists_rejections](../../tests/test_join.py). RattleSQL keeps
  LIMIT 0 unsupported and treats LIMIT 1 as redundant for each outer key in a shared scan.
* [finish_in_subquery_plan](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/subquery.rs#L644-L715)
  picks the comparison collation before building a temporary index. For two text columns,
  [RattleSQL](../../src/join.rt) sorts the filtered values once with the left column's collation.
  The [tests](../../tests/test_join.py) adapt in-nocase-subquery and in-subquery-collation-mismatch-falls-back.
* [in-correlated-subquery.sql](in-correlated-subquery.sql) is the unmodified correlated setup from
  [in-index-seek.sqltest](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/in-index-seek.sqltest#L754-L780).
  [The test](../../tests/test_join.py) runs its original SELECT and adds NULLs and empty groups.
  RattleSQL sorts (parent, member) pairs once instead of translating Turso's VM instructions.
* [Rowid bounds](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/constraints.rs#L2702-L2732)
  distinguish a point from a range. RattleSQL [collects rowids](../../src/join.rt) from the left
  input and shifts each key with checked arithmetic. See the
  [neighbor joins](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/join.sqltest#L208-L229)
  and test_offset_probes for the 64-key boundary.
* Turso [splits AND terms](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/planner.rs#L1252-L1296)
  on an expression tree. RattleSQL [walks postfix instructions](../../src/filter.rt) backwards
  to find the same required conditions without building a tree. The
  [price and name filter](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L480-L486)
  pairs a required range with an OR. [Our search](../../docs/cli.md#one-track-or-207) puts the two
  alternatives on opposite sides of a join.
* Turso's [range constraints](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/constraints.rs#L1430-L1476)
  retain separate start and stop operators. [RattleSQL](../../src/filter.rt) pairs required text comparisons
  in the bound filter program without importing the optimizer's expression tree and affinity analysis.
  [test_required_text_bounds](../../tests/test_index.py) adapts
  [where-multiple-and](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L227-L234)
  to check that an intervening condition survives.
* Turso's [outer join constraints](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/constraints.rs#L905-L924)
  and [access methods](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/access_method.rs#L2095-L2105)
  explain why a right input needs a complete scan and WHERE must see missing rows.
  RattleSQL records positions in [buffered inputs](../../src/join.rt). The
  [WHERE regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L858-L886)
  motivates tests of chained joins, including a missing prefix. In a conjunction,
  [local_test](../../src/join.rt) can select one equality per input that cannot gain a NULL row.
  [Join tests](../../tests/test_join.py) check both the scan counts and the complete WHERE result.
* Turso's [constraint selection](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/constraints.rs#L1219-L1227)
  considers equalities first. RattleSQL uses one required equality, checks the rest of the AND
  chain on table rows and counts fetched records separately from matches. The full cost model
  depends on Turso's schema, expression and join planner. [Tests](../../tests/test_index.py)
  reuse the duplicate-key setup below to distinguish a rejected row from a stale index.
* [indexed-by-multiple-rows.sql](indexed-by-multiple-rows.sql) takes the duplicate-key setup from
  [indexed_by.sqltest](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/indexed_by.sqltest).
  [Our regression](../../tests/test_index.py) runs the original `SELECT *` and a covering projection.
  Turso [defers the table seek](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/vdbe/execute.rs#L6859-L6893)
  through its VM. Our reader follows ordered rowids directly from the index traversal.
* [Index selection](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/access_method.rs#L412-L466)
  checks coverage and both directions. [Our planner](../../src/sql.rt) skips the cost model for
  [indexed-by-no-where](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/indexed_by.sqltest#L16-L27).
  [test_ordered_queue](../../tests/test_index.py) adds an explicit order and projects only
  the indexed column and the rowid alias so no table fetch is needed. The
  [rowid regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/indexed_by.sqltest#L193-L206)
  puts the smaller key second in the table. [test_text_range_shadowed_rowid](../../tests/test_index.py)
  uses that order with text keys and a column named rowid. RattleSQL binds the signed ID directly
  to the second index field for filters. The correlated projection remains outside this test.
  Turso [distinguishes rowids](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/translate/optimizer/constraints.rs#L250-L264)
  from ordinary IN seek keys. Here the text interval supplies the order and the rowid list filters
  the hits. [test_text_range_rowids](../../tests/test_index.py) also adapts the
  [nested OR regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L519-L540).
* The [index cursor](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L3133-L3190)
  compares a key prefix at a seek boundary. [RattleSQL](../../src/index.rt) locates both ends
  of a text interval and retains matching overflow records until emission. For a matching
  [interior key](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L2532-L2537),
  LT stops before the first equal entry and LE continues through the last one.
  [Tests](../../tests/test_index.py) adapt the [overflow key regression](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/index-cursor-record-after-overflow-update.sqltest#L13-L37)
  to a closed snapshot with repeated endpoints on 512-byte pages.
* The three overflow SQL files contain setup statements from Turso's
  [overflow-column-read.sqltest](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/overflow-column-read.sqltest).
  [Our tests](../../tests/test_turso.py) compare all columns of every row with
  SQLite on a closed file. Turso's queries use additional SQL features and are
  outside this comparison.

Run `python3 tools/turso.py` to compare these excerpts and the license with the
pinned GitHub sources. This optional check downloads text only. The build and
regression tests use the local files and require no Turso installation.

## Parser experiment

The pinned [parser crate](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/parser/Cargo.toml)
depends on memchr, turso_ast and turso_macros. Its lexer uses a procedural
macro to generate case-insensitive keyword matches. Rattle's Rust dialect
cannot run Cargo procedural macros. The [AST crate](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/ast/Cargo.toml)
also brings CompactString, derive macros and diagnostic dependencies.

Two smaller imports worked in the engine.

* [The identifier continuation table](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/parser/src/lexer.rs#L185-L205)
  and its accessor are unchanged in [token.rt](../../src/token.rt).
  The fast compiler accepted the constant loop. The checker needed
  `const_eval = True` on the engine target for the 256-entry initializer.
* The [Indexed enum](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/ast/lib.rs#L2508-L2516)
  represents INDEXED BY, NOT INDEXED or, inside Option, no hint.
  [sql.rt](../../src/sql.rt) reuses the enum body. It omits derives and
  uses the tokenizer's decoded String for Name. Turso's full Name retains
  quoting metadata and a compact string.

Use `python3 tools/turso.py` to compare the excerpts, `make verify` to
check the engine and `make indexes` to compare hint behavior. These imports
cover only the identified pieces. The grammar remains local. Before
importing larger statement types, isolate the macro expansion and pin
tests for token classification, source spans and quoting semantics.
