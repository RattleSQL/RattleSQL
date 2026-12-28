# Matrix, page reads, window queries, joins and indexes

- `matrix.py` owns the small comparison fixture. `trace.py` checks page reads. `projection.py` counts
  whole pages and four-byte overflow links separately.
  `scale.py` measures a separate million-row workload. `footprint.py` uses `peak.c` to measure only
  the native CLI's peak RSS. Keep `make membership` separate from the v0.1.0 workload. Check each
  input tree against dbstat and compare counts with SQLite before reporting memory. All honor `RATTLESQL_BIN`. Keep the 512-byte and 4 KiB fixtures distinct.
  For title membership, reverse the sources to change the left collation. Assert the matching counts
  and one visit per data page. Include the two NOT IN composer lists from credits.json in both
  catalogue.py and turso_compare.py. Keep the NULL case separate from the empty artist list.
  In scale.py, hold the 32 distinct lookup keys fixed between VALUES and the longer JSON batch.
  Compare every position and NULL before checking page visits. More rows still cost parsing and output.
  The 4 KiB summary fixture feeds make scale, make summaries and footprint.py --summary.
  For grouped flags compare unequal counts at 65,536 inputs, one row beyond and a million rows.
  Check the page visits and both SDK paths. Keep two FILTER counts as a control. For GROUP_SUMMARY
  the middle group must survive a zero filtered count. PAIR_SUMMARY groups in reverse projection order.
  Keep the duplicate and NULL picks. DISTINCT_PAIRS and PAIR_BOUNDS must return the same four keys
  and page counts. In PAIR_BOUNDS only the group containing ID 1 has no next ID. Test both HAVING
  conditions in make summaries. Measure the full groups with footprint.py --groups.
  In Distant IDs keep ON independent of the exact IDs so only the two WHERE terms enable seeks.
  Check one decoded record per input and compare the labels and gap in both SDKs.
  For adjacent IDs, keep the key offset at two because the fixture uses odd rowids. Compare reads
  on both roots below and above 64 distinct keys. Compare BETWEEN with two required inequalities
  and include duplicate and absent IDs in the sparse list. Check all five credit comparisons in make catalogue.
  Compare the same 65,536-row prefix on both builds. Keep driver image copies out of CLI RSS.
  Use the same 4 KiB fixture for footprint.py --sort. Keep labels increasing so a descending sort
  replaces every candidate after the heap fills. Vary OFFSET while holding output at three rows.
  For repeated prefixes, keep the second input a filtered full scan. Check both roots and all three outputs.
  For --compound keep all inputs identical across cases. Check the number of complete scans
  with dbstat, including none on an empty inner page and all 8 or 16 on an outer LIMIT 1.
  In the Chinook inventory keep the same roots, page visits, typed counts and ranking for
  both label positions. Use COUNT(column) as the control. Check every chosen column is populated
  before comparing the decoded counts in site/search.json for all 11 tables. Run make summaries
  and tools/scale.py --count-baseline with the previous checked CLI for the million-row comparison.
  In workloads.py keep northern airfields and issue queues outside the release score. Check the queue
  demo against all three plans. Compare index entries and table rows separately. More visits can coexist
  with fewer decoded records. Run make workloads and use make workloads-record only after reviewing changes.
  Change expected counts only after explaining the difference in [measurements](../docs/measurements.md).
- In `json_reads.py`, alternate the two filters and check the exact typed IDs and equal page visits
  outside the timer. Keep elapsed time descriptive. The last predicate must be evaluated for every row.
