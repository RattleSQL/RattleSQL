# RattleSQL plan

Build an embedded SQL database in Rattle that reads, writes and recovers SQLite-compatible files.
Applications should be able to switch engines through a stable API and idiomatic language drivers.
The long-term test is a round trip. Write a transaction in either engine, reopen it in the other, compare
the results, then repeat with a crash at every persistence boundary. Prove the invariants behind those tests.

## Now

**M14 is active.** Make one application's reads work unchanged and give SQLite a file it can edit.
Spend roughly 60% on storage and transactions, 25% on application compatibility and 15% on proofs,
performance and partner tests. Choose SQL work from a failing application query or a wrong answer.
After each compatibility fix, return to the next storage boundary. Defer more date syntax and GLOB seeks.
[v0.2.0](docs/release.md) stays read-only. Keep the [writer](writer/README.md) and [crash tests](docs/transactions.md)
on disposable files. Existing-file and receipt modes remain restricted to the canonical items fixture.

**Next action.** Use the [Rattle ORM example](https://github.com/rattle-foundation/rattle/issues/845) to extend
the fresh writer. Start in `writer/test_script.py` with a nonunique index on `owner_id` in
`notes(id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, body TEXT NOT NULL)`. Test repeated and negative owners.
Make the nonnegative check optional in `writer/src/script.rt` and `indexed.rt`. Keep `items` bytes and checks intact.
Compare ordered scans and index reads before and after a SQLite edit. Run `make writer-fast-test`,
then `make writer-test crash-verify` for the shared parser and encoder.

## SQLite replacement gates

These are proposed release targets. Publish evidence and remaining incompatibilities at each gate.
Passing a finite query set measures that workload alone. Track silent mismatches separately from refusals.

- v0.3. Run one read path from an external application on a closed SQLite snapshot through the SDK.
  Pin its schema, unmodified SQL and bindings. Compare values, types, column names, order and empty results.
  Every query on that path must match. Publish the reproducer, latency, peak memory and limits.
  Keep ties and reverse scans in test_descending_group_bounds for [#1](https://github.com/RattleSQL/RattleSQL/issues/1).
- v0.4. Create user-defined tables and maintain multi-page indexes across INSERT, UPDATE and DELETE.
  Exercise splits, merges, free pages, constraints and overflow. After each batch, reopen, check integrity
  and edit in SQLite. Reopen in RattleSQL and compare table scans and indexed reads with SQLite.
- v0.5. Commit or roll back single-writer transactions from Python and Node. Kill the writer at each sync,
  inject I/O failures and check that either complete state survives. Require exclusive ownership and recovery.
- v0.6. Test concurrent readers, lock contention and live WAL interoperability with SQLite in both roles.
  Cover checkpoints with held snapshots, restart, busy handling and cancellation.
- v0.7. Switch real applications by changing their driver. Compare migrations, query results, errors,
  latency and peak memory on identical inputs. Publish a reproducible compatibility matrix.
- v1.0. Support a documented production workload with a stable API, recovery guarantees, upgrade tests
  and explicit limits. Track full SQLite API, extension and SQL compatibility separately.

Run `make features` for the [24 README reads](docs/features.md) and `make test matrix dialect` for the wider suite.
For new matches on the [358 reads](docs/dialect.md), run `make dialect-record` and review the named changes.
Test new syntax beyond those cases with small fixtures. Retain the [91 corpus checks](docs/corpus.md).
Keep proofs focused on arithmetic and storage invariants. No SQLite fallback in the engine.

## Current interfaces

The C API accepts paths and complete byte images. Column names arrive before scanning, even for empty results.
- `make preview` tests the [offline bundle](bindings/README.md#offline-preview) in `.local/dist/`.
  The checked CLI ships with the SDK. Test both C headers against both libraries with make preview-upgrade.
  The extracted bundle passed five lookups on all ten CPython 3.10–3.14 and Node 22/24 pairs.
  The build checks ELF dependencies, glibc symbol versions, headers, sources and notices.
  [AlmaLinux 9.9](bindings/README.md#running-on-glibc-234) with glibc 2.34 passed all four clients.
  The read-only containers share the build host's CPU and kernel. Installation ran on Debian 13.
- `make bindings-kit` builds a [C and C++ kit](bindings/README.md#c-and-c-kit) with pkg-config metadata.
  The extracted example loads its bundled shared library after relocation.
- [Python cursors](bindings/README.md#python-cursors) buffer one result. Use `visit` for streaming.
  `make bindings-test bindings-wheel` checks callbacks, cleanup, 12 crash outcomes and an isolated install.
  The local wheel passed on CPython 3.10–3.14. No registry release.
- [Node.js and TypeScript](bindings/node/README.md) use synchronous callbacks. Keep V8 on the Node thread.
  `make bindings-node` tests a local npm install, the same SQLite fixture and the 12 transfer stops.
- [Local upgrades](bindings/README.md#local-upgrades) test the last integer-only drivers against the new
  shared library, then the current packages in fresh processes. Set `RATTLESQL_PREVIOUS` to reuse old builds.
  New drivers reject the old engine on import. Node must resolve native symbols before the first query.
- `make bindings-corpus bindings-node-corpus` compares [91 queries](docs/corpus.md) with SQLite.
  [1,978 binding cases](bindings/fixture.py) also compare integer, text, BLOB and NULL parameters on both sources.
  [BINARY equality and text ranges](docs/indexes.md#text-and-blob-parameters) can use a covering index.
  `make bindings-indexes` compares the Linux read traces with scans. Byte seeks need BINARY.
  [Parameter slices](bindings/README.md#what-was-checked) have checked bounds and contents.
  Foreign pointer validity and the lifetime of the buffer remain caller responsibilities.

The [fresh writer](writer/README.md#create-a-unique-index) builds ordinary and unique indexes with user-chosen names.
At 4,096 full-width keys both readers agree before and after SQLite deletes and reuses a promoted rank.
[SQL recovery](docs/transactions.md#when-the-index-outgrows-its-root) matches across 47 process stops.
[Power model](docs/transactions.md#power-loss-model) checks 898 cases, including 520 for two-page resizes.
[Fresh typed batches](docs/transactions.md#indexed-batches) match both SQL images and all 520 resize cases.
[Supplied rows](docs/transactions.md#reusing-a-database) also cross both boundaries on one disposable inode.
[Receipt recovery](docs/transactions.md#restart-without-the-original-rows) checks 90 stops and the 520 cases.
The private shared reader checks the same snapshot twice under lock. Check test_shared_index_resize.
Check script conflicts before persistence. Run `make writer-test crash-verify` after changing the shared parser.
Keep `make joins` and the [three ordered lists](docs/dialect.md#ordered-track-lists) separate from the pinned sample.
The [album lookup](docs/indexes.md#aggregating-one-key) takes four data page visits, down from 58 with a scan.

[Offline WAL replay](docs/wal.md) covers 96 interrupted checkpoints, held snapshots and reuse.
Run `make wal-counterexample` to check the [exact frame boundary](https://rattlesql.dev/wal.html).
[Rollback lock tests](docs/transactions.md#holding-a-read-lock) use the private shared reader only.
Run `make crash-test crash-verify` on contention changes. Maintain the release comparison below.

Keep [M7 writes](docs/transactions.md) isolated to disposable transfer and validated indexed fixtures.
Recovery needs a known input or a receipt. The byte model assumes correct sync and replay.
[Try](https://rattlesql.dev/?cut=rollback#crash) two crashes or [the missing page](https://rattlesql.dev/flight.html).
Use `make crash-replay` to [reopen 22 captures](docs/transactions.md#replay-offline) with another SQLite.
Keep `make crash-counterexample fault-test power-test` working when touching shared storage code.

[Driver measurements](docs/measurements.md#streaming-through-the-drivers) compare batched queries with callbacks.
[Progress callbacks](bindings/README.md#stop-a-long-scan) can cancel an aggregate before it emits a row.
Both drivers expose [error codes](bindings/README.md#diagnostics) from the v1 callback. Keep v0 working.
Four [Python threads](bindings/test_overlap.py) and [Node workers](bindings/node/overlap.js) exercise
independent reads with synchronized callbacks. No shared cursors or live writers.

Use `make compatibility` for the [release comparison](docs/release.md#compatibility-with-main).
It verifies the v0.1.0 archive before running both CLIs and installed drivers on identical inputs.

Main checks both ends of a symlink and refuses files with multiple hard links. Keep the linked-path
negative control in `tools/compatibility.py`. A second name hides a hot journal from v0.1.0.

The [SQLite backup helper](examples/snapshot.py) prepares closed inputs. `make snapshot-demo`
shows a committed row missing from a bare file copy and excludes a pending change in the WAL.
Use `make compatibility` to compare the two backups across both CLIs and installed drivers.

Manual [Reader runs](.github/workflows/reader.yml) build the integer-only packages at 585941e separately.
Verify both driver sources, the old bridge imports and both load orders. The dev0 version alone is ambiguous.
The [local upgrade](bindings/README.md#local-upgrades) tests subqueries, cancellation, reuse and errors.
Manual runs also install the verified v0.2.0 SDK and check both library versions in new processes.

## Start from zero

- Read [AGENTS.md](AGENTS.md) and the guides for the paths you will edit. Run `make context` to check the plan.
- `make demo` shows a real database written by SQLite, closed, then read by the Rattle executable.
  [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, the compiler pin, build modes and experiment commands.
- [The reader](src/AGENTS.md) handles trusted, closed UTF-8 snapshots in rollback journal mode.
  It streams JSON Lines, seeks signed rowids in either direction, reads overflow and counts leaf slots.
  No locking, recovery, WAL, writes, general SQL or equivalence proof. Keep those limits visible.
- SQLite is the behavior reference. Consult [Turso](third_party/turso/README.md) before porting functionality.
  Reuse isolated Rust helpers and SQL fixtures. Preserve licenses. Keep the executable free of SQLite.
- [Recorded measurements](docs/measurements.md) distinguish logical page counters from file reads.
  Use them to detect regressions. They make no latency guarantee.
- The website at [rattlesql.dev](https://rattlesql.dev) ships from site/ through GitHub Pages.

## Milestones

- [x] M0. Read real SQLite files and check storage primitives. [Evidence](docs/measurements.md)
- [x] M1. Check the complete varint decoder and replay two failures. [Proof and demo](docs/varint.md)
- [x] M2. Ship the v0.1.0 read-only CLI for SQLite snapshots. [Release and evidence](docs/release.md)
- [x] M3. Project overflow fields and compact cycle checks. [I/O and memory](docs/measurements.md)
- [x] M4. Seek covering indexes and scan WITHOUT ROWID tables. [Queries and evidence](docs/indexes.md)
- [x] M5. Extract the typed Rattle core and prototype a C API with Python. [Scope and evidence](bindings/README.md)
- [x] M6. Bulk load new SQLite files with overflow and B-tree splits. [Round trips and limits](writer/README.md)
- [x] M7. Commit and recover single-writer fixtures. [Protocol, tests and limits](docs/transactions.md)

- [ ] M8. Stabilize the application API and ship language drivers.
  - Exercise real transactions, typed parameters, error propagation, resource cleanup and cancellation
    through a shared binding conformance suite. Prove ownership boundaries where Rattle can express them.
  - Pilot Python DB-API and JavaScript/TypeScript packages. Test installation and upgrades on supported
    platforms before declaring a stable ABI. Prioritize Rust, Go and other SDKs by demonstrated demand.
  - [Upgrade CI](https://github.com/RattleSQL/RattleSQL/actions/runs/50621313393) passed both load orders.
    The foreign adapter is unproved. Write APIs still need real transactions and a compatibility policy.

- [x] M9. All 12 single-table requests in the CLI and both drivers. [Page counts](docs/dialect.md#music-catalogue)
- [x] M10. All 16 catalogue requests match SQLite. [Python and TypeScript measurements](docs/music.md)
- [x] M11. [SQL comparison](docs/dialect.md) matches 358/358 pinned statements and all 36 application queries.
- [x] M12. [Fresh SQL scripts](writer/README.md) and [disposable recovery](docs/transactions.md#one-query-two-answers).
- [x] M13. [Offline WAL checkpoints](docs/wal.md) and [mixed readers](docs/transactions.md#holding-a-read-lock).

- [ ] M14. Application transactions and driver stability.
  - Grow the notes index across a page boundary, then shrink it. Compare edits in both engines on disposable copies.
    Require recovery, locking (`make cursor-demo`), durability and mixed-engine evidence before application writes.
  - Prioritize SQLAlchemy offset-only reads (`LIMIT ? OFFSET ?` bound to -1 and 2) and Cascabel's numbered
    parameters (`?1`, `?2`). Test reused slots and resource limits. Track schema discovery separately.
    Compare `PRAGMA table_info` and `table_xinfo` with SQLite. Test a read-only backend once Rattle's ORM lands.
  - Check the [crash trace](https://github.com/RattleSQL/RattleSQL/issues/4) against the proposed disk model.
    Isolate both [varint failures](docs/varint.md) for [#794](https://github.com/rattle-foundation/rattle/issues/794).
  - [Installed drivers](bindings/README.md#stop-and-retry-a-query) survive SQLite recovery, a blocked commit,
    retry, rollback and [WAL mode changes](bindings/README.md#when-is-it-safe-to-retry). ABI policy remains open.

- [ ] M15. Broader SQL on the same snapshots. Keep views, recursive series and [graphs](docs/cli.md#following-edges).
  - [Compound reads](docs/dialect.md#compound-ordering), [join costs](docs/measurements.md#adjacent-ids)
    and [recording sizes](docs/cli.md#comparing-recordings) are covered by make verify catalogue turso-compare.
    Preserve bound pages for mixed sets, arithmetic and all four join modes.
  - [Grouped index scans](docs/indexes.md) preserve the representative's storage class on descending indexes.
    [Descending range pages](docs/indexes.md#paging-a-descending-index) visit 5 or 6 pages on one million rows.
  - [Sorting combined results](docs/cli.md#sorting-a-combined-result) takes one page across all SELECTs.
    Keep test_union_order, test_union_budget and 5,000 cases in test_union_storage_order. Reproduce the
    [two million candidates](docs/measurements.md#two-million-candidates) with tools/footprint.py --sort.
    [Search](https://rattlesql.dev/coverage.html#library) covers two tracks with the same title across a page break.
  - [Text membership](docs/cli.md#matching-text-with-a-subquery) matches all four union_all.sqltest queries.
    Check 300 collation and storage queries in test_membership_collation and 4,096 generated pages in
    bindings/test_parameters.py. Keep test_membership_payload on both sides of 16 MiB. Run
    make membership on 65,536 distinct titles per input and python3 tools/turso.py for the pinned SQL.
  - [Labels](docs/cli.md#labeling-results) distinguish artists, albums and tracks with the same ID.
    Check 3,072 pages in bindings/test_parameters.py and tagged summaries above the buffer limit with
    test_streaming_summary. Preserve empty aggregate rows and type differences between equal numbers.
  - [UNION ALL](docs/cli.md#combining-queries) streams up to 16 SELECTs when no final sort is requested.
    Check branch-local parameters, aliases, duplicate rows and stopping before a damaged scan with
    test_union_all, test_union_roots, test_union_progress and make bindings-node.
  - [EXISTS and NOT EXISTS](docs/dialect.md#tracks-without-sales) match four additional Chinook requests.
    [Queue counts](docs/dialect.md#priorities-without-jobs) cover indexed IN and EXISTS in make indexes.
  - [Correlated IN](docs/dialect.md#matching-an-album-and-genre) checks two more Chinook queries.
    `make membership` checks one scan per input and peak RSS at the inner limit of 65,536 rows.
  - All 47 pinned [joins](docs/dialect.md#join-checks) and 21,472 generated joins match SQLite.
    [RIGHT and FULL](docs/cli.md#keeping-unmatched-rows) preserve unmatched rows by position. Use ON for both.
    Test both cancellation paths and four Chinook requests. Keep merged names out until they can coalesce.
    [Text prefixes](docs/dialect.md#matching-text-prefixes) work in SELECT, GROUP BY and equality joins.
    Test LOWER and UPPER at 65,536 and 65,537 pairs with `make joins`. Seven requests run in `make catalogue`.
  - [Remainders](docs/dialect.md#track-durations) match both mod() queries. Test 16,384 REAL results
    and signed zeros in test_mod_matrix. Keep the hidden divisor in projections, sorts, groups and covering scans.
    Predicates and FILTER keep both slots. Test primary-key-first storage in test_filter_primary_layout.
    [Album durations](https://rattlesql.dev/coverage.html#duration) compare truncated and exact cutoffs.
    Test both filtered aggregates in test_mod_aggregates. Check 15 remainder queries in make catalogue.
    Leave sin() out. Rattle and SQLite differ at 653 on Linux x86-64 despite matching the five pinned inputs.
  - [Time](docs/dialect.md#time-of-day) matches 5,769 inputs and [dates](docs/dialect.md#calendar-dates) 10,000 shifts.
    Check both true and unknown WHERE with RIGHT JOIN. Revisit decimal Julian text with `auto` on application demand.
  - Constant CASE, COALESCE and IFNULL support lazy evaluation. Check `tests/test_constants.py`.
  - [Derived results](docs/dialect.md#filtering-a-query-result) support outer filters, grouping and sorting.
    The first four B titles need 31 decoded rows. The four longest in the same window need all 100.
    Scalar aggregates over limited results pass 200 comparisons. Preserve the streaming COUNT shortcut.
  - GLOB, integer casts and Boolean bounds match four more WHERE statements. Keep shadowing tests.
  - NOT preserves unknown in table filters. Compare 128 expressions on all 27 truth triples in `tests/test_sql.py`.
  - [Column comparisons](docs/dialect.md#comparing-columns) match three more Chinook queries through both drivers.
  - [Title matches](https://rattlesql.dev/coverage.html#self-titled) compare LEFT, RIGHT and FULL with ON or WHERE.
    Run `make catalogue` and `python3 tools/webcheck.py` for all six plans. FULL drops from 611 rows to 11.
  - [Arithmetic on totals](docs/dialect.md#arithmetic-on-totals) passes 1,800 checks plus 120 signed expressions.
    A further 288 compare leading constants, bitwise operations and shifts on grouped and empty inputs.
  - ORDER BY can calculate aggregate keys without adding columns. Test negative multipliers with NULL.
  - [Group labels](docs/dialect.md#group-labels) join an aggregate with a key in SELECT, HAVING or ORDER BY.
    Compare 8,200 REAL inputs across SQLite versions and seven Chinook queries in both SDKs.
  - [Integer labels](docs/dialect.md#integer-labels) use one printf or format conversion on a constant,
    column or aggregate. Run test_integer_format_flags and check all four labels in `make catalogue`.
  - [Bare columns](docs/cli.md#which-row-supplied-the-maximum) share a group row. Test the three queries
    in agg-functions.sqltest lines 213–229. Verify all 347 winners against ROW_NUMBER in `make catalogue`.
  - [Numbers in text](docs/dialect.md#adding-song-titles) work in grouped SUM, AVG and TOTAL. Keep FILTER
    and DISTINCT before conversion. Compare 1,080 inputs in test_numeric_text_matrix and four Chinook albums.
    Moving windows convert on arrival and departure. See [frame costs](docs/measurements.md#summing-text)
    and `make window-text-scale`. Recheck test_moving_text on both SQLite versions.
  - [Invoice totals](docs/dialect.md#invoice-totals) match across 412 invoices and 2,240 lines.
    Compare integer bounds, compensated REAL addition, ROUND and up to eight HAVING conditions.
  - [Album playlists](https://rattlesql.dev/coverage.html#picks) use CASE on a grouping key or a numeric
    aggregate. Check both complex_result_expression cases in Turso's groupby.sqltest and 288 combinations
    in test_grouped_case_matrix. Verify the two cutoffs and three more catalogue requests with `make catalogue`.
  - Column aliases work in table filters and GROUP BY. Test collisions and aggregate aliases in HAVING.
  - [Title lengths](docs/dialect.md#how-long-is-a-track-title) exercise length in filters and GROUP BY.
  - [Track lists](docs/cli.md#functions-on-aggregate-results) measure length after concatenation in both drivers.
  - [Composer credits](docs/dialect.md#missing-composer-credits) group text equality into NULL, false and true.
  - [Join a subquery](docs/dialect.md#joining-the-largest-albums) on either side. Check 18 Turso cases.
  - [Chained results](docs/dialect.md#two-ctes) pass all 46 subquery cases. Preserve early stops.
    [LIMIT demo](https://rattlesql.dev/coverage.html#limit) checks 14 runs in `make catalogue`.
  - [JSON track lists](docs/dialect.md#json-track-lists) use two index pages for ten IDs, four with titles.
  - [CASE filters](docs/dialect.md#case-filters) match both Turso variants and 330 generated cases.
  - [VALUES batches](docs/dialect.md#a-batch-of-track-ids) keep duplicates and gaps. All 52 SELECT cases pass.
  - [NULL ordering](docs/dialect.md#sorting-missing-credits) works in queries and ordered aggregate inputs.
  - [Four-table joins](docs/dialect.md#track-credits) and multi-key USING match 12 more pinned cases.
    Keep the candidate and copy limits across steps. Check progress stops at each root.
  - [Sorted rowid probes](docs/measurements.md#a-million-rows) cut a 64-request batch from 96 visits to four.
    The same 32 IDs repeated across 4,096 requests still visit four pages. Check 64 and 65 distinct IDs
    with test_distinct_probes. Track 1, its album and artist need three decoded records. Run `make scale catalogue`.
    [Three songs](https://rattlesql.dev/coverage.html#credits) shows four plans with per-table counts.
  - A [second sample](docs/dialect.md#second-sample) matches 422/568. 470 statements test JSON.
    Use `make dialect-extra` with SQLite 3.46+ and JSON. Keep the first 358 queries fixed.
    [COALESCE and IFNULL](docs/dialect.md#missing-composer-credits) support one column per table call.
    [All nine GLOB reads](docs/dialect.md#title-search) match. Filters accept a pattern from another column.
  - [NULL flags](docs/cli.md#checking-for-missing-values) distinguish missing credits from missing tracks.
    [Computed sort keys](docs/dialect.md#missing-composer-credits) support aliases, positions and DISTINCT.
    Test reordered keys, joins and bound operands in test_sort_calculated_keys and test_null_flags.
    [DISTINCT flags](docs/cli.md#removing-duplicates) keep at most nine pairs on table scans.
    Check test_distinct_flags, 600 queries in test_distinct_flag_matrix and 648 pages in test_distinct_flag_pages.
    Compare make summaries, footprint.py --groups and four requests in make catalogue turso-compare.
    [Result ordering](docs/dialect.md#sorting-names) respects NOCASE, RTRIM and BINARY on each key.
    Compare 640 indexed cases in make indexes and seven Chinook queries in make catalogue.
    [Missing credits](https://rattlesql.dev/coverage.html#missing-credits) take three visits, down from 58.
    Test the fallback at 65,537 rows in test_null_sort_prefix. Check six plans in make catalogue.
  - [A million labels](docs/measurements.md#a-million-labels-three-results) sort with three candidates.
    Compare test_top_k_ties, make scale and tools/footprint.py --sort. Preserve full scans and cancellation.
    The three northernmost airfields match in both SDKs. Run make workloads outside the release comparison.
  - [Aggregate comparisons](docs/cli.md#aggregate-comparisons) share the table and subquery projection parser.
    Test paired counts on the four nested requests and the first 100 composer credits in `make catalogue`.
    [Filtered arithmetic](docs/dialect.md#subtracting-filtered-counts) checks 2,048 pairs on both layouts.
    Check test_filtered_pairs and test_arithmetic_preserves_count_shortcut.
  - [Scalar summaries](docs/measurements.md#a-million-rows-one-summary) use one state per COUNT, SUM, AVG or TOTAL.
    Check make summaries on one million rows through the CLI, Python and Node. Keep the buffer for stored
    column extrema, lists and bare columns. Retain cancellation and no partial totals.
  - [Grouped counts](docs/measurements.md#two-groups) split one million rows by one comparison in 25,064 visits.
    Check 0, 1 and NULL in test_streaming_flags. Run footprint.py --groups for RSS.
    [Two comparisons](docs/measurements.md#two-comparisons) can produce nine groups. Test reversed and hidden keys
    in test_streaming_flag_pairs and 288 pages in test_flag_pair_pages.
    Compare three [playlists](https://rattlesql.dev/coverage.html#playlist-lengths) with make catalogue turso-compare.
    [Filtered counts and totals](docs/measurements.md#five-aggregates-per-group) share that scan.
    Check test_streaming_flag_measures and 768 pages in test_grouped_flag_pages. Preserve zero-count groups.
  - [Indexed groups](docs/indexes.md#counting-tracks-per-album) visit 10 pages for 347 albums, versus 58
    on a table scan. Check the [range and IN paths](docs/indexes.md#counting-a-range-of-albums) in make catalogue.
    Run make indexes summaries over a million entries, including 2,632 interior records. Verify 1,025 groups,
    [an offset of 999,995](docs/measurements.md#a-million-groups) and four late winners among 99,994 batches.
    Preserve the limit for a million unpaged groups. Measure RSS with tools/footprint.py --index-groups.
  - [FILTER and WHERE](https://rattlesql.dev/coverage.html#new-tracks) differ on zero-count groups.
    Compare all 77 cutoffs and NULL. Test numeric ties in test_ordered_where_fallback, late cancellation
    in test_group_probe_progress and filtered [comparison arguments](docs/cli.md#counting-comparisons).
    [Mixed summaries](docs/indexes.md#one-track-left) and [required ranges](docs/indexes.md#choosing-a-range)
    share the same scan. Check Event share and Range share in make indexes summaries.
  - [Distinct counts](docs/indexes.md#counting-distinct-albums) handle three inputs differently. Index keys
    use adjacent runs, comparisons use two bits and a physical rowid needs no duplicate set on one table.
    Check test_distinct_rowid_scope, test_ordered_rowid_shadow and test_distinct_summary_progress.
    Verify [the NULL group](docs/measurements.md#counting-the-group-key) and 120,743 distinct IDs in 328 visits.
    Check test_distinct_key_pages (3,024 pages) and test_distinct_rowid_pages (5,184). Compare the 616 rows
    behind the [import demo](https://rattlesql.dev/coverage.html#import-distinct) separately in make turso-compare.
  - [Rowid bounds](docs/indexes.md#resuming-an-import) span key runs, probes and comparison groups.
    Check [77 cutoffs](https://rattlesql.dev/coverage.html#resume) on 27 tracks in six visits.
    Compare [raw and filtered extrema](docs/indexes.md#which-albums-are-finished) before pagination in
    test_having_rowid_pages and test_having_null_pages. For [album sizes](docs/indexes.md#filtering-albums-by-size)
    check the inner AND and NULL endpoints in test_having_ranges and 4,608 pages in test_having_range_pages.
    [Choose album sizes](https://rattlesql.dev/coverage.html#album-sizes) with IN and NOT IN. Check NULLs,
    empty lists and 64/65 items in test_having_lists and 2,880 pages in test_having_list_pages.
    For [missing IDs](docs/indexes.md#matching-a-missing-track-id), compare IS with = and both DISTINCT FROM
    spellings. Check test_having_identity and 4,320 bound pages in test_having_identity_pages.
    [Prioritize albums](docs/indexes.md#which-album-should-finish-next) with separate hidden filters in
    HAVING and ORDER BY. Check test_hidden_filters, test_hidden_filter_pages (2,160 pages) and make summaries.
    In test_hidden_extremum_pages compare 2,376 typed pages and separate 216 refusals for a forced
    non-covering index. Preserve SQLite's aggregate order in test_hidden_extremum_key.
    [Compare two aggregates](docs/cli.md#comparing-two-aggregates) before windows. Check test_having_pairs,
    5,400 pages in test_having_pair_pages and [album credits](https://rattlesql.dev/coverage.html#album-credits).
    [Group and negate HAVING tests](https://rattlesql.dev/coverage.html#credit-rule) with 7,776 cases in
    test_having_truth_tables, 4,500 pages in test_having_alternative_pages and 3,000 in test_having_mixed_keys.
    [Compare IS TRUE with = TRUE](https://rattlesql.dev/coverage.html#credits-true) on album counts.
    Check test_having_truth_errors for shadowed names and test_having_numeric_truth for 1,800 bound pages.
    Test the eight-term limit in test_having_nesting_limits and 8,192 expressions in test_having_nested_truth.
    [Grouped INTEGER keys](docs/cli.md#filtering-by-a-group-key) share the input's slot across both scans.
    Run test_having_group_key_pages and check [five tickets](docs/measurements.md#using-a-ticket-number-in-having).
    In test_hidden_empty_list SQLite 3.46 drops the minimum and 3.53 keeps it.
    [Text keys](docs/cli.md#grouping-invoices-by-state) cover 14 requests and 3,600 pages in test_having_text_key_pages.
    [Country ranges](docs/cli.md#country-ranges) cover 12 requests and 4,608 pages in test_text_range_pages.
    [Text seeks](docs/indexes.md#skipping-a-result-before-offset) read 3 pages for six ranges, including ID filters.
    Check test_text_range_logic (900), test_text_seek_pages (1,296) and test_text_range_rowid_pages (3,600).
  - [REAL bounds](docs/cli.md#tables-and-filters) cover price filters, HAVING and fractional rowid ranges.
  - [JSON reads](docs/cli.md#reading-json) match 330/470. Use `tests/test_json.py` for depth and edit cases.
    [Bound requests](docs/dialect.md#a-batch-of-track-ids) with bare keys and trailing commas pass through json().
    Compare comments, quote escapes and numbers in test_normalize_tokens. Keep version-dependent escapes out.
    Test strict validation and the shared text budget in test_normalize and test_normalize_limits.
    [json_remove](docs/dialect.md#removing-tracks) applies paths in order. Quoted labels and [#-N] work
    across JSON reads. [Path edits](docs/cli.md#editing-json-values) work on aggregates and subqueries.
    Compare ten Chinook edits and lookups through both drivers. Use test_edit_matrix for mixed path sequences.
    [Playlist](https://rattlesql.dev/coverage.html#playlist-cuts) compares three path orders with the original titles.
    [Merge patch](docs/cli.md#merging-json-objects) treats arrays as single values. Test duplicate keys
    and object member limits in test_patch_matrix and test_patch_limits. Compare three Chinook maps.
    [json_each](docs/cli.md#rows-from-json) and json_tree expose eight columns, including id and parent.
    Compare absolute offsets with SQLite 3.45.1, 3.46.1 and 3.53.1 in test_node_offsets and test_parent_links.
    Check five [Chinook requests](docs/dialect.md#a-batch-of-track-ids) and test_each_requests.
    All 31 reads in the pinned json_tree block (3359–3682) match. Test 1,000 levels and 65,536 rows in both SDKs.
    [Two discs](https://rattlesql.dev/coverage.html#discs) checks five starting paths in `make catalogue`.
    Compare path and ID order in the [13-track request](docs/dialect.md#two-discs).
    Reject JSON aggregation over either source.
    SQLite can keep container subtypes through a flattened subquery.
    [Nested extraction](docs/dialect.md#json-track-lists) returns typed scalars and compact arrays and objects.
    Arrows select a fragment or an SQL value. Up to 16 extraction paths share a scan. Run `make json-reads`.
    Recheck numeric arrow operands on SQLite 3.45 and 3.46. Keep pinned samples separate.
    [JSON constructors](docs/cli.md#building-json) retain the subtype in CASE, IFNULL and COALESCE.
    Use test_constructor_subtypes for skipped expressions and test_json_constructor_limits for nested output.
    [Track records](https://rattlesql.dev/coverage.html#records) allow 16 fields. Compare ten IDs on two
    index pages with complete JSON on four pages and a 58-page scan in `make catalogue`.
    [Reading aggregate results](docs/cli.md#reading-a-json-aggregate) supports direct JSON paths. Check
    all eight catalogue reads and tests/test_group.py. Keep raw JSONB unsupported across SQLite versions.
    [Nested lists](https://rattlesql.dev/coverage.html#elements) preserve direct JSON fragments. Test DISTINCT
    on extracted values and agg-functions.sqltest lines 388 and 395. Test both formatting orders on SQLite 3.46+.
    [json_pretty](docs/cli.md#formatting-json) matches 18 pinned reads. Keep it ordinary text.
    Check test_pretty_limits, 1,000 empty levels and four Chinook reads in tools/catalogue.py.
    [Immediate conversions](docs/cli.md#formatting-json) use json() or json_pretty() around jsonb(x).
    Reject raw BLOBs. Test both renderers with a column named jsonb in test_render_jsonb.
    Check 4,000 documents in test_normalize_combinations on SQLite 3.45.1, 3.46.1 and 3.53.1.
  - [Per-album numbering](docs/dialect.md#longest-tracks) matches SQLite in four Chinook queries.
    [Window functions](docs/cli.md#running-totals) match 32/37 pinned window queries.
    Up to 16 calls use independent orders or share a named or inline window. One row buffer serves every pass.
    Preserve SQLite's tie order when ORDER BY reuses an output. See tests/test_window.py and tools/windows.py.
    [A tie for fifth](https://rattlesql.dev/coverage.html#ties)
    compares RANK, DENSE_RANK and COUNT with two frames. Run `make windows` for 26,310 more cases.
    [Scalar windows](docs/dialect.md#counting-summary-rows) see one row for an empty aggregate unless HAVING
    removes it. Check test_scalar_window, 288 generated cases and six Chinook reads.
    [Grouped windows](https://rattlesql.dev/coverage.html#albums) see the groups left by HAVING.
    LAG takes two index pages with and without a CTE. Check both hints and 3,888 typed pages in
    test_indexed_window_types. Keep all 39 surviving groups in the running total in make summaries.
    [FILTER and WHERE](docs/dialect.md#comparing-albums) show eight and seven songs respectively.
    Check 384 cases of modified aggregates beside windows on tables and nested results.
    [Moving ROWS](docs/cli.md#moving-windows) support six aggregates and frame lookups.
    Check cancellation in test_moving_numbers and tied keys in test_moving_extrema.
    [Windows over joins](docs/cli.md#windows-over-joins) compare 1,728 joins and seven Chinook queries.
    [Indexed subqueries](docs/indexes.md#filtering-before-a-join) cut the album lookup from 60 page visits to 6.
    Check four roots and cancellation in test_indexed_join_inputs and test_indexed_join_progress.
    Keep the 65,536-pair limit before LIMIT. Check test_join_window_limits and test_join_window_delivery.
    RANGE and GROUPS start at UNBOUNDED PRECEDING.
    [Named CTE columns](docs/cli.md#reading-a-query-result) work over VALUES, scans, joins and grouped results.
    Outer windows see only filtered inner outputs. The first 100 tracks take three data pages.
    ORDER BY can use a hidden window. DISTINCT keeps the first projected tuple in window order.
    PERCENT_RANK and CUME_DIST use peer boundaries. NTILE takes a positive integer literal.
    [LAG and LEAD](https://rattlesql.dev/coverage.html#neighbors) ignore frame bounds.
    Each argument accepts one arithmetic operation. Check 896 generated queries and eight Chinook requests.
    [Window keys](docs/cli.md#window-collations) inherit BINARY, NOCASE and RTRIM. Explicit COLLATE wins.
    Check 1,344 explicit and 352 inherited cases plus [eight titles](docs/dialect.md#title-spellings).
    Run python3 tools/turso.py for the two text comparators. Keep unknown declarations unsupported.
    FIRST_VALUE, LAST_VALUE and NTH_VALUE accept a [calculated value](docs/dialect.md#track-lengths-in-seconds).
    Check 768 frame expressions and four catalogue queries.
    [Functions on window results](docs/cli.md#functions-on-window-results) run before DISTINCT and final order.
    Check test_window_inspection_budget, 1,080 generated cases, 160 NULL flags and eight Chinook queries.
    [SQL literals](docs/cli.md#sql-literals-and-hexadecimal) preserve group winners. Test embedded zeros
    and reject ambiguous REAL spelling with test_literal_numbers on old and new SQLite. Compare 80 matches in
    [82 queries](docs/dialect.md#window-navigation) with `make dialect-navigation`. Check 15 error cases separately.
    [Conditional values](docs/cli.md#conditional-track-names) use one WHEN on the selected row.
    Check the 16 MiB boundary, 960 generated queries and four Chinook examples with make windows catalogue.
    [ROWS frames](docs/dialect.md#rows-frames) match 36/46 pinned reads. `make dialect-frames` also checks 17 errors.
    ROWS takes constant arithmetic or decimal integer text. Reject negative results, functions and column offsets.
    [Window arithmetic](docs/dialect.md#changes-between-tracks) combines two results or one with a number or column.
    Check 732 pairs and 604 single calls plus 16 Chinook requests. Keep bare ungrouped columns out of groups.
    [FILTER](https://rattlesql.dev/coverage.html#filter) works on six window aggregates. Use CASE on old SQLite.
    Predicate arguments use separate 1, 0 or NULL cells. Check track 12 with SUM and COUNT in `make catalogue`.
    Ordinary FILTER also works with GROUP_CONCAT, STRING_AGG and both JSON aggregates on both tree layouts,
    joins and derived results. Filter before DISTINCT and input ordering. Check tests/test_group.py and
    14 [Chinook reads](docs/dialect.md#counting-long-songs), including six ordered lists on SQLite 3.44+.
    With LEFT JOIN, test the same cutoff in ON, WHERE and FILTER. Keep both sides' hidden columns.
    [Compound lookups](docs/indexes.md#filtering-index-hits) use one indexed equality before testing the rest.
    [Equality lookups](docs/indexes.md#sorting-matching-rows) support ASC and DESC before filters and sorting.
    Compare automatic, forced and full scans, plus an interruption before the first sorted row.
    [Nullable parameters](docs/cli.md#binding-null) work in filters. Test all four IS forms and Boolean
    keywords with test_identity and 1,440 pages in test_identity_pages. Compare 14 unassigned issues and
    977 missing composer credits with make workloads catalogue turso-compare.
    [Result flags](docs/cli.md#sorting-by-a-match) share the filter test. Compare 1,296 bound sorts
    and groups with test_identity_flag_pages, both layouts with test_identity_flags and six app requests.
    [Nullable columns](docs/cli.md#comparing-nullable-columns) work in WHERE, FILTER and ON.
    Check NULL runs and pair limits in test_null_matching and test_null_probe_budget. Compare
    132 bound pages in test_column_identity_pages and 13 invoice, credit and issue requests.
    [Comparison flags](https://rattlesql.dev/coverage.html#compare-credits) share the predicate comparator.
    Check returned values and hidden keys in test_comparison_flags and 624 pages in test_column_flag_pages.
    Match every 1 in the four credit flags against the IDs selected by WHERE in make catalogue.
    [Duration flags](docs/cli.md#sorting-tracks-by-duration) use the same operator on a typed value.
    Check both layouts with test_numeric_flags, 2,592 pages with test_numeric_flag_pages and four
    requests in make catalogue turso-compare. Keep two different limits on the same column.
    [Ranges](docs/cli.md#counting-tracks-in-a-range) and [picks](docs/cli.md#playlist-picks) each cover 810 pages
    in test_range_flag_pages and test_list_flag_pages. Keep the NULL endpoints and the 64-item list limit.
    [Text ranges](https://rattlesql.dev/coverage.html#country-ranges) cover 3,872 pages in test_text_flag_pages.
    Test 12 requests and [a million codes](docs/measurements.md#grouping-by-two-text-comparisons).
    [Download limits](docs/indexes.md#download-limits) keep the same four visits with an OR on size
    and duration. Compare 1,080 predicates across three plans with make indexes and 6,144 bound pages
    in test_index_filter_pages. Keep test_dangling_and_stale_index_entries and test_progress_across_index_and_table.
    [NULL keys](docs/indexes.md#missing-keys) work with payload lookups. Test 1,296 pages with
    test_null_key_pages and three plans on the [issue queue](https://rattlesql.dev/coverage.html#queue).
    Check test_stale_null_key and measure both a deep page and the full result with make indexes.
    Run `make window-scale window-filter-scale` to [widen frames](docs/measurements.md#moving-counts) on 65,536 rows.

- [ ] M16. Transactions beyond the fixed fixture.
  - [Repeated splits](docs/transactions.md#repeated-index-splits) matched across 2,048 restarts and two boundaries.
    Keep [35 resize faults and 28 interrupted queue faults](docs/transactions.md#failed-system-calls).
  - [Named SQL scripts](docs/transactions.md#a-job-queue-with-a-named-index) cover 67 stops on a jobs queue.
    [Shared priorities](docs/transactions.md#tied-priorities) cover 73 more. Both drivers read the interrupted split.
    [DESC](docs/transactions.md#descending-priorities) adds 51 stops. Keep writes disposable until release review.

- [ ] M17. Track compatibility and performance across read-only releases.
  - [x] RattleSQL matches SQLite on 450 [bound queries](docs/dialect.md#three-engines) and 13,415 rows.
    Turso 0.8.4 agrees on 448. Track the two [count pages](docs/dialect.md#paging-through-counts) separately.
    Keep the first 52 queries and 269 rows. [Range counts](https://rattlesql.dev/coverage.html#title-range) use 2 pages.
    Run make turso-compare with the checked CLI, Python, installed Node and pyturso 0.8.4 on disposable copies.
    On the first 358 reads, RattleSQL matches 355 in order and 3 reordered. Turso matches 357 and refuses 1.
  - [x] [Release comparison](docs/release.md#comparing-releases) runs both CLIs on three applications.
    v0.1.0 matches 4/36. v0.2.0 matches 36/36. Run `make release-compare` for SDK installation, typed
    queries, page visits and peak RSS on the catalogue and one million events.
    Measure the published SDK against [release counters](tools/v0.2.0-work.json). Main can change page visits
    and decoded counts independently. The unassigned issue query now decodes 133 records, down from 134.
  - [x] [SDK upgrades](bindings/README.md#upgrading-the-preview) test the public dev1 and local dev2 drivers
    on 16 Chinook reads across [71 snapshots](bindings/README.md#two-readers-one-commit). Run make preview-upgrade.
  - v0.2.0 includes the SDK as a separate preview. No registry releases. Track API and ABI changes explicitly.

## How to iterate

- Pick the smallest end-to-end example that changes a user's result or closes a proof gap.
  Use the fastest relevant feedback loop. Do not turn every edit into a full release rehearsal.
- For new behavior, add a differential test or an explicit rejection case. For risky storage arithmetic,
  prefer a local contract and a counterexample. Recheck the executable after changing proof boundaries.
- A green fast build is useful for iteration. It does not check proofs. Keep checked and observed claims separate.
- The remaining design choices are revisable. Replace a rule if it creates friction without catching mistakes.
  Keep the reason and check close to the code. Keep decisions affecting project scope here.

## Keeping this plan small

- Keep one active milestone, one next action and a check under Now. Replace them when work advances.
  Link durable evidence in docs or tests. Use Git for history. Do not append per-session status reports.
- Keep the plan within 600 lines and 120 Unicode characters per line. Start consolidating near 480 lines.
- To close a milestone, put its outcome and evidence link on the checklist line, mark it done, and move
  any live decisions or unfinished work elsewhere. Run `make compact` and inspect the diff.
  Only indented detail under completed, linked milestones is disposable. Retain the outcome and its evidence.
- Run `make context` after edits. If context is lost, resume from Now and the named test before widening scope.
