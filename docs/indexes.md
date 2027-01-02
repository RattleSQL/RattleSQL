# Secondary index reads

RattleSQL v0.2.0 can answer some SELECTs entirely from a secondary
index. The indexed value and the rowid are stored together, so
the reader does not have to fetch each matching table row. The v0.1.0
binary predates this feature.

```sh
make corpus
db=.local/corpus/Chinook_Sqlite.sqlite
.local/rattlesql "$db" --stats \
  'SELECT TrackId, AlbumId FROM Track WHERE AlbumId BETWEEN 10 AND 12 ORDER BY AlbumId DESC, TrackId DESC LIMIT 4'
```

The four answers start at `[122,12]` and end at `[119,12]`. With the pinned
Chinook file, the reader visits three schema pages and two pages rooted at
the AlbumId index. Inspect its physical entries with
`--index IFK_TrackAlbumId`.

## Counting distinct albums

How many albums do the 3,503 tracks belong to?

```sql
SELECT count(DISTINCT AlbumId) AS albums, count(*) AS tracks FROM Track;
```

On main this returns `[347,3503]` in **10 index page visits**. Forcing
`INDEXED BY IFK_TrackAlbumId` gives the same result. With `NOT INDEXED`
the reader visits 58 table pages. All three decode 3,503 entries, excluding
three schema pages. Run `make catalogue` on the pinned Chinook snapshot.

Equal album IDs sit together in the index. Each count needs only the current
ID and whether its own filter has seen a match. A NULL ID never contributes
to the distinct count. An empty range returns one row with both counts zero.

What if you want to count unique tracks too?

```sql
SELECT count(DISTINCT AlbumId) AS albums, count(DISTINCT TrackId) AS tracks
FROM Track WHERE AlbumId BETWEEN 1 AND 8;
```

The answer is **8 albums and 76 tracks**. At `9040e7d` this read all 3,503 tracks
on 58 table pages. On main it reads 76 entries on two index pages. TrackId is
the rowid, so each qualifying track occurs once. Picking albums `IN (1,3,3,NULL,8)`
reads three album ranges and returns 27 tracks. A join can repeat a track,
so it still needs to remove duplicates.

