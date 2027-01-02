# What to keep working

Regression notes for behavior that already ships or runs on main. Search this page for the function,
query or test you are changing. There is no need to read it from the top. [PLAN.md](../PLAN.md) has the
work ahead. When you finish something, add its check here in the section it belongs to, in one or two lines.

Run `make features` for the [24 README reads](features.md) and `make test matrix dialect` for the wider suite.
For new matches on the [358 reads](dialect.md), run `make dialect-record` and review the named changes.
Test new syntax beyond those cases with small fixtures. Retain the [91 corpus checks](corpus.md).

## Storage contracts

- `make queue-cycle` alternates 934 native and five SQLite edits on [one named queue](transactions.md#one-queue-two-writers).
  Check six free pages at empty and none after refill. Keep the separate overflow control. Manual Reader runs both.

- [v0.3.0](release.md#checks-for-v030) ships the writer separately. Run `make update-preview` and
  `PYTHONPATH=examples python3 tools/check_release.py --update` against all three staged archives.
  Keep the [35 resize faults and 28 interrupted queue faults](transactions.md#failed-system-calls).
- [Moving a priority](transactions.md#moving-an-indexed-key) covers 48 stops at ties and 26 between leaves.
  Run `make crash-test crash-verify cursor-demo bindings-test update-preview` for both scans and stale writers.
- [A full leaf](transactions.md#when-a-leaf-is-full) covers 171 stops, including a six-page commit.
  Run `make mutation` for the parent budget and test_redistribute for a one-byte miss in either direction.
- [Index growth](transactions.md#when-the-index-grows) covers 236 commit and 88 rollback stops.
  Check test_root_budget at the last byte, test_last_page at 64 MiB and test_split_replay for undo after sync.
  `make mutation` must reject an extra page in index_append.limit. In test_fourth_separator both writers
  use the new leaf on the same inode. Compare both engines and both scans after every commit.
- [Three leaves](transactions.md#three-leaves) covers 154 commit and 24 rollback stops.
  Test the left, middle and right windows and a donor outside the window. Require index_triple.parent
  to reject a missing slot. Run `make update-preview` for the 1,699 and 1,700 job comparison.
- [Freelist reuse](transactions.md#reusing-a-free-page) covers 62 commit and 46 rollback stops.
  Test four consecutive splits. Require freelist_end.bounded to reject a 1,023rd pointer in `make mutation`.
- [Merges](transactions.md#when-a-page-comes-back) and [rotations](transactions.md#rotating-five-leaves)
  cover 322 commit and 238 rollback stops. Keep site/reuse.json and 17 acknowledgements in sync.
  Run test_chain_parent for the last byte of the root and `make mutation` for index_rotation.child.
- [Indexed INSERT](transactions.md#adding-job-186) covers 114 commit and 80 rollback stops.
  Check site/root.json with test_insert_replay, both ends of the size limit and `make update-preview`.
- [Two table leaves](transactions.md#when-the-table-leaf-is-full) add 130 commit and 96 undo stops.
  Check the copied divider, all 17 Python stops and the next SQLite insert. Keep the file at 28 KiB.
- A [third table leaf](transactions.md#when-the-table-leaf-is-full) adds 92 commit and 68 undo stops.
  Growing both trees adds 138 and 104. Check test_nine_writes through all 18 Python stops.
- [Job 532](transactions.md#when-the-table-leaf-is-full) adds 66 commit and 50 undo stops.
  Check test_fill_four_table_leaves and test_split_between_untouched_leaves for both stale bounds.
- [Grow both roots](transactions.md#from-empty-to-372-jobs) through 308 commit and 214 undo stops.
  Run test_grow_from_empty, test_partial_root_split and test_sql_queue with the fresh and SQLite schemas.
- [Delete a promoted priority](transactions.md#draining-a-multi-page-queue) through 50 commit and 34 undo stops.
  Emptying children adds 234 and 170. Test both orders, the fourth released page and same-file refill.
- [Resize a priority](transactions.md#changing-the-size-of-a-priority) through 114 commit and 80 undo stops.
  Test 4,088 bytes and one byte more. Keep the local end of a spilled row in test_overflow_priority (26 and 18 stops).
- [Finish a long job](transactions.md#finishing-a-long-job) at 30 commit and 22 undo stops.
  Keep test_full_journal at 64 MiB and test_delete_across_trunks at 1,018 free pages.
- [One job per priority](transactions.md#one-job-per-priority) checks 28 commit and 18 undo stops.
  Keep test_unique_queue, test_index_unique and three refusals on the same file in `make queue-cycle`.
- [Refill a described queue](transactions.md#refilling-a-queue-with-descriptions) at 149 commit and 101 undo stops.
  Keep test_wrong_tail, test_four_leaf_window and the 36 KiB handoff in `make queue-cycle`.
  Compare [six M54 refusals](transactions.md#six-queue-edits-since-m54) with `compare_updates.py --queue-growth`.
- [All jobs in priority order](indexes.md#all-jobs-in-priority-order) includes 240 jobs with NULL priorities.
  Run `make test bindings-test bindings-node queue-cycle` for legacy DESC, signed IDs and 1,080 mixed edits.
- [Nine edits across releases](transactions.md#nine-queue-edits) compare v0.3.2 with main and SQLite.
  Run `transactions/compare_updates.py --queue-edits` on the same inputs as the sector model.
- [Six edits](transactions.md#six-edits-with-free-pages-or-empty-leaves) compare checked writers with
  `transactions/compare_updates.py --reuse`. Keep the same input, inode, both scans and per-edit page counts.
- [Ownership](transactions.md#accounting-for-every-page) covers 16 commit and 12 rollback stops.
  Keep the overflow length checks on index dividers and WITHOUT ROWID tables in test_index_ownership.py.
- In test_adjacent_fragments, two SQLite replacements leave four adjacent fragment bytes on both pages.
  Count all unclaimed bytes after checking disjoint cells and freeblocks. Refuse a wrong total on either page.
- [Resizing one note](transactions.md#changing-a-file-that-sqlite-made) covers 33 stops with both journal readers.
  Run `make crash-test crash-verify` for the exact fit, split refusal, overflow neighbor and header growth.
- `make counterexample` checks the [standalone decoder](../examples/varint/README.md) and
  replays both errors in the full reader. Use `make varint-case` to check only the small package.
- `make fault-test disk-proof` checks [page coverage and call order](transactions.md#any-commit-any-power-cut).
  Match Linux call traces, including the [836 UPDATE, 1,038 INSERT and 646 DELETE faults](transactions.md#failed-system-calls).
- `make crash-test crash-verify` replays [24 SQLite journals](transactions.md#replay-a-captured-journal)
  over stdin. Compare restored bytes, integrity and typed reads. Require empty output on malformed input.

- [Remove the middle job](transactions.md#removing-the-middle-job), then
  [drain and refill the queue](transactions.md#draining-and-refilling-a-queue).
  Run `make crash-test bindings-test` for both index directions, 52 process stops per operation and
  test_lost_drain. Keep the stale-token refusal when a replacement has the same ID and priority.
  `make update-preview` alternates 15 commits on one file. Check all eight busy retries, both scans and the next job.
- [Quoted keys](../transactions/test_edit_names.py) guard against the [wrong-row update](release.md)
  in both v0.3 writer previews. Match 42 valid edits and refuse 22 without touching the database.
  Run `make crash-verify verify` for these and test_keyword_references on the read path.
- Keep test_stored_byte_order_mark in the reader and writer. The [two spellings](update.md#byte-order-marks-in-stored-sql)
  must never resolve to the same physical column. Check the fresh script rejection with `make writer-fast-test`.

## Interfaces

The C API accepts paths and complete byte images. Column names arrive before scanning, even for empty results.
- `make preview` tests the [offline bundle](../bindings/README.md#offline-preview) in `.local/dist/`.
  The checked CLI ships with the SDK. Test both C headers against both libraries with make preview-upgrade.
  The extracted bundle passed five lookups on all ten CPython 3.10–3.14 and Node 22/24 pairs.
  The build checks ELF dependencies, glibc symbol versions, headers, sources and notices.
  [AlmaLinux 9.9](../bindings/README.md#running-on-glibc-234) with glibc 2.34 passed all four clients.
  The read-only containers share the build host's CPU and kernel. Installation ran on Debian 13.
- `make bindings-kit` builds a [C and C++ kit](../bindings/README.md#c-and-c-kit) with pkg-config metadata.
  The extracted example loads its bundled shared library after relocation.
- [Python cursors](../bindings/README.md#python-cursors) buffer one result. Use `visit` for streaming.
  `make bindings-test bindings-wheel` checks callbacks, cleanup, 12 crash outcomes and an isolated install.
  The local wheel passed on CPython 3.10–3.14. [PyPI](release.md) has the released one.
- Compare BLOB parameters against SQLite with `test_parameters.TypedParameters.test_blob_buffers`.
  The Python adapter copies bytearrays and contiguous memoryviews, including slices and multi-byte elements.
  The [Turso buffer test](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/bindings/python/tests/test_database.py#L679-L684)
  exercises both types. `make bindings-node` checks foreign `Uint8Array` snapshots and BLOB slices in both APIs.
- `make optuna-report order-report` compares [two direct ORM reports](applications.md#can-optuna-find-the-best-trial-on-a-backup)
  on closed backups. Block SQLite connections in the installed candidate and compare again after reopening.
  Keep test_best_trial and test_case_sort_key for bound CASE ranks, infinities and outer joins.
  Check [tied winners and exact study names](applications.md#which-settings-should-i-keep)
  in the installed report. Check both directions at the resource limit. Ambiguous study names,
  inconsistent constraints and studies without feasible trials must print no settings.
  Keep test_long_in_parameters for 500 keys, 501 keys and mixed lists. Use `make optuna-bench`
  for whole export costs, repeated lookups and native statement timings on five and 1,000 trials.
- `make optuna-report` takes [two installed backups](applications.md#can-training-continue-during-the-report)
  while a WAL study is open. Require trial 0, then 1, then 0 again on the original backup.
- `make digits-report` trains 24 classifiers and [rebuilds the winner](applications.md#which-model-fits-in-64-kib)
  from the command's JSON. Compare tree bytes and validation scores before using the test split.
  Check [two objectives](applications.md#when-is-a-larger-model-worth-it) against all pairs and Optuna's
  `best_trials`. Preserve duplicate trade-offs and refuse missing constraints before any output.
- `make optuna-report` also checks [an older study](applications.md#can-i-read-an-older-optuna-study).
  Preserve both feasible ties and their typed parameters across Optuna versions. Keep the producer separate.
  [Resume training](applications.md#can-i-compare-trials-after-changing-the-search-space) with new ranges.
  Require full and compact reports to preserve earlier settings and the type of each conditional value.
- `make long-report` compares [10,000 trials](applications.md#ten-thousand-trials) in both driver orders.
  Compare both commands with the producer at 2, 20 and 200 feasible ties. Keep infeasible trials out.
  With 128 winners, require one parameter SELECT in compact mode. With 129, require two.
  Check ordered trial numbers, typed settings, constraints and byte-identical backups in each run.
- `make article-report` checks [Django's own model methods](applications.md#next-and-previous-articles)
  on the installed wheel, including both ends of the list, UTC values and escaped wildcards.
  Require native cursors, no SQLite connections or backup changes and explicit write refusals.
  [Restore the export](applications.md#can-django-restore-the-export) with SQLite.
  Verify all eight tag links in both directions, empty groups, authors and an identical second dump.
  [Prefetch every tag](applications.md#fetch-a-page-of-tags-in-two-queries) in two SELECTs even with a second traversal.
  Reverse the relation on four articles, exclude Weather and check both empty lists and the cached second pass.
  Check the parenthesized join key, alias, ambiguous names and syntax with test_django_prefetch_key
  and test_parenthesized_columns in test_join.py. Check file and image headers in test_columns.py.
  Test [derived column names](cli.md#reading-a-query-result) with test_derived_column_has_no_schema
  and test_derived_boolean_names. Keep a physical table alias valid on either side of a derived join.
- [Python shadow mode](../bindings/README.md#shadow-mode) compares typed rows on private copies.
  Run `make bindings-test bindings-wheel` for live WAL, rollback, cursor failures and value-free reports.
- [Django dates](applications.md#next-and-previous-articles) use BINARY scans for nonnumeric text.
  Check both OR arms in test_django_get_next_previous_by and complete numbers in test_numeric_affinity_text.
- Run `make application-shadow` before each release. Compare [three upstream suites](applications.md) with
  ordinary sqlite3. Rank native refusals separately from Python functions and investigate every difference.
  Test the same private copy of the native library in every container. Check test_rebuild_between_suites.
- [Node.js and TypeScript](../bindings/node/README.md) use synchronous callbacks. Keep V8 on the Node thread.
  `make bindings-node` tests a local npm install, the same SQLite fixture and the 12 transfer stops.
- [Local upgrades](../bindings/README.md#local-upgrades) test the last integer-only drivers against the new
  shared library, then the current packages in fresh processes. Set `RATTLESQL_PREVIOUS` to reuse old builds.
  New drivers reject the old engine on import. Node must resolve native symbols before the first query.
- `make bindings-corpus bindings-node-corpus` compares [91 queries](corpus.md) with SQLite.
  [2,018 binding cases](../bindings/fixture.py) also compare integer, text, BLOB and NULL parameters on both sources.
  [BINARY equality and text ranges](indexes.md#text-and-blob-parameters) can use a covering index.
  `make bindings-indexes` compares the Linux read traces with scans. Byte seeks need BINARY.
  [Parameter slices](../bindings/README.md#what-was-checked) have checked bounds and contents.
  Foreign pointer validity and the lifetime of the buffer remain caller responsibilities.

The [fresh writer](../writer/README.md#create-a-unique-index) builds ordinary and unique indexes with user-chosen names.
At 4,096 full-width keys both readers agree before and after SQLite deletes and reuses a promoted rank.
[SQL recovery](transactions.md#when-the-index-outgrows-its-root) matches across 47 process stops.
[Power model](transactions.md#power-loss-model) checks 33,266 cases, including 8,752 indexed UPDATEs,
17,840 INSERTs and 5,776 DELETEs.
[Fresh typed batches](transactions.md#indexed-batches) match both SQL images and all 520 resize cases.
[Supplied rows](transactions.md#reusing-a-database) also cross both boundaries on one disposable inode.
[Receipt recovery](transactions.md#restart-without-the-original-rows) checks 90 stops and the 520 cases.
The private shared reader checks the same snapshot twice under lock. Check test_shared_index_resize.
Check script conflicts before persistence. Run `make writer-test crash-verify` after changing the shared parser.
Keep `make joins` and the [three ordered lists](dialect.md#ordered-track-lists) separate from the pinned sample.
The [album lookup](indexes.md#aggregating-one-key) takes four data page visits, down from 58 with a scan.

[Offline WAL replay](wal.md) covers 96 interrupted checkpoints, held snapshots and reuse.
Run `make wal-counterexample` to check the [exact frame boundary](https://rattlesql.dev/wal.html).
[Rollback lock tests](transactions.md#holding-a-read-lock) use the private shared reader only.
Run `make crash-test crash-verify` on contention changes. Maintain the release comparison below.

Keep [M7 writes](transactions.md) isolated to disposable transfer and validated indexed fixtures.
On-disk recovery needs a known input or a receipt. The byte model assumes correct sync and replay.
[Try](https://rattlesql.dev/?cut=rollback#crash) two crashes or [the missing page](https://rattlesql.dev/flight.html).
Use `make crash-replay` to [reopen 22 captures](transactions.md#replay-offline) with another SQLite.
Keep `make crash-counterexample fault-test power-test` working when touching shared storage code.

[Driver measurements](measurements.md#streaming-through-the-drivers) compare batched queries with callbacks.
[Progress callbacks](../bindings/README.md#stop-a-long-scan) can cancel an aggregate before it emits a row.
Both drivers expose [error codes](../bindings/README.md#diagnostics) from the v1 callback. Keep v0 working.
Four [Python threads](../bindings/test_overlap.py) and [Node workers](../bindings/node/overlap.js) exercise
independent reads with synchronized callbacks. No shared cursors or live writers.

Use `make compatibility` for the [release comparison](release.md#compatibility-with-main).
It verifies the v0.1.0 archive before running both CLIs and installed drivers on identical inputs.

Main checks both ends of a symlink and refuses files with multiple hard links. Keep the linked-path
negative control in `tools/compatibility.py`. A second name hides a hot journal from v0.1.0.

The [SQLite backup helper](../examples/snapshot.py) prepares closed inputs. `make snapshot-demo`
shows a committed row missing from a bare file copy and excludes a pending change in the WAL.
Use `make compatibility` to compare the two backups across both CLIs and installed drivers.

Manual [Reader runs](../.github/workflows/reader.yml) build the integer-only packages at 585941e separately.
Verify both driver sources, the old bridge imports and both load orders. The dev0 version alone is ambiguous.
The [local upgrade](../bindings/README.md#local-upgrades) tests subqueries, cancellation, reuse and errors.
Manual runs also install the verified v0.2.0 SDK and check both library versions in new processes.

## SQL

- [SQLAlchemy keyword loading](applications.md#loading-keywords-for-an-order) joins a subquery to two tables.
  Check duplicates and all four roots in test_relationship_subquery and cancellation in test_join_subquery_progress.
  Keep test_relationship_order_ties for repeated keys, NULLs and explicit CROSS joins. Run
  test_join_prefix_pages for 864 paginated results with both lookup directions.
- [Wagtail and SQLAlchemy](applications.md) join before filtering on EXISTS. Check test_sqlalchemy_joined_exists,
  test_wagtail_nested_exists and test_nested_exists_limits_and_nulls. Cancel all four scans in
  test_nested_exists_join_progress. Keep 164-item lists in test_long_in_parameters. Run `make application-shadow`.
- [SQLAlchemy table discovery](applications.md) needs a literal underscore in `NOT LIKE`.
  Check test_sqlalchemy_reflection and all 53,040 cases of test_like_escape_matrix against SQLite.
- [SQLAlchemy relationship loads](applications.md#loading-a-relationship) use `? = column`.
  In tests/test_join.py, keep test_relationship_parameter for duplicate links, missing rows, NULL and slot order.

Keep views, recursive series and [graphs](cli.md#following-edges). Keep ties and reverse scans in
test_descending_group_bounds for [#1](https://github.com/RattleSQL/RattleSQL/issues/1).

- [Compound reads](dialect.md#compound-ordering), [join costs](measurements.md#adjacent-ids)
  and [recording sizes](cli.md#comparing-recordings) are covered by make verify catalogue turso-compare.
  Preserve bound pages for mixed sets, arithmetic and all four join modes.
- [Grouped index scans](indexes.md) preserve the representative's storage class on descending indexes.
  [Descending range pages](indexes.md#paging-a-descending-index) visit 5 or 6 pages on one million rows.
- [Sorting combined results](cli.md#sorting-a-combined-result) takes one page across all SELECTs.
  Keep test_union_order, test_union_budget and 5,000 cases in test_union_storage_order. Reproduce the
  [two million candidates](measurements.md#two-million-candidates) with tools/footprint.py --sort.
  [Search](https://rattlesql.dev/coverage.html#library) covers two tracks with the same title across a page break.
- [Text membership](cli.md#matching-text-with-a-subquery) matches all four union_all.sqltest queries.
  Check 300 collation and storage queries in test_membership_collation and 4,096 generated pages in
  bindings/test_parameters.py. Keep test_membership_payload on both sides of 16 MiB. Run
  make membership on 65,536 distinct titles per input and python3 tools/turso.py for the pinned SQL.
- [Labels](cli.md#labeling-results) distinguish artists, albums and tracks with the same ID.
  Check 3,072 pages in bindings/test_parameters.py and tagged summaries above the buffer limit with
  test_streaming_summary. Preserve empty aggregate rows and type differences between equal numbers.
- [UNION ALL](cli.md#combining-queries) streams up to 16 SELECTs when no final sort is requested.
  Check branch-local parameters, aliases, duplicate rows and stopping before a damaged scan with
  test_union_all, test_union_roots, test_union_progress and make bindings-node.
- [EXISTS and NOT EXISTS](dialect.md#tracks-without-sales) match four additional Chinook requests.
  [Queue counts](dialect.md#priorities-without-jobs) cover indexed IN and EXISTS in make indexes.
  Run test_django_exists and test_django_exists_rejections for [bound projections](django.md#one-inner-row),
  parenthesized keys, covering indexes, duplicate witnesses and the scope of LIMIT 1.
- [Correlated IN](dialect.md#matching-an-album-and-genre) checks two more Chinook queries.
  `make membership` checks one scan per input and peak RSS at the inner limit of 65,536 rows.
- All 47 pinned [joins](dialect.md#join-checks) and 21,472 generated joins match SQLite.
  [RIGHT and FULL](cli.md#keeping-unmatched-rows) preserve unmatched rows by position. Use ON for both.
  Test both cancellation paths and four Chinook requests. Keep merged names out until they can coalesce.
  [Text prefixes](dialect.md#matching-text-prefixes) work in SELECT, GROUP BY and equality joins.
  Test LOWER and UPPER at 65,536 and 65,537 pairs with `make joins`. Seven requests run in `make catalogue`.
- [Remainders](dialect.md#track-durations) match both mod() queries. Test 16,384 REAL results
  and signed zeros in test_mod_matrix. Keep the hidden divisor in projections, sorts, groups and covering scans.
  Predicates and FILTER keep both slots. Test primary-key-first storage in test_filter_primary_layout.
  [Album durations](https://rattlesql.dev/coverage.html#duration) compare truncated and exact cutoffs.
  Test both filtered aggregates in test_mod_aggregates. Check 15 remainder queries in make catalogue.
  Leave sin() out. Rattle and SQLite differ at 653 on Linux x86-64 despite matching the five pinned inputs.
- [Time](dialect.md#time-of-day) matches 5,769 inputs and [dates](dialect.md#calendar-dates) 10,000 shifts.
  Check both true and unknown WHERE with RIGHT JOIN. Revisit decimal Julian text with `auto` on application demand.
- Constant CASE, COALESCE and IFNULL support lazy evaluation. Check `tests/test_constants.py`.
- [Derived results](dialect.md#filtering-a-query-result) support outer filters, grouping and sorting.
  The first four B titles need 31 decoded rows. The four longest in the same window need all 100.
  Scalar aggregates over limited results pass 200 comparisons. Preserve the streaming COUNT shortcut.
- GLOB, integer casts and Boolean bounds match four more WHERE statements. Keep shadowing tests.
- NOT preserves unknown in table filters. Compare 128 expressions on all 27 truth triples in `tests/test_sql.py`.
- [Column comparisons](dialect.md#comparing-columns) match three more Chinook queries through both drivers.
- [Title matches](https://rattlesql.dev/coverage.html#self-titled) compare LEFT, RIGHT and FULL with ON or WHERE.
  Run `make catalogue` and `python3 tools/webcheck.py` for all six plans. FULL drops from 611 rows to 11.
- [Arithmetic on totals](dialect.md#arithmetic-on-totals) passes 1,800 checks plus 120 signed expressions.
  A further 288 compare leading constants, bitwise operations and shifts on grouped and empty inputs.
- ORDER BY can calculate aggregate keys without adding columns. Test negative multipliers with NULL.
- [Group labels](dialect.md#group-labels) join an aggregate with a key in SELECT, HAVING or ORDER BY.
  Compare 8,200 REAL inputs across SQLite versions and seven Chinook queries in both SDKs.
- [Integer labels](dialect.md#integer-labels) use one printf or format conversion on a constant,
  column or aggregate. Run test_integer_format_flags and check all four labels in `make catalogue`.
- [Bare columns](cli.md#which-row-supplied-the-maximum) share a group row. Test the three queries
  in agg-functions.sqltest lines 213–229. Verify all 347 winners against ROW_NUMBER in `make catalogue`.
- [Numbers in text](dialect.md#adding-song-titles) work in grouped SUM, AVG and TOTAL. Keep FILTER
  and DISTINCT before conversion. Compare 1,080 inputs in test_numeric_text_matrix and four Chinook albums.
  Moving windows convert on arrival and departure. See [frame costs](measurements.md#summing-text)
  and `make window-text-scale`. Recheck test_moving_text on both SQLite versions.
- [Invoice totals](dialect.md#invoice-totals) match across 412 invoices and 2,240 lines.
  Compare integer bounds, compensated REAL addition, ROUND and up to eight HAVING conditions.
- [Album playlists](https://rattlesql.dev/coverage.html#picks) use CASE on a grouping key or a numeric
  aggregate. Check both complex_result_expression cases in Turso's groupby.sqltest and 288 combinations
  in test_grouped_case_matrix. Verify the two cutoffs and three more catalogue requests with `make catalogue`.
- Column aliases work in table filters and GROUP BY. Test collisions and aggregate aliases in HAVING.
- [Title lengths](dialect.md#how-long-is-a-track-title) exercise length in filters and GROUP BY.
- [Track lists](cli.md#functions-on-aggregate-results) measure length after concatenation in both drivers.
- [Composer credits](dialect.md#missing-composer-credits) group text equality into NULL, false and true.
- [Join a subquery](dialect.md#joining-the-largest-albums) on either side. Check 18 Turso cases.
- [Chained results](dialect.md#two-ctes) pass all 46 subquery cases. Preserve early stops.
  [LIMIT demo](https://rattlesql.dev/coverage.html#limit) checks 14 runs in `make catalogue`.
- [JSON track lists](dialect.md#json-track-lists) use two index pages for ten IDs, four with titles.
- [CASE filters](dialect.md#case-filters) match both Turso variants and 330 generated cases.
- [VALUES batches](dialect.md#a-batch-of-track-ids) keep duplicates and gaps. All 52 SELECT cases pass.
- [NULL ordering](dialect.md#sorting-missing-credits) works in queries and ordered aggregate inputs.
- [Four-table joins](dialect.md#track-credits) and multi-key USING match 12 more pinned cases.
  Keep the candidate and copy limits across steps. Check progress stops at each root.
- [Sorted rowid probes](measurements.md#a-million-rows) cut a 64-request batch from 96 visits to four.
  The same 32 IDs repeated across 4,096 requests still visit four pages. Check 64 and 65 distinct IDs
  with test_distinct_probes. Track 1, its album and artist need three decoded records. Run `make scale catalogue`.
  [Three songs](https://rattlesql.dev/coverage.html#credits) shows four plans with per-table counts.
- A [second sample](dialect.md#second-sample) matches 422/568. 470 statements test JSON.
  Use `make dialect-extra` with SQLite 3.46+ and JSON. Keep the first 358 queries fixed.
  [COALESCE and IFNULL](dialect.md#missing-composer-credits) support one column per table call.
  [All nine GLOB reads](dialect.md#title-search) match. Filters accept a pattern from another column.
- [NULL flags](cli.md#checking-for-missing-values) distinguish missing credits from missing tracks.
  [Computed sort keys](dialect.md#missing-composer-credits) support aliases, positions and DISTINCT.
  Test reordered keys, joins and bound operands in test_sort_calculated_keys and test_null_flags.
  [DISTINCT flags](cli.md#removing-duplicates) keep at most nine pairs on table scans.
  Check test_distinct_flags, 600 queries in test_distinct_flag_matrix and 648 pages in test_distinct_flag_pages.
  Compare make summaries, footprint.py --groups and four requests in make catalogue turso-compare.
  [Result ordering](dialect.md#sorting-names) respects NOCASE, RTRIM and BINARY on each key.
  Compare 640 indexed cases in make indexes and seven Chinook queries in make catalogue.
  [Missing credits](https://rattlesql.dev/coverage.html#missing-credits) take three visits, down from 58.
  Test the fallback at 65,537 rows in test_null_sort_prefix. Check six plans in make catalogue.
- [A million labels](measurements.md#a-million-labels-three-results) sort with three candidates.
  Compare test_top_k_ties, make scale and tools/footprint.py --sort. Preserve full scans and cancellation.
  The three northernmost airfields match in both SDKs. Run make workloads outside the release comparison.
- [Aggregate comparisons](cli.md#aggregate-comparisons) share the table and subquery projection parser.
  Test paired counts on the four nested requests and the first 100 composer credits in `make catalogue`.
  [Filtered arithmetic](dialect.md#subtracting-filtered-counts) checks 2,048 pairs on both layouts.
  Check test_filtered_pairs and test_arithmetic_preserves_count_shortcut.
- [Scalar summaries](measurements.md#a-million-rows-one-summary) use one state per COUNT, SUM, AVG or TOTAL.
  Check make summaries on one million rows through the CLI, Python and Node. Keep the buffer for stored
  column extrema, lists and bare columns. Retain cancellation and no partial totals.
- [Grouped counts](measurements.md#two-groups) split one million rows by one comparison in 25,064 visits.
  Check 0, 1 and NULL in test_streaming_flags. Run footprint.py --groups for RSS.
  [Two comparisons](measurements.md#two-comparisons) can produce nine groups. Test reversed and hidden keys
  in test_streaming_flag_pairs and 288 pages in test_flag_pair_pages.
  Compare three [playlists](https://rattlesql.dev/coverage.html#playlist-lengths) with make catalogue turso-compare.
  [Filtered counts and totals](measurements.md#five-aggregates-per-group) share that scan.
  Check test_streaming_flag_measures and 768 pages in test_grouped_flag_pages. Preserve zero-count groups.
- [Indexed groups](indexes.md#counting-tracks-per-album) visit 10 pages for 347 albums, versus 58
  on a table scan. Check the [range and IN paths](indexes.md#counting-a-range-of-albums) in make catalogue.
  Run make indexes summaries over a million entries, including 2,632 interior records. Verify 1,025 groups,
  [an offset of 999,995](measurements.md#a-million-groups) and four late winners among 99,994 batches.
  Preserve the limit for a million unpaged groups. Measure RSS with tools/footprint.py --index-groups.
- [FILTER and WHERE](https://rattlesql.dev/coverage.html#new-tracks) differ on zero-count groups.
  Compare all 77 cutoffs and NULL. Test numeric ties in test_ordered_where_fallback, late cancellation
  in test_group_probe_progress and filtered [comparison arguments](cli.md#counting-comparisons).
  [Mixed summaries](indexes.md#one-track-left) and [required ranges](indexes.md#choosing-a-range)
  share the same scan. Check Event share and Range share in make indexes summaries.
- [Distinct counts](indexes.md#counting-distinct-albums) handle three inputs differently. Index keys
  use adjacent runs, comparisons use two bits and a physical rowid needs no duplicate set on one table.
  Check test_distinct_rowid_scope, test_ordered_rowid_shadow and test_distinct_summary_progress.
  Verify [the NULL group](measurements.md#counting-the-group-key) and 120,743 distinct IDs in 328 visits.
  Check test_distinct_key_pages (3,024 pages) and test_distinct_rowid_pages (5,184). Compare the 616 rows
  behind the [import demo](https://rattlesql.dev/coverage.html#import-distinct) separately in make turso-compare.
- [Rowid bounds](indexes.md#resuming-an-import) span key runs, probes and comparison groups.
  Check [77 cutoffs](https://rattlesql.dev/coverage.html#resume) on 27 tracks in six visits.
  Compare [raw and filtered extrema](indexes.md#which-albums-are-finished) before pagination in
  test_having_rowid_pages and test_having_null_pages. For [album sizes](indexes.md#filtering-albums-by-size)
  check the inner AND and NULL endpoints in test_having_ranges and 4,608 pages in test_having_range_pages.
  [Choose album sizes](https://rattlesql.dev/coverage.html#album-sizes) with IN and NOT IN. Check NULLs,
  empty lists and 64/65 items in test_having_lists and 2,880 pages in test_having_list_pages.
  For [missing IDs](indexes.md#matching-a-missing-track-id), compare IS with = and both DISTINCT FROM
  spellings. Check test_having_identity and 4,320 bound pages in test_having_identity_pages.
  [Prioritize albums](indexes.md#which-album-should-finish-next) with separate hidden filters in
  HAVING and ORDER BY. Check test_hidden_filters, test_hidden_filter_pages (2,160 pages) and make summaries.
  In test_hidden_extremum_pages compare 2,376 typed pages and separate 216 refusals for a forced
  non-covering index. Preserve SQLite's aggregate order in test_hidden_extremum_key.
  [Compare two aggregates](cli.md#comparing-two-aggregates) before windows. Check test_having_pairs,
  5,400 pages in test_having_pair_pages and [album credits](https://rattlesql.dev/coverage.html#album-credits).
  [Group and negate HAVING tests](https://rattlesql.dev/coverage.html#credit-rule) with 7,776 cases in
  test_having_truth_tables, 4,500 pages in test_having_alternative_pages and 3,000 in test_having_mixed_keys.
  [Compare IS TRUE with = TRUE](https://rattlesql.dev/coverage.html#credits-true) on album counts.
  Check test_having_truth_errors for shadowed names and test_having_numeric_truth for 1,800 bound pages.
  Test the eight-term limit in test_having_nesting_limits and 8,192 expressions in test_having_nested_truth.
  [Grouped INTEGER keys](cli.md#filtering-by-a-group-key) share the input's slot across both scans.
  Run test_having_group_key_pages and check [five tickets](measurements.md#using-a-ticket-number-in-having).
  In test_hidden_empty_list SQLite 3.46 drops the minimum and 3.53 keeps it.
  [Text keys](cli.md#grouping-invoices-by-state) cover 14 requests and 3,600 pages in test_having_text_key_pages.
  [Country ranges](cli.md#country-ranges) cover 12 requests and 4,608 pages in test_text_range_pages.
  [Text seeks](indexes.md#skipping-a-result-before-offset) read 3 pages for six ranges, including ID filters.
  Check test_text_range_logic (900), test_text_seek_pages (1,296) and test_text_range_rowid_pages (3,600).
- [REAL bounds](cli.md#tables-and-filters) cover price filters, HAVING and fractional rowid ranges.
- [JSON reads](cli.md#reading-json) match 330/470. Use `tests/test_json.py` for depth and edit cases.
  [Bound requests](dialect.md#a-batch-of-track-ids) with bare keys and trailing commas pass through json().
  Compare comments, quote escapes and numbers in test_normalize_tokens. Keep version-dependent escapes out.
  Test strict validation and the shared text budget in test_normalize and test_normalize_limits.
  [json_remove](dialect.md#removing-tracks) applies paths in order. Quoted labels and [#-N] work
  across JSON reads. [Path edits](cli.md#editing-json-values) work on aggregates and subqueries.
  Compare ten Chinook edits and lookups through both drivers. Use test_edit_matrix for mixed path sequences.
  [Playlist](https://rattlesql.dev/coverage.html#playlist-cuts) compares three path orders with the original titles.
  [Merge patch](cli.md#merging-json-objects) treats arrays as single values. Test duplicate keys
  and object member limits in test_patch_matrix and test_patch_limits. Compare three Chinook maps.
  [json_each](cli.md#rows-from-json) and json_tree expose eight columns, including id and parent.
  Compare absolute offsets with SQLite 3.45.1, 3.46.1 and 3.53.1 in test_node_offsets and test_parent_links.
  Check five [Chinook requests](dialect.md#a-batch-of-track-ids) and test_each_requests.
  All 31 reads in the pinned json_tree block (3359–3682) match. Test 1,000 levels and 65,536 rows in both SDKs.
  [Two discs](https://rattlesql.dev/coverage.html#discs) checks five starting paths in `make catalogue`.
  Compare path and ID order in the [13-track request](dialect.md#two-discs).
  Reject JSON aggregation over either source.
  SQLite can keep container subtypes through a flattened subquery.
  [Nested extraction](dialect.md#json-track-lists) returns typed scalars and compact arrays and objects.
  Arrows select a fragment or an SQL value. Up to 16 extraction paths share a scan. Run `make json-reads`.
  Recheck numeric arrow operands on SQLite 3.45 and 3.46. Keep pinned samples separate.
  [JSON constructors](cli.md#building-json) retain the subtype in CASE, IFNULL and COALESCE.
  Use test_constructor_subtypes for skipped expressions and test_json_constructor_limits for nested output.
  [Track records](https://rattlesql.dev/coverage.html#records) allow 16 fields. Compare ten IDs on two
  index pages with complete JSON on four pages and a 58-page scan in `make catalogue`.
  [Reading aggregate results](cli.md#reading-a-json-aggregate) supports direct JSON paths. Check
  all eight catalogue reads and tests/test_group.py. Keep raw JSONB unsupported across SQLite versions.
  [Nested lists](https://rattlesql.dev/coverage.html#elements) preserve direct JSON fragments. Test DISTINCT
  on extracted values and agg-functions.sqltest lines 388 and 395. Test both formatting orders on SQLite 3.46+.
  [json_pretty](cli.md#formatting-json) matches 18 pinned reads. Keep it ordinary text.
  Check test_pretty_limits, 1,000 empty levels and four Chinook reads in tools/catalogue.py.
  [Immediate conversions](cli.md#formatting-json) use json() or json_pretty() around jsonb(x).
  Reject raw BLOBs. Test both renderers with a column named jsonb in test_render_jsonb.
  Check 4,000 documents in test_normalize_combinations on SQLite 3.45.1, 3.46.1 and 3.53.1.
- [Per-album numbering](dialect.md#longest-tracks) matches SQLite in four Chinook queries.
  [Window functions](cli.md#running-totals) match 32/37 pinned window queries.
  Up to 16 calls use independent orders or share a named or inline window. One row buffer serves every pass.
  Preserve SQLite's tie order when ORDER BY reuses an output. See tests/test_window.py and tools/windows.py.
  [A tie for fifth](https://rattlesql.dev/coverage.html#ties)
  compares RANK, DENSE_RANK and COUNT with two frames. Run `make windows` for 26,310 more cases.
  [Scalar windows](dialect.md#counting-summary-rows) see one row for an empty aggregate unless HAVING
  removes it. Check test_scalar_window, 288 generated cases and six Chinook reads.
  [Grouped windows](https://rattlesql.dev/coverage.html#albums) see the groups left by HAVING.
  LAG takes two index pages with and without a CTE. Check both hints and 3,888 typed pages in
  test_indexed_window_types. Keep all 39 surviving groups in the running total in make summaries.
  [FILTER and WHERE](dialect.md#comparing-albums) show eight and seven songs respectively.
  Check 384 cases of modified aggregates beside windows on tables and nested results.
  [Moving ROWS](cli.md#moving-windows) support six aggregates and frame lookups.
  Check cancellation in test_moving_numbers and tied keys in test_moving_extrema.
  [Windows over joins](cli.md#windows-over-joins) compare 1,728 joins and seven Chinook queries.
  [Indexed subqueries](indexes.md#filtering-before-a-join) cut the album lookup from 60 page visits to 6.
  Check four roots and cancellation in test_indexed_join_inputs and test_indexed_join_progress.
  Keep the 65,536-pair limit before LIMIT. Check test_join_window_limits and test_join_window_delivery.
  RANGE and GROUPS start at UNBOUNDED PRECEDING.
  [Named CTE columns](cli.md#reading-a-query-result) work over VALUES, scans, joins and grouped results.
  Outer windows see only filtered inner outputs. The first 100 tracks take three data pages.
  ORDER BY can use a hidden window. DISTINCT keeps the first projected tuple in window order.
  PERCENT_RANK and CUME_DIST use peer boundaries. NTILE takes a positive integer literal.
  [LAG and LEAD](https://rattlesql.dev/coverage.html#neighbors) ignore frame bounds.
  Each argument accepts one arithmetic operation. Check 896 generated queries and eight Chinook requests.
  [Window keys](cli.md#window-collations) inherit BINARY, NOCASE and RTRIM. Explicit COLLATE wins.
  Check 1,344 explicit and 352 inherited cases plus [eight titles](dialect.md#title-spellings).
  Run python3 tools/turso.py for the two text comparators. Keep unknown declarations unsupported.
  FIRST_VALUE, LAST_VALUE and NTH_VALUE accept a [calculated value](dialect.md#track-lengths-in-seconds).
  Check 768 frame expressions and four catalogue queries.
  [Functions on window results](cli.md#functions-on-window-results) run before DISTINCT and final order.
  Check test_window_inspection_budget, 1,080 generated cases, 160 NULL flags and eight Chinook queries.
  [SQL literals](cli.md#sql-literals-and-hexadecimal) preserve group winners. Test embedded zeros
  and reject ambiguous REAL spelling with test_literal_numbers on old and new SQLite. Compare 80 matches in
  [82 queries](dialect.md#window-navigation) with `make dialect-navigation`. Check 15 error cases separately.
  [Conditional values](cli.md#conditional-track-names) use one WHEN on the selected row.
  Check the 16 MiB boundary, 960 generated queries and four Chinook examples with make windows catalogue.
  [ROWS frames](dialect.md#rows-frames) match 36/46 pinned reads. `make dialect-frames` also checks 17 errors.
  ROWS takes constant arithmetic or decimal integer text. Reject negative results, functions and column offsets.
  [Window arithmetic](dialect.md#changes-between-tracks) combines two results or one with a number or column.
  Check 732 pairs and 604 single calls plus 16 Chinook requests. Keep bare ungrouped columns out of groups.
  [FILTER](https://rattlesql.dev/coverage.html#filter) works on six window aggregates. Use CASE on old SQLite.
  Predicate arguments use separate 1, 0 or NULL cells. Check track 12 with SUM and COUNT in `make catalogue`.
  Ordinary FILTER also works with GROUP_CONCAT, STRING_AGG and both JSON aggregates on both tree layouts,
  joins and derived results. Filter before DISTINCT and input ordering. Check tests/test_group.py and
  14 [Chinook reads](dialect.md#counting-long-songs), including six ordered lists on SQLite 3.44+.
  With LEFT JOIN, test the same cutoff in ON, WHERE and FILTER. Keep both sides' hidden columns.
  [Compound lookups](indexes.md#filtering-index-hits) use one indexed equality before testing the rest.
  [Equality lookups](indexes.md#sorting-matching-rows) support ASC and DESC before filters and sorting.
  Compare automatic, forced and full scans, plus an interruption before the first sorted row.
  [Nullable parameters](cli.md#binding-null) work in filters. Test all four IS forms and Boolean
  keywords with test_identity and 1,440 pages in test_identity_pages. Compare 14 unassigned issues and
  977 missing composer credits with make workloads catalogue turso-compare.
  [Result flags](cli.md#sorting-by-a-match) share the filter test. Compare 1,296 bound sorts
  and groups with test_identity_flag_pages, both layouts with test_identity_flags and six app requests.
  [Nullable columns](cli.md#comparing-nullable-columns) work in WHERE, FILTER and ON.
  Check NULL runs and pair limits in test_null_matching and test_null_probe_budget. Compare
  132 bound pages in test_column_identity_pages and 13 invoice, credit and issue requests.
  [Comparison flags](https://rattlesql.dev/coverage.html#compare-credits) share the predicate comparator.
  Check returned values and hidden keys in test_comparison_flags and 624 pages in test_column_flag_pages.
  Match every 1 in the four credit flags against the IDs selected by WHERE in make catalogue.
  [Duration flags](cli.md#sorting-tracks-by-duration) use the same operator on a typed value.
  Check both layouts with test_numeric_flags, 2,592 pages with test_numeric_flag_pages and four
  requests in make catalogue turso-compare. Keep two different limits on the same column.
  [Ranges](cli.md#counting-tracks-in-a-range) and [picks](cli.md#playlist-picks) each cover 810 pages
  in test_range_flag_pages and test_list_flag_pages. Keep the NULL endpoints and the 64-item list limit.
  [Text ranges](https://rattlesql.dev/coverage.html#country-ranges) cover 3,872 pages in test_text_flag_pages.
  Test 12 requests and [a million codes](measurements.md#grouping-by-two-text-comparisons).
  [Download limits](indexes.md#download-limits) keep the same four visits with an OR on size
  and duration. Compare 1,080 predicates across three plans with make indexes and 6,144 bound pages
  in test_index_filter_pages. Keep test_dangling_and_stale_index_entries and test_progress_across_index_and_table.
  [NULL keys](indexes.md#missing-keys) work with payload lookups. Test 1,296 pages with
  test_null_key_pages and three plans on the [issue queue](https://rattlesql.dev/coverage.html#queue).
  Check test_stale_null_key and measure both a deep page and the full result with make indexes.
  Run `make window-scale window-filter-scale` to [widen frames](measurements.md#moving-counts) on 65,536 rows.

- [Type names and defaults](cli.md#reading-rows-written-before-add-column) from ordinary schemas keep a table readable. Run
  tests/test_types.py for 46 declarations, tests/test_added_columns.py for 19 default clauses and tests/test_app_schemas.py
  for 31 tables modelled on Django, Rails, Laravel, SQLAlchemy, Prisma and desktop apps. v0.2.1 opens 15 of the 31.
  Check [Django's four-table count](django.md), integer comparisons on indexed mixed types and quoted
  INTEGER aliases in test_types. Keep the inline PRIMARY KEY DESC exception separate from table keys.
  Before a release run [frameworks.sh](../tools/frameworks.sh), which lets the real tools create their databases.

## Releases and comparisons

- RattleSQL matches SQLite on 450 [bound queries](dialect.md#three-engines) and 13,415 rows.
  Turso 0.8.4 agrees on 448. Track the two [count pages](dialect.md#paging-through-counts) separately.
  Keep the first 52 queries and 269 rows. [Range counts](https://rattlesql.dev/coverage.html#title-range) use 2 pages.
  Run make turso-compare with the checked CLI, Python, installed Node and pyturso 0.8.4 on disposable copies.
  On the first 358 reads, RattleSQL matches 355 in order and 3 reordered. Turso matches 357 and refuses 1.
- [Release comparison](release.md#comparing-releases) runs eight CLIs on three applications.
  v0.1.0 matches 4/36. v0.2.0 through v0.4.0 match 36/36. Run `make release-compare` for SDK installation,
  typed queries, page visits and peak RSS on the catalogue and one million events. The [v0.4.0 counters](../tools/v0.4.0-work.json)
  match v0.2.1 through v0.3.2. The unassigned issue query decodes 133 records, down from 134 in v0.2.0.
- [SDK upgrades](../bindings/README.md#upgrading-the-preview) test the public dev1 and local dev2 drivers
  on 16 Chinook reads across [71 snapshots](../bindings/README.md#two-readers-one-commit). Run make preview-upgrade.
- Every release since v0.2.0 includes a separate SDK preview. Python is on [PyPI](https://pypi.org/project/RattleSQL/) since
  v0.2.2 and Node.js is on [npm](https://www.npmjs.com/package/rattlesql) since v0.3.0. The
  [distribution rehearsal](../CONTRIBUTING.md#publish-the-read-only-packages) checks both installed packages
  and compares their bytes with the registries. Track API and ABI changes explicitly.
