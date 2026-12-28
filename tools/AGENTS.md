# Local tools and experiment runners

- `setup` pins the community compiler and optional Bazel. Keep binaries and caches in `.local/`.
  Verify hashes before executing downloads. Preserve the local `RATTLE_HOME` override.
- `foundation` checks a separate [preview](../CONTRIBUTING.md#rattle-foundation-preview).
  Use the compiler and sources from the same release. Run `make foundation-check` on the committed tree.
- `build` skips proofs. `bazel` runs checked targets. Pass `--writer` for the fresh-image CLI and `--transactions` for the
  crash experiment. Keep dependencies and entry points aligned with
  [the Makefile](../Makefile). Test cold setup for pin changes and warm rebuilds for dependency changes.
  Stage fast binaries under .local/ and rename after success. Parallel SDK and crash tests can rebuild
  the same transaction binary. A failed build must leave the previous executable in place.
  Finish comparisons against bazel-bin/rattlesql before rebuilding changed sources. Bazel can remove
  that path during linking. For a baseline, copy the checked binary under .local/ and set RATTLESQL_BIN.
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
- `make preview` combines the checked CLI, backup helper and three packages. Keep the older
  `bindings-preview` alias working. Check the executable's bytes, permissions and static linkage.
  Compare library bytes, headers, source modules and notices outside the checkout. Require the
  manifest to verify after use. Replace staged outputs only after each package passes its own checks.
  Keep the install commands in [the guide](../examples/preview.md) aligned with the smoke test.
- Use [the optional runtime test](../bindings/README.md#running-on-glibc-234) to check the oldest
  advertised glibc on a pinned image. Keep mounts read-only. Track host builds and container runs
  separately. Verify the loaded libc version and compare every client with the same SQLite rows.
- `driver_indexes.py` measures actual path reads with strace. Keep schema and header in those totals
  and compare both the returned rows and the page sequence with `make bindings-indexes`.
- `corpus.py` compares pinned public inputs and generated edge cases. Keep downloads optional,
  verify cached files too, and run `make bindings-corpus` to compare the CLI, path and image APIs.
  `make bindings-node-corpus` sends the same statements to a separate Node process. Keep its
  typed transport in [corpus.js](../bindings/node/corpus.js) aligned with the SQLite oracle.
  For cursor_snapshots send one --batch per closed snapshot. Check each path and image result
  against a fresh SQLite cursor, including types, headers, cancellation and end markers. Keep
  sidecar refusals path-only. Run make bindings-node.
  Update [the corpus](../docs/corpus.md) with any fixture or oracle change.
- Keep [the SQL sample](../docs/dialect.md) fixed. Refusals require a diagnostic and no rows.
  Never convert a crash or wrong result into a refusal. Run `make dialect-record` after adding SQL,
  inspect each gain and compare with `make dialect`. Check duplicates and types even when order is
  unspecified. Report different orders explicitly. A pin or selection change requires a new baseline.
  Keep `make dialect-extra` separate. Use SQLite 3.46+ with JSON and run `make dialect-extra-record`
  for the checked comparison. Review named changes in site/extra.json. Never skip a new SQLite error.
  For `make dialect-navigation` and `make dialect-frames`, rebuild the named setup per query.
  Require exact row order even without an outer sort. Review site/navigation.json or site/frames.json
  after its `-record` command. Distinguish invalid starting and ending offsets in FRAME_ERRORS.
  Keep expected errors outside the score. Fetch every SQLite row to catch a late failure, require
  the expected SQLite diagnostic and reject partial CLI output even if an error follows.
- [Catalogue requests](../site/catalogue.json) are a fixed workload. Change a `matched` flag only
  after `make catalogue` reports a new match. Keep SQL and parameters identical across all consumers.
  Bind CLI NULL with `null`, empty text with `text:` and the word null with `text:null`. Keep the three distinct
  in catalogue.arguments and compare the exact typed row sequence even when a result is empty.
  Review `work` counters from the checked CLI on the pinned file. Explain any change before recording it.
  For [ordered searches](../site/search.json) compare both pages with the complete result in order.
  Check the two tracks with identical titles by ID. Keep the scan work separate from retained rows.
  Compare complete title sets in SQLite order before recording [the replay](../site/search.json).
  For ALBUM_PAGES, preserve the explicit table scan and derive both directions and the HAVING page
  from its complete counts. Require 58 Track pages for that scan and 10 IFK_TrackAlbumId pages
  for each automatic query. Keep the three bound pages in make turso-compare.
  For ALBUM_RANGES, compare both hints on the first eight albums and check each root. Reversed bounds
  skip the index. A plausible range past the last key must still seek. Keep both in make turso-compare.
  For [imports](../site/imports.json), check all six views at every cutoff through the CLI and both SDKs.
  WHERE keeps exactly the nonzero FILTER counts. Share the numeric replay with SUM only after comparing
  every result. Compare AVG and TOTAL as REALs before rounding for display. At a NULL cutoff preserve
  NULL for AVG and 0.0 for TOTAL. Require two index visits even when WHERE returns no rows.
  Check TRACK_ANSWERS separately. Only a partly imported album has two distinct answers.
  Derive all four IMPORT_SPLIT counts from FILTER. At track 3 albums 1 and 3 overlap, tracks never do.
  For RESUME_TRACKS compare all 77 cutoffs with the 27 displayed IDs in album order. Require six visits
  on the album index. The next ID can be on a different album from the next index entry.
  In IMPORT_CHECKS require the eight albums to split into two complete and six unfinished at track 10.
  Check the Track table root for the comparison groups and the album index for grouped ID bounds.
  For NEXT_ID_TESTS compare the same SQL with NULL and 11. Among the eight albums IS NOT 11
  keeps the two completed albums that != 11 drops. Match the full split with IMPORT_CHECKS.
  In HIDDEN_FILTERS compare projected IDs with IMPORT_CHECKS. At track 22 the next ID belongs to album 5,
  but album 7 needs the fewest tracks. Verify both orders using the same 76 entries.
  CREDIT_COUNTS needs Composer from Track. IMPORT_PAIRS needs only the album index. Keep those roots
  distinct and compare site/albums.json with the same ordered rows for complete, partial and missing credits.
  IMPORT_CHOICES checks the complement of each split in HIDDEN_FILTERS. Keep a small album that
  qualifies on the left and albums with a NULL left side that qualify on the right.
  CREDIT_LOGIC must move only album 38 when the minimum covers both choices. Check each complement.
  In IMPORT_LOGIC, a missing minimum stays unknown under NOT. Keep the empty results and column headers.
  In CREDIT_TRUTH keep seven albums for IS TRUE and none for = TRUE. Test both links in webcheck.py.
  In IMPORT_TRUTH, NOT on a missing minimum must drop the album while IS NOT TRUE keeps it.
  ALBUM_KEYS must agree across hidden keys and aliases on the album index. Compare the two counts for
  albums 5 and 8 with the corresponding rows in large albums by id. Keep all 76 entries in the measurement.
  For INVOICE_KEYS require the IS NOT page to equal the NULL group followed by the <> page.
  Compare site/states.json against those rows and the empty NOT IN. Test all four in check_billing_states.
  COUNTRY_BANDS compares WHERE, HAVING and FILTER. The two one-sided NOT BETWEEN results must concatenate
  to the complement of the closed range in country order. Count 412 invoices across both sides.
  In BILLING_FLAGS compare the same counts to projected 0, 1 and NULL groups. Replay all five COUNTRY_FLAG
  inputs from site/bands.json in check_country_ranges. Reversing the bounds must leave one false group.
  In ALBUM_BANDS check both one-sided NULL bounds against the complete NOT BETWEEN result.
  In ALBUM_PICKS compare the six SIZE_LISTS queries and three nullable next IDs. An album absent
  from both IN and NOT IN gives NULL. Check all six states in webcheck.py against the recorded rows.
  Share matrix.arguments across CLI measurements so a bound NULL reaches the engine as null.
  In UNIQUE_TRACKS keep the duplicate and NULL album picks. Verify three albums and 27 tracks.
  For albums 1–8 compare both counts against the forced index and the 3,503-row scan.
  Count only fixed requests in make turso-compare. Keep the Requests table in docs/dialect.md in sync
  with check_request_table. Compare all 616 ALBUM_SPLIT rows separately.
  Match per-album flags and counts against FILTER in make catalogue. A partial album has two ones.
  Keep the four-row TrackId scan and forced 76-entry index control. Both visit two pages, on different roots.
  On the same 76 tracks compare AVG with AVG(DISTINCT ...) over the entire range. Check one track left,
  unknown input and no albums separately. Match the scan and forced index to the automatic result.
  Keep replay IDs distinct from catalogue names converted to hyphens. Test both links in webcheck.py.
  Match the playlist length replay in search.json against all three PAIR_FLAGS queries. Preserve NULL
  separately on each axis and include zero missing credits. Exercise the radio keys with webcheck.py.
  The 53 shared titles include TV episodes. Check both credits before changing the Greatest Hits example.
  In turso_compare.py keep the unpaged UNION ALL control and both LIMIT cases on fresh copies.
  Compare the published counts.json values with SQLite, both SDKs and the pinned wheel. Distinguish
  different rows from refusals, including an empty successful result. Never add either to the matches.
  For the album sequence compare rows and headers between both SQL forms. Check each root against
  sqlite_schema. The indexed subquery has to fetch track names before the album lookup.
  For long songs check the same four rows and both trees with automatic and forced plans. A skipped
  track still costs a table read when duration determines whether it qualifies.
  Keep supplemental queries separate from the original 16. Check derived results, column comparisons,
  aggregate arithmetic, EXISTS and correlated IN on every run. Ordered lists need SQLite 3.44+.
  For [outer joins](../site/artists.json), verify the 11 pairs and every unmatched artist and album
  by position. Compare aggregate counts separately. Replay LEFT, RIGHT and FULL with ON and WHERE
  in webcheck.py. Keep all six queries on the same 622 records.
  For the unsold count check both tables, one index, both forced indexes and the automatic plan.
  Keep the SQL and page counts in [the plan comparison](../site/unsold.json) in that order.
  Verify the recorded result and decoded count with `make catalogue` before changing the page.
  For [track credits](../site/credits.json), check each root against sqlite_schema. Preserve the
  shared-album and absent-key cases. A repeated result need not cost another lookup.
  For missing credits, compare both rowid directions with the title sort and the first 64 tracks.
  Keep the latter case short of three missing credits. Check the fallback ID and every page count
  in credits.json and webcheck.py. Compare the album 85 sort under all three access paths. Require
  identical rows and verify index and table visits separately before publishing the total.
  Check every limit in [the track grid](../site/limits.json) against the complete ordered prefix.
  The grid assumes IDs 1–100 in scan order. Recheck that assumption before changing the sample.
  Compare both driver sources and CLI statistics with `make catalogue` before reporting their costs.
  Exclude schema traversal and distinguish logical page visits from disk I/O. Compare [the rows](../site/rows.json)
  with SQLite, including headers when the result is empty. Keep Chinook attribution with the published data.
- In turso_compare.py, run check() against a table on a disposable snapshot. Constant-only SELECTs
  lack the page statistics required by catalogue.measure. See the midnight case in clock_reports.
- Use the same `catalogue.measure` checks for [issues and airports](workloads.py). Keep previous requests
  fixed. Run `make workloads-record`, inspect results and counters in `site/workloads.json`, then run
  `make workloads` on the recorded report. The first failed request must never hide a later wrong answer.
- `make music` measures the path API in fresh Linux processes. Compile the example with strict TypeScript,
  verify every result outside the timer and report whole-process peak RSS. Keep the
  [measurement notes](../docs/music.md) tied to the engine revision, host and warmup count.
- `make release-compare` runs archived builds without compiling main. Pin each download by digest
  and verify the SDK's CLI against its standalone release. Expand only the fixed application inputs
  for v0.1.0. Compare with the bound SQLite query and check the published SDK with real parameters.
  Keep [v0.2.0](v0.2.0-work.json) and [v0.2.1](v0.2.1-work.json) counters fixed to each tag's
  site/catalogue.json and site/workloads.json. Install each SDK separately and check the snapshots stay unchanged.
  When main changes a plan, verify both `make workloads` and `make release-compare` independently.
  Keep per-process peak RSS separate from logical page visits. Recheck [the table](../docs/release.md#comparing-releases).
- Generate [the release replay](../site/versions.json) from the 24 fixed cases in features.py. Use the
  downloaded CLIs to check matches and refusals per query. Keep main separate from the published versions.
  Check all selections, row order and highlighted squares with `python3 tools/webcheck.py`.
- `make compatibility` runs both CLIs and the installed drivers against the same files.
  Verify the released archive against the [pinned digest](../docs/release.md) before extracting
  the executable. Test the preview from its extracted directory. Check refusals
  before recovery. Only the test owns the temporary crash directory and its journal.
- `snapshot_demo.py` must show three distinct views of a WAL transaction. Force uncommitted frames
  to spill before taking the first backup. Only SQLite opens the live source. Use child processes
  for extra file descriptors so the writer retains its locks. Run `make snapshot-demo compatibility`.
- `mutation.py` requires a successful baseline and a failure on the intended proof clause.
  Mutate copies. A stale source match, missing compiler or unrelated failure must not pass.
  Each random package has a separate bazel-bin tree. Remove only that run's new output after the build,
  keeping .local/mutation-*.log for diagnosis. Compare bazel-bin/mutation_* before and after make mutation.
  `make counterexample` separately runs two rejected copies without proofs on disposable inputs.
  `make writer-test` runs the separate `--writer` check on a copy of the writer after its baseline.
  `make crash-counterexample` checks the transaction baseline and replays the rejected WAL,
  rollback and sync rules. For just the WAL, run `make wal-counterexample`. Check the named goal,
  [recording](../site/wal.json) and full checkpoint images at all three lengths. Keep only the last
  five bytes of the frame and the optional zero in the recording. Earlier free space can vary by SQLite version.
  Keep the decoder witnesses in sync with [the website](../site/index.html) and the proof documentation.
- `turso.py` verifies pinned excerpts without running upstream code. Keep that network check optional.
  For `make turso-compare`, pin the wheel separately from the SQL sample. Pass only disposable copies
  to the isolated worker. Even opening a database can change its journal mode. Check test_dialect,
  verify column names and typed rows, and require the exact known refusal. Review all changed outcomes
  against SQLite before updating docs/dialect.md or the website. Keep the original 52 requests fixed.
  For the composer comparison, check all projected values against site/comparisons.json in make catalogue.
  Compare the track IDs for each true result with the corresponding WHERE. Keep NULL separate from 0.
  Compare all titles on the NOCASE copy, including the rows omitted from the spelling demo.
  Build indexed titles separately with BINARY. Match each page against NOT INDEXED and INDEXED BY by_title.
  Count only automatic plans in turso_compare.py. Use TITLE_CUTS to verify the five copies of each
  endpoint and all four totals in site/intervals.json. Keep the cumulative controls outside the totals.
  Keep the full compound-select-orderby file separate. Include constant SELECTs without @setup.
  Check all 63 reads and four invalid diagnostics in the CLI and both SDKs. Test changes in test_sql.py.
  Compare site/rates.json to the bound recording queries in catalogue.py. Keep byte counts and
  milliseconds exact. Check the 25 kB/s filter against the original rows for each song. For album
  lengths compare automatic and forced index roots with a full scan. Keep the ten candidates fixed.
  For download limits check all three plans. On album 85 the last page needs both tests, then only
  duration, then only size. Check candidates before OFFSET with tools/indexes.py.
  Keep names in sequence_reads unique across catalogue groups. Assert both Track scans separately
  for the ID comparison. The rate filter must retain the same Album probes as the unfiltered title.
  For site/parentheses.json compare all ordered rows on both SQL forms before sampling three for display.
  Keep the miss and the track, album and double matches. Check both roots and all eight keyboard states.
  In site/radio.json preserve the track ID tie break. Test every slider step with webcheck.py,
  including the two 127 ms gaps at 3:15. Render the same limit and duration in the SQL.
- `package.py` takes the checked executable and the pinned runtime's notices. Follow
  [release staging](../CONTRIBUTING.md) and test the extracted files before publishing.
  Keep cli_reference shared with the SDK preview. Release guides link to tagged docs. Check local
  links from the extracted directory and verify that the two archives contain the same executable.
- `c_kit.py` uses the same deterministic archive writer as the CLI. Check the relocated example
  with `make bindings-kit`. Use `inspect_library` on both native libraries. Keep dependency names,
  loader paths and the maximum required glibc symbol version aligned with the supported Linux builds.
- `python_wheel.py` shares the pinned notice inventory. Keep wheels under .local/wheels/ and
  stage only after installation and removal in an isolated venv. Check `make bindings-wheel`.
  Preserve the platform tag and document CPU and glibc restrictions the tag cannot express.
- `node_package.py` verifies the header archive before reading it, even from cache. Install the
  local package offline and without lifecycle scripts. Stage only after the external consumer passes.
  Run `make bindings-node` with RATTLESQL_TSC set for the additional type checks.
- `binding_upgrade.py` checks the last integer-only packages against the new library before installation.
  Check both source digests and the Node bridge imports. Two incompatible builds share the dev0 version.
  Keep old package versions fixed to the tested Git revision. After a version change test both drivers
  in new processes with `make bindings-upgrade`. Require a catchable import error when the old
  library lacks a symbol required by a new driver. Update the examples in both package guides.
  Run make preview-upgrade against release_compare.sdk_archive(), never a local build of dev1.
  Verify both directions with the same typed query. It must distinguish a driver upgrade from an
  engine upgrade. Check each package against the intended library bytes, even if versions match.
  Keep v0.2.0 refusals before column delivery and compare both APIs against typed SQLite rows.
  For upgrade_cases, send only paths before recovery. Assert RSQL_OPEN and no columns or rows.
  Compare both files before SQLite reopens the same path. Keep the committed control.
  Compile test_consumer.c beside a copy of each header so its quoted include cannot select the wrong one.
  Verify loader resolution in fresh processes for both libraries. Preserve v0 and v1 cancellation checks.
  Carry 64-bit IDs through node_corpus.tagged. Keep the 16 catalogue reads on a separate pinned copy.
- `driver_bench.py` and [the Node harness](../bindings/node/bench.js) measure complete API calls.
  Validate rows first. Keep streaming counts separate from collection and compare the two Node
  collection paths on identical outputs. Run `make bindings-bench`.
- `webcheck.py` checks keyboard interaction, narrow screens and shareable replay URLs with Playwright.
  Keep it optional. Test local files first. After Pages deploys, run with `--live` to compare the
  public bytes against tracked site files before replaying the demos. Never request untracked paths.
  Read expected balances from the recorded executions and check the address after each state change.
- `context.py` is a fast, offline check. Keep it usable before toolchain setup. Test both positive and
  negative paths when changing guide discovery or plan compaction.

When a command changes its inputs, output or cost, update the narrowest affected guide and its documented example.
