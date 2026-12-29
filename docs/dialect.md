# Which SQL queries work?

[`make dialect`](../tools/dialect.py) compares RattleSQL and SQLite on 358 read statements.
The [corpus](corpus.md) exercises seven supported patterns on 13 tables. Here the SQL varies
and the data stays fixed. Neither test estimates how many applications will run.

On the [development branch](https://rattlesql.dev/coverage.html) all 358 statements
match SQLite 3.45.1, 3.46.1 and 3.53.1. Of those, 355 match in order and three return the same
rows in a different order. The sample includes constant expressions.
The sample covers 52 SELECT cases, 103 WHERE cases, 29 sorts, six offsets,
47 joins, 31 GROUP BY cases, 44 aggregate cases and 46 subqueries.
A separate [test](../tests/test_constants.py) compares 3,600 nested expressions, including
both forms of CASE, COALESCE and IFNULL. It checks the type as well as the value of each result.
[GLOB tests](../tests/test_sql.py) compare 900 generated patterns on 220 values against SQLite,
including brackets, Unicode and zero bytes. The same suite checks 128 combinations of NOT, AND
and OR on all 27 triples of true, false and NULL. These tests stay outside the 358 statements.
The [subqueries](cli.md#reading-a-query-result) include counting distinct ages and
applying `upper` to a label built by `concat` in a common table expression.

## Three engines

[Compare](https://rattlesql.dev/coverage.html#engines) RattleSQL on main, SQLite 3.53.1 and
[pyturso 0.8.4](https://pypi.org/project/pyturso/0.8.4/). RattleSQL matched SQLite on
**450 parameterized queries** and 13,415 rows. Turso matched 448 queries and 13,411 rows,
including all 3,503 titles. Two [pages of counts](#paging-through-counts) differed.

Two checks run separately. All three engines agreed on the 616 per-album rows
across 77 positions of the [import slider](https://rattlesql.dev/coverage.html#import-distinct)
and on four [cumulative title counts](indexes.md#seeking-a-range-of-titles).

| Requests | Queries | Rows |
|---|---:|---:|
| [Chinook](../site/catalogue.json) | 16 | 90 |
| [Issue tracker](../site/workloads.json) | 10 | 45 |
| [Airport directory](../site/workloads.json) | 10 | 33 |
| [Chinook windows](#changes-between-tracks) | 16 | 101 |
| [Window collations](cli.md#window-collations) | 6 | 41 |
| [Sorting names](#sorting-names) | 7 | 28 |
| [Track lengths](#track-lengths-in-seconds) | 4 | 9 |
| [Functions on window results](cli.md#functions-on-window-results) | 4 | 14 |
| [Window literals and positions](#window-navigation) | 4 | 14 |
| [Windows over joins](cli.md#windows-over-joins) | 7 | 25 |
| [Conditional track names](cli.md#conditional-track-names) | 4 | 16 |
| [Combined queries](cli.md#combining-queries) | 5 | 19 |
| [Labels](cli.md#labeling-results) | 8 | 16 |
| [Matching titles and credits](cli.md#matching-text-with-a-subquery) | 8 | 17 |
| [Ordered searches](cli.md#sorting-a-combined-result) | 10 | 34 |
| [Title sets](cli.md#matching-titles) | 15 | 7,193 |
| [Mixed operators](cli.md#keeping-duplicates-at-the-end) | 6 | 348 |
| [Counting and paging combined results](cli.md#counting-a-page) | 6 | 9 |
| [Airtime](cli.md#filling-a-radio-slot) | 10 | 32 |
| [Searching a track or album](cli.md#one-track-or-207) | 8 | 828 |
| [Download limits](indexes.md#download-limits) | 4 | 11 |
| [Issue owners](cli.md#binding-null) | 5 | 19 |
| [Issue queues](indexes.md#missing-keys) | 5 | 13 |
| [Composer credits](cli.md#binding-null) | 5 | 10 |
| [Credit flags](cli.md#sorting-by-a-match) | 4 | 16 |
| [Owner flags](cli.md#sorting-by-a-match) | 2 | 8 |
| [Owner audits](../tools/workloads.py) | 2 | 8 |
| [Comparison flags](https://rattlesql.dev/coverage.html#compare-credits) | 4 | 23 |
| [Duration flags](cli.md#sorting-tracks-by-duration) | 4 | 28 |
| [Range flags](cli.md#counting-tracks-in-a-range) | 6 | 28 |
| [Playlist picks](cli.md#playlist-picks) | 6 | 30 |
| [Playlist lengths](https://rattlesql.dev/coverage.html#playlist-lengths) | 3 | 10 |
| [Distinct flags](cli.md#removing-duplicates) | 4 | 8 |
| [Tracks per album](indexes.md#counting-tracks-per-album) | 3 | 17 |
| [Album ranges and selections](indexes.md#counting-a-range-of-albums) | 6 | 23 |
| [Track filters](indexes.md#which-albums-have-no-new-tracks) | 14 | 99 |
| [Album totals](indexes.md#counting-distinct-albums) | 5 | 5 |
| [Import progress](indexes.md#one-track-left) | 5 | 5 |
| [Track progress](indexes.md#choosing-a-range) | 4 | 4 |
| [Resuming an import](indexes.md#resuming-an-import) | 7 | 7 |
| [Checking completed albums](indexes.md#which-albums-are-finished) | 11 | 28 |
| [Matching a missing track ID](indexes.md#matching-a-missing-track-id) | 12 | 38 |
| [Prioritizing unfinished albums](indexes.md#which-album-should-finish-next) | 11 | 31 |
| [Missing album credits](https://rattlesql.dev/coverage.html#album-credits) | 5 | 17 |
| [Comparing import counts and endpoints](cli.md#comparing-two-aggregates) | 5 | 19 |
| [Choosing albums with OR](cli.md#combining-having-conditions) | 5 | 28 |
| [A 14-track minimum](https://rattlesql.dev/coverage.html#credit-rule) | 5 | 17 |
| [Grouped and negated import checks](cli.md#parentheses-and-not-in-having) | 5 | 8 |
| [Any credit or exactly one](https://rattlesql.dev/coverage.html#credits-true) | 5 | 16 |
| [Zero and missing track IDs](cli.md#testing-an-aggregate-for-zero) | 5 | 5 |
| [Album IDs and counts](cli.md#filtering-by-a-group-key) | 5 | 13 |
| [Grouping invoices by state](https://rattlesql.dev/coverage.html#billing-states) | 14 | 65 |
| [Country ranges](cli.md#country-ranges) | 12 | 66 |
| [Counting matches, misses and unknowns](https://rattlesql.dev/coverage.html#country-ranges) | 12 | 24 |
| [Unique tracks and albums](indexes.md#counting-distinct-albums) | 6 | 8 |
| [Filtering albums by size](indexes.md#filtering-albums-by-size) | 5 | 12 |
| [Choosing album sizes](indexes.md#choosing-album-sizes) | 9 | 33 |
| [Issue assignments](cli.md#comparing-nullable-columns) | 5 | 27 |
| [Billing states](cli.md#comparing-nullable-columns) | 4 | 13 |
| [Adjacent track credits](cli.md#comparing-nullable-columns) | 4 | 14 |
| [Numeric filters](cli.md#filtering-on-a-calculation) | 10 | 19 |
| [Recording sizes](cli.md#comparing-recordings) | 6 | 22 |
| [Ranking tables](cli.md#ranking-tables) | 5 | 39 |
| [Counts with and without LIMIT](#paging-through-counts) | 3 | 7 |
| [Title spellings](#title-spellings) | 1 | 3,503 |
| [Indexed title ranges](indexes.md#seeking-a-range-of-titles) | 18 | 59 |

The [title queries](https://rattlesql.dev/coverage.html#title-sets) compare whole sets as well as pages.
There are 3,551 distinct titles across albums and tracks. The 53 shared titles,
294 album-only titles and 3,204 track-only titles account for every one.
The check includes all rows from each request, so a title can count in several queries.

The first four groups preserve the original 52 queries and 269 rows.
The same results held with SQLite 3.45.1 and 3.46.1 as the reference.

The [runner](../tools/turso_compare.py) uses the checked CLI and both file and in-memory
APIs in Python and an installed Node package. The drivers also check column names.
For example, the missing track returns the names of four columns and no rows.

On a separate set of 358 reads from [Turso’s tests](../third_party/turso/README.md),
the two engines differed in four places. These counts held with SQLite 3.45.1,
3.46.1 and 3.53.1 as the reference.

| Engine | In SQLite order | Same rows in another permitted order | Refused |
|---|---:|---:|---:|
| RattleSQL CLI | 355 | 3 | 0 |
| Turso 0.8.4 | 357 | 0 | 1 |

Three queries leave the order unspecified. The fourth places a RIGHT JOIN after
a FULL JOIN. Turso 0.8.4 reports a parse error. SQLite and RattleSQL return
one row containing zero. See [the query and its controls](#time-of-day).
These counts describe the selected queries and versions only.

Run `make turso-compare` on Linux x86-64 with the [build tools](../CONTRIBUTING.md),
Node, npm and CPython 3.10 or newer. The first run downloads a 28 MB wheel.
The [digest](../tools/turso_compare.py) pins the executable independently of the test files.
The wheel runs in an isolated Python process without a system install. Opening a database
with Turso can switch it to WAL mode, so each run gives Turso a fresh copy and discards
it with its sidecars. A partial result or unexpected error fails the run.

## Recursive pages

For a [series](cli.md#recursive-integer-series) from 1 to 10, what happens
when the offset is 9 and the limit is 2? Only **10** remains. An offset of
10 returns no rows, with the same column name. `make turso-compare` checks
these pages, two full pages and a zero limit against SQLite through the CLI,
Python, Node and pyturso 0.8.4. It also runs two [Turso alias queries](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L632-L661).
Both return 1 through 4 under the column name `x`, even when the recursive
queue orders by the seed alias descending.

The pinned Turso test `recursive-cte-dependency-chain` runs unchanged.
It generates 1 through 3, multiplies by 10 and formats the results as
`v=10`, `v=20`, `v=30`. The [Chinook example](cli.md#reading-a-query-result)
returns 343, 270 and 263 seconds with either materialization hint or none.
Move the division into `ORDER BY` and select just the titles. All three
variants return “For Those About To Rock (We Salute You)”, “Spellbound”
and “Evil Walks” in that order. At a cutoff of 270 seconds only the first
two qualify. The [Turso filter chain](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/cte_expressions.sqltest)
keeps even numbers from 1 through 6, then drops 2. The CLI, Python, Node and
pyturso return 4 and 6. Turso’s `cte-comparison-chain` returns 2 and 4.
Combining a four-minute cutoff with a track ID range and an exception for
the opener returns “For Those About To Rock (We Salute You)” and “Evil Walks”
in all three modes. [Grouping the first two tests](cli.md#reading-a-query-result)
excludes the opener in each mode. Negating that group with `NOT` and taking
the three longest remaining tracks gives “Let's Get It Up”, “Inject The Venom”
and “Put The Finger On You”. These 21 checks run separately from the fixed 450 queries.

Two more pinned queries qualify the column with the CTE name or a table alias.
For a step of `cnt.x + 1`, all engines accept `ORDER BY cnt.x + 1` and reject
`ORDER BY cnt.x` because the input column alone is absent from the output.

Two [multiple-seed queries](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L45-L75)
use VALUES and SELECT to start the same queue. Both return 1, 10, 2, 3.
The [priority queue](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L1300-L1322)
returns 5, 6, 7 before visiting the second seed, 1. The [cycle test](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L101-L120)
visits 1 through 9 and then 0. UNION discards the repeated 1.

The [branching query](cli.md#branching-from-one-row) checks the order of nine
rows produced by two recursive terms. A second cycle visits 20,000 distinct
integers and sums them to 199,990,000. These fifteen reads and one rejection
are separate from the 450 requests.

The separate [diamond test](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L584-L601)
[follows edges](cli.md#following-edges) from node 1. Both 2 and 3 lead to 4,
and 5 leads back to 1. The five integers appear exactly once each.
The same query runs twice, first on Turso’s table and then on a table
with an ID, the child, an 8 KiB BLOB and the parent, in that order.

The pinned [indexed tree](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L375-L394)
places the recursive table first and uses `UNION ALL`. All five nodes
match. RattleSQL scans the edge table once and builds its own adjacency list.

The [manager ID comparison](cli.md#reading-a-query-result) returns employees 2 through 8.
Employee 1 has a NULL manager. The CLI, Python, Node and pyturso match SQLite
on all seven rows with either materialization hint or none.
With `EmployeeId BETWEEN ReportsTo AND ?` and an upper bound of 6,
each returns employees 2 through 6. With `LastName BETWEEN FirstName AND 'T'`,
the matches in employee ID order are Peacock, Park and Mitchell. These six
range checks run separately from the fixed comparison.

With `EmployeeId NOT IN (ReportsTo, ?)` bound to 6, the CLI, Python, Node
and pyturso match SQLite on IDs 2, 3, 4, 5, 7 and 8. Employee 1 drops out
because the manager is NULL. These three runs also sit outside the fixed set.

The [self-titled album query](cli.md#reading-a-query-result) finds 12 titles
with `LIKE` and 11 with `GLOB`. Only `LIKE` matches “House of Pain” to
“House Of Pain”. The CLI, Python, Node and pyturso check these 69 rows
against SQLite across both hints and the default, outside the fixed set.

With a wildcard on each side of the artist name, `LIKE` finds 62 albums
and `GLOB` finds 60. The six additional runs bind both wildcards in
`concat(?, q.Name, ?)` and compare all 366 rows in album ID order.

[Combining the two functions](cli.md#finding-titles-that-differ-in-case)
isolates albums 258 and 261. With either CTE hint or neither, SQLite,
the CLI, Python, Node and pyturso return both IDs and titles in order.

The [five-byte title check](cli.md#character-and-byte-limits) returns track
IDs 288, 300, 595, 857, 861 and 1525. Both copies of “O Erê” count.
The CLI, Python, Node and pyturso match SQLite on all 18 rows across
the three CTE variants, outside the fixed comparison.

The [storage class filter](cli.md#filtering-by-storage-class) finds the
first five artists without albums (IDs 25, 26, 28, 29 and 30). The CLI,
Python, Node and pyturso match SQLite on all 15 rows across the three
CTE variants. This check runs separately from the fixed comparison.

Two additional Chinook queries each run with both join orders and reversed
equality operands. Employee 2’s team includes 2, 3, 4 and 5. The [chain](cli.md#following-edges)
from employee 8 returns 1, 6 and 8 in ID order. Both run separately from
the fixed 450 requests.

The [depth comparison](cli.md#how-far-from-the-root) adds eight Chinook
employees and two seven-row Turso examples. The pinned
[breadth-first](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L268-L290)
walk visits node 3 before node 4. The
[depth-first](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L560-L582)
walk reaches node 7 before returning to 3. Compare both columns in visit order.

Three more Chinook queries start from managers 6 and 2 in that order.
Both the default queue and `ORDER BY 2` return 6, 2, 7, 8, 3, 4, 5 on
this snapshot. With `ORDER BY 2 DESC`, manager 6’s reports come first
and the sequence is 6, 7, 8, 2, 3, 4, 5. These checks are separate from
the fixed sample.

Three [one-row pages](cli.md#how-far-from-the-root) use employee ID as
the first queue key. They check depth as well as ID to distinguish two
visits to employee 2. A twelfth query starts with 1, 2 and 2. Recursive
`UNION` keeps employee 2 once at depth zero and once at depth one.
Four more queries compare [depth limits](cli.md#how-far-from-the-root)
in both directions. Starting at employee 8, a strict zero limit keeps
just 8. An inclusive zero limit adds 6. Two [employee name queries](cli.md#who-reports-to-adams)
reverse the outer join order and return the same three names and depths.
Two [self-joins](cli.md#which-employees-appear-at-two-depths) start at 1, 2 and 2.
Matching visits by employee yields 9 pairs with UNION and 23 with UNION ALL.
Three [level counts](cli.md#how-large-is-each-level) group the walk in a second CTE.
Plain AS, AS MATERIALIZED and AS NOT MATERIALIZED each return two employees
at depth one and five at depth two. Three more queries filter and rank the
groups in a third CTE before restoring depth order. The 26 hierarchy queries
compare 114 rows in total.

On the pinned diamond, two distinct-pair walks return 12 and 6 rows.
A [nearest-root query](cli.md#nearest-root) groups the visits by node.
For nodes 1 through 5 the minimum depths are 0, 1, 1, 0 and 1.

## Compound ordering

The pinned [Turso file](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/compound-select-orderby.sqltest)
has 63 valid queries and four invalid ones. RattleSQL and Turso 0.8.4 matched SQLite on all 63
and rejected all four. These are separate from the 450 bound application requests.

The last gap was `SELECT a + c FROM t1 UNION ALL SELECT a + c FROM t2 ORDER BY a + c`.
The sort must use the sum. Sorting by the first column alone can reverse two rows.
The [runner](../tools/turso_compare.py) checks the CLI and both SDKs against SQLite,
including names, types, duplicates and order. Run `make turso-compare` to reproduce it.

## Paging through counts

[Try](https://rattlesql.dev/coverage.html#count-pages) the same counts with three different limits.
Here the three bound values are written out.

```sql
SELECT count(*) AS items FROM Track WHERE AlbumId = 1
UNION ALL SELECT count(*) FROM Album WHERE ArtistId = 1
UNION ALL SELECT count(*) FROM Track WHERE GenreId = 1
LIMIT 2 OFFSET 1;
```

| Final clause | SQLite and RattleSQL | Turso 0.8.4 | RattleSQL page visits |
|---|---|---|---:|
| None | 10, 2, 1297 | 10, 2, 1297 | 7 |
| LIMIT 2 | 10, 2 | 10, 2, 1297 | 3 |
| LIMIT 2 OFFSET 1 | 2, 1297 | No rows | 7 |

The last query succeeded on all three engines. Only two returned rows.
`make turso-compare` checks each result on a fresh copy of Chinook.
Turso’s [source tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/compound-select-aggregate-arm-limit.sqltest#L1-L41)
cover this case separately. The measurements here apply to the pinned Python wheel.

## Reproduce

Run `make dialect` from the checkout. The first run downloads about 1.3 MB of [Turso inputs](../third_party/turso/README.md)
and checks their SHA-256 digests. Later runs check the cached copies. To see individual refusals, run
`python3 tools/dialect.py --verbose` after building. Use `RATTLESQL_BIN=bazel-bin/rattlesql make dialect`
after `make proof` to check the native executable built with proof checking.

For a new match, run `make dialect-record` and review [the diff](../site/queries.json).
The runner checks each previous match by name. A different result, a partial row stream followed
by an error, or a process crash fails the run. A refusal requires exit 1, a diagnostic and no output.
Tests compare every typed value, including the number of times a row occurs. A query containing
ORDER, LIMIT or OFFSET must also match in returned order. This conservative rule includes those words
inside subqueries. All other queries can match in a different order. The report names each such case.

For example, the pinned `select-where-and` and `select-where-or` both ask for people named Jamie over 80.
SQLite 3.53.1 uses the age index. RattleSQL scans in rowid order. Both return the same six rows.
The third order difference is a join of users over 70 with products sharing their ID.
None of the three queries specifies ORDER BY.

### Calendar dates

On main, `SELECT date('2024-02-28', '+1 day')` returns `2024-02-29`.
The same query in 1900 skips to March 1. Use a column, literal or bound
`YYYY-MM-DD` with an optional whole day, hour, minute or second offset.
Both singular and plural units accept either sign, with the same
[limits as datetime()](#time-of-day). All four shifts and `date(value)`
also accept a bare clock reading or Julian day as input.
The 12 mixed input rows in `make turso-compare` include `date(2440587.5)`,
which returns `1970-01-01`. Moving back one second crosses midnight.
`date(2440587.5, '-1 second')` returns `1969-12-31`.

SQLite accepts day numbers 1 through 31 and carries excess days into
the next month. Month 13 and day 32 return NULL. ISO timestamps use the UTC date.
Bind modifiers or quote them in SQL. NULL gives NULL. Clock reads,
fractional shifts and general month arithmetic remain unsupported.
[10,000 seeded shifts](../tests/test_functions.py) matched SQLite 3.46.1 and 3.53.1,
including results outside the calendar range, which return NULL.

The [timestamp tests](../tests/test_functions.py) compare 5,000 seeded
shifts against SQLite. Both 3.46.1 and 3.53.1 keep January 28 for
`2024-01-28 24:00` but return January 30 for `2024-01-29 24:00`.
An explicit `0 days` normalizes both to the following day.

With `start of day`, `start of month` or `start of year`, SQLite resets the
clock before normalizing hour 24. For example, `2024-01-31 24:00` belongs
to January. A nonzero zone converts a dated timestamp to UTC first, so
`2024-01-31 24:00-00:01` belongs to February. Even `2024-02-31` keeps its
written day with `start of day`. Use these modifiers for grouping, not validation.

On a bare clock, these modifiers clear the time and zone together.
`date('00:30+01:00','start of day')` gives `2000-01-01`. For a Julian day,
the reader checks the resulting midnight. Julian zero begins at noon,
so `date(0,'start of day')` gives NULL. A later day shift can bring the
result into range. Signed ISO years remain unsupported for period starts.
The reader also rejects day shifts from disputed negative century month
starts, including `date(4797,'start of month','1 day')`.

Outside the fixed workload, `make turso-compare` checks 36 mixed input rows
and [89 Chinook invoice rows](cli.md#invoices-in-the-same-period) through
the CLI, Python, Node and pyturso 0.8.4 against SQLite.

`weekday N` selects the first matching UTC date on or after the input.
RattleSQL accepts integers from 0 (Sunday) through 6 (Saturday). It rejects
out-of-range arguments during preparation. At `2024-01-01 24:00` the UTC
day is already Tuesday, so `weekday 1` returns January 8.
A bare clock with `weekday N` as its first modifier uses the written hour
on January 1, 2000. For example, `date('00:30+01:00','weekday 5')` returns
January 7. Adding `'0 days'` before the weekday converts to UTC first and
returns December 31, 1999. Pyturso 0.8.4 returns December 31 for the first
query too. `make turso-compare` checks that difference separately from
48 matching day and weekday rows and [four invoice rows](cli.md#julian-invoice-dates).

For Julian day 4797, `weekday 3` gives January 12 in year −4699 in SQLite
3.53.1 and January 19 in 3.45.1 and 3.46.1. RattleSQL refuses weekday
calculations at these disputed negative century boundaries.

The [Monday payment queries](cli.md#monday-payments) group Chinook into
202 payment dates and list four invoices for December 8, 2025.
The [14-day terms](cli.md#monday-payments-after-14-days) move those four
payments to December 22. Each pair of queries compares 206 rows outside
the fixed comparison.

With `start of month` followed by a whole-day offset, the shift begins
at midnight on the first. For example, `2024-03-01T00:30+01:00` falls in
February UTC, so subtracting one day from the first gives January 31.
The [previous month end](cli.md#previous-month-end) comparison checks
60 groups and seven March invoices against SQLite through the CLI,
Python, Node and pinned pyturso.

For the [current month end](cli.md#current-month-end), use `start of month`,
`+1 month`, `-1 day` in that order. December 9999 returns NULL because
the next month starts outside SQLite’s date range. The comparison checks
60 closing dates and seven invoices from February 2024. These reports
run separately from the fixed comparison.

For [adjacent months](cli.md#adjacent-months), follow `start of month` with
an integer offset of up to 176,546 months in either direction. An optional
`-1 day` selects the day before the resulting month starts. The comparison
checks 60 groups in each direction and seven December invoices.

Month starts outside the Julian range return NULL. For in-range targets
before year 0000 the reader refuses the shift. For example,
`date('0000-04-01','start of month','-55200 months')` gives April 1
of year -4600 in SQLite 3.53.1 and April 2 in SQLite 3.46.1.

For [annual reports](cli.md#annual-invoice-counts), use `start of year` and
an integer offset of up to 14,713 years in either direction. Append `-1 day`
to get the preceding December 31. The same range checks apply to the
target January 1. For example, shifting from year 0000 back 99 years
gives January 1 in SQLite 3.53.1 and January 2 in 3.46.1. RattleSQL
refuses that shift. Three additional Chinook queries compare five prior
year starts, five year ends and the final five invoices of 2025.

A whole day, hour, minute or second offset can precede
`weekday N`. This chain accepts ISO timestamps, bare clock readings and Julian
days. Malformed text such as `bad` gives NULL. A [billing day](cli.md#billing-day) beginning at 04:00 UTC
uses `-4 hours` before selecting the weekday. Outside the fixed benchmark,
`make turso-compare` checks two Chinook queries (356 rows) and five rollover
queries (50 rows) against SQLite through the CLI, Python, Node and pyturso 0.8.4.
If the intermediate instant falls outside the Julian range, the result is
NULL. For an in-range intermediate year before 0000, the reader refuses
the chain. Try `date('1965-01-17','-1849548 days','weekday 6')` in SQLite.
Both versions identify the shifted date as Saturday. SQLite 3.53.1 keeps
`-3099-02-26` while 3.46.1 advances to `-3099-03-05`.

The [invoice reports](cli.md#monthly-invoice-counts) group 412 invoices
into 354 days, 60 months and five years. A fourth query selects six months
with fewer than seven invoices. `make turso-compare` checks all 425 rows
against SQLite through the CLI, Python, Node and pinned pyturso.

The [December invoice query](cli.md#invoice-dates-in-utc) returns IDs
406 through 412. The CLI, Python, Node and pyturso match SQLite on
all 21 rows with both CTE hints and the default. A second set of three
queries adds 14 days to each invoice and filters for January 2026.
Only invoice 412 qualifies. Both sets run outside the fixed comparison.

### Invoice labels

`strftime(format, stamp)` returns text. Choose `%Y`, `%m`, `%d`, `%Y-%m` or
`%Y-%m-%d` for calendar labels. On main, `%F` is another spelling of
`%Y-%m-%d`. For day 2, `%e` returns `' 2'` and `%d` returns `'02'`.
For weekdays, `%w` numbers Sunday through
Saturday from 0 to 6 and `%u` numbers Monday through Sunday from 1 to 7.
Use `%j` for day of year (001–366) or `%Y-%j` to include the year.
Week 01 starts on the first Monday for `%W` and the first Sunday for `%U`.
Earlier days belong to week 00.

For [ISO weeks](cli.md#iso-weeks), `%G` gives the year of the week's
Thursday, `%g` its two-digit form and `%V` the week number (01–53).
Use `%G-W%V` for a weekly label or `%G-W%V-%u` to include the weekday.
These formats follow SQLite 3.46 and later.

Use a literal or bind the format with `?`. NULL in either position gives NULL.
[Clock labels](#time-of-day) and all 18 calendar formats accept ISO
timestamps, time-only inputs and Julian days. Malformed timestamps such
as `bad` return NULL. Year width includes the sign. For Julian day 1721059,
`strftime('%Y',1721059)` gives `-001` and `date(1721059)` gives `-0001-12-31`.
For integer Unix seconds, add `'unixepoch'` as the third argument.
All 18 calendar formats accept a [whole-unit shift](cli.md#settlement-month)
in days, hours, minutes or seconds. The reader converts to UTC, applies the shift,
then computes the calendar field. A zero shift still normalizes hour 24.
Other formats and modifiers are unsupported. Unshifted calendar fields follow
the [calendar date](#calendar-dates) limits. A nonzero offset converts the stamp
to UTC, so `2024-03-01 00:30+01:00` belongs to February.

In `make turso-compare`, the CLI, Python, Node and pyturso 0.8.4 compare
two settlement queries (356 rows) and 48 calendar queries (480 rows)
with SQLite outside the fixed benchmark.

Five [Chinook label queries](cli.md#invoices-in-the-same-iso-week) match
on 18 rows. Another 14 queries match on 168 mixed inputs and one checks
two February timestamps. Two further queries each differ on one of 12 rows.
For a bare `24:00`, SQLite and RattleSQL return `001` for `%j` and `2000-001`
for `%Y-%j`. Pyturso returns `002` and `2000-002`. The comparison checks
every row and keeps both queries outside the matching totals.

Without a shift or nonzero zone offset, SQLite keeps the written date at hour 24
on days 1 through 28. This includes the month at `2023-02-28 24:00`,
where `%m` still gives `02`. Weekdays always follow the instant. For example,
`2024-01-28 24:00` displays January 28 with weekday 1 (Monday), while
`2024-01-29 24:00` displays January 30 with weekday 2 (Tuesday).

For day-of-year and week numbers, SQLite counts days from January 1
at the same clock time. At `2024-02-29 24:30`, the calendar label is
March 1 and the day number is still 060. The [calendar regression](../tests/test_functions.py)
compares all 146,097 dates from 1800 through 2199 with SQLite.
It includes `%U` and ISO week dates on SQLite 3.46 and later.
SQLite retains hour 24 when counting days to the week's Thursday.
Both 3.46.1 and 3.53.1 return `2015-W01-1` for `2015-01-04 24:00`
and `2015-W02-1` for `2015-01-05 00:00` at the same instant.

Outside the fixed comparison, `make turso-compare` checks three
[Chinook reports](cli.md#invoice-labels) and the February 2024 filter.
The CLI, Python, Node and pinned pyturso each compare 84 rows with SQLite
(5 years, 12 month numbers, 60 year-month pairs and 7 invoices).
Five [daily queries](cli.md#invoices-on-the-31st) compare another 406 rows
(31 day numbers, 354 dates, both sets of seven weekdays and seven invoices).
Five [day-of-year and week queries](cli.md#day-60) compare 756 rows
(294 day numbers, 354 year and day pairs, 54 Monday weeks, 53 Sunday
weeks and one invoice).
Six ISO queries compare 624 rows across five groupings and the three
invoices in 2020-W53. These include 202 distinct weeks and 354 dates.

### Fractional seconds

On main, `strftime('%f', '12:34:05.7')` returns the text `05.700`.
Use `%H:%M:%f` for a clock reading. For a full timestamp use
`%Y-%m-%d %H:%M:%f` or `%Y-%m-%dT%H:%M:%f`, each with an optional
literal `Z` at the end. A nonzero zone converts the timestamp to UTC.
Whole-second shifts keep the millisecond digits. Integer Unix seconds
always give a fraction of `.000`.

The reader rejects more than three fractional digits and fractional shifts.
For these six formats it also rejects Julian inputs whose scaled value is
less than 0.25 milliseconds from a half-millisecond boundary. Small decimal
conversion differences there could change the last displayed digit.

Outside the fixed workload, `make turso-compare` checks three
[Chinook exports](cli.md#millisecond-exports) (10 rows), six queries
on mixed inputs before and after a one-second shift (78 rows) and six
Unix timestamp queries (66 rows). The CLI, Python, Node and pyturso 0.8.4
compare typed results with SQLite. The [engine tests](../tests/test_functions.py)
also check all 1,000 millisecond values across a minute boundary.

### Subsecond modifiers

`time(value, 'subsec')` and `datetime(value, 'subsecond')` return text with
three fractional digits. Either spelling works with either function.
You can add one whole day, hour, minute or second shift in either order.
For integer Unix seconds, put `'unixepoch'` first and precision second.
Implicit clock reads and finer input precision remain unsupported.

With precision alone, SQLite retains the written date even after day 28.
For example, `datetime('2024-02-29 24:00', 'subsec')` returns
`2024-02-29 24:00:00.000`. Adding `'+0 seconds'` returns
`2024-03-01 00:00:00.000`. A nonzero time zone offset also forces conversion.

Outside the fixed sample, `make turso-compare` checks three [receipt
queries](cli.md#subsecond-receipts) (10 rows) and four clock queries
(40 rows) against SQLite through the CLI, Python, Node and pyturso 0.8.4.

### Julian day numbers

`julianday(value)` returns a REAL number of days since noon UTC on
November 24, year −4713 in the proleptic Gregorian calendar. For example,
`julianday('1970-01-01')` returns 2440587.5 and noon returns 2440588.0.
The reader converts the UTC instant to integer milliseconds first.

Supply a timestamp, a clock reading, a Julian day or integer Unix seconds
with `'unixepoch'`. One whole day, hour, minute or second shift is optional.
NULL, malformed timestamps and out-of-range results yield NULL. The reader
rejects implicit clock reads, BLOBs, disputed negative centuries, precision
beyond milliseconds and Julian inputs near a [rounding boundary](#fractional-seconds).
Use [explicit Julian input](#explicit-julian-input) to exclude date text.

Outside the fixed sample, `make turso-compare` checks three [Chinook
reports](cli.md#convert-invoice-timestamps-to-julian-days) (363 rows)
and four timestamp queries (37 rows) through the CLI, Python, Node and
pyturso 0.8.4 against SQLite. The [engine tests](../tests/test_functions.py)
cover the milliseconds around noon, grouping and window results.

### Explicit Julian input

Put `'julianday'` immediately after the input in `date()`, `time()`,
`datetime()`, `julianday()`, `unixepoch()` or a supported `strftime()`
format. Integers, REALs and complete decimal strings in the interval
0 ≤ day < 5373484.5 qualify. Calendar text, bare times and out-of-range
numbers return NULL. Clock reads, BLOBs and misplaced modifiers are rejected.
One whole day, hour, minute or second shift may follow. For millisecond
output, use `'subsec'` instead of a shift where [supported](#subsecond-modifiers).

Outside the fixed sample, `make turso-compare` checks three [Chinook
imports](cli.md#import-julian-days) (11 rows) and two mixed-input queries
(25 rows) against SQLite through the CLI, Python, Node and pyturso 0.8.4.
A separate 12-row report checks the upper limit. Adding one hour to
5373484.49 exceeds year 9999. SQLite and RattleSQL return NULL for
`strftime('%Y-%m-%d', 5373484.49, 'julianday', '+1 hour')`. The pinned
pyturso returns `'2000-01-01'`, so the whole report stays outside the matches.

### Automatic integer timestamps

For [mixed integer timestamps](cli.md#mixed-integer-timestamps), put
`'auto'` first in `date()`, `time()`, `datetime()`, `julianday()`, `unixepoch()`
or a supported `strftime()` format. RattleSQL picks the unit for each row
before applying an optional whole day, hour, minute or second shift.

| Integer input | Interpretation |
| --- | --- |
| −210866760000 to −1 | Unix seconds |
| 0 to 5373484 | Julian days, even when the source meant early 1970 |
| 5373485 to 253402300799 | Unix seconds |
| Outside these ranges | NULL |

The table also applies to decimal integer strings. Both `'auto'` and
`'unixepoch'` accept a leading sign, leading zeros and surrounding ASCII
whitespace. For example, `' +005373484 '` names the last whole Julian day
under `'auto'`. With `'unixepoch'` it names a second in March 1970.

NULL stays NULL. RattleSQL accepts [timestamp text](#automatic-text-timestamps)
with `'auto'`. Both modifiers reject BLOBs and numeric strings with a decimal
point or exponent. Discard any earlier rows if a streaming query fails.

Outside the fixed sample, `make turso-compare` checks three Chinook queries
(11 rows) and three mixed-unit queries (34 rows) against SQLite through
the CLI, Python, Node and pyturso 0.8.4. The [engine tests](../tests/test_functions.py)
also cover both signed integer extremes and shifts across the supported range.

### Automatic Julian days

With `'auto'`, a REAL from 0 up to but excluding 5373484.5 represents a
Julian day. The reader chooses the unit before rounding to milliseconds or
applying a shift. For example, `datetime(2460765.5, 'auto')` gives midnight
on March 31, 2025. Use [explicit Julian input](#explicit-julian-input)
for the string `'2460765.5'`. RattleSQL rejects REALs outside this interval
and values too close to a [rounding boundary](#fractional-seconds).

Outside the fixed sample, `make turso-compare` checks three [invoice
queries](cli.md#fractional-julian-days) (11 rows) and three queries on
stored REALs (24 rows) through the CLI, Python, Node and pyturso 0.8.4
against SQLite. The [engine tests](../tests/test_functions.py) also
compare 10,000 seeded millisecond instants across the Julian interval.

### Automatic text timestamps

With `'auto'`, a column can mix [integer timestamps](#automatic-integer-timestamps)
with ISO dates, timestamps and bare clock readings. Malformed dates yield NULL.
Implicit clock reads and precision finer than milliseconds remain unsupported.

SQLite keeps the written date for `datetime('2023-12-31 24:00', 'auto')`.
The result is `2023-12-31 24:00:00`, while the weekday follows January 1.
Adding `'+0 days'` produces `2024-01-01 00:00:00`. A nonzero zone offset
also forces conversion. Without a shift or offset, even `2024-02-30`
retains its written day.

Outside the fixed sample, `make turso-compare` checks three [Chinook
reports](cli.md#match-text-and-integer-timestamps) (363 rows) and four
clock queries (31 rows) against SQLite through the CLI, Python, Node and
pyturso 0.8.4. These include leap day at hour 24 and a zero-day shift.
Three further Chinook queries bind integer strings (11 rows). Three queries
read them from a TEXT column (24 rows), including both sides of the Julian cutoff.

### Time of day

With [`unixepoch`](cli.md#unix-seconds) as the only modifier, `date()`,
`time()` and `datetime()` read integer seconds since 1970-01-01 UTC.
With no modifiers, all three functions treat
numbers as Julian days. In Unix mode, NULL and integers outside −210866760000
through 253402300799 return NULL. Unix mode accepts [decimal integer strings](#automatic-integer-timestamps)
and rejects other text, REALs and BLOBs.

For [delayed logs](cli.md#delayed-logs), `unixepoch()`, `datetime()`, `time()`,
`date()` and `strftime()` allow one whole day, hour, minute or second shift
after `'unixepoch'`. The reader shifts the instant before choosing the
[reporting day](cli.md#reporting-day). Both the input and shifted instant
must fall in range or the result is NULL. Further shifts remain unsupported.

[`strftime(format, seconds, 'unixepoch')`](cli.md#match-an-event-by-minute)
uses the same integer limits. It accepts the [fractional formats](#fractional-seconds), the twelve clock formats below
and `%Y-%m-%d %H:%M`, `%Y-%m-%d %H:%M:%S` and `%Y-%m-%dT%H:%M:%S`.
All 18 [calendar formats](#invoice-labels) also accept Unix seconds.

[`strftime('%s', stamp)`](cli.md#export-unix-seconds) returns Unix seconds
as text. It accepts the same inputs as `time()`, including Julian days.
Use `'unixepoch'` for integer seconds. A timestamp one millisecond before
1970 returns `'-1'`. Hour 24 advances the date once, so
`1969-12-31 24:00` returns `'0'`. The reader rejects clock reads,
fractions finer than milliseconds and disputed negative-century inputs.
Text ordering of these results can differ from chronological order.

Use [`unixepoch(stamp)`](cli.md#filter-by-unix-seconds) for numeric ranges and ordering.
Bind integer bounds. One millisecond before 1970 returns the integer −1.
An optional [whole day, hour, minute or second shift](cli.md#invoice-due-times)
applies in UTC before the range check. A number means a Julian day unless the
first modifier is `'unixepoch'`, which requires integer seconds as above.
A NULL modifier returns NULL. Fractional shifts and implicit clock reads are unsupported.

For [fractional Unix seconds](cli.md#fractional-unix-seconds), add `'subsec'` or
`'subsecond'`. The same [modifier rules](#subsecond-modifiers) apply.
`unixepoch()` returns REAL even for whole seconds, while `strftime('%s', …)`
returns text with three decimal places. The final millisecond of 1969
returns −0.001 and `'-0.001'`, respectively. The reader still requires
integer input for the `'unixepoch'` modifier.

Outside the fixed sample, `make turso-compare` checks two Chinook queries
(356 rows) and four timestamp queries (38 rows) against SQLite through
the CLI, Python, Node and pyturso 0.8.4. The [engine tests](../tests/test_functions.py)
also compare all 1,000 milliseconds in the second before 1970.

SQLite versions disagree on some negative years. For Unix timestamp
`-156805121932` (January 16, year −2999), SQLite 3.46.1 gives day 015
and ISO week 02. SQLite 3.53.1 gives 016 and 03. RattleSQL rejects
ordinal and week-number calculations when January 1 follows a negative
century year that was not a leap year. ISO weeks use the year of Thursday.
Calendar dates and weekday numbers remain available.

Outside the fixed benchmark, `make turso-compare` compares two Chinook
queries (5 rows) and three event queries (17 rows) with SQLite through
the CLI, Python, Node and pyturso 0.8.4. [Matching by day](cli.md#match-an-event-by-day)
adds two Chinook queries (356 rows) and three event queries (21 rows).
The Unix clock checks add two Chinook queries (3 rows) and eleven
event queries (115 rows), including a NULL group for missing or
out-of-range timestamps. [Unix calendar reports](cli.md#find-the-week-of-a-unix-timestamp)
add three Chinook queries (70 rows) and 18 event queries (189 rows).
Exporting seconds adds two Chinook queries (356 rows) and three event
queries (21 rows), including a round trip through integer timestamps.
Integer `unixepoch()` checks add 356 Chinook rows across two queries and
11 event rows across three queries, including a pre-1970 range filter.
Two invoice queries with 30-day deadlines compare another 356 rows.
Three event queries check 15 rows for shifts and integer Unix input.
Shifting an explicit Unix timestamp adds two Chinook queries (4 rows)
and six event queries (66 rows) covering both ends of the date range.
Two more Chinook queries (4 rows) and three daily reports (28 rows)
check the reporting day and grouped counts.

Two separate `strftime()` queries in `make turso-compare` differ on pyturso
0.8.4. Subtract one second from −210866760000 or add an hour to 253402300799.
SQLite 3.53.1 and RattleSQL return NULL for each of `%Y-%m`, `%H:%M` and `%s`.
The pinned wheel returns `2000-01`, `00:00` and `946684800` in both cases.
These differences sit outside the fixed 450-query comparison.

[Clock labels](cli.md#clock-labels) use the same inputs as `time()`.
Choose `%H` for hours (00–24), `%M` for minutes and `%S` for whole seconds.
Use `%H:%M` or `%H:%M:%S` for a complete reading. SQLite 3.46+ also
recognizes their short forms `%R` and `%T`. A nonzero offset converts the
clock to UTC. With no time zone or a zero time zone, `24:00` keeps hour 24
until a shift is applied.

For a 12-hour clock, `%I` pads with zeros and `%l` (lowercase L) pads
with spaces. Use `%k` for a space-padded 24-hour clock. At 13:00 the three
fields give `'01'`, `' 1'` and `'13'`. The separate fields `%p` and `%P`
return `PM` and `pm`. SQLite keeps `24:00` as `12` with `PM`, but adding
`'0 days'` gives `12` with `AM`. Combined templates such as `%I %p` are unsupported.

Outside the fixed comparison, `make turso-compare` checks these five fields
plus `%F` and `%e` against SQLite through the CLI, Python, Node and pyturso 0.8.4.
Three [invoice queries](cli.md#morning-invoice-notices) return 11 rows.
Seven event queries compare 63 rows before and after a zero shift.
Seven Unix timestamp queries compare another 77 rows.

[Shifted clock labels](cli.md#reminder-times) accept one whole day, hour,
minute or second adjustment on the same inputs as `time()`. This also
works for the three combined date and time formats above and `%s`.
Even `+0 seconds` changes `24:00` to `00:00`.
Outside the fixed comparison, `make turso-compare` checks two Chinook
queries (356 rows) and 33 event queries (297 rows) against SQLite
through the CLI, Python, Node and pyturso 0.8.4.

[`time(value, modifier)`](cli.md#daily-reminder-schedule) accepts the same
integer shifts as `datetime()` below and returns only `HH:MM:SS`. Even
`time('24:00', '0 minutes')` returns `00:00:00`. The date still matters for
range checks. Adding a second to `9999-12-31 23:59:59` returns NULL.
In `make turso-compare`, the CLI, Python, Node and pyturso 0.8.4 compare
two shifted Chinook queries (4 rows) and five event queries (37 rows)
with SQLite outside the fixed benchmark.

[`datetime(value)`](cli.md#matching-invoices-by-timestamp) returns date and
time text to whole seconds. It accepts the inputs of `time()`, including
Julian days. NULL and malformed timestamps return NULL. An optional text
modifier shifts the UTC instant by an integer number of days, hours,
minutes or seconds. Use one space before the singular or plural unit,
as in `-1 hour` or `+90 minutes`. A NULL modifier returns NULL.
The absolute count must be less than 5,373,485 days, 128,970,000,000 hours,
7,737,900,000,000 minutes or 464,270,000,000,000 seconds.
The reader rejects other modifiers, live clock reads, BLOBs and fractions
finer than milliseconds.

Even `0 days` normalizes hour 24. For example, `2024-01-28 24:30` becomes
`2024-01-29 00:30:00`. The range check follows the shift, so subtracting
one day from `9999-12-31 24:00` gives midnight on December 31, 9999.
Two [invoice deadline queries](cli.md#invoice-deadlines) and four event
queries compare 384 shifted rows. The [reminder queries](cli.md#invoice-reminders)
check another 356 invoice and 28 event rows across the same engines.

The CLI, Python, Node and pinned pyturso match SQLite on two Chinook
queries (356 rows) and three event queries (11 rows) in `make turso-compare`.

For year −1, `datetime()` writes `-0001` and `strftime('%Y-%m-%d %H:%M:%S', …)`
starts with `-001`. Both functions reject timestamp conversions where
SQLite versions disagree about a negative century. For example,
`datetime('-0200-03-01 01:00+01:00')` lands on March 2 in SQLite 3.45.1
and 3.46.1 and March 1 in 3.53.1. See the [boundary tests](../tests/test_functions.py).

[Combined timestamps](cli.md#timestamps-across-midnight) accept the same
inputs. A bare time starts on January 1, 2000 before offset conversion.
SQLite displays bare `24:00` as `2000-01-02 24:00`. With an explicit
date, the [written day rule](#invoice-labels) applies. For example,
`2024-01-28 24:00` keeps January 28, while `2024-01-29 24:00` displays
January 30 with hour 24.

Outside the fixed benchmark, `make turso-compare` checks two Chinook
queries (four rows) and nine queries on a disposable events table
(73 rows). The CLI, Python, Node and pinned pyturso compare each result
with SQLite. Two events share the minute `00:30` after offset conversion.
Adding dates separates them by a day. Seven combined timestamp queries
compare 356 Chinook rows and 36 event rows, including a leap-day filter.

The [last query in the WHERE sample](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/where/default.sqltest#L880-L886)
combines FULL JOIN, RIGHT JOIN and `WHERE time('not a time')`. SQLite returns
NULL for the invalid time. No rows pass the filter, so the count is zero.
[Controls](../tests/test_join.py) replace the input with a valid time, check
missing rows and test the difference between midnight and a nonzero hour.

[5,769 inputs](../tests/test_functions.py) cover calendar dates, UTC offsets, invalid
text and Julian days. The CLI matched SQLite 3.45.1, 3.46.1 and 3.53.1. All three
agree on millisecond input. With `23:59:59.9995+02:00`, SQLite 3.46.1 returns
`21:59:59` and 3.53.1 returns `22:00:00`. RattleSQL rejects this precision.

The [midnight page](cli.md#time-of-day) tests a range and a bare time
predicate with both CTE hints and the default. The CLI, Python, Node and
pyturso match SQLite on the five invoice rows and the zero count each time.
These six queries run separately from the fixed comparison.

In Chinook all 412 invoice timestamps are midnight. Grouping them by
[time](cli.md#time-of-day) visits ten data pages. Filtering for `02:00+02:00` and
taking the first three invoices visits two pages and decodes three rows.
`make catalogue` checks both results and a three-table join through the CLI,
Python and Node. Page counts exclude the schema.

## Second sample

The [second sample](https://rattlesql.dev/coverage.html#extra) asks about expressions,
window functions and JSON. On SQLite 3.46.1 and 3.53.1, the checked CLI matched 422 of
568 reads in order and refused 146 before returning a row. Of the 568, 470 test JSON.
These cases exercise different features from the first sample. Keep the two scores separate.

| Turso suite | Matched | Reads |
|---|---:|---:|
| COALESCE | 3 | 3 |
| GLOB | 9 | 9 |
| Arithmetic and math | 42 | 43 |
| NULL | 6 | 6 |
| Window functions | 32 | 37 |
| JSON | 330 | 470 |

Run `make turso-extra` on Linux x86-64 with CPython 3.10+ and SQLite 3.46+
with JSON. The [runner](../tools/turso_extra.py) gives pyturso 0.8.4 its own
copy of the same file. It compares typed rows with SQLite. This sample
excludes column names. A failure after returning a row stops the run.

| SQLite reference | Engine | Same rows in order | Different result | Error or refusal |
| --- | --- | ---: | ---: | ---: |
| 3.53.1 | RattleSQL checked CLI | 422 | 0 | 146 |
| 3.53.1 | pyturso 0.8.4 | 527 | 22 | 19 |
| 3.46.1 | RattleSQL checked CLI | 422 | 0 | 146 |
| 3.46.1 | pyturso 0.8.4 | 531 | 18 | 19 |

All of Turso's differences and errors were in JSON. Six cases changed
outcome between SQLite versions. Turso matched 3.53.1 on `json_extract_quote`
and matched 3.46.1 on five integer overflow cases. RattleSQL refused all six.
To inspect individual cases after the build, run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/turso_extra.py --verbose`.

The [window argument](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/window/default.sqltest#L764)
test sums `price BETWEEN 1 AND 50`. On our snapshot four of eleven products
qualify, so SQLite and RattleSQL return 4 on every row. The upstream example
uses different data and lists 7. We compare both readers on the same file.

All 31 reads in the [json_tree block](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/json/default.sqltest#L3359-L3688)
match. They check subtree paths, ordering, parent links and node IDs.
Correlated calls like `FROM t, json_tree(t.tags)` remain unsupported.

The JSON count includes 18 [conversions](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/json/default.sqltest#L2480-L2615)
of the form `json(jsonb(text))`. The intermediate value never leaves the expression.
RattleSQL returns text directly and cannot read or return a JSONB BLOB.

A separate [test](../tests/test_json.py) generates 4,000 documents with repeated keys,
mixed quotes, comments and nested lists. It compares compact output with SQLite 3.45.1,
3.46.1 and 3.53.1, including the immediate conversion above. The last two versions
also support `json_pretty`. All 40,000 text results matched byte for byte.

Run `make dialect-extra` with SQLite 3.46 or later and JSON support. Use
`RATTLESQL_BIN=bazel-bin/rattlesql make dialect-extra` after `make proof` for the checked CLI.
`python3 tools/dialect.py --extra --verbose` prints a diagnostic for each refusal.
After adding support, run `make dialect-extra-record` and review [the named matches](../site/extra.json).

The six default.sqltest files at the same [pin](#inputs) contain 632 cases.
Exclude 56 expected errors and five multi-statement tests. One query needs the
`generate_series` extension. Two use negative JSON array indices with the arrow
operators, which require SQLite 3.47. The [runner](../tools/dialect.py) names these three
exclusions. Any other SQLite error fails the run. Both samples use the same backup
procedure, digest checks and typed comparison.

### Track durations

[Try](https://rattlesql.dev/coverage.html#duration) filling a 40-minute slot with one of Chinook’s first eight albums.

```sql
SELECT AlbumId, count(*) AS songs,
  sum(Milliseconds) / 60000 AS minutes,
  mod(sum(Milliseconds), 60000) AS ms
FROM Track WHERE AlbumId <= 8
GROUP BY AlbumId
HAVING minutes <= 40
ORDER BY AlbumId;
```

Four albums pass. Two run long. Album 1 totals 2,400,415 ms, just 415 ms
over the cutoff. Album 4 runs 53.259 seconds over. Change the last test to
`HAVING sum(Milliseconds) <= 2400000` and only albums 2 and 3 remain.
Both queries visit 58 data pages and decode 3,503 tracks. Looking up
album 1 alone costs four visits and 20 decodes with the index.

How many seconds past the last full minute does each song on album 1 run?

```sql
SELECT TrackId, Name, mod(Milliseconds, 60000) AS tail
FROM Track WHERE AlbumId = 1 ORDER BY tail, TrackId LIMIT 3;
```

“C.O.D.” comes first at 19.836 seconds past the minute, followed by
“Snowballed” and “Breaking The Rules”. Sorting by the remainder decodes
ten index entries and ten tracks. Taking the first three tracks by ID
decodes three of each. Both plans visit four data pages, excluding the schema.

Four of the ten songs finish less than 25 seconds past the minute.

```sql
SELECT count(*) FILTER (WHERE mod(Milliseconds, 60000) < 25000) AS hits,
       count(*) AS tracks
FROM Track WHERE AlbumId = 1;
```

Put the same condition in WHERE to list the four songs. Using the album index
costs four page visits and 20 decodes. `NOT INDEXED` reads 58 pages and 3,503
tracks. In a LEFT JOIN put the cutoff in ON to keep albums with no matches.
For albums 1, 2 and 3 the counts are 4, 0 and 2.

`make catalogue` checks 15 [requests](../tools/catalogue.py) through the CLI,
Python and Node. A two-column FILTER on track and album IDs needs only the index.
So do two counts with separate filters on track IDs. On album 1 the counts
are six and four. Their remainder is `2.0` after ten index entries and no table reads.
The [math cases](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/math/default.sqltest#L278-L307)
cover a constant divisor and a second column. The [matrix](../tests/test_functions.py)
checks 16,384 results including signed zeros against SQLite 3.45.1, 3.46.1 and 3.53.1.

A separate [driver test](../bindings/test_parameters.py) pairs eight aggregates
with independent filters on both table layouts and on limited subqueries.
Of 1,024 queries, 1,016 matched all three versions including the sign of zero.
Eight repeated a filtered MIN or MAX on the same grouped column. RattleSQL
refused these before returning column names.

### Subtracting filtered counts

On album 1, six songs run under four minutes and four run at least that long.
The difference is two. The sum of all ten durations is 2,400,415 ms.

```sql
SELECT count(*) FILTER (WHERE Milliseconds < 240000)
     - count(*) FILTER (WHERE Milliseconds >= 240000) AS balance,
       sum(Milliseconds), count(*) OVER ()
FROM Track WHERE AlbumId = 1;
```

The CLI, Python and Node return `[2,2400415,1]` on `main`. The query visits
two index and two table pages. A [second query](../tools/catalogue.py)
takes the 100 tracks after track 3. It counts 31 under four minutes and
returns a total of 27,071,333.0 ms after three page visits.

The [driver test](../bindings/test_parameters.py) compares 2,048 pairs
of filtered aggregates on both table layouts and on a subquery with
LIMIT and OFFSET. All matched SQLite 3.45.1, 3.46.1 and 3.53.1, including
result types. Another 512 queries put a window directly on a WITHOUT ROWID
table. The reader refused them before returning column names.

### Counting summary rows

The [summary query](cli.md#counting-summary-rows) counts tracks and then counts
the rows left after aggregation. The checked CLI, Python and Node agree with SQLite
on six [Chinook queries](../tools/catalogue.py) in `make catalogue`.

| Album | Longest track (ms) | Tracks | Summary rows | Data page visits | Records decoded |
|---|---:|---:|---:|---:|---:|
| 1 | 343,719 | 10 | 1 | 4 | 20 |
| 999 | NULL | 0 | 1 | 2 | 0 |

The two visits for the missing album are index pages. Neither plan counts schema
reads. With only the track count and a row number, the album index covers both
`HAVING count(*) >= 10` and `HAVING count(*) >= 11`. Both read ten entries on
two pages. Only the first returns a row.

## Changes between tracks

[Try](https://rattlesql.dev/coverage.html#neighbors) **Change** on album 1.
The first song lasts 343,719 ms and the next lasts 205,662 ms.
[Subtracting LAG](cli.md#previous-and-next-tracks) returns **−138,057 ms**.
The [ten rows](../site/changes.json) cost four page visits and 20 decoded records.

`make catalogue` compares eight such calculations against SQLite with the checked CLI,
Python and Node. Track 14 falls 72,856 ms short of the longest song. The biggest
drop among the first 100 tracks comes at track 51. Ordering by that difference
requires all 100 rows even with LIMIT 5.

Two [pinned](../third_party/turso/README.md) tests use arithmetic around a window result.
`window-nested-in-expression` adds a person’s age to the oldest age in their ZIP code.
`lag-in-subquery-aggregate` sums the changes between consecutive integers from 1 to 20.
There are 20 rows and 19 differences. The first NULL contributes nothing.

On main, eight more requests combine two window results. For track 6 the
[sum](cli.md#previous-and-next-tracks) of the two neighboring durations is
**577,645 ms**. Ranking the first 100 tracks by file size and by playing time
puts track 5 **78 places** apart. The two ranks need different orders, but
the engine reads the tracks once on three pages.

The pinned `lag-lead-arithmetic` case adds the adjacent numbers in 1 through 5
with zero at either end. It returns 2, 4, 6, 8, 4. Ordering by the sum must
move both operands together when they share the same window.

## Window navigation

[Step through](https://rattlesql.dev/coverage.html#neighbors) the ten tracks on Chinook album 1.
Finding each song’s neighbors costs two index and two table page visits for the whole album.
`make catalogue` also checks a two-song preview, album openers and missing composer credits
through the CLI, Python and Node.

Choose **Jump** to skip one track for each full minute of the current song.
The [recorded query](../site/jumps.json) goes from track 1 to 10, then 14.
The next jump lands beyond the album, so LEAD returns NULL. The ten lookups
still take four page visits. Eight requests check calculated arguments in all
three clients, including the previous album’s duration and a customer’s change
in invoice total. The first invoice uses its own total as the fallback.

Six [collation queries](cli.md#window-collations) run through each client.
Ordering all 275 artists by name takes three data pages. JET ranks 116th in
byte order and 123rd under NOCASE. Counting recordings by title under NOCASE
visits 58 pages for 3,503 tracks. Five share the title “The Trooper”.

Run `RATTLESQL_BIN=bazel-bin/rattlesql make dialect-navigation` after `make proof`.
On SQLite 3.45.1, 3.46.1 and 3.53.1 the checked CLI matched **80 of 82** queries
and refused two before returning any rows. All 38 LAG and LEAD queries matched.
FIRST_VALUE and LAST_VALUE account for 21 of 21, NTH_VALUE for 21 of 23.
Both refusals generate large BLOBs from three copies of a CTE joined with CROSS JOIN.
The [CASE example](cli.md#conditional-track-names) checks the difference between
a missing row and a selected NULL. Four queries on two albums each take four page visits.
[Results](https://rattlesql.dev/coverage.html#navigation) link each match to its upstream query.

This sample takes every single deterministic SELECT or WITH query with a named setup
and a successful expectation in three [Turso files](../third_party/turso/README.md).
The [runner](../tools/dialect.py) checks each file’s hash, runs its setup in a fresh
database, then reopens the snapshot read-only. SQLite supplies the expected rows,
types and order. A wrong answer fails the run. Review [named changes](../site/navigation.json)
after `make dialect-navigation-record`. The two earlier samples stay fixed.

The same command checks 15 invalid queries separately. Three misuse a window
function and twelve supply an invalid NTH_VALUE position. One fails only after
two valid positions. SQLite must report the expected error. RattleSQL must exit
with a diagnostic and no rows. Some inputs fail during parsing, so this check
does not imply identical error messages or support for the surrounding syntax.

The four [window function queries](cli.md#functions-on-window-results) check the length of
the preceding title, the second song on two albums, the next artist and a rolling invoice average.
Album 1’s second title has 21 characters. Album 2 has no second song. SQLite returns
`'null'` for its type and SQL NULL for its length. All three clients preserve the distinction.

Four more Chinook checks [quote](cli.md#sql-literals-and-hexadecimal) the previous title,
show the next artist’s UTF-8 bytes, flag albums missing a second song and number tracks in reverse.
The first query visits four pages. At track 8 the previous title becomes `'Let''s Get It Up'`.
At track 1 there is no previous title, so the result is the four characters `NULL`.

[Album openers and closers](cli.md#album-openers-and-closers) take the same four
page visits as the neighbor query. Finding the second longest track on each album
takes all 3,503 tracks on 58 pages. In the checked build, the CLI and both drivers
also agree with SQLite on a single-track album and the first four running results.

For one frame lookup with no DISTINCT or change in order, LIMIT can skip later
position checks. OFFSET still evaluates skipped rows. The complete partition
remains buffered, so a closing song can come from beyond the output page.
With several calls, RattleSQL can reject an invalid position beyond LIMIT.

A [moving count](measurements.md#moving-counts) also checks the number of composer
credits in the last three tracks. At the end of album 8, COUNT(*) returns three
and COUNT(Composer) returns zero. The checked CLI visited four data pages.
`make catalogue` checks the same four moving-window queries through all three clients.
Four more calls compare rolling track durations, sums of grouped counts and the
previous invoice per customer. On album 8, track 76 has no next song. For the
two following rows, SQLite and all three clients return 0.0 for TOTAL and NULL for SUM.

The [moving minimum and maximum](cli.md#moving-windows) take four page
visits for ten frames of up to three songs each on album 1. The clients also compare upcoming
composer credits, the size of neighboring albums and each customer’s invoice range.

### Track lengths in seconds

```sql
SELECT DISTINCT AlbumId,
  first_value(Milliseconds / 1000) OVER w AS opener,
  nth_value(Milliseconds / 1000, 2) OVER w AS second,
  last_value(Milliseconds / 1000) OVER w AS closer
FROM Track WHERE AlbumId = 1
WINDOW w AS (ORDER BY TrackId ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING);
```

Chinook’s first album opens with 343 seconds, follows with 205 and closes with 270.
Integer division drops fractions. Album 2 has no second track, so its second
duration is NULL. Both reads visit four data pages each.

`make catalogue` compares the checked CLI, Python and Node with SQLite 3.53.1 on
these two reads, a moving frame with fractional seconds and grouped album minutes.
`make windows` checks 768 more expressions, including division by zero,
integer overflow and a position that changes on every row.

### Sorting names

```sql
SELECT ArtistId, Name FROM Artist
ORDER BY Name COLLATE NOCASE, ArtistId LIMIT 5 OFFSET 115;
```

The first name on this page is Jack Johnson. Change NOCASE to BINARY and it’s JET.
Both queries read the same 275 artists on three data pages. The checked CLI,
Python and Node also find [all four recordings](#title-spellings) on a single
page with `ORDER BY Name COLLATE NOCASE, TrackId LIMIT 4 OFFSET 717` on Track.

Run `make catalogue` for seven [Chinook queries](../tools/catalogue.py) on SQLite 3.53.1,
including a join, a CTE, grouped titles and composer credits. `make indexes` checks
640 more orders against SQLite on mixed values with a BINARY index. They include
embedded zero bytes, spaces, NULL placement and pages that end in a tie.

### Title spellings

[Try](https://rattlesql.dev/coverage.html#spelling) “Dazed and Confused”. All four recordings
share a title under NOCASE. Under BINARY, tracks 340 and 1621 share “and” while 1581 and
1666 share “And”. Eight titles split this way, affecting 20 recordings.

`make catalogue` copies the 3,503 track IDs and names into a temporary SQLite table
with `Name TEXT COLLATE NOCASE`. Chinook itself uses BINARY. The first window inherits
the declaration and the second overrides it. Each returns the number of recordings
and the lowest track ID in the partition. The checked CLI visits 22 data pages.
It and both drivers match SQLite on every row. The [demo](../site/spelling.json)
keeps just the rows where the counts differ.

### ROWS frames

[Results](https://rattlesql.dev/coverage.html#frames) cover all 46 valid queries in Turso’s pinned
[rows_frame.sqltest](../third_party/turso/README.md). The checked CLI matched **36 of 46**
and refused 10 before returning any rows on SQLite 3.45.1, 3.46.1 and 3.53.1.
The suite includes leading and trailing sums, averages with NULLs and partition resets.
Two cases test what happens when a skipped row leaves the frame. For inputs
10, 20, 30, 40, 50, a two-row sum excluding 20 gives **10, 10, 30, 70, 90**.
At 40 the engine removes nothing because 20 never entered the sum.
Seven refusals use `printf` around a window result. Three use invalid offsets
on an empty table. SQLite checks these only when it processes a partition.
RattleSQL checks them when preparing the statement.

The pinned `(1+1) PRECEDING` and `'2' PRECEDING` cases both match.
Another 216 [generated queries](../tools/windows.py) vary the offset, frame
and partition order. `make catalogue` compares four more requests with
SQLite through the CLI, Python and Node. A trailing three-song sum on
album 1 reaches **783,307 ms** at track 7. The four page visits include
two index pages and two table pages.

Run `RATTLESQL_BIN=bazel-bin/rattlesql make dialect-frames` after `make proof`.
It uses the same per-query snapshots and exact ordering as the navigation sample.
The 17 invalid statements have a separate check. The SQLite error must match the
expected syntax, frame specification or offset error for the named case.
Review [changes](../site/frames.json) after `make dialect-frames-record`.

### Album playlists

[Try](https://rattlesql.dev/coverage.html#picks) two cutoffs on the first eight Chinook albums.
The [query](cli.md#grouping-and-totals) builds a playlist only for albums with ten or more songs.

| Album | Songs | At least four minutes | At least six minutes |
| --- | ---: | --- | --- |
| 1 | 10 | `[1,10,12,14]` | `[]` |
| 2 | 1 | NULL | NULL |
| 5 | 15 | 14 IDs | `[37]` |

On main, `make catalogue` checks both results through the checked CLI, Python and Node
against SQLite 3.53.1. Both queries scan 3,503 tracks across 58 data pages, excluding the schema.
With `WHERE AlbumId = 1`, checking the song count and returning the total length takes four
pages. Album 1 runs for 2,400,415 ms.

### Counting long songs

[Try](https://rattlesql.dev/coverage.html#filter) the last three songs at track 12.
FILTER keeps tracks 10, 11 and 12 in the frame. Only 10 and 12 run at least four
minutes. WHERE removes the shorter songs first, so the frame reaches back
to track 1. All three songs now count.

Pass the comparison to SUM or COUNT and track 11 stays in the frame.
SUM adds 1 + 0 + 1. COUNT includes the zero and returns 3. A missing
duration would give NULL, which both aggregates skip. See the same
[comparison](measurements.md#counting-true-values) on 65,536 rows.

`make catalogue` checks [all four queries](../site/filter.json) and eight more
through the checked CLI, Python and Node against SQLite 3.53.1. Each of the
four visits two album index pages and two Track pages, decoding ten index
entries and ten table records. WHERE returns four rows. The others return ten.

The original **long songs** request uses the same WHERE clause and sorts by
duration. The automatic plan and `INDEXED BY IFK_TrackAlbumId` each visit four
data pages. `NOT INDEXED` visits 58 and decodes all 3,503 tracks. All three
plans return the same four track IDs and titles in the same order. These
[logical visits](indexes.md#filtering-index-hits) exclude the schema.

On main, five more [catalogue queries](../tools/catalogue.py) check FILTER
without OVER. On album 1 the four long tracks add up to **1,141,367 ms**.
A one-hour cutoff leaves the album in the result with a count of 0 and a NULL sum.
Both queries visit four pages. Counting tracks with `TrackId >= 10` on that
album needs just the two index pages. The index holds both album and rowid.

What if the cutoff moves to six minutes? The first album has ten songs,
all shorter. These three LEFT JOIN queries count joined rows with `count(*)`
and qualifying songs with `count(t.TrackId)`. Only the first uses FILTER.

| Apply the cutoff in | Joined rows on album 1 | Six-minute songs | Albums returned out of eight |
| --- | ---: | ---: | ---: |
| FILTER on the song count | 10 | 0 | 8 |
| ON | 1 | 0 | 8 |
| WHERE | No row | No row | 6 |

ON leaves a single row with NULL track columns. WHERE removes that album entirely.
The [three queries](../tools/catalogue.py) run through the CLI and both drivers.

Six more queries check ordered lists on SQLite 3.44 and newer. The
[track list](cli.md#grouping-and-totals) counts all ten songs but prints four
titles, longest first. It reads four pages. Asking for just the IDs from
10 up in descending order returns `[14,13,12,11,10]` from two index pages.
At an hour, an empty selection gives SQL NULL for the titles, `[]` for
the JSON array and `{}` for the object.

### Comparing albums

[Try](https://rattlesql.dev/coverage.html#albums) the album filter. [One query](cli.md#comparing-albums) compares each album with its predecessor.
With a ten-track minimum, the direct query and the CTE both return five of the first
eight albums. Both decode [76 entries on two index pages](indexes.md#counting-a-range-of-albums).
Forcing a table scan with `NOT INDEXED` takes 58 pages. The [same test](../tools/catalogue.py)
ranks album 141 first with 57 songs and checks that the running count ends at
3,503 on album 347. Each of those two queries reads all ten album index pages.

On `main`, require three songs of at least four minutes each. Six albums
qualify either way. The [demo](https://rattlesql.dev/coverage.html#albums)
shows how many songs from album 4 reach the next row.

| Where the cutoff applies | Long songs on album 5 | Previous album | Songs counted by LAG |
|---|---:|---:|---:|
| FILTER on the first count | 14 | 4 | 8 |
| WHERE before grouping | 14 | 4 | 7 |

The direct FILTER query and the two-step CTE return identical rows.
All three queries read 3,503 tracks on 58 pages. The CLI,
Python and Node check the [published rows](../site/albums.json) against SQLite.
Another [384 cases](../tools/windows.py) vary FILTER, arithmetic, HAVING
and the direction of the running total.

## Longest tracks

Run `make catalogue` with the checked CLI and library to compare the [album query](cli.md#numbering-tracks-within-an-album)
and three variations through the CLI, Python and Node. On Chinook, the checked reader
decoded 3,503 tracks in 58 table page visits. Selecting the first track in every
partition gave 347 rows. Filtering for album 1 before numbering took two index
and two table page visits for ten tracks. These counts exclude the schema.

The [MAX query](cli.md#which-row-supplied-the-maximum) returns the same
347 IDs, titles and durations as selecting row number one, with the same
58 page visits. Each album has a unique longest track. On album 100,
“05 - Phantom of the Opera” wins at 428,016 ms. Only consider songs under
five minutes and “06 - Transylvania” wins at 259,343 ms. Both queries visit
four pages. Album 0 is missing. Its MAX query returns one row of three NULLs
after two index pages. The [runner](../tools/catalogue.py) checks all six
requests, including the shortest track on each of albums 100 through 102.

Four more requests check [running totals](cli.md#running-totals), extrema
and counts. All three pinned `row_number()` cases match, including tied rows in
two partitions and a VALUES list without an explicit ordering key.

[Two songs](https://rattlesql.dev/coverage.html#ties) on album 24 last 240,091 ms.
RANK puts both fifth. The next song ranks seventh, or sixth with DENSE_RANK.
COUNT with the default RANGE frame gives both songs six. With ROWS it gives
five and six. Either song can come first when duration is the only key.
The five displayed rows start at offset three. Against SQLite 3.53.1,
`make catalogue` checks the [results](../site/ties.json) and the checked CLI’s two
index and three table page visits. Ordering the same 23 tracks by ID gives
33,149 ms elapsed after one track and 4,238,776 ms for the full album.

Four [distribution queries](../tools/catalogue.py) check relative ranks, quartiles,
the shortest tenth of each album and ordering by a hidden percentile. On album 24
four tracks are longer than the two tied tracks. Both have a percent rank of
4/22 and a cumulative distribution of 6/23. The [quartiles](cli.md#running-totals)
use the same five page visits. Comparing all albums takes 58 table page visits.

[Rank both songs](cli.md#running-totals) within their album and against
the entire catalogue in one SELECT. Both rank fifth on album 24 and 2,037th
among 3,503 tracks. The checked CLI visits 58 track pages once across both
rankings. Each sort rearranges positions in one buffer. The pinned Turso
`window-multiple-functions` case uses six functions across four window definitions.

A [CTE](cli.md#reading-a-query-result) can limit the input before ranking.
Take the first 100 tracks by ID, keep tracks lasting at least five minutes, then
rank them by duration. The checked CLI decoded 100 rows on three pages.
“You Oughta Know (Alternate)” led at 491,885 ms.

Sort tracks by total album duration without returning that total, or use
`SELECT DISTINCT AlbumId, sum(Milliseconds) OVER (PARTITION BY AlbumId) AS ms`
to show one total per album. Both read 3,503 tracks on 58 pages. Album 229
leads with 70,665,582 ms. Its first track is “A Tale of Two Cities”.

`make windows` generates [26,310 queries](../tools/windows.py) on a separate snapshot.
The fixture mixes INTEGER 1, REAL 1.0, TEXT '1' and a single byte 0x31. The first two
share a partition, the other two each have their own. In 4,608 cases the same sort keys
reappear with different frames. These check SQLite's exact traversal on two unindexed
tables. SQL allows ties to come out differently on another plan.
Another 720 pass predicates to six window aggregates, including NULL endpoints,
moving frames and filters. A false argument stays in the frame as zero.
A further 1,080 apply functions to window results. They compare DISTINCT, aliases
and repeated expressions, including lookups past the end of a partition.
Another 160 check all five spellings of a NULL test before an implicit alias.
In 604 queries, arithmetic combines a window result with a column or number.
The 1,344 collation cases use a separate table with embedded zeros, trailing
spaces, Unicode, numbers and BLOBs. They vary partition keys and ordering
independently, including three different orders on the same column.
Another 352 check inherited collations and explicit overrides, including ties across window passes.
A separate [limit test](../tests/test_window.py) compares RANK, COUNT and LAG on
65,536 rows under NOCASE and RTRIM. One more row triggers an error before output.
A further 732 combine two calls, including 84 on tied keys with aliases, column
numbers and repeated expressions in ORDER BY.
Another 896 calculate a value on the destination row or an offset or fallback
on the current row. A frame limited to the current row still permits both lookups.
Another 960 vary the CASE condition, result types, order, partition and frame across five functions.
A separate 288 test a single summary row across two frames, including empty inputs and HAVING.
A further 1,152 queries run windows over groups. With MIN or MAX, even the type of a
group key can depend on the row that supplies the result. A [regression test](../tests/test_group.py)
groups INTEGER 1 with REAL 1.0 and checks the type returned for the winning row.
In 1,152 moving-frame queries the tests also compare extrema over NULLs, text,
BLOBs and numbers. Another 588 try every legal pair of ROWS bound categories with
integers around 2⁵³ and the signed 64-bit limits.
For rolling sums, 1,280 cases mix INTEGER, REAL and NULL values, vary both
frame edges and check the complete result after sorting.

Another 450 queries give four aggregates different filters on one frame.
SQLite 3.45.1 and 3.46.1 ignore FILTER on moving MIN and MAX. For example,
`max(v) FILTER (WHERE 0) OVER (ORDER BY v ROWS 1 PRECEDING)` on a single
1 returns 1. SQLite 3.53.1 and RattleSQL return NULL. The runner checks
the filtered extrema against equivalent CASE expressions on every version
and checks the original SQL too when the SQLite probe returns NULL.

For a tied minimum, a reverse index scan can encounter REAL 1.0 first
where a table scan sees INTEGER 1. The descending GROUPS comparison pins
a table scan with `NOT INDEXED` so both engines visit the same tied value first.
Run `make verify` to repeat the comparison with the checked build.

## Join checks

`make joins` runs [21,472 comparisons](../tools/joins.py) outside the pinned sample.
The checked CLI compares types and values in order. A refusal fails the run.
All cases matched SQLite 3.45.1, 3.46.1 and 3.53.1 on eight schema pairs.
Repeat with `make verify`.

| Cases | What varies |
| ---: | --- |
| 9,600 | Eleven ON conditions for each of INNER, LEFT, RIGHT and FULL, plus USING and NATURAL for INNER and LEFT |
| 800 | Eight rowid offsets on two INTEGER PRIMARY KEY columns, in all four join types |
| 8,192 | Three tables, all 16 combinations of joins, four conditions, four filters and four projections |
| 1,728 | Windows over four join types, three ON conditions, three filters and six projections |
| 1,152 | Indexed subqueries on both sides, including misses, repeated keys and LIMIT before the join |

The first 10,400 cases use five filters and five projections. Keys include NULLs,
duplicates, embedded NULs, BLOBs and integers beyond the exact range of a double.

[Four Chinook queries](../tools/catalogue.py) exercise [unmatched rows](cli.md#keeping-unmatched-rows)
in Python and Node. A RIGHT JOIN finds 71 artists without albums. A FULL JOIN
returns 418 rows, one per album plus those 71 artists. Restricting ON to the
first 100 album IDs keeps 100 matches, 220 artists and 247 albums without a
match. Each query visits seven table pages and decodes 622 rows after schema lookup.

Seven [window queries](cli.md#windows-over-joins) join Chinook tables in all three clients.
Two compare [the same four tracks](indexes.md#filtering-before-a-join) with and without an index lookup.
The Grunge playlist takes 31 page visits. The last running total is 4,122,018 ms
for all 15 tracks. A three-table join finds the first
and last songs by ID for playlists 16–18 in 41 visits. Two empty playlists take 25 visits.
LEFT JOIN keeps a row for each, so `count(*) OVER w` returns one and
`count(t.TrackId) OVER w` returns zero.

The pinned joins include a [four-way self join](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/join/default.sqltest#L292)
and queries mixing INNER and LEFT joins or chaining USING clauses.
All 47 pinned joins match. One [unordered query](#reproduce) returns its rows in a different order.

### Matching text prefixes

Which album titles start with the same two letters as an artist’s name?
In Chinook, AC/DC matches *Acústico MTV [Live]*. The [query](cli.md#joining-tables)
compares prefixes across the whole catalogue, regardless of who recorded each album.

On main, the checked CLI, Python and Node return **1,168 pairs** for 217 artists.
A LEFT JOIN finds the other 58 artists. Each query reads seven data pages and decodes
622 records. Reproduce with `make catalogue` and SQLite 3.53.1.

Which three characters start the most song titles? This query returns
`THE` (219 tracks), `YOU` (38), `COM` (32), `LOV` (30) and `WHE` (26).

```sql
SELECT upper(substr(Name,1,3)) AS opening, count(*) AS tracks
FROM Track GROUP BY 1 ORDER BY tracks DESC, opening LIMIT 5;
```

The CLI and both drivers read the same 3,503 tracks on 58 data pages.
The [test](../tools/catalogue.py) orders by `-1 * count(1)` as in the pinned
GROUP BY case. It also checks initials on 275 artists and groups the matching
artist and album pairs. The most common shared prefix is `TH` with 420 pairs.

How large a result can the reader handle? `make joins` also builds a table of 65,536
rows on 4 KiB pages and matches each name to a code in reverse order. SQLite uses
an expression index. RattleSQL computes each prefix once per input row and sorts
the right side’s positions. Both LOWER and UPPER matched every pair in order on SQLite
3.46.1 and 3.53.1, visiting 1,032 table pages across two scans. Changing one code
gives the first name two matches and the last none. The extra NULL row brings
the left join to 65,537 pairs, so the reader refuses the count before output.

## Track credits

[Try](https://rattlesql.dev/coverage.html#credits) three tracks from one album, then three
from different albums. In the first case the reader decodes three tracks, one album and
one artist. In the second it decodes nine records. Both take six page visits.
If all three IDs are missing, the reader skips Album and Artist.

`make catalogue` runs all four [examples](../site/credits.json) through the CLI and both
drivers. The test checks each table’s root page against sqlite_schema, then checks page
visits and records decoded separately. The demo replays the measurements on Chinook.

[One query](cli.md#joining-tables) finds the album and artist for track 1.
It returns *For Those About To Rock (We Salute You)* by AC/DC. A second query starts
with all 275 artists. Two LEFT joins keep the 71 artists with no tracks. Iron Maiden
leads with 213 tracks, followed by U2 with 135.

These five extra requests run through the same CLI, Python and Node checks as
the original 16 in `make catalogue`. The checked CLI reports the following work
on Chinook with SQLite 3.53.1 as the reference. Visits exclude schema pages.

| Request | Rows | Page visits | Records decoded |
|---|---:|---:|---:|
| Track 1, album and artist | 1 | 6 | 3 |
| Track −1, missing | 0 | 2 | 0 |
| Top five artists by track count | 5 | 65 | 4,125 |
| Count artists without tracks | 1 | 65 | 4,125 |
| First five credits in playlist 5 | 5 | 89 | 12,835 |

[The first version](https://github.com/RattleSQL/RattleSQL/commit/d257958) of the track lookup
decoded 623 records. Looking up the matching album and artist by ID reduces that to three.
A missing track skips both other trees. The two artist reports still use full scans.

## Music catalogue

Run `make catalogue` to try [16 requests](../site/catalogue.json) against
[Chinook](corpus.md). The first 12 use a single table without grouping. The final four need joins or grouping.
All requests use the same SQL and bound values in SQLite, the checked CLI, Python
and a local npm installation. The CLI uses `text:` for text parameters. All three readers must
agree on every refusal. A successful CLI call must return the exact typed rows in order.
Both RattleSQL drivers read the file and a byte image. The [runner](../tools/catalogue.py) checks
column names even for the missing track, plus row order, field types and values. Unsupported
requests must fail before either driver delivers a header or row.

All 16 catalogue requests match SQLite 3.53.1. The [report](https://rattlesql.dev/coverage.html)
shows the checked CLI's `--stats` for every matching request. Page visits exclude the three schema
pages. These are logical visits on the pinned file, independent of the operating system's cache.
The runner repeats each query with statistics enabled and verifies the rows again.
It also checks the [published results](../site/rows.json), including headers for empty results, against SQLite.
The [walkthrough](music.md) compares time and peak memory through Python and TypeScript.

| Request | Rows returned | Data pages visited | Records decoded |
| --- | ---: | ---: | ---: |
| Look up track 1 | 1 | 2 | 1 |
| Next ten tracks after ID 50 | 10 | 3 | 10 |
| Count tracks in playlist 1 | 1 | 9 | 0 |
| Find the first eight artists starting with A | 8 | 3 | 275 |
| List the tracks on album 1 | 10 | 4 | 20 |
| [Long songs](#counting-long-songs) on album 1 | 4 | 4 | 20 |
| Count tracks and sum durations for the first ten albums | 10 | 58 | 3,503 |
| Find the artist for album 1 | 1 | 4 | 2 |
| List the first eight tracks in playlist 1 | 8 | 82 | 12,218 |
| Rank artists by album count | 10 | 7 | 622 |

The playlist count uses index entries directly. The album request reads ten AlbumId index entries
and [looks up](indexes.md#looking-up-columns-outside-the-index) ten names in Track.
It visits two pages in each tree. The playlist join reads 8,715
playlist entries and 3,503 tracks. Each traversal contributes its own page count. To try the artist search,
run `make catalogue` first, then run

```sh
bazel-bin/rattlesql .local/corpus/Chinook_Sqlite.sqlite --stats \
  'SELECT ArtistId, Name FROM Artist WHERE Name LIKE ? ORDER BY Name, ArtistId LIMIT ? OFFSET ?' text:A% 8 0
```

### Comparing columns

On the pinned Chinook file the [first five self-titled albums](cli.md#tables-and-filters)
start with Audioslave and Black Sabbath. The checked CLI visits seven data pages and
decodes 622 records to compare artist names with album titles.

Two more queries compare rows from the same table. Four employees work in a different
city from their manager. There are 138 pairs of customers in the same country when
`a.CustomerId < b.CustomerId` excludes each customer and the reverse pair.
The [runner](../tools/catalogue.py) checks all three queries separately from the original
16 with `make catalogue`, including column names and types in Python and Node.

[Try](https://rattlesql.dev/coverage.html#self-titled) moving the title comparison
from ON to WHERE. Eleven artists have an album with the same name. With the
comparison in ON, each unmatched artist or album can still get a row of its own.

| Join | Title test in ON | Title test in WHERE |
| --- | ---: | ---: |
| LEFT | 275 rows | 11 rows |
| RIGHT | 347 rows | 11 rows |
| FULL | 611 rows | 11 rows |

The full join returns 11 pairs, 264 artists and 336 albums without a title match.
With the test in WHERE, only the 11 pairs survive. For each query the runner checks
counts and individual rows through the three clients, including IDs, names, titles
and NULLs. All six queries visit seven data pages and decode 622 records.

### Missing composer credits

The [comparison](cli.md#grouping-by-a-comparison) with `'AC/DC'` returns
three groups. Eight tracks credit AC/DC, 2,518 have a different credit
and 977 have no composer listed. The checked CLI visits 58 data pages
and decodes 3,503 records. A second query groups customers by country
inside a CTE. Five live in Brazil and 54 elsewhere. It visits three pages
and decodes 59 records. Both queries run through Python and Node against
SQLite on the same Chinook bytes in `make catalogue`.

The [NULL test](cli.md#checking-for-missing-values) finds 977 missing credits
in 58 page visits. Among the first 100 tracks by ID, 14 have no credit.
That query takes three page visits. A left join for tracks 54, 63 and 9999
decodes two tracks in four page visits. Only track 63 exists without a credit.

Sorting the same three requests by availability and then by missing credit
returns 63, 54 and 9999 for the same four visits.

[Try](https://rattlesql.dev/coverage.html#missing-credits) changing the order
of the first three tracks. Each query puts missing credits first. On the pinned
Chinook file, `make catalogue` compares the checked CLI, Python and Node with
SQLite 3.53.1. The CLI counts logical page visits excluding the schema.

| Break ties by | Track IDs | Page visits | Records decoded |
| --- | --- | ---: | ---: |
| Lowest ID | 63, 64, 65 | 3 | 65 |
| Highest ID | 3499, 3497, 3496 | 2 | 8 |
| Title, then ID | 2918, 3254, 3045 | 58 | 3,503 |
| Lowest ID among tracks 1–64 | 63, 64, 1 | 3 | 64 |
| Composer, then ID on album 85, full scan | 1073, 1074, 1077 | 58 | 3,503 |
| Same order with the album index | 1073, 1074, 1077 | 4 | 28 |

The [first query](cli.md#checking-for-missing-values) took 58 visits and
3,503 records with the [original sort](https://github.com/RattleSQL/RattleSQL/commit/0142771).
Once the reader finds three gaps in ID order, no later ID can displace one.
Tracks 1–64 have only two gaps. Track 1 takes the third spot.
Filtering on album 8 before sorting returns 63–65 in four visits. The index
and table each supply three records, down from 14 apiece.

Album 85 has two missing credits. To find the first credited composer after those
two gaps, the [sorter](indexes.md#sorting-matching-rows) needs all 14 tracks on that album.

Grouping by a missing invoice line counts 1,519 unsold tracks and 1,984
with a sale. The query uses `count(DISTINCT t.TrackId)` because a song can
sell more than once. It visits 72 data pages and decodes all 3,503 tracks
and 2,240 invoice lines. The CLI and both SDKs check these results.

Use [COALESCE](cli.md#column-functions) to show “Uncredited”
for the missing names. Looking up tracks 1, 63 and 64 keeps the first
credit and fills the other two in three page visits. Two IFNULL checks
supply “Individual” for three of the first five customers and “No album”
for artists 25, 26 and 28 after a LEFT JOIN.

### Title search

The first five titles containing “Rock” take eight data page visits and 436
decoded records in track ID order. Showing a match flag on the first four
tracks of album 1 visits two index pages and two table pages.

With [LIKE](cli.md#pattern-matching), 11 tracks credit someone whose name
contains “young”, 2,515 list other names and 977 have no credit.
A case-sensitive GLOB finds 68 artist names beginning with A, B or C.

Chinook has 62 album titles matching `LIKE concat('%', a.Name, '%')`.
The first five prefix matches include “BackBeat Soundtrack” by BackBeat.
Requiring the whole title to match the artist name drops that album.
Each join visits seven data pages and decodes 622 records. `make catalogue`
checks all eight pattern searches in the CLI, Python and Node.

### How long is a track title?

The most common length in Chinook is 13 characters, with 227 tracks.
Four titles are just two characters long. “FX” and “RV” appear once each,
and two tracks are called “Go”. Another query finds 2,526 tracks with a
nonempty composer field. Each [length query](cli.md#column-functions)
visits 58 data pages and decodes all 3,503 records in `make catalogue`.

The [longest list](cli.md#functions-on-aggregate-results) of titles on one
album takes 1,005 characters, including the commas and spaces. It belongs
to album 141. The same query for album 1 returns 187 characters for ten
tracks and visits just four data pages using the album index.

### Group labels

```sql
SELECT UnitPrice || ' × ' || count(*) AS sales
FROM InvoiceLine GROUP BY UnitPrice ORDER BY UnitPrice;
```

The two labels, **0.99 × 2129** and **1.99 × 111**, account for all 2,240 invoice lines.
The checked reader visits 14 pages after schema lookup. [Seven queries](../tools/catalogue.py)
exercise labels through Python and Node, including a filtered count of long tracks.
Two [Turso queries](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/groupby/default.sqltest#L358-L368)
use the label only to filter or sort groups.

SQLite versions can spell a REAL differently. For the same input, 3.46.1 prints
`0.000981` and 3.53.1 prints `0.0009810000000000001`. RattleSQL refuses that input.
[Tests](../tests/test_group.py) compare 8,200 REAL inputs within the [supported range](cli.md#labels-for-groups)
and 160 combinations of aggregation, concatenation and filtering.

### Integer labels

[Four requests](../tools/catalogue.py) compare formatted labels in the CLI,
Python and Node. On Chinook the first three tracks on album 1 have labels
`Track 0001`, `Track 0006` and `Track 0007`. Reading their names takes four
pages. Formatting the average duration on album 100 as `271882 ms` also
takes four. Hex artist IDs from `A-00FE` to `A-0101` take two pages.
Counting songs on every album takes ten index pages. Album 141 leads with 57.

The [flag test](../tests/test_functions.py) checks 81,840 strings against
SQLite 3.45.1, 3.46.1 and 3.53.1. It combines six conversions, 40 inputs and
every sequence of up to four flags. Order matters for signs. With the value
7, `%+ 04d` prints a space followed by `007`, while `% +04d` prints `+007`.

### Adding song titles

[Try](https://rattlesql.dev/coverage.html#totals) adding the titles on a Chinook album.
On *Iron Maiden*, they start with `01` through `09`. On *The Number of the Beast*,
only “22 Acacia Avenue” starts with a number. Its seven neighbors each contribute
zero to the sum and one to the count.

| Album ID | Tracks | SUM(Name) | AVG(Name) | TOTAL(Name) | Data page visits |
|---:|---:|---:|---:|---:|---:|
| 100 | 9 | 45.0 | 5.0 | 45.0 | 4 |
| 112 | 8 | 22.0 | 2.75 | 22.0 | 5 |
| 1 | 10 | 0.0 | 0.0 | 0.0 | 4 |
| 0 | 0 | NULL | NULL | 0.0 | 2 |

`make catalogue` compares the checked CLI, Python and Node.js with SQLite 3.53.1.
Each album has three queries. The first calculates totals, the second shows
each track's contribution and the third computes a running sum and the mean
of the last three titles. On album 100 the running sum goes from 1 to 3 to 6
and ends at 45. The last three titles average 8.0. The page count applies
to each query separately and excludes schema reads.
[Inspect](../site/totals.json) the SQL and rows or compare the [cost of wider frames](measurements.md#summing-text).

The [conversion tests](../tests/test_group.py) check 60,000 generated text and BLOB
values on SQLite 3.46.1 and 3.53.1. Another 1,080 inputs exercise grouped sums
and DISTINCT. Separate cases cover the [limits](cli.md#numbers-stored-as-text)
on integer and decimal conversion.

### Invoice totals

The 412 invoices add up to 2,328.60. Adding the 2,240 line prices gives
the same result on this snapshot. The invoice query visits ten data pages,
the line query fourteen. [Ranking customers](cli.md#grouping-and-totals)
puts customer 6 first with 49.62. An empty range takes two page visits and
returns NULL for both sum and average, 0.0 for total.

`make catalogue` checks the totals and four price filters in the CLI, Python and Node.
Five customers spent at least 45.50. The first five invoices between 0.99 and 1.98
take two page visits and 13 decoded records. An ID range from 100.5 to 104.9
reads exactly four records on three pages. Counting lines above 0.99 visits all
fourteen data pages.

A [separate test](../tests/test_group.py) adds 10¹⁶, 1 and −10¹⁶ in order.
A running binary64 sum loses the 1. The [correction](../third_party/turso/README.md)
keeps it, matching SQLite. The same test file checks 4,096 mixed inputs in 64 groups.

The [top five](cli.md#reading-a-query-result) customers spent
235.10 in all. Computing their total takes the same ten page visits
as ranking them. Skipping the ten newest invoice IDs and adding the next
ten gives 49.50 in three visits with 20 records decoded. The first page
past the end returns a count of zero, a NULL sum and a total of 0.0.
A fourth request formats a count of five tracks after decoding just five.

### Arithmetic on totals

The [genre query](cli.md#grouping-and-totals) subtracts tracks with a composer
from all tracks. Genre 7 has 309 missing credits. On the same file, grouping by album
and dividing total milliseconds by 60,000 gives 1,177 whole minutes for album 229.
Each query visits 58 data pages and decodes all 3,503 track records. An indexed lookup
for album 1 returns a mean length of 240,041 whole milliseconds in four data pages.
`make catalogue` checks all three against SQLite, including the Python and Node readers.

Playlist 1 has room for 210 more tracks under a limit of 3,500.
Subtracting the count from the bound limit takes nine page visits and
decodes no records. Two more checks group tracks by album. Album 2 has
11 open slots under a limit of 12. Album 340 fits into an hour 69 times.
Both visit 58 pages and decode 3,503 tracks.

The gap between the longest and shortest tracks is widest on album 227
at 2,723,015 milliseconds. That query reads all 58 data pages. For album 1
the shortest track is 143,883 milliseconds shorter than the longest.
The indexed query reads four data pages and decodes 20 records.

Two [grouped queries](../tools/catalogue.py) order by values absent from
the result. Sorting by the length of the track list puts albums 141, 253
and 23 first, with 57, 24 and 34 tracks respectively. Sorting genres by
total duration puts IDs 1, 19 and 21 first. Both queries bind −1 as the
multiplier, visit 58 data pages and decode 3,503 records.

Album 1's ten tracks total 2,400,415 milliseconds. Integer division gives
240,041, while `round(avg(Milliseconds))` returns 240,042.0. Album 999 has
no tracks. Its total is 0.0 and its average is NULL. The index lookup
visits two pages and decodes zero records. Across the full table the
[query with two conditions](cli.md#grouping-and-totals) finds
album 253 first, with 24 tracks averaging 2,925,574 milliseconds after rounding.

Two more requests use output names in filters and grouping. The first counts
tracks in four genres. The second finds albums with no credited composer
using `count(Composer) > 0 AS credited` and `HAVING credited = 0`.
The first four album IDs are 8, 14, 15 and 16.

The [group tests](../tests/test_group.py) also compare 1,800 combinations of operators,
aggregates, filters and ordering with SQLite across rowid and WITHOUT ROWID tables.
Another 120 expressions vary signs on both operands, including integer overflow.
The suite compares 72 combinations of aggregate, integer factor and sort direction.
On 65,537 rows, both `count(*) - 1` and `-count(*)` decode no table records.

### Ordered track lists

On SQLite 3.44 or newer, `make catalogue` also checks three [ordered lists](../tools/catalogue.py)
through the same CLI, Python and installed Node package. These are separate from the 16 original
requests. Each list has a deterministic order inside the aggregate. SQLite 3.53.1 and all three
readers agreed on these results on Chinook.

| Request | Rows returned | Data pages visited | Records decoded |
| --- | ---: | ---: | ---: |
| Track names on album 1 by TrackId | 1 | 4 | 20 |
| All tracks on the same album as track 1 | 1 | 60 | 3,504 |
| Album titles for the first ten artist IDs | 10 | 6 | 357 |

The [album lookup](indexes.md#aggregating-one-key) decodes ten index entries
and ten table records. The forced scan still visits 58 pages and decodes
3,503 tracks, the cost of the automatic plan on
[516df25](https://github.com/RattleSQL/RattleSQL/commit/516df25).

### Tracks without sales

**1,519 of 3,503 tracks** have no invoice line in Chinook. The [NOT EXISTS query](cli.md#testing-for-a-related-row)
can answer that question from two indexes. One supplies sold track IDs.
The other stores a track ID beside each album ID, including tracks with no album.

| Inputs | Data page visits | Records decoded |
| --- | ---: | ---: |
| Both tables | 72 | 5,743 |
| Track table and InvoiceLine index | 65 | 5,743 |
| Both indexes, also chosen automatically | 17 | 5,743 |

[Compare](https://rattlesql.dev/coverage.html#tracks-never-sold) the exact queries.
The indexes contain smaller records. All three plans still read every track and invoice line.
These are logical visits, excluding schema reads. They do not measure disk I/O or elapsed time.

The checked build matched SQLite 3.53.1. Run `make catalogue` for the [four extra queries](../tools/catalogue.py) in the CLI, Python and Node.
They also find artists without albums (3 visits), albums with a track of at least ten minutes
(60) and tracks in playlist 1 (26). Each list returns the first ten matches in ID order.
The original 16 requests and the pinned Turso comparison stay separate.

### Priorities without jobs

```sql
SELECT count(*) FROM priorities p
WHERE NOT EXISTS (SELECT 1 FROM jobs j WHERE j.priority=p.id);
```

Of 4,096 priorities, 512 have no jobs. The checked CLI and SQLite 3.53.1
agree on that count and the 3,584 priorities with jobs. [Run](../tools/indexes.py)
`make proof && RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/indexes.py` to compare plans.

| RattleSQL inputs | 4 KiB page visits |
| --- | ---: |
| Both tables | 1,588 |
| Jobs index and priorities table | 258 |
| Jobs table and priorities index | 1,505 |
| Both descending indexes, also chosen automatically | 175 |

Each plan reads 65,536 jobs and 4,096 priorities once, excluding schema reads.
The two indexes store priority and rank respectively, each beside a rowid.
The rank itself can be NULL. Its rowid still identifies a priority.

Changing the predicate to `p.id IN (SELECT priority FROM jobs)` finds the same
3,584 priorities with jobs and costs the same page visits. But `NOT IN`
returns **zero** in RattleSQL. Some jobs have a NULL priority, so each
of the 512 missing IDs has an unknown result. SQLite 3.53.1 returns zero
before the index is created and 512 with the descending index.
The runner reports this [difference](cli.md#tables-and-filters)
separately and checks all RattleSQL plans against the unindexed result.

If the question is which priorities have no assigned jobs, exclude NULLs explicitly.

```sql
SELECT count(*) FROM priorities
WHERE id NOT IN (SELECT priority FROM jobs WHERE priority IS NOT NULL);
```

Both engines now return **512**. RattleSQL visits the same 175 index pages.
It checks every job and keeps only the 57,344 assigned priorities before deduplication.

### Matching an album and genre

The [correlated IN query](cli.md#tables-and-filters) finds **520 tracks** whose album has a recording
of at least ten minutes in the same genre. NOT IN finds 2,983 more. All 3,503 tracks in Chinook
have both an album and a genre. On other files a NULL in a nonempty group can exclude a row from
both counts. Each query visits 116 data pages and decodes 7,006 records in two passes over Track.

`make catalogue` checks both queries against SQLite 3.53.1 through the checked CLI, Python and Node.
They sit outside the original 16. A separate [Turso example](../third_party/turso/in-correlated-subquery.sql)
checks that a member in one group cannot produce a match in another.

### Filtering a query result

Nine more Chinook [requests](../tools/catalogue.py) run under `make catalogue`.
The checked CLI, Python and Node matched SQLite 3.53.1, including column names in both drivers.
These requests are separate from the original 16. Page counts exclude the schema.

| Request | Rows | Data page visits | Records decoded |
| --- | ---: | ---: | ---: |
| Five [large albums](cli.md#reading-a-query-result) after the first | 5 | 10 | 3,503 |
| First four titles starting with B among the first 100 tracks | 4 | 2 | 31 |
| Four tracks after skipping ten inside and three outside | 4 | 2 | 17 |
| Four longest B tracks among the first 100 | 4 | 3 | 100 |
| Five albums with the most tracks, sorted by album ID | 5 | 10 | 3,503 |
| Distinct genres among the first 100 tracks | 4 | 3 | 100 |
| Group the [composer comparison](#missing-composer-credits) outside the subquery | 3 | 58 | 3,503 |
| Three most common album sizes | 3 | 10 | 3,503 |
| Genres with at least two tracks among IDs 11 through 110 | 4 | 3 | 110 |

Grouping twice returns 82 albums with one track, 34 with 14 and 29 with 12.
The first grouping reads the album index. The second groups those counts in memory.

The nested page combines both offsets. The filtered request stops at its fourth match
after reading IDs 1 through 31. It returns IDs 2, 12, 18 and 31. The
[previous reader](https://github.com/RattleSQL/RattleSQL/commit/484780c) decoded all
100 inner rows and visited three pages. Sorting by duration needs all 100
rows to find the four longest matches. It puts track 95, “Bring'em Back Alive”,
in second place. Grouping still needs the entire input.

### Two CTEs

[Try](https://rattlesql.dev/coverage.html#limit) changing LIMIT or sorting the results.
The grid shows the first 100 tracks in ID order. Each setting replays a
[measured query](../site/limits.json) with the schema visits excluded.

The [two-step search](cli.md#reading-a-query-result) returns IDs 2,
12, 18 and 31 after decoding 31 tracks on two data pages. Sorting the same
titles alphabetically reads all 100 tracks on three pages. “Bleed the Freak”
at ID 54 takes the place of “Breaking the Rules”.

A second pair of CTEs counts tracks per album and then albums per size.
Five sizes occur at least 25 times. This takes ten index page visits and
3,503 entries. The CLI and both drivers [check](../tools/catalogue.py) the album
counts and all 14 combinations of order and limit. Without an outer ORDER BY,
the displayed IDs describe this scan plan. SQLite can choose another order.

### A batch of track IDs

Request tracks 54, 2, 54 and 9999 with a [VALUES list](cli.md#inline-rows).
The first three answers are “Bleed The Freak”, “Balls to the Wall” and
“Bleed The Freak”. The last title is NULL. The caller can tell a missing
track from a repeated request.

| Join condition | Data page visits | Records decoded |
| --- | ---: | ---: |
| `t.TrackId = w.column2` | 3 | 2 |
| `t.TrackId = w.column2 OR 0` | 58 | 3,503 |

The first plan looks up each distinct integer once, including the miss.
The second uses an equivalent condition that prevents the rowid shortcut.
The [check](../tools/catalogue.py) compares both with SQLite through the
CLI, Python and installed Node. Tracks 54 and 2 share a leaf. A second leaf covers the miss.

On main, [json_each](cli.md#rows-from-json) takes the same requests as one
bound string, `[54,2,54,9999]`. Both plans return the same titles and repeat the
page and record counts above. The positions now start at zero. An empty list
reads no track pages. Adding a NULL request inside `{"ids":[54,2,null,54,9999]}`
returns five rows and still decodes just two tracks.
The CLI, Python and Node also check 1,024 repetitions of the four-ID list.
All 4,096 positions match SQLite on three data page visits. See the same
[lookup on a million rows](measurements.md#a-million-rows).

The caller can also send `{ids:[54,2,54,9999,],}`. Pass it through
[json()](cli.md#reading-json) before `json_each` to quote the key and drop the final commas.
For two lists, `json_tree(json(?))` keeps the paths in
`{disc:[54,2,],encore:[54,9999,],}`. Both queries return the same four titles
through all three interfaces. Each visits three data pages and decodes two tracks.
Sending `{/*pick*/'ids':[0x36,+2,54,9999,],}` with a line comment before the repeat
gives the same result. The hexadecimal ID `0x36` and decimal 54 share one lookup.

### Two discs

[Try](https://rattlesql.dev/coverage.html#discs) the same four requests split across
two discs. Bind `{"disc":[[54,2],[54,9999]]}` and a starting path.

```sql
SELECT w.fullkey AS path, w.atom AS id, t.Name AS title
FROM (SELECT fullkey, atom FROM json_tree(?, ?)) w
LEFT JOIN Track t ON t.TrackId = w.atom
WHERE w.atom IS NOT NULL
ORDER BY w.fullkey;
```

| Start | Rows | Track page visits | Records decoded |
| --- | ---: | ---: | ---: |
| `$` | 4 | 3 | 2 |
| `$.disc[0]` | 2 | 2 | 2 |
| `$.disc[1]` | 2 | 3 | 1 |
| `$.disc[1][1]` | 1 | 2 | 0 |
| `$.disc[2]` | 0 | 0 | 0 |

Track 9999 is absent. The left join returns its path with a NULL title.
There is no third disc, so its path yields no requests. The [checks](../tools/catalogue.py)
compare the CLI, Python and Node with SQLite and verify the work shown in the replay.
Sorting by path is lexical. In longer lists `[10]` sorts before `[2]`.
For document order on main, include `id` in the subquery and use
`ORDER BY w.id`. A 13-track request checks positions 9, 10 and 11 through
both drivers. It still takes three page visits and two decoded records.

The CLI and both SDKs also [compare counts](cli.md#aggregate-comparisons)
after the left join. Each of the four requests has a distinct node ID,
even the two requests for track 54. Three find a title. Checking all four
takes the same three page visits and two decoded records.

### Sorting missing credits

Sorting Chinook tracks by `Composer NULLS LAST, TrackId` returns tracks
2107, 2108 and 2109 first. With `Composer DESC NULLS FIRST, TrackId` the
first three IDs are 63, 64 and 65. A third [query](../tools/catalogue.py)
orders albums by their first alphabetic composer credit and puts albums
with no credits last. Album 174 comes first.

Each query visits 58 data pages and decodes 3,503 tracks. The CLI and both
drivers check the same three requests against SQLite. The [ordering tests](../tests/test_sql.py)
also cover a column named `"null"`, aggregate inputs and two physical table layouts.

### CASE filters

Chinook has 701 tracks with [a composer credit](cli.md#case-in-filters)
and a duration of at least five minutes. A second query counts 1,427 Rock
or Jazz tracks. Each reads all 3,503 records on 58 data pages. Selecting
the first four missing credits stops after 66 records on three pages.

The [catalogue checks](../tools/catalogue.py) run these statements in the CLI,
Python and Node. A [separate test](../tests/test_predicates.py) combines
11 expressions with five comparisons and three Boolean contexts on each
of two table layouts. It checks all 330 results against SQLite.

### Arrays inside arrays

[Try](https://rattlesql.dev/coverage.html#elements) changing `->` to `->>`.
Each album starts with a list of track IDs. Album 2 has just one song, track 2.
After the application parses the outer JSON, it gets either the array `[2]`
or the string `"[2]"`. Reading the first element gives the number 2 in one
case and the character `[` in the other.

The same distinction matters with [json_pretty](cli.md#formatting-json).
Format each album inside `json_group_array` and the result holds three strings.
Format the outer array last and JavaScript still sees track ID 2.

All four [queries](../site/elements.json) visit 58 data pages and decode 3,503
records. For album 1 alone, formatting ten IDs takes two index pages.
Including their titles takes four pages and twenty records. Wrapping the ID list
in `jsonb()` just before formatting gives the same output on the same two pages.

`make catalogue` compares every character through the checked CLI, Python
and Node. The two arrow queries need SQLite 3.45 or later to preserve the JSON
subtype during sorting. The formatting queries need SQLite 3.46 or later.

### One album, three plans

[Try](https://rattlesql.dev/coverage.html#records) loading the ten tracks on album 1.
The album index holds the album ID and the rowid, which is also the track ID.

| Fields in each object | Plan | Data page visits | Records decoded |
|---|---|---:|---:|
| Track and album IDs | Index only | 2 | 10 |
| IDs, title and duration | Index then table | 4 | 20 |
| IDs, title and duration | Table scan | 58 | 3,503 |

The last two queries return identical JSON, down to the order of keys.
Only the scan specifies `NOT INDEXED`. The [test](../tools/catalogue.py) compares
the entire string with SQLite through the CLI, Python and Node.js. Run
`make catalogue` with SQLite 3.45 or newer. Counts exclude schema reads.

Select **Two titles** to [read the completed array](cli.md#reading-a-json-aggregate).
The same four page visits return 56 bytes of JSON instead of 595. These
are UTF-8 lengths of the SQL result before the CLI quotes it. The runner
checks both titles against the first and last entries in the full playlist.

Seven more requests read a count and a track ID from two index pages,
look up a title and a missing key, and convert three JSONB aggregates to
text. These include tracks of at least four minutes, durations by track
ID and both empty containers. The CLI and both drivers check each result
against SQLite, including the distinction between SQL NULL and JSON text.

### Removing tracks

Chinook album 1 has ten tracks. Drop the first and last IDs in one query.

```sql
SELECT json_remove(json_group_array(TrackId ORDER BY TrackId),
                   '$[0]', '$[#-1]') AS ids
FROM Track WHERE AlbumId = 1;
```

The result is `[6,7,8,9,10,11,12,13]`. The second path sees nine tracks.
The [CLI and drivers](../tools/catalogue.py) visit two index pages and decode ten entries.
Trimming a list of titles takes four pages and twenty records. Removing an entry
from a duration map costs the same. Each operation changes only the result.

[Try](https://rattlesql.dev/coverage.html#playlist-cuts) removing positions 1 and 3.
The query cuts “Put The Finger On You” and “Snowballed”. Reverse the paths
and “Snowballed” stays. “Inject The Venom” goes instead.

The [edit tests](../tests/test_json.py) compare 8,192 combinations of documents and
removal paths with SQLite, including duplicate keys and shifting array positions.
Another 12,288 cases cover [inserting and replacing](cli.md#editing-json-values) values.

To append an ID, use `json_insert` with `'$[#]', 15` in place of the two removal paths.
The query still visits two pages. Replacing the final title with “Encore” takes four.

### Changing a title map

One [merge patch](cli.md#merging-json-objects) can drop track 6 and rename track 14.

```sql
SELECT json_patch(json_group_object(TrackId, Name ORDER BY TrackId),
                  '{"14":"Encore","6":null}') AS titles
FROM Track WHERE AlbumId = 1;
```

The returned object has nine titles. The lookup visits four data pages and
decodes twenty records. Dropping two duration keys costs the same.
Patching three ordered album lists in a CTE scans 3,503 tracks.
Another 4,096 checks apply sixteen patches to the same 256 documents as
the path edits. They compare the complete JSON strings with SQLite.

### JSON track lists

Chinook album 1 has ten tracks. Its [ordered ID array](cli.md#json-aggregates)
is `[1,6,7,8,9,10,11,12,13,14]`. The AlbumId index contains those IDs.
Returning titles takes two more page visits.

| Result | Data page visits | Records decoded |
| --- | ---: | ---: |
| Track IDs | 2 | 10 |
| Titles | 4 | 20 |
| Titles keyed by track ID | 4 | 20 |
| Missing album, empty array | 2 | 0 |

The [four checks](../tools/catalogue.py) compare the exact JSON text with SQLite
in the CLI and both drivers. They require SQLite 3.44 or newer for ORDER BY
inside the aggregate. Four more queries [read the lists back](cli.md#reading-json).
The tenth ID is an integer. Looking one place farther gives SQL NULL.
The empty album has length zero. Checking the types and lengths costs
the same page visits as building the lists.

Four extraction queries in `make catalogue` read that same album.
The endpoints of the ID list are 1 and 14. Reading both takes two index
page visits. Extracting the first and last titles, selecting a title by
track ID or reading “Snowballed” from `$[4].title` takes four visits each.

The same test reads the opening title with both arrows. Only `->` keeps
the surrounding quotes. Looking up `$.1` and `$.14` gives the same
pair of titles as indexing the array. Index 10 is past the end and gives
SQL NULL. Each query visits the same pages as the corresponding list.

Four more requests extract several values at once. Looking up the last
ID, the first, the last again and a missing ID gives `[14,1,14,null]` in two
page visits. An empty album gives `[null,null]` in two. Looking up three
titles or a title with its enclosing object takes four. [Measure](measurements.md#eight-json-paths)
how sharing a scan changes the cost of reading several fields.

The second sample matches 111 JSON reads, including chained lookups,
[constructors](cli.md#building-json) and checks of the SQL storage class. [Separate tests](../tests/test_json.py) compare
50,000 edited strings with SQLite. They also check all 400 generated
documents and 800 variants with a deleted or doubled delimiter.
Binary JSON remains unsupported.

### Joining the largest albums

In Chinook the [three largest albums](cli.md#joining-tables) are *Greatest Hits*
with 57 tracks, *Minha Historia* with 34 and *Unplugged* with 30. A LEFT JOIN
on that same result finds 344 other albums. Each query visits 14 data pages
and decodes 3,850 records across Album and the Track album index.

Restrict Album to its first ten IDs in a second CTE and *Big Ones* leads with
15 tracks. That query visits 12 pages and decodes 3,513 records. All three
[requests](../tools/catalogue.py) run in the CLI, Python and installed Node
against the same SQLite snapshot, outside the original 16.

Six additional queries in `make turso-compare` join the first ten albums
to themselves. Matching album 1 by artist returns two rows and matching
by title returns one. The runner repeats both queries with `AS MATERIALIZED`
and `AS NOT MATERIALIZED`. SQLite, pyturso 0.8.4 and RattleSQL through the
CLI, Python and Node agree on all nine rows. Three [standalone pages](cli.md#reading-a-query-result)
use the same hints and return albums 4 and 1 in descending order each time.
Both comparisons run separately from the fixed 450 queries.

## Issue tracking and airport searches

Run `make workloads` for two more sets of ten requests on the development branch.
The [runner](../tools/workloads.py) uses the same checks as the music catalogue.
Every query runs against identical bytes in SQLite, the checked CLI and the Python
and Node.js readers. The [report](../site/workloads.json) includes SQL, parameters,
column names, returned rows and logical work. The inputs are independent of Chinook
and the 358 Turso statements.

* **Issue tracker** · 10 of 10 matched SQLite 3.53.1. The runner creates a temporary
  1 KiB-page database with six people, 128 issues and 336 comments, then checks
  every foreign key. [Quiet issues](https://rattlesql.dev/coverage.html#quiet-issues)
  finds four issues with no replies. [Owner workload](https://rattlesql.dev/coverage.html#owner-workload)
  includes Faye with zero tickets and NULL minutes. The query uses the owner ID
  to break ties without displaying it. [Active owners](https://rattlesql.dev/coverage.html#active-owners)
  finds the five people with open issues in seven page visits.
  [Unassigned](https://rattlesql.dev/coverage.html#unassigned) reads 128 issues and
  looks up five distinct owners. Faye has no tickets, so the join skips her record.
  That brings the total from 134 records decoded in v0.2.0 to 133 on main.
* **Airport directory** · 10 of 10 matched. The [OurAirports](corpus.md) fixture
  contains 86,582 records on 4 KiB pages. [Highest airports](https://rattlesql.dev/coverage.html#highest-airports)
  returns five airports with scheduled service, led by Daocheng Yading at
  14,472 feet. [Heathrow](https://rattlesql.dev/coverage.html#heathrow) takes
  six page visits with an identifier index, down from 2,977 for the scan
  on [d26f7eb](https://github.com/RattleSQL/RattleSQL/commit/d26f7eb).
  [Three codes](https://rattlesql.dev/coverage.html#airport-codes) take 18 visits and six decoded
  records, down from 2,977 visits and 86,582 records on [0b74eba](https://github.com/RattleSQL/RattleSQL/commit/0b74eba).
  A missing code takes three visits. The [conversion](https://rattlesql.dev/coverage.html#elevation-in-metres)
  from 83 feet to 25.2984 metres takes the same six visits as reading Heathrow by code.
  A separate [workload check](../tools/workloads.py) orders all 86,582 records
  by latitude, breaking ties by ID. The CLI, Python and Node return Ward Hunt
  Island, Disraeli Inlet and Alert as the northernmost three. The CLI visits
  2,977 data pages and [keeps three candidates](measurements.md#a-million-labels-three-results).
  This query stays outside the 36 release checks.

After adding support, run `make workloads-record`, review every changed result and
page count, then run `make workloads`. Recording refuses to change a previous answer,
drop a match or silently replace SQL and parameters.

## Inputs

At [e716c4d](https://github.com/tursodatabase/turso/tree/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests)
use the `default.sqltest` files in select, where, orderby, offset, join, groupby, agg-functions and subquery.
Of 391 tests, exclude 13 expected errors, one EXPLAIN, 15 multi-statement cases and four queries using
`random()` or `sqlite_version()`. Keep each other SELECT or WITH statement intact.

SQLite backs up Turso's [testing.db](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/testing/system/testing.db)
into a closed rollback-mode snapshot. It contains 10,000 users and 11 products. The rows differ from the
upstream generated fixture. SQLite supplies fresh expected results on the same bytes. The upstream expected
text is unused. This sample does not test errors, column names, performance, writes or live databases.

## Starting point

On [0b7fe56](https://github.com/RattleSQL/RattleSQL/commit/0b7fe56) and v0.1.0, six statements matched
SQLite 3.53.1 and 352 were refused. The development branch already supported covering seeks and parameter
binding. This sample contains no bound parameters. See [index reads](indexes.md) for separate measurements.
