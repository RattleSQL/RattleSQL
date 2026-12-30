# Chinook, application workloads and recorded results

- `make optuna-report digits-report order-report article-report` exercises the installed wheel on private
  backups. Pin application inputs by hash alongside shared shadow pins. Block SQLite connections before
  importing each ORM in the candidate and repeat after reopening. Keep the full export separate from
  repeated `make optuna-bench` lookups. Update site/digits.json only via direct_reports.py --digits --record
  after inspecting the refit. Keep the test split out of model selection.
- Keep the Optuna 4 producer separate from the installed reader in `make optuna-report`.
  Compare its own winners after reopening. Use `make long-report` for 10,000 trials. Compare the
  full and compact commands in both driver orders and report process peak RSS alongside wall time.
- Run `make application-shadow` before a release. Pin the image, test modules and package hashes together.
  Compare test IDs and outcomes with ordinary sqlite3. Keep only masked shapes and fixed diagnostics.
  Rank the full counts before truncating. A changed execution count alone can reflect upstream variation.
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