- In `windows.py`, break ties in the final order and in row_number, but retain them for aggregate
  frames and ranks. Keep mixed storage classes and compare every typed result without tolerating refusals.
  For moving MIN/MAX check against CASE as well. SQLite 3.45.1 and 3.46.1 can ignore FILTER there.
  Keep the runtime probe and run the native comparison where it works. Preserve exact type checks.
  Give ROWS and NTILE a unique ordering key when comparing individual rows. Keep ties in RANGE,
  GROUPS and relative ranks. Include singleton partitions and more buckets than rows.
  For frame lookups compare every storage class. Vary the ordinal independently of the value
  expression and include frames with no target. Use a total order for ROWS, then test tied
  RANGE and GROUPS boundaries separately on unindexed data in tests/test_window.py.
  In window_cases let the condition differ between the current and target rows. Use a non-NULL
  default to distinguish a missing target from a NULL branch. Check all five functions with make windows.
  For grouped windows vary HAVING before the frame and keep mixed INTEGER and REAL keys.
  Include hidden extrema. They can change the type of the key returned to the caller.
  For derived windows vary the inner page, outer WHERE, partition and order independently.
  Order DISTINCT by the full output tuple. Adding a rowid to that tuple prevents duplicate removal.
  Keep the interleaved cases on unindexed tables. They intentionally compare exact SQLite tie
  order when output positions and hidden sort keys interact. Preserve the seeds and row order.
  Keep title experiments on a disposable copy. Generate spelling.json from the two window counts and
  minimum IDs after all clients match SQLite. Display those groups directly without folding in JavaScript.
  Recheck ties.json, neighbors.json, around.json, albums.json, elements.json and filter.json in `make catalogue`.
  Verify changes.json alongside neighbors.json. Match track IDs and names, the initial NULL and every signed
  difference in milliseconds. Check the exact row set marked on the track strip for each mode.
  Follow jumps.json by returned track ID. Full minutes count positions on the album. IDs have gaps.
  In filter.json check SUM and COUNT against the same frame. Track 11 contributes zero to SUM and one
  to COUNT. Only FILTER crosses it out, and only WHERE brings in track 1 at track 12.
  For totals.json, compare all three queries on each album. Use SQL for contributions and running sums.
  Match track IDs and titles across both lists. The final window sum must equal the ordinary nonempty sum.
  The empty album has NULL for SUM and AVG but 0.0 for TOTAL. Test all four selections in webcheck.py.
  For the track records, compare both complete JSON strings, the ID projection and the first and last
  titles. Count UTF-8 bytes before CLI escaping. Keep the plans on the same album and exclude schema reads.
  Compare typed results from each client. Check highlighted SQL and keyboard choices in webcheck.py.
  Replay both playlist cuts on a copy of the ordered titles. Check every retained position against the
  SQL result. The playlist demo requires unique titles and a fixed first album. Check that fragment IDs
  stay unique after loading the catalogue. Request names also create IDs.
  For discs, compare both halves with the full request including absolute paths. A missing track
  keeps its path and a NULL title. A missing root skips Track entirely. Check all five roots in webcheck.py.
  For `window_scale.py`, rotate frame widths and verify counts, sums, extrema, types and page visits
  outside the timer. Report timing variation. Keep timing out of pass or fail decisions.
  In filtered runs, keep v equal to i except where NULL. SQLite aggregates v to check guarded rowids.
  For predicates, compare SUM(test) with filtered COUNT(*) and COUNT(test) with COUNT(v). Every frame must
  have at least one known input or the first pair can disagree. Keep a false input to distinguish the pairs.
  For numeric text, keep the four encodings on one row. Check SQLite storage classes separately even
  where integer and REAL totals compare equal in Python.
  Compare COUNT(*) with COUNT(v). Both must produce one result for every row, including skipped inputs.
- Keep [joins.py](joins.py) independent of the pinned SQL sample. Require an exact match on all
  generated reads within the pair limit, with unique pair ordering for non-aggregate queries. Run `make joins verify`.
  In window_joins keep (v,w) unique even for unmatched rows. Partition on each side separately
  and break ties before positional lookups. Check all eight schemas on each supported SQLite.
  In prefix_limit keep the expression indexes for SQLite. RattleSQL must scan each input once, match every
  pair at the limit and reject the next pair before returning the count. Compare visits for both case mappings.
- `indexes.py` must verify both roots and results. Specify a tie breaker when testing order.
  Keep [the access path comparison](../docs/indexes.md) current with changes to the fixture or planner.
  Reuse group_fixture, group_pages and distinct_counts for make indexes, make summaries and footprint.py --index-groups.
  Compare distinct counts to a forced SQLite table scan. The NULL ticket contributes only to count(*).
  Count interior entries in both directions. Check the entire category interval against NOT INDEXED
  before checking the five-row pages. Keep the NULL ticket on the descending page
  and the four largest batches at the end of their index. Require replacement across the OFFSET boundary.
  Ticket slice excludes 370 IDs at both ends before OFFSET. Check both boundaries and the entire index walk.
  Text codes must end in '' then NULL. Hidden code drops '' under LIKE. Code range must cross
  the excluded interval on the same page. Compare all three to by_code in dbstat.
  Code flags uses the events table. Count only leaf records there and every entry in the Code totals index.
  For Code seek compare all ten codes with a forced scan, then skip five in reverse order in both SDKs.
  At T000010, Code < and Code <= must differ by one entry. After OFFSET 4 only Code < reaches empty text.
  In Code skip, exclude ID 500001 before OFFSET 4. Check the fifth eligible ID against a forced table scan.
  Iterate with make text-seeks. Keep code_pages in group_pages so make summaries replays the same requests.
- `driver_indexes.py` measures actual path reads with strace. Keep schema and header in those totals
  and compare both the returned rows and the page sequence with `make bindings-indexes`.
