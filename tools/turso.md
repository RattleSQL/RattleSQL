# Corpus, SQL sample and pinned Turso comparisons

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
- `make turso-extra` compares the same typed rows against the pinned wheel. Keep SQL errors distinct from
  different rows. A partial answer must stop the comparison. Test test_turso_fetch_errors offline.
  Review `tools/turso_extra.py --verbose` on both SQLite versions before updating the reported JSON counts.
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