How can eight albums add up to nine? After importing track 10, there are 66 tracks
left. Three albums have started and six have tracks left. Album 1 counts in both sets.
[Try](https://rattlesql.dev/coverage.html#import-distinct) moving the cutoff
back to track 3. Now two albums count twice. At each of the 77 stops the
reader counts both sets of albums and both sets of tracks in one index pass.

Group those four counts by album to see the overlap. At track 10, album 1 has six
imported tracks and four left. Both filtered `count(DISTINCT AlbumId)` calls
return 1. A completed album contributes only to the first count. `make turso-compare`
checks all eight albums at every slider position separately from the fixed queries.

The query needs a complete BINARY index on one column of a rowid
table. Other counts can use that key, the rowid or `*`. A key range or
IN list can narrow the scan. Each FILTER may test the key and rowid.
Without an index, [scalar counts](cli.md#counting-unique-values) can retain up to 65,536 rows of new values.
See [a million tickets](measurements.md#counting-distinct-tickets) for memory use.

### One track left

After importing 75 of 76 tracks, how much is left?
[Try](https://rattlesql.dev/coverage.html#import-progress) moving the slider.

```sql
SELECT count(DISTINCT AlbumId) AS albums,
       sum(TrackId > 75) AS remaining,
       avg(TrackId > 75) AS share,
       avg(DISTINCT TrackId > 75) AS mean
FROM Track WHERE AlbumId BETWEEN 1 AND 8;
```

There are eight albums and one track left. The first average is **1.3%**.
It counts 75 zeros and one 1. DISTINCT keeps one of each, so the second
average is **50%**. At track 10, the same two averages are 86.8% and 50%.

On main, all four answers come from 76 entries on two index pages.
At track 10, `NOT INDEXED` reads 3,503 records on 58 table pages. Both
exclude three schema pages. Run `make catalogue` to check the pinned
Chinook snapshot against SQLite 3.53.1 through the CLI, Python and Node.
All five [bound examples](dialect.md#three-engines) also run against Turso.

The comparison can use the index key, the rowid or both. Each aggregate
applies its own FILTER. The distinct album count starts looking for a
match on each new album. The distinct average remembers 0 and 1 across
all eight albums. With a NULL cutoff both averages and the sum are NULL.

### Choosing a range

What if you only want the track count and the fraction remaining?

```sql
SELECT sum(TrackId > 10) AS remaining, avg(TrackId > 10) AS share
FROM Track WHERE AlbumId BETWEEN 1 AND 8;
```

At `e968bd2` dropping the album count made this query read 58 table
pages. On main the AlbumId range alone is enough to use the index.
The answer is 66 tracks, or 86.8% of the library in this example.

| Selection | Entries decoded | Data pages visited |
| --- | ---: | ---: |
| Albums 1–8 | 76 | 2 index |
| Albums 1–8 with `NOT INDEXED` | 3,503 | 58 table |
| Albums 1, 2 and 8 with a repeated 2 and NULL in the IN list | 25 | 6 index |
| Albums 1–8 and `TrackId <= 4` | 4 | 2 table |
| Same four tracks with `INDEXED BY IFK_TrackAlbumId` | 76 | 2 index |

For comparison aggregates or rowid bounds without a distinct key count, an existing
rowid range takes priority unless you force the index. Both plans check
every remaining condition. The last two rows use a cutoff of 1 and return
three tracks out of four. Run `make catalogue` on the same Chinook snapshot
as above. See [a million events](measurements.md#counting-distinct-tickets)
for a larger range.

### Resuming an import

You’re importing tracks from albums 1, 3 and 8 in order of track ID.
You stopped at 14. Which track comes next? [Try](https://rattlesql.dev/coverage.html#resume).

```sql
SELECT count(DISTINCT AlbumId) AS albums,
       max(TrackId) FILTER (WHERE TrackId <= 14) AS previous_id,
       min(TrackId) FILTER (WHERE TrackId > 14) AS next_id
FROM Track WHERE AlbumId IN (1, 3, 8);
```

The answer is **63**. Tracks 15 through 62 belong to other albums.
Try stopping at 1. The index lists 6 next because both belong to album 1.
Track 3 on album 3 comes first in ID order. The reader keeps the largest
imported ID and the smallest remaining ID across all three albums.
An empty side returns NULL.

On main, the CLI, Python and Node read 27 entries in six index page visits,
including repeat visits. With `NOT INDEXED` they read 3,503 tracks on 58 table
pages. Both exclude three schema pages. Run `make catalogue` to check every
cutoff from 0 to 76. The seven [fixed requests](dialect.md#three-engines)
include a NULL cutoff, an empty range and a range without a distinct count.

This works because TrackId is the rowid. A MIN or MAX of an ordinary stored
column, or a bare column from the winning row, still needs the sort buffer.

### Which albums are finished?

After track 10, **albums 2 and 3 are complete**. Album 1 still needs tracks 11–14.
Use FILTER to find the next track on each album. HAVING keeps the albums with
no next track.

```sql
SELECT AlbumId, min(TrackId) FILTER (WHERE TrackId > 10) AS next_id
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId HAVING next_id IS NULL ORDER BY AlbumId;
```

Switch to `IS NOT NULL` for the six albums with tracks left. Their next
track IDs are 11, 15, 23, 38, 51 and 63. Moving the filter into WHERE
would remove completed albums before grouping.

On main, both queries read 76 entries in two index visits. The alias
sees the filtered minimum. Writing `HAVING min(TrackId) > 10` would test
the first track on the entire album and drop album 1.
Run `make catalogue turso-compare` to check the [eleven requests](dialect.md#three-engines),
including cutoffs 75 and 76, a missing cutoff and a summary without GROUP BY.

### Matching a missing track ID

An app can use the same query to find the album waiting for track 11 and
the albums with no tracks left. Change the last line above to
`GROUP BY AlbumId HAVING next_id IS ? ORDER BY AlbumId`.
Bind 11 for album 1 or NULL for albums 2 and 3.

| HAVING test | Bind 11 | Bind NULL |
| --- | ---: | ---: |
| `next_id = ?` | 1 album | 0 albums |
| `next_id IS ?` | 1 | 2 |
| `next_id != ?` | 5 | 0 |
| `next_id IS NOT ?` | 7 | 6 |

The extra two albums in the last row have no next ID. A missing ID
is distinct from 11, but `NULL != 11` gives an unknown result.
`IS DISTINCT FROM` behaves like `IS NOT`, and `IS NOT DISTINCT FROM`
like `IS`. All twelve queries read the same two index pages.

### Which album should finish next?

After importing the first 22 tracks, album 5 is next in file order.
Album 7 takes the least work to finish. It needs 12 tracks to album 5’s 15.

```sql
SELECT AlbumId FROM Track
WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId
HAVING count(*) FILTER (WHERE TrackId > 22) > 0
ORDER BY count(*) FILTER (WHERE TrackId > 22), AlbumId
LIMIT 4;
```

On main this returns **7, 6, 8, 5**. Change the sort expression to
`min(TrackId) FILTER (WHERE TrackId > 22)` and you get **5, 6, 7, 8**.
Both queries read 76 index entries in two visits and return just the album IDs.

To find albums that are partly imported, use two counts in HAVING. Require
at least one track on each side of the cutoff. At track 3 this gives albums
1 and 3. By track 10 only album 1 is partly imported. Run
`make catalogue turso-compare` to check all eleven requests.

## Counting tracks per album

This page skips the first 30 albums with at least 12 tracks. The cutoff applies
to the count for a complete album, before the offset.

```sql
SELECT AlbumId, count(*) AS n FROM Track
GROUP BY AlbumId HAVING count(*) >= 12
ORDER BY AlbumId LIMIT 5 OFFSET 30;
```

On the pinned Chinook snapshot, RattleSQL on main visits **10 index pages**.
Adding `NOT INDEXED` after `Track` takes 58 table pages. Both paths decode
3,503 entries and exclude schema reads. SQLite 3.53.1 also chooses
`IFK_TrackAlbumId`. Run `make catalogue` to compare all 347 counts, the five
rows above, a descending page and the last seven groups through the checked
CLI, Python and Node.

Group by one column of a rowid table with a complete BINARY index and no join.
Grouped scans, one-sided numeric bounds, BETWEEN and IN probes accept either index direction.
For two inclusive numeric bounds use BETWEEN. Separate inequalities may fall back to a scan.
Scalar counts, including COUNT(DISTINCT key), and rowid extrema can also use either direction.

Index direction can change the type of the result. Insert `3.0` then `3` into an untyped column `k`
with an index on `k DESC`. For `SELECT k,count(*) FROM t GROUP BY k ORDER BY k` SQLite walks
backwards and sees the integer first. Both readers return `[3,2]`. With `NOT INDEXED` the real
comes first and both return `[3.0,2]`. Adding `WHERE k >= 3` preserves those results.
A strict bound such as `k > 3` skips the entire tie, even across index pages.
SQL leaves the choice of representative unspecified.

When another filter forces a table scan, SQLite may still use the descending index.
For an ascending group key with a mixed numeric tie, RattleSQL can reject that fallback.
Use `NOT INDEXED` in both engines to request table order explicitly.
RattleSQL rejects outer filters on unbounded encoded group keys such as `quote(k)` because moving
the filter before grouping can change the result.

Each aggregate FILTER must use only the indexed value, the rowid or constants.
The reader counts adjacent keys, including entries on interior pages.
For the NULL group, `count(*)` includes every row and `count(AlbumId)`
returns zero. HAVING runs after each complete group.

For a plain count in either index direction, only the requested page
needs to fit the result buffer. A [deep page](measurements.md#a-million-groups)
can skip 999,995 groups. Sorting by count with a small LIMIT keeps the best
LIMIT plus OFFSET candidates. Windows, SELECT DISTINCT, unbounded sorts and sorted pages
beyond 65,536 candidates require all qualifying groups to fit the buffer.

Run `RATTLESQL_BIN=bazel-bin/rattlesql make indexes` after `make proof`.
On a separate SQLite 3.53.1 fixture with 4 KiB pages, one pass over **2,644
index pages** counted one million entries, including 2,632 on interior pages.
All 1,025 groups matched SQLite, including 34,482 rows under NULL.
On `main` a forced table scan also returns all 1,025 counts in one pass over 6,511 pages.
Grouping by a million distinct tickets still exceeds the table scan's
65,536-row budget, even with LIMIT 5.
Inspect the Chinook page counts with SQLite's `dbstat`.

```sql
SELECT name, count(*) FROM dbstat
WHERE name IN ('Track','IFK_TrackAlbumId') GROUP BY name;
```

### Filtering albums by size

Which of the first eight albums have 10 to 14 tracks?

```sql
SELECT AlbumId, count(DISTINCT TrackId) AS tracks
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId HAVING tracks BETWEEN 10 AND 14
ORDER BY tracks DESC, AlbumId;
```

On main, albums 8, 6, 7 and 1 qualify with 14, 13, 12 and 10 tracks.
WHERE limits the scan to 76 entries on two index pages. HAVING tests each
completed count, including both endpoints.

What happens if a parameter is NULL? With `tracks NOT BETWEEN 10 AND NULL`,
albums with fewer than ten tracks still qualify. They are outside the range
whatever the upper bound is. For the other albums the answer is unknown,
so HAVING drops them. With `tracks NOT BETWEEN NULL AND 14` only album 5
qualifies. It has 15 tracks. A direct `tracks >= NULL` drops every album.
Run `make catalogue turso-compare` to check all five cases.

### Choosing album sizes

[Try](https://rattlesql.dev/coverage.html#album-sizes) excluding albums with 10, 12 or 14 tracks.

```sql
SELECT AlbumId, count(*) AS tracks
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId HAVING tracks NOT IN (10, 12, 14)
ORDER BY tracks DESC, AlbumId;
```

Five albums remain. Add NULL to the list and all five disappear. SQL can
rule out 10, 12 and 14 for each album, but the missing number could still
match. HAVING keeps only groups where the test is true.

An empty list does the opposite. `NOT IN ()` keeps all eight albums, even
when you test a missing next track ID. Run `make catalogue turso-compare`
to compare six track count queries and three next ID queries on the same
76 index entries.

### Counting a range of albums

How many tracks are on each of the first eight albums?

```sql
SELECT AlbumId, count(*) AS songs
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId ORDER BY AlbumId;
```

The counts are 10, 1, 3, 8, 15, 13, 12 and 14. On main the reader can
use just **two index pages** for all 76 tracks. The same range works
with a CASE expression that shows the first four counts and labels the
rest “later”. Run `make catalogue` on the pinned Chinook snapshot to
compare that query with SQLite 3.53.1 through the checked CLI and both
drivers. These logical visits exclude three schema pages.

| Plan | Index visits | Table visits | Entries decoded |
| --- | ---: | ---: | ---: |
| Automatic or INDEXED BY IFK_TrackAlbumId | 2 | 0 | 76 |
| NOT INDEXED | 0 | 58 | 3,503 |

Track IDs on the first album run from 1 to 14. Only ten belong to it.
The index stores the track ID beside each album ID, so the same two pages
can also answer this query.

```sql
SELECT AlbumId, count(TrackId), min(TrackId), max(TrackId)
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId ORDER BY AlbumId;
```

Within each album the index sorts entries by rowid. Here `TrackId` is
an INTEGER PRIMARY KEY, SQLite’s other name for that rowid. The reader counts
the entries and takes the endpoints in either direction. A column declared
`INT PRIMARY KEY` does not have this property.

Use one interval on the group key, including a single equality, an open
bound or a NULL test. A positive IN list can also seek distinct integer,
text or BLOB keys. For `IN (85,8,NULL,85,1,400)`, four probes find three
albums and decode 38 entries. The repeated 85 counts once. Other predicates
can still require a table scan. A forced index must support the whole query.

Add [LAG](cli.md#comparing-albums) to compare each count with the previous one.
The index still supplies all 76 entries. The reader keeps every group that
passes HAVING until the window runs. The [demo](https://rattlesql.dev/coverage.html#albums)
shows how adding a duration filter changes both the answer and the pages read.

### Which albums have no new tracks?

Suppose you’ve imported track IDs through 10. How many tracks are left on
each of the first eight albums? [Try](https://rattlesql.dev/coverage.html#new-tracks) a different cutoff.

```sql
SELECT AlbumId, count(*) AS songs,
  count(*) FILTER (WHERE TrackId > 10) AS added
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId ORDER BY AlbumId;
```

Album 1 has four tracks left out of ten. Albums 2 and 3 still appear, both
with zero left. Add `HAVING added = 0` to see just those two. A filtered
`min(TrackId)` or `max(TrackId)` returns NULL for them.

To list just the albums with tracks left, move the test to WHERE.

```sql
SELECT AlbumId, count(*) AS added
FROM Track WHERE AlbumId BETWEEN 1 AND 8
  AND TrackId > 10
GROUP BY AlbumId ORDER BY AlbumId;
```

Both queries find 66 tracks. The second returns six albums because WHERE
removes imported tracks before grouping. On main both queries read 76 entries
on two index pages, excluding the schema. With `NOT INDEXED` each visits
58 table pages. The WHERE query skips the first ten rowids and decodes 3,493 tracks.

The reader can combine a required key range or positive IN list with a
rowid range. A rowid IN list or an extra test on another column can still
require the table. Run `make catalogue` to check all 77 cutoffs against SQLite.
`make turso-compare` includes both queries at track 10.

The same two pages also supply [four aggregates over a comparison](cli.md#counting-comparisons).
For all 77 numeric cutoffs, `count(TrackId > ?)` gives the album size and
`sum(TrackId > ?)` matches the filtered count. AVG gives the fraction left
and TOTAL gives the remaining count as a REAL. With a NULL cutoff, COUNT
and TOTAL give 0 and 0.0. SUM and AVG both return NULL.

To find albums partway through an import, use
`HAVING count(DISTINCT TrackId > 10) = 2`. Only album 1 has both old
and new tracks. For each of the 77 cutoffs, `make catalogue` checks the
distinct answers against the number of tracks left and the album size.

### Finding the first and last album in a range

```sql
SELECT count(*), min(AlbumId), max(AlbumId)
FROM Track INDEXED BY IFK_TrackAlbumId
WHERE AlbumId BETWEEN 1 AND 8;
```

On Chinook both plans return `[76, 1, 8]`. The checked CLI reports the
following work, excluding three schema pages.

| Access path | Pages visited | Entries decoded |
| --- | ---: | ---: |
| NOT INDEXED | 58 | 3,503 |
| INDEXED BY IFK_TrackAlbumId | 2 | 76 |

Which track wins a tie? Replace the projection with `TrackId, max(AlbumId)`.
SQLite and RattleSQL return track 76 on album 8. A lone unfiltered maximum
starts at the high end and decodes **one entry** on the same two pages.
Add `count(*)` and the scan follows the declared index order instead.
It reads all 76 entries and returns track 63, the first track on album 8.

Run `make catalogue` to check both queries against SQLite through the CLI,
Python and Node. Use an explicit index with numeric bounds or a
[BINARY text interval](#seeking-a-range-of-titles). A lone minimum or
maximum without FILTER stops at the first match. A range that needs
another table column is refused.
The [cursor experiment](transactions.md#why-is-the-writer-busy-after-commit)
also checks bounds after an index grows or shrinks.

### A million entries, two winning rows

```sql
SELECT count(*), min(batch), max(batch)
FROM events INDEXED BY by_batch
WHERE batch >= 1;
```

The result is `[1000000, 1, 99994]`. The reader visits 2,855 index pages,
including the interior entries. It keeps a count and the first row of
the first and current distinct keys. For equal keys it checks the rowid
order without replacing the winner. That preserves the difference between
an integer and an equal real.

The highest batch number occurs 25 times. Asking for `id, count(batch), max(batch)`
returns ID 999903, the first row of that batch in index order.

What happens when that row is ineligible?

```sql
SELECT id,
       count(batch) FILTER (WHERE batch = 99994),
       max(batch) FILTER (WHERE id > 999903)
FROM events INDEXED BY by_batch
WHERE batch >= 1;
```

The result is `[999907, 25, 99994]`. The count includes all 25 rows.
Only the maximum skips the first tied row, so SQLite and RattleSQL
both return the next ID. This takes one pass over the same 2,855 pages.
Each filtered extremum keeps one winning key and rowid. Live winners
share a 16 MiB text and BLOB budget. If no row qualifies for the maximum,
the maximum is NULL and the bare ID comes from the first row in the range.
An empty range yields a NULL ID too.

Run `make summaries` to compare the checked CLI, Python and Node with
SQLite on the same 4 KiB-page file. `make indexes` also checks the answers
against a SQLite table scan.

On Linux x86-64 with a SQLite 3.53.1 fixture, the checked CLI used
2,156 KiB peak RSS for the first query (`Batch bounds`) and 2,220 KiB for
the second (`Later winner`). These are medians of three whole-process
runs, excluding fixture creation. To repeat after `make proof`, run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --index-groups`.

### A million codes

```sql
SELECT count(*), min(code), max(code)
FROM events INDEXED BY by_code WHERE code <= 'T999999';
```

One code is NULL. The empty string counts and wins the minimum.
The checked CLI returned `[999999, "", "T999999"]` after reading 3,919
index pages. Peak RSS was 2,220 KiB by the same method. Ask for just
`id, max(code)` and it reads three pages and decodes one entry.
Run `make text-seeks` to check both plans and a filtered maximum.

Use a BINARY TEXT column with an upper bound, optionally paired with
a lower bound, or use BETWEEN. A lower bound alone could include BLOBs
that sort after every text value. This forced plan refuses that case.

## Aggregating one key

List the tracks on the first Chinook album in TrackId order.

```sql
SELECT AlbumId, group_concat(Name, ' • ' ORDER BY TrackId) AS tracks
FROM Track WHERE AlbumId = 1 GROUP BY AlbumId;
```

Run `make catalogue` with SQLite 3.44 or newer. On SQLite 3.53.1 the
checked reader, Python and installed Node package returned the same ten
names as SQLite. The runner checks the automatic plan and repeats the
query with each hint. The counts exclude three schema pages.

| Access path | Index visits | Table visits | Index entries decoded | Table rows decoded |
| --- | ---: | ---: | ---: | ---: |
| NOT INDEXED | 0 | 58 | 0 | 3,503 |
| INDEXED BY IFK_TrackAlbumId | 2 | 2 | 10 | 10 |
| Automatic | 2 | 2 | 10 | 10 |

A single equality on an ascending one-column index leaves matching rowids
in order. When the group uses just the key and rowid, the reader can stay
in the index. Ordering the list by another field or using a separator
column may require a table lookup even if the field never appears in
the output. The [tests](../tests/test_group.py) check both paths,
including an empty lookup and pagination after grouping.

## How much work does it save?

Run `make indexes` or use `make proof` and
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/indexes.py`.
[The experiment](../tools/indexes.py) uses SQLite to create 131,072 rows on
4 KiB pages. Each has an integer id, a category and an 80-byte BLOB.
Categories repeat across the table. Every 29th category is NULL.
The complete database including the index occupies 13,635,584 bytes with
SQLite 3.53.1. All three RattleSQL paths produce the same multiset as SQLite.

| Predicate on category | Matches | Forced scan pages | Index pages | Full records decoded by index |
| --- | ---: | ---: | ---: | ---: |
| `= 42` | 124 | 2,987 | 4 | 124 |
| `> 1021` | 248 | 2,987 | 3 | 248 |
| `IS NULL` | 4,519 | 2,987 | 12 | 4,519 |
| `= 2048` | 0 | 2,987 | 3 | 0 |
| `BETWEEN 17 AND 23` | 866 | 2,987 | 5 | 866 |
| Count that range | 866 | 2,987 | 5 | 0 |

The checked reader's automatic choice and `INDEXED BY by_category` must
match in both root and counters. The `NOT INDEXED` control decodes 131,072
records to evaluate the predicate. Counters exclude the schema. A probe
can examine a leading key without materializing a complete record. Leaf
and interior entries count once each. Page visits are logical work.
They cannot predict cold-disk latency.

## Looking up columns outside the index

Try the same file with `SELECT id, payload FROM events WHERE category = 42 ORDER BY id`.
The index supplies the rowids. Only the table holds the 80-byte payload.

| Request | Full scan pages | Index pages | Table pages | Index entries decoded | Table records decoded |
| --- | ---: | ---: | ---: | ---: | ---: |
| All 124 matches | 2,987 | 4 | 132 | 124 | 124 |
| Missing category 2048 | 2,987 | 3 | 0 | 0 | 0 |
| Descending, LIMIT 5 OFFSET 90 | 2,275 | 3 | 7 | 95 | 5 |

These are checked `make indexes` cases on the same SQLite 3.53.1 fixture.
Each result must match the SQLite scan in order and include every payload byte.
The last query uses `ORDER BY id DESC LIMIT 5 OFFSET 90`. It skips 90 index
entries before fetching any table rows.

For a fixed numeric, BINARY or NULL key, rowids arrive in order. The [cursor](../src/tree.rt)
keeps the current path from the table root to a leaf. When the next rowid
needs another child, it discards the old branch. Both trees share the visited
page check and progress counter. A missing row or conflicting key fails the read.
The reader cannot detect a missing index entry without scanning the table.

### Missing keys

On main, the index can find rows with no category even when the reader needs the payload.
Here the first 4,000 matches cost no table reads.

```sql
SELECT id, payload FROM events
WHERE category IS NULL
ORDER BY id DESC LIMIT 5 OFFSET 4000;
```

| Result | Scan visits | Index visits | Table visits after seek | Table rows decoded after seek |
| --- | ---: | ---: | ---: | ---: |
| Five rows after skipping 4,000 | 2,648 | 11 | 6 | 5 |
| All 4,519 payloads | 2,987 | 12 | 2,987 | 4,519 |

The first request visits 17 pages in total and decodes 4,005 index entries.
The scan decodes 116,138 rows. With no limit, the matching rows span every table page,
so the index costs 12 extra visits. The scan decodes all 131,072 rows in that case.
These are data page visits from the checked CLI on the same SQLite 3.53.1 fixture.
Run `RATTLESQL_BIN=bazel-bin/rattlesql make indexes` for all three plans and a byte comparison with SQLite.

[Try](https://rattlesql.dev/coverage.html#queue) an issue tracker where the index only knows the owner.
The reader has to fetch each candidate before deciding which rows to skip.

```sql
SELECT id, title, priority
FROM issues
WHERE owner_id IS ?
  AND (priority >= ?
       OR state = ?)
ORDER BY id DESC LIMIT ? OFFSET ?;
```

Bind `NULL, 3, 'reopened', 4, 4` for the second page. The reader checks 13 unassigned
issues before the eighth match. A scan checks 111 issues. For Faye, who has no issues,
one index visit rules out the entire table. `make workloads` checks the [five pages](../site/queues.json)
with the CLI, Python and Node. Each page uses the automatic plan, `INDEXED BY by_owner` and `NOT INDEXED`.

The planner has no cost estimates. On [Chinook](dialect.md#music-catalogue),
all ten tracks on album 1 cost four page visits instead of 58. A four-row
page near the start of the same album costs four visits instead of two.
The first few matches happen to sit on the first table leaf.

## Filtering before a join

Which song precedes each of the first four tracks on album 1, in track ID order?
On main, filter the tracks inside a subquery. The index gives the ten track IDs.
The reader looks up their names in Track, then fetches the album title once.

```sql
SELECT t.TrackId, b.Title, lag(t.Name) OVER play AS previous
FROM (SELECT TrackId, AlbumId, Name FROM Track WHERE AlbumId = 1) t
JOIN Album b ON b.AlbumId = t.AlbumId
WINDOW play AS (ORDER BY t.TrackId)
ORDER BY t.TrackId LIMIT 4;
```

Replace the FROM and JOIN lines with
`FROM Track t JOIN Album b ON b.AlbumId = t.AlbumId WHERE t.AlbumId = 1`.
Both return tracks 1, 6, 7 and 8. The first has no predecessor.
Track 8 follows *Let's Get It Up*. Only the subquery uses the album index.

| Filter | IFK_TrackAlbumId visits | Track visits | Album visits | Total visits | Records decoded |
|---|---:|---:|---:|---:|---:|
| After the join in SQL | 0 | 58 | 2 | 60 | 3,504 |
| Inside the subquery | 2 | 2 | 2 | 6 | 21 |

`make catalogue` compares the four typed rows with SQLite 3.53.1 through Python,
Node and the checked CLI on the pinned [Chinook file](dialect.md#music-catalogue).
It binds the album and limit and checks each root in `--stats`. Counts exclude
the three schema pages. The 21 records include ten index entries and eleven table rows.

## Sorting matching rows

```sql
SELECT TrackId, Name, Composer IS NULL AS missing
FROM Track
WHERE AlbumId = 85
ORDER BY Composer COLLATE NOCASE NULLS FIRST, TrackId
LIMIT 3;
```

[Try](https://rattlesql.dev/coverage.html#missing-credits) the two album 85 plans.
Both return 1073, 1074 and 1077. The [previous CLI](https://github.com/RattleSQL/RattleSQL/commit/a9d699f)
visited 58 pages and decoded all 3,503 tracks. On main, two index pages supply 14 rowids.
Two table pages supply the tracks. The index puts them in ID order, so every track can
still enter the first three by composer. LIMIT bounds the sorter to three candidates.

Run `make catalogue` for the checked CLI, Python and installed Node against SQLite 3.53.1.
The automatic plan matches `INDEXED BY IFK_TrackAlbumId` on both trees. `NOT INDEXED`
reproduces the full scan. Counts exclude the schema.

On [the events fixture](#how-much-work-does-it-save), try
`WHERE category=42 ORDER BY payload,id DESC LIMIT 5 OFFSET 90`.
All 124 matching payloads tie, so the ID decides the result. The checked CLI
visits 4 index pages for ASC or 3 for DESC, then 132 table pages in either case.
A full scan visits 2,987 pages and decodes 131,072 records.
`make indexes` compares the same five IDs with both indexes and the scan. Changing the order
to ID alone lets the reader [skip 90 payloads](#looking-up-columns-outside-the-index).

## Filtering index hits

```sql
SELECT TrackId, Name FROM Track
WHERE AlbumId = 1 AND Milliseconds >= 240000
ORDER BY Milliseconds DESC, TrackId;
```

On Chinook the album index finds ten tracks. The duration test keeps four.
The [three-client check](dialect.md#counting-long-songs) compares the same results
with a forced table scan. Both index pages and both table pages count toward the four visits.

For a top-level query on one rowid table, the planner can use the first eligible
numeric or BINARY equality or `IS NULL` in an AND chain. It prefers a bounded rowid range
when available. An explicit `INDEXED BY` can require a particular eligible index.
The equality can sit beside OR or NOT. It must be true for every match.
A comparison inside OR or NOT cannot supply the key. A row-dependent CASE
still prevents this optimization.
The engine checks the table key against the index before evaluating the other
conditions. Even a count or a projection of just the rowid needs those table reads.

On the 131,072-row events fixture, `RATTLESQL_BIN=bazel-bin/rattlesql make indexes`
compared the checked CLI with SQLite 3.53.1. The counts exclude the schema.

| Additional condition on category 42 | Scan visits | Index visits | Table visits after seek | Table records fetched |
| --- | ---: | ---: | ---: | ---: |
| Count payloads whose length differs from 80 | 2,987 | 4 | 132 | 124 |
| Keep every third ID in descending order, skip seven, return five | 851 | 3 | 39 | 36 |

The count is zero. All 124 payloads still need a length check. The second
query uses an IN list of rowids. OFFSET skips seven qualifying rows, so the
fifth result arrives at candidate 36. Adding a second alternative that
never matches leaves both counts unchanged. Another 1,080 queries compare
all three plans with SQLite on 512, 4,096 and 65,536 byte pages.

### Download limits

Which tracks on one album exceed a limit on duration or file size?

```sql
SELECT TrackId, Name, Milliseconds, Bytes
FROM Track
WHERE AlbumId = 85 AND (Milliseconds > 220000 OR Bytes > 7400000)
ORDER BY Milliseconds DESC, TrackId LIMIT 3 OFFSET 3;
```

Six tracks qualify. The second page shows why both tests matter.

| Track | Duration (ms) | Bytes | Over the limit |
| --- | ---: | ---: | --- |
| Baião Da Penha | 247,928 | 8,393,047 | Both |
| Juazeiro | 222,275 | 7,349,779 | Duration |
| Óia Eu Aqui De Novo | 219,454 | 7,469,735 | Size |

On the pinned Chinook snapshot the checked CLI reads 14 index entries and
14 tracks in four data page visits. `NOT INDEXED` reads all 3,503 tracks
in 58 visits. The counts exclude the schema. `make catalogue` compares
automatic, forced index and forced scan plans against SQLite 3.53.1 in the
CLI, Python and Node. `make turso-compare` runs the four automatic queries
with [Turso 0.8.4](dialect.md#three-engines) on the same data.

## Looking up several keys

```sql
SELECT id, payload FROM events WHERE category IN (99,42,99,NULL,17)
ORDER BY category,id;
```

The duplicate 99 and NULL leave three keys. On the 131,072-row fixture
above, the checked CLI returns 371 payloads in 11 index visits and 395 table
visits. A forced scan takes 2,987. Asking for five rows after the first 150
in descending order takes seven index and seven table visits. Only the
five rows returned need a payload lookup.

The reader sorts the keys, discards duplicates and skips NULL. Each secondary probe
gets a new traversal because different keys can lead back to the same page.
The page counts include those repeat visits. LIMIT, OFFSET and progress
callbacks span the whole list. Results stream in index order.

Rowid lists use one cursor for the whole batch. The IDs move in one direction,
so the path to a leaf stays valid until the next key changes a child slot.
A miss between two keys leaves the path intact. [64 requests](measurements.md#a-million-rows)
on a million rows take four visits when all 32 distinct IDs fall on two leaves.
Repeating the same batch 64 times in a [JSON parameter](cli.md#rows-from-json)
leaves that page count unchanged.

For a secondary index, order by its
key with an optional rowid tie breaker in the same direction. A count or
`INDEXED BY` can also use the index without ORDER BY. NOT IN, REAL list
operands and compound conditions cannot drive these repeated seeks.
A separate [equality](#filtering-index-hits) can still narrow the scan.

Run `make indexes` to compare the three-key lookups with SQLite and check
900 ordered queries with integer, text, BLOB and NULL inputs. The [runner](../tools/indexes.py)
checks every type and value on 512, 4,096 and 65,536 byte pages.
Use `make proof` and `RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/indexes.py`
for the checked build. Both runs passed on SQLite 3.53.1.

## Getting the next page

These queries return the same 20 IDs on the same fixture. The first starts
at the beginning of the table and visits 2,736 table pages. The second
starts from the last ID on the previous page and visits three.

```sql
SELECT id FROM events ORDER BY id LIMIT 20 OFFSET 120000;
SELECT id FROM events WHERE id > 120000 ORDER BY id LIMIT 20;
```

The first query decodes 120,020 records, the second 20. Here IDs start
at one and have no gaps. In an application, pass the last ID you actually
received. It can differ from the number of rows you've seen.

## Seeking a range of titles

There are five recordings of “The Number Of The Beast” in Chinook and
five of “The Trooper”. How many titles in that range occur more than once?

```sql
SELECT Name, count(*) AS tracks FROM Titles
WHERE Name BETWEEN 'The Number Of The Beast' AND 'The Trooper'
GROUP BY Name HAVING tracks >= 2 ORDER BY Name;
```

| Title | Tracks |
| --- | ---: |
| The Number Of The Beast | 5 |
| The Song Remains The Same | 2 |
| The Trooper | 5 |

Both endpoints count. Across the full range the reader visits **two index pages**
and decodes 57 entries. A table scan visits 22 pages and decodes 3,503 rows.
Reversing the bounds returns no groups. Reversing the sort order keeps the
matches. Use `ORDER BY Name DESC, TrackId DESC` to page backwards through ties.

Which recording wins a tie? Try this on the same copy.

```sql
SELECT TrackId, max(Name) FROM Titles INDEXED BY by_title
WHERE Name BETWEEN 'The Number Of The Beast' AND 'The Trooper';
```

SQLite and RattleSQL start at the high end and pick track 1361.
Add `count(*)` to the projection and they read all 57 entries in index
order. Track 1213 now wins. Both recordings are “The Trooper”.
Use an explicit second sort key with LIMIT 1 if the recording matters.

`make catalogue` copies Chinook track IDs and titles into a disposable
`Titles(TrackId INTEGER PRIMARY KEY, Name TEXT)` table and builds an index
on Name. Eighteen requests run against SQLite 3.53.1 through the checked CLI,
Python and Node.js with a forced scan, a forced index and automatic planning.
`make turso-compare` repeats the automatic plans on a fresh copy with
[pyturso 0.8.4](dialect.md#three-engines).

Four cumulative counts check that both ends are included. All three
engines agree. Each count visits 19 index pages in RattleSQL.

| Title | Before (`<`) | Through (`<=`) |
| --- | ---: | ---: |
| The Number Of The Beast | 3,000 | 3,005 |
| The Trooper | 3,052 | 3,057 |

Subtracting the 3,000 earlier recordings from 3,057 leaves exactly 57.
[Try changing either comparison](https://rattlesql.dev/coverage.html#title-range).
Excluding one end leaves 52 tracks. Excluding both leaves 47. Each count
reads two index pages and decodes no records.

### Titles starting with “The ”

Which tracks start with the word “The” followed by a space? In BINARY
order the byte after a space is `!`. Stop just before it.

```sql
SELECT Name, TrackId FROM Titles
WHERE Name >= 'The ' AND Name < 'The!'
ORDER BY Name, TrackId LIMIT 5;
```

“The 23rd Psalm” comes first. RattleSQL reads **two index pages** and
decodes five entries. Counting all 210 matches with `count(*)` visits
three pages and decodes none. Both queries used to scan 3,503 table rows.
The match is case sensitive. Lowercase “the” falls outside this range.
This shortcut assumes text values. SQLite builds can disagree on whether
`GLOB 'The *'` matches a BLOB with the same bytes. RattleSQL rejects
[pattern matching](cli.md#pattern-matching) on a stored BLOB.

Add `AND TrackId != 2887` to hide “The 23rd Psalm”. The index stores each
track ID beside its title, so RattleSQL reads six entries to return five.
“The Aftermath” now comes first. Counting the 209 remaining tracks requires
checking all 210 IDs, still on just three pages.

For a shortlist, use `AND TrackId IN (2887, 1400, 1400, 192)`. The list
filters the index entries in title order. Repeating an ID does not
repeat a track. The [driver tests](../bindings/test_parameters.py)
compare 1,200 combinations of range, ID filter and pagination with SQLite
under automatic planning, a forced table scan and a forced index.

### Ten out of a million

```sql
SELECT code, id FROM events
WHERE code BETWEEN 'T444440' AND 'T444449'
ORDER BY code;
```

| Plan | Data pages visited | Records decoded |
| --- | ---: | ---: |
| Table scan | 6,511 | 1,000,000 |
| Index on code | 3 | 10 |
| Same index with `count(*)` | 3 | 0 |

Run `RATTLESQL_BIN=bazel-bin/rattlesql make indexes` after `make proof`.
The [events fixture](../tools/indexes.py) uses SQLite 3.53.1 and 4,096-byte
pages. Both examples exclude schema visits. `make text-seeks` checks
six [five-row pages](measurements.md#five-groups-from-three-index-pages) in reverse order through the CLI and both drivers.

The smallest code is the empty string. The next is `T000002`.
On the same million rows, `code < 'T000010'` returns nine codes and
`code <= 'T000010'` returns ten. Both visit three index pages and skip
the NULL. With a descending sort and `LIMIT 5 OFFSET 4`, only the strict
comparison reaches the empty string.

### Skipping a result before OFFSET

```sql
SELECT code, id FROM events
WHERE code >= 'T4' AND code < 'T5' AND id != 500001
ORDER BY code DESC, id DESC LIMIT 5 OFFSET 4;
```

On the same million rows, **100,000 codes** begin with T4.
The first, T499999, has the excluded ID. The reader skips the next
four matches and returns T499994 through T499990. It visits three
index pages and decodes ten entries. Forcing a table scan visits
6,511 pages and decodes all one million rows.

## Text and BLOB parameters

```python
rows = rattlesql.query("catalog.db", "SELECT id FROM t WHERE label=? ORDER BY id", ["moon-0042"])
```

Run `make bindings-indexes` on Linux with strace. [The experiment](../tools/driver_indexes.py)
builds 131,072 rows with SQLite 3.53.1. Each has an integer id, a text label, a
four-byte BLOB code and 80 bytes of padding. Labels and codes repeat every
1,024 rows. With an index on each column the test file occupies 18,169,856 bytes.

| Bound key | Matches | Scan pages | Index pages | Bytes read by scan | Bytes read by index |
| --- | ---: | ---: | ---: | ---: | ---: |
| `moon-0042` | 128 | 3,450 | 4 | 14,131,300 | 16,484 |
| `00 ff 00 2a` (BLOB) | 128 | 3,450 | 5 | 14,131,300 | 20,580 |
| `moon-0042` through `moon-0044` | 384 | 3,450 | 5 | 14,131,300 | 20,580 |
| Prefix `moon-004` | 1,280 | 3,450 | 9 | 14,131,300 | 36,964 |
| Before `moon-0002` | 256 | 3,450 | 5 | 14,131,300 | 20,580 |
| Through `moon-0002` | 384 | 3,450 | 5 | 14,131,300 | 20,580 |

These are Linux `read` results from the Python path API using the experimental
shared library. They include the 4 KiB schema page and a separate 100-byte
file header. Each automatic plan visited the same pages in the same order
as `INDEXED BY`. The range queries return the label and ID sorted by both.
Results match SQLite and the `NOT INDEXED` scan. The OS may have served
the data from cache.

When a request also needs the 80-byte padding, both plans must visit
the table root and return identical BLOBs. The text lookup reads
142 pages (581,732 bytes) and the BLOB lookup reads 143 pages
(585,828 bytes), including the same schema and header. The control
still reads 3,450 pages. The trace rejects any page read twice.

The same trace checks [cancellation](../bindings/README.md#stop-a-long-scan)
during `SELECT count(*) FROM t NOT INDEXED`. A callback stopped the count
after eight data pages. Linux recorded 36,964 bytes including the schema
and header. The reader delivered no aggregate row.

## All jobs in priority order

Which tickets come first, including jobs that still lack a priority?
With an index named `pickup` on `priority DESC`, the reader on main
can walk either way without fetching the job descriptions.

```sql
SELECT priority,ticket FROM jobs INDEXED BY pickup ORDER BY priority DESC,ticket;
SELECT priority,ticket FROM jobs INDEXED BY pickup ORDER BY priority,ticket DESC;
```

At `d49fa37` the reader refused both queries. Adding a filter for
non-NULL priorities would lose 240 jobs. On main both queries agree
with SQLite 3.53.1 on all 1,200 jobs. In [the SDK test](../bindings/test_progress.py)
the descriptions contain 500 copies of 雪 each. The index takes four
page visits in either direction. Replacing `INDEXED BY pickup` with
`NOT INDEXED` takes 603. These are logical visits to 4 KiB data pages,
excluding the schema. Run `make bindings-test` to check both a file and
its byte image, including cancellation on the first progress callback.

Use an explicit single-column BINARY index on a rowid table. Select
the key, the rowid or both. Order by the key with SQLite's default
NULL placement. The optional rowid tie breaker must follow the walk.
A forward walk always visits ties in ascending rowid order. Reversing
the walk flips both columns. The [mixed queue](transactions.md#mixed-queue-edits)
uses the same scan after each edit.

### Older files with descending indexes

SQLite schema formats 1 through 3 ignore the `DESC` in an index
declaration. The [format 3 regression](../tests/test_index.py) builds
an index on the values 4 and 7 with SQLite. The file passes integrity
checks. At `d49fa37` a search for 7 counted two matches, a lookup for 4
missed its row and a maximum above 1 returned 4. Each used the declared
direction on ascending data. Main refuses reads that depend on a descending
secondary index unless the schema format is 4. Run `make test` for the
ascending controls and the unordered membership query.

## Paging a descending index

On main, an index on `category DESC` can serve both orders below.
The first walk visits higher categories first. The second walks the same
index backwards, reversing the rowids within each category too.

```sql
SELECT category,id FROM events WHERE category BETWEEN 400 AND 410
ORDER BY category DESC,id LIMIT 20 OFFSET 940;

SELECT category,id FROM events WHERE category BETWEEN 400 AND 410
ORDER BY category,id DESC LIMIT 20 OFFSET 940;
```

[Run](../tools/indexes.py) `make indexes` with SQLite 3.53.1. The million-row
fixture uses 4 KiB pages and has both ascending and descending indexes.
Each result crosses a category boundary. The automatic plan and
`INDEXED BY newest` matched SQLite in value, type and order.

| RattleSQL plan | Data page visits | Records decoded |
| --- | ---: | ---: |
| Forced table scan, either query | 6,511 | 1,000,000 |
| Descending index, forward | 5 | 960 |
| Descending index, backward | 6 | 960 |

These counts exclude schema pages and measure logical visits. The reader
still decodes the 940 skipped entries. The [driver test](../bindings/fixture.py)
also checks both directions after recovering an interrupted index split.

To count every category, the same index needs a full pass.

```sql
SELECT count(DISTINCT category), count(category), count(*), min(id), max(id)
FROM events INDEXED BY newest;
```

The checked CLI visited all 2,644 index pages once and read no table pages.
It found 1,024 distinct categories among 965,518 non-NULL entries. SQLite's
table scan agreed on all five values, including the ID range of 1 to 1,000,000.

## When the planner can choose this path

* Use a single-column index without a partial predicate or expression.
  Covering ranges, equality and IN lookups support either index direction.
  For extra payload filters or a separate sort, fix one key with equality. Ranges may require a scan.
  Equality, one-sided bounds and BETWEEN accept signed integers or finite REAL
  literals on INTEGER, REAL, NUMERIC, DECIMAL or untyped columns. `!=` and `<>` require a scan. NULLs sort before
  numbers and never satisfy a numeric comparison. TEXT and BLOB sort after
  numbers, so they can match `>` and `>=`. Streaming key order when TEXT can match
  requires BINARY on both the column and the order term. `make indexes`
  compares 640 sorts, including [overrides](dialect.md#sorting-names) and IN probes. `IS NULL` and `IS NOT NULL`
  also support seeks on other declared types.
* The [drivers](../bindings/README.md#parameters) also accept text or BLOB
  equality on a TEXT, BLOB or untyped column. Both the column and the
  single-column index must use BINARY collation. Storage classes
  sort in the order NULL, numbers, TEXT, BLOB. Within a byte key, compare
  bytes up to the first difference. A shorter common prefix sorts first.
* A [text range](#seeking-a-range-of-titles) needs a BINARY TEXT column.
  Use `<` or `<=` with a text upper bound, or `BETWEEN` with two text bounds.
  Two adjacent AND terms can bound the same key in either order. Use `>` or `>=` at
  the low end and `<` or `<=` at the high end. Each strict comparison skips all ties.
  Lower bounds alone, NULL endpoints and NOT BETWEEN still use scans.
  A required interval can also [filter rowids](#skipping-a-result-before-offset)
  for `count(*)` or a page in index order or its reverse.
  An existing rowid bound takes priority unless you request the index.
* A covering query projects the indexed key, rowid or its aliases, or asks for
  `count(*)`. [Grouping by the key](#counting-a-range-of-albums) also supports
  counts and rowid extrema. A [forced range](#finding-the-first-and-last-album-in-a-range) can also return key extrema.
  With one fixed key, including NULL, other projections can use the
  [table lookup](#looking-up-columns-outside-the-index) above. An eligible
  [IN list](#looking-up-several-keys) repeats that operation. A required
  equality can [narrow an AND chain](#filtering-index-hits). Other predicates
  with extra columns use a table scan. An unsupported `INDEXED BY` fails.
* For ranges on an ascending index use `ORDER BY key, rowid` or both terms DESC.
  For a descending index use `ORDER BY key DESC, rowid` or `ORDER BY key, rowid DESC`. Reverse
  traversal reverses ties too. With `WHERE key = n`, ordering by the fixed
  key alone keeps forward rowid order, matching the SQLite plan tested
  here. Specify the rowid direction to guarantee the tie order. Results
  without an ORDER BY have no guaranteed order.
* [The search](../src/index.rt) finds two boundaries per visited page.
  An interior page with k entries in range has k+1 candidate child
  subtrees, even when k is zero. A binary search probe needs only a local
  prefix for a numeric key. For byte keys, follow overflow only if both
  values continue beyond an identical local prefix. Remember the comparison
  and rowid per spilled slot for the second boundary. Equality can reuse
  the search key. A range can match a different value, so retain that
  record until output. These retained keys share a 16 MiB limit across
  the active path. A plain count needs only the comparisons.
  [Tests](../bindings/test_byte_index.py) cover duplicate separators, a
  cycle in a spill chain and the difference between text and identical BLOB bytes.

[Regression cases](../tests/test_index.py) include both signed limits,
integers beyond exact binary64 range, fractional values, repeated keys
across separators, a [Turso setup](../third_party/turso/README.md) and
rejections for wrong-table or inapplicable indexes. [Physical index scans](corpus.md)
exercise other index layouts without enabling them in the SQL planner.

## WITHOUT ROWID is a different layout

A WITHOUT ROWID table is itself an index B-tree. The command `--index table_name`
shows its physical record. For SQL the reader places primary-key fields first
internally, then the remaining fields in declaration order. It maps projections,
filter positions and REAL affinity through that layout. For a table declared
`t(note TEXT, a INTEGER, price REAL, b TEXT, PRIMARY KEY(b DESC, a)) WITHOUT ROWID`,
the stored order is `b, a, note, price`. The query `SELECT * FROM t` returns
`note, a, price, b`. An INTEGER PRIMARY KEY here is a real stored field.
There is no hidden rowid, even when a declared field happens to be named rowid.

Full scans, projections, counts, limits and the same numeric filters work
on the primary tree. Filters scan it, without a secondary seek. Ordering
by the leading primary key with its declared collation chooses forward or reverse
traversal according to its declared direction. Add a unique leading key when a deterministic
tie order is important. Ordering by a different field or collation uses the
[bounded sorter](cli.md). Overriding collation in a primary-key term and
forcing a secondary index on these tables are unsupported. The [tests](../tests/test_index.py) exercise both STRICT
option orders, descending keys, split records, hidden-name rejection and
ordinary columns that shadow built-in names.
