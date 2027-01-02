# RattleSQL CLI

Use a **trusted, closed, standalone SQLite 3 file**. The reader opens it
read-only and performs no locking, checkpoint, repair or recovery. It cannot
tell whether another process has the file open. Avoid live and hostile files.
Keep the original separate and work with a disposable copy.

In v0.4.0 you can [read an entire priority index](indexes.md#all-jobs-in-priority-order)
in either direction, including NULL keys. Use SQLite for older files
that declare descending indexes in schema formats 1 through 3.
Use it also for schemas containing a [byte-order mark](update.md#byte-order-marks-in-stored-sql)
at a token boundary. Earlier releases could return the wrong result.

## Make a snapshot

Copying a database file can lose committed changes that are still in
its write-ahead log (WAL). Use SQLite’s backup API. From the source
checkout, run the [helper](../examples/snapshot.py) with Python 3.10+
and its standard SQLite module.

```sh
python3 examples/snapshot.py app.db
```

The v0.4.0 Python wheel also installs this helper as
`rattlesql-snapshot app.db`. It runs SQLite in its own process.

The helper opens the source with SQLite’s `mode=ro`, takes one read
transaction and prints the path of a new file in a private directory
under the current directory. It sets rollback mode on the copy, checks
it with `PRAGMA quick_check` and closes it. The snapshot contains the
database contents. Store it somewhere private and remove it when done.

SQLite may need access to the source’s shared memory and WAL sidecars.
It can create or update coordination files even for read-only access.
If the source is locked or needs recovery, let the owning application
finish or recover the transaction first. Never delete sidecars to bypass
the reader’s checks.

Use the printed path in place of `snapshot.db`. Leave it untouched until
RattleSQL exits. Supported inputs use UTF-8, rollback journal mode and
power-of-two page sizes from 512 to 65,536 bytes. The header command can
inspect other encodings. The reader rejects visible `-wal` and `-journal`
sidecars and WAL-mode headers. These guards cannot establish consistency.

The CLI and drivers check for sidecars at both the supplied name
and a symlink’s resolved target. They refuse a file with multiple hard
links because the journal could be beside a different name. Use a fresh
backup instead of removing links. Keep the directory and file names
unchanged during the read. Byte images have no path to check.

### A commit still in the WAL

Run `make snapshot-demo` from source. SQLite writes Io, checkpoints the
database and commits Titan to the WAL. While a third row is uncommitted,
SQLite writes more pages to the WAL. The backup includes only committed
rows. The first backup stays unchanged after the next commit.

| View | Rows |
| --- | --- |
| Database file alone, inspected on an isolated copy | Io |
| Writer inside its transaction | Io, Titan, Europa |
| First backup | Io, Titan |
| Second backup after commit | Io, Titan, Europa |

The [experiment](../tools/snapshot_demo.py) checks the source file and
WAL bytes before and after each backup. SQLite handles the live database.
RattleSQL reads only the closed backups.

## Inspect and query

```sh
rattlesql --version
rattlesql snapshot.db
rattlesql snapshot.db --tables
rattlesql snapshot.db --schema
rattlesql snapshot.db --scan Track
rattlesql snapshot.db 'SELECT Name, TrackId FROM Track WHERE TrackId = 1'
rattlesql snapshot.db --stats 'SELECT * FROM Track ORDER BY rowid DESC LIMIT 3'
rattlesql snapshot.db 'SELECT count(*) FROM Track WHERE rowid BETWEEN 1 AND 100'
```

The first file command prints page size, page count, usable bytes per page
and the numeric encoding. The other file commands write UTF-8 JSON Lines.

| Command | One array per row in stdout |
| --- | --- |
| `--tables` | Table name and root page, in schema order. Includes internal tables. Listing is independent of query support. |
| `--schema` | Schema rowid, type, name, table name, root page and stored SQL |
| `--scan TABLE` | Rowid followed by stored fields, including the physical NULL for an INTEGER PRIMARY KEY alias |
| `--index NAME` | Physical index fields or a WITHOUT ROWID record, with no synthetic rowid |
| `SELECT ...` | Logical values in projection order. A missing key returns no lines. A count of zero returns `[0]`. |

Try `rattlesql snapshot.db --index IFK_TrackAlbumId` on Chinook.
It returns [AlbumId, rowid] pairs. Index entries can live on interior pages
as well as leaves. An index on a rowid table stores its rowid last. A
WITHOUT ROWID table stores its primary key first and the other columns in
declaration order. An index on that table appends missing primary key fields.
This inspection mode follows physical order, including descending keys. It
does not reconstruct logical column order or apply affinities.

Pass the whole statement as a single argument. Use `?` for
parameters and supply each value as a separate argument in order. Use a signed
integer for a numeric bound, LIMIT or OFFSET. Prefix text with `text:`, even
when it looks like a number. An empty `text:` supplies an empty string. On main,
`null` binds [SQL NULL](#binding-null) and `text:null` binds the four letters. Missing or extra parameters are errors.
On main, a negative LIMIT returns all remaining matches. For example, on Chinook run

```sh
rattlesql snapshot.db 'SELECT Name FROM Track WHERE TrackId BETWEEN ? AND ? LIMIT ?' 1 20 5
rattlesql snapshot.db 'SELECT Name FROM Artist WHERE Name LIKE ? ORDER BY ArtistId LIMIT ?' 'text:A%' 8
```

The parser binds these values directly without splicing text into SQL.
Named parameters are unsupported. Keywords and identifiers fold
ASCII case. Names allow double quotes, backticks and square brackets. Double
an embedded quote or backtick. UTF-8 identifiers are supported.
On main a direct IN or NOT IN filter accepts up to 500 bare parameters,
enough for a SQLAlchemy batch. Mixed lists, projections and HAVING keep
the 64-item limit.

Quote names such as `"NULL"` and `"CURRENT_TIME"` in expressions.
An unquoted SQL constant can have a different meaning or cause a refusal.

```text
SELECT [DISTINCT] ( * | column | function | aggregate ) [, ...] FROM table [AS alias]
  [INDEXED BY name | NOT INDEXED | [NATURAL] [INNER | LEFT [OUTER] | CROSS] JOIN table [AS alias]
      [ON predicate | USING(key [, key ...])] ...]
  [WHERE predicate]
  [GROUP BY key [, key ...]] [HAVING group condition]
  [ORDER BY key [ASC | DESC] [, key [ASC | DESC] ...]]
  [LIMIT integer [OFFSET integer]] [;]
```

The release orders by `rowid`, `oid`, `_rowid_` or a column aliasing the rowid.
A declared name shadows the corresponding built-in. Use signed 64-bit
decimal integers. BETWEEN includes both bounds. ORDER BY controls traversal
direction. Specify it when order matters. LIMIT applies to output rows,
so `SELECT count(*) FROM t LIMIT 1` still counts the whole table.

Order by up to eight keys or one-based result positions, with
ASC or DESC on each. For example, `ORDER BY 2 DESC, 1` sorts on the second
output and breaks ties on the first. A rowid scan,
a leading primary key or a [secondary index](indexes.md) can stream in order.
For other orders, [the sorter](../src/sort.rt) compares matching rows before
applying OFFSET and LIMIT. In ascending order,
NULLs come first, then numbers, TEXT and BLOBs. DESC reverses that order.
Use a unique final key to break ties.

On main, ordinary ungrouped reads can rank one input column with
`ORDER BY CASE WHEN state = ? THEN ? ELSE ? END, id`. Each of up to
64 conditions must test the same column. The first true condition wins,
even when its rank is NULL. Use numeric or NULL ranks. An omitted ELSE
yields NULL. The column can come from a join and need not appear in
the output. [Optuna](applications.md#can-optuna-find-the-best-trial-on-a-backup)
uses this to rank infinities before comparing the stored scores.

On main, ORDER BY inherits BINARY, NOCASE or RTRIM from a source column, including
through an alias or output position. Calculated results default to BINARY.
Override individual keys before ASC or DESC. For example, [compare](dialect.md#sorting-names)
`ORDER BY Name COLLATE NOCASE, ArtistId` with `ORDER BY Name, ArtistId`.
This changes result order only. [Grouping](#grouping-by-spelling) has its own COLLATE clause.
SELECT DISTINCT still requires BINARY.

Set NULL placement independently for each term, including inside ordered
aggregates. For example, list [credited tracks](dialect.md#sorting-missing-credits)
first while keeping rows with no composer at the end.

```sql
SELECT TrackId, Composer FROM Track
ORDER BY Composer NULLS LAST, TrackId LIMIT 3;
```

When a subquery has a LIMIT, give it its own ORDER BY to choose the input
rows. SQLite can move an unordered inner LIMIT past the outer sort.
RattleSQL takes the inner window first, so the sets of rows can differ.

A bare `ORDER BY NULL` ties every row and provides no ordering guarantee.
It still counts as one of the eight terms. To sort on a column named
`null`, quote the identifier as `"null"`.

A buffered sort can retain 65,536 rows, 1,048,576 field slots and 16 MiB of
TEXT and BLOB payload. Exceeding any limit fails before the first data row.
LIMIT 0 skips the scan.

On main, a plain ordered rowid table scan can keep just the best LIMIT plus
OFFSET rows in a heap, up to 65,536 candidates. It still checks each match.
For example, finding the [three largest labels](measurements.md#a-million-labels-three-results)
reads one million records and keeps three. A [NULL test and rowid](#checking-for-missing-values)
can stop earlier. DISTINCT, groups, windows, joins and larger requests still
use full buffers when they need a sort.

Qualify columns with a table or its alias, as in
`SELECT t.TrackId AS id, t.Name AS title FROM Track t WHERE t.AlbumId = 1 ORDER BY id`.
The alias hides the table name. Use `t.*` for all its columns. An explicit result name
can supply an ORDER BY key when the original column supports that order. Quoted names
keep embedded dots. Only the `main` database is available.

A table filter or GROUP BY can use an unqualified alias for a source column.
HAVING can refer to a numeric aggregate by its alias, including a calculated total.
On main it can also filter [integer](#filtering-by-a-group-key) and
[text](#grouping-invoices-by-state) grouping keys, or test MIN and MAX of a rowid
or its INTEGER PRIMARY KEY alias.
Use [IS NULL or IS NOT NULL](indexes.md#which-albums-are-finished) on these results
to check whether a filter left any values. COUNT returns zero on an empty input.
In these clauses a source column with the same name wins. ORDER BY prefers the
output label. Qualify a source column to make that choice explicit.

```sql
SELECT GenreId AS genre, count(1) AS tracks
FROM Track WHERE genre IN (1,2,3,4)
GROUP BY genre HAVING tracks >= 100
ORDER BY tracks DESC, genre;
```

Computed columns and aggregates cannot supply a WHERE value. Use a
[derived table](#reading-a-query-result) to filter a calculated result.

`LIMIT 10 OFFSET 20` returns up to ten rows after the first twenty matches.
`LIMIT 20, 10` means the same thing. Supply plain `?` values in the order written. A negative
offset skips nothing. Use an explicit ORDER BY to keep pages stable. Offset pagination
still visits skipped matches. `count(1)` counts every matching row just like `count(*)`.
A positive offset skips the single count result.

### Inspect table columns

On main, ask what a table declares before selecting rows. For example, on
a closed Chinook snapshot run

```sh
rattlesql snapshot.db 'PRAGMA table_info(Album)'
```

```json
[0,"AlbumId","INTEGER",1,null,1]
[1,"Title","NVARCHAR(160)",1,null,0]
[2,"ArtistId","INTEGER",1,null,0]
```

The fields are `cid`, `name`, `type`, `notnull`, `dflt_value` and `pk`.
A composite key gives each member its one-based position in the key.
The default is SQL text. A missing default returns NULL. A missing table
returns the column names and no rows through the drivers.

`PRAGMA main.table_xinfo('Album')` adds `hidden`. Ordinary columns have
value 0, virtual generated columns 2 and stored generated columns 3.
`table_info` skips generated columns and numbers the remaining rows from zero.
The reader cannot select data from tables with generated columns. Views,
virtual tables, attached databases and unsupported declarations are refused.
These two read-only forms require parentheses and a table name, with no
bound arguments. The declaration limit is 2,000 columns and 16 MiB.

`make turso-compare` checks both forms across all 11 Chinook tables and
one missing name. The CLI, Python and Node matched SQLite 3.53.1 on all
24 queries (128 rows). Pyturso 0.8.4 matched four. The other 20 lost
74 type sizes or precisions, including `NVARCHAR(160)` above. This test
is separate from the [24 fixed reads](features.md).

### Numbered parameters

On main, `?1` reads the first argument each time it appears. A plain `?` gets
the next slot above the highest number used so far, even across subqueries
and UNION arms. This Chinook query binds artist 2 first in the SQL, artist 1
second and the page size last.

```sh
rattlesql snapshot.db 'SELECT AlbumId,Title FROM Album WHERE ArtistId=?2 OR ArtistId=?1 ORDER BY AlbumId LIMIT ?' 1 2 3
```

Supply every slot through the highest number, including gaps. Statements with
numbered parameters allow slots 1 through 32,766 and at most 32,766 uses.
Each use of text or a BLOB counts toward a shared 16 MiB limit.
`make turso-compare` checks three examples (six rows) against SQLite and
pyturso 0.8.4 through the CLI, Python and Node.

On main, a parameter can also come first in a WHERE equality.
For example, SQLAlchemy uses `? = link.owner` when loading a relationship.
The same type and collation rules apply as for `link.owner = ?`.
A NULL parameter matches no rows. See the [two-table example](applications.md#loading-a-relationship).

### Offset-only reads

To skip the first two albums and keep the rest, bind `4, -1, 2` in order.
This is the SQL emitted by SQLAlchemy 2.0.41 for the SQLite dialect.

```sql
SELECT "Album"."AlbumId", "Album"."ArtistId", "Album"."Title"
FROM "Album"
WHERE "Album"."ArtistId" <= ? ORDER BY "Album"."ArtistId", "Album"."AlbumId"
 LIMIT ? OFFSET ?
```

Chinook returns four albums starting with *Balls to the Wall*. An offset
of 50 returns no rows. Any negative integer count has the same effect as
−1. Zero returns no rows. Sorting and recursion budgets still apply.

Outside the fixed sample, `make turso-compare` checks both pages and a
descending query with comma syntax (eight rows total) against SQLite
through the CLI, Python, Node and pyturso 0.8.4.

### Labeling results

Artist 1, album 1 and track 1 are three different things. On main, tag each
row with its source. The labels can also be bound parameters.

```sql
SELECT 'artist' AS kind, ArtistId AS id, Name AS title FROM Artist WHERE ArtistId=1
UNION ALL SELECT 'album', AlbumId, Title FROM Album WHERE AlbumId=1
UNION ALL SELECT 'track', TrackId, Name FROM Track WHERE TrackId=1;
```

| kind | id | title |
|---|---:|---|
| artist | 1 | AC/DC |
| album | 1 | For Those About To Rock We Salute You |
| track | 1 | For Those About To Rock (We Salute You) |

This lookup decodes three records in six data page visits on Chinook.
A literal keeps its own type, including NULL, REAL and BLOB. Use AS to name
it. For example, `SELECT 'track' AS kind, count(*) FROM Track WHERE TrackId=0`
returns `["track",0]` even when the input is empty.

### Combining queries

On main, `UNION ALL` combines 2 to 16 SELECTs and keeps duplicates.
Without a final ORDER BY it streams each SELECT in turn. LIMIT and OFFSET
apply to the combined output.

```sql
SELECT TrackId, Name FROM
  (SELECT TrackId, Name FROM Track WHERE AlbumId = 1 ORDER BY TrackId) a
UNION ALL
SELECT TrackId, Name FROM
  (SELECT TrackId, Name FROM Track WHERE AlbumId = 3 ORDER BY TrackId) b
LIMIT 4 OFFSET 8;
```

On Chinook the page crosses from *Spellbound* to *Fast As a Shark*.
The checked reader returns tracks 13, 14, 3 and 4 in eight data page visits.
Change the offset to zero and it stops after four visits, all on the first album.

Both SELECTs must have the same number of columns. The first supplies the column
names, even if it returns no rows. Parameters bind from left to right, including
those in skipped queries. A bad column in the last SELECT fails before the first
callback. A read error can still follow earlier rows.

The order here describes this snapshot and plan. [Try](https://rattlesql.dev/coverage.html#count-pages)
a page of counts.

### Ranking tables

[Try](https://rattlesql.dev/coverage.html#inventory) ranking all 11 Chinook tables by row count.
Here are the largest three.

```sql
SELECT 'PlaylistTrack' AS entity, count(*) AS n FROM PlaylistTrack
UNION ALL
SELECT 'Track' AS entity, count(*) AS n FROM Track
UNION ALL
SELECT 'InvoiceLine' AS entity, count(*) AS n FROM InvoiceLine
ORDER BY n DESC, entity;
```

PlaylistTrack has 8,715 rows, Track has 3,503 and InvoiceLine has 2,240.
On main, RattleSQL counts the cells on the leaf pages and attaches the table name once.
Putting the label in a separate outer SELECT gives the same result and costs the same.

Change `count(*)` to `count(Name)` on Track. Every track has a name, so the answer is still
3,503. The reader now decodes each record to check for NULL. Run `make catalogue` for all
11 [tables](../tools/catalogue.py). Each query visits 120 data pages, excluding the schema.
Counting a populated column in each table decodes 15,607 records. Counting rows decodes zero.
See the [million-row test](measurements.md#a-million-rows) for a larger example.

### Matching titles

[Try](https://rattlesql.dev/coverage.html#title-sets) finding the tracks that share an album title
but never appear on that album. `INTERSECT` finds 53 names in both tables.
`EXCEPT` removes the 50 that occur on an album of the same name.

```sql
SELECT Title AS title FROM Album
INTERSECT
SELECT Name FROM Track
EXCEPT
SELECT a.Title FROM Album a JOIN Track t ON a.AlbumId = t.AlbumId
WHERE a.Title = t.Name
ORDER BY title;
```

The three remaining names are *Greatest Hits*, *Houses Of The Holy* and *Iron Maiden*.
Try changing the first operator to `UNION` and removing the EXCEPT clause.
That returns all 3,551 names, once each.

On main, combine 2 to 16 SELECTs with UNION, UNION ALL, INTERSECT and EXCEPT.
They apply from left to right and compare whole rows before the final ORDER BY, LIMIT and OFFSET.
NULL matches NULL. Integers and reals compare numerically. Text and BLOBs are distinct.
The first declared collation at each position determines equality. A COLLATE on the
final ORDER BY changes only the display order.

When two inputs supply equal keys, UNION keeps the right spelling and INTERSECT keeps the left.
Within one input RattleSQL keeps the first occurrence. On a table containing integer 1 followed
by real 1.0, `SELECT v FROM d UNION SELECT 9` returns integer 1 here and on SQLite 3.53.1.
SQLite 3.45.1 and 3.46.1 return real 1.0. Adding ORDER BY 1 gives integer 1 on all three.

Each intermediate set must fit 65,536 rows, 1,048,576 fields and 16 MiB of text and BLOBs.
The right side of INTERSECT and EXCEPT [probes](measurements.md#repeated-prefixes) the current set.
A small LIMIT still needs the entire set. Three consecutive UNION operators with
conflicting declarations for the same position are refused. SQLite 3.53 can compare
later pairs with a different collation. A trailing UNION ALL cannot be the first input
to supply a nonbinary collation for a set column.

### Counting a page

How many matches are left after the first 51? On Chinook this query returns 2.
Change the offset to 53 and it returns 0.

```sql
SELECT count(*) AS remaining FROM (
  SELECT Title AS title FROM Album
  INTERSECT
  SELECT Name FROM Track
  ORDER BY title LIMIT 5 OFFSET 51
);
```

A combined query in FROM exposes the first SELECT’s column names. Give each one a distinct name.
The outer SELECT can pick columns, use `*` or return a single `count(*)`.
Put ordering inside the parentheses. An outer LIMIT and OFFSET page the result again.
On a count they can hide the one output row. An outer LIMIT 1 still counts the
[entire input](measurements.md#counting-eight-million-rows).
Outer expressions, filters, grouping, DISTINCT and sorting are unsupported here.

### Keeping duplicates at the end

The position of ALL matters. This query returns *Black Sabbath* twice.
One row is the shared title. The other is the band.

```sql
SELECT Title AS title FROM Album
INTERSECT
SELECT Name FROM Track
UNION ALL
SELECT Name FROM Artist WHERE ArtistId = 12
ORDER BY title LIMIT 4 OFFSET 6;
```

Change UNION ALL to UNION and you get the name once. Move UNION ALL before
INTERSECT and the intersection removes duplicates from both inputs.
Without an ORDER BY, the final UNION ALL can stop reading as soon as the
page fills. With an ORDER BY, later rows can still displace earlier ones.

### Sorting a combined result

[Search](https://rattlesql.dev/coverage.html#library) Chinook for “sabbath”.
Four of the six hits have the same title. Break ties by kind, then by ID.

```sql
SELECT 'artist' AS kind, ArtistId AS id, Name AS title
FROM Artist WHERE Name LIKE '%sabbath%'
UNION ALL
SELECT 'album', AlbumId, Title FROM Album WHERE Title LIKE '%sabbath%'
UNION ALL
SELECT 'track', TrackId, Name FROM Track WHERE Name LIKE '%sabbath%'
ORDER BY title COLLATE NOCASE, kind, id
LIMIT 3 OFFSET 0;
```

| Page | kind | id | title |
|---:|---|---:|---|
| 1 | album | 16 | Black Sabbath |
| 1 | artist | 12 | Black Sabbath |
| 1 | track | 149 | Black Sabbath |
| 2 | track | 3278 | Black Sabbath |
| 2 | album | 17 | Black Sabbath Vol. 4 (Remaster) |
| 2 | track | 3285 | Sabbath, Bloody Sabbath |

Set OFFSET to 3 for page two. Each request reads 4,125 records in 65 data page
visits. The last table can change the first result, so a positive LIMIT still
scans all inputs. A read error in any SELECT stops the query before the first row.

Use up to eight ordering terms. Give a one-based result position, an alias or a
projected column. A qualifier such as `t.Name` must refer to a source column.
The first SELECT with a match wins. A repeated call such as `upper(t.Name)`
must match both the operation and the column. On main, a repeated calculation
such as `a + b` must also match the second column in order. The first declared column at
that position supplies the collation, even on an empty input.
Use COLLATE BINARY, NOCASE or RTRIM to override it. ASC, DESC and NULLS FIRST
or LAST apply to each key. Use a unique final key for repeatable pages.

For example, the last SELECT can supply the sort key for the whole result.

```sql
SELECT upper(Title) AS title FROM Album
UNION
SELECT upper(t.Name) FROM Track t
ORDER BY upper(t.Name) LIMIT 5;
```

For UNION ALL, when LIMIT plus OFFSET fits, the [sorter](measurements.md#two-million-candidates)
keeps at most that many rows. Otherwise the full result must fit. The limits are
65,536 retained rows, 1,048,576 fields and 16 MiB of retained text and BLOBs.
LIMIT 0 still checks all columns and parameters before skipping the reads.

### Numbering tracks within an album

`row_number()` starts at one in each partition. This Chinook query finds
the two longest tracks on each album. TrackId breaks ties in duration.

```sql
SELECT AlbumId, TrackId, Name, Milliseconds, n
FROM (
  SELECT AlbumId, TrackId, Name, Milliseconds,
         row_number() OVER (PARTITION BY AlbumId ORDER BY Milliseconds DESC, TrackId) AS n
  FROM Track
)
WHERE n <= 2
ORDER BY AlbumId, n LIMIT 6;
```

The first album opens with “For Those About To Rock (We Salute You)” at 343,719 ms
and “Spellbound” at 270,863 ms. Move a filter inside the subquery to decide which
tracks compete. The outer query can reorder or drop rows without changing their numbers.

Use ORDER BY inside OVER to make the numbering reproducible.

<a id="running-totals-on-main"></a>

### Running totals

The final track on album 1 ends 2,400,415 ms into the album when played in TrackId
order. The last track appears first here because the two ORDER BY clauses are independent.

```sql
SELECT TrackId, row_number() OVER play AS pos,
       sum(Milliseconds) OVER play AS elapsed
FROM Track WHERE AlbumId = 1
WINDOW play AS (PARTITION BY AlbumId ORDER BY TrackId)
ORDER BY pos DESC LIMIT 3;
```

| TrackId | pos | elapsed |
|---:|---:|---:|
| 14 | 10 | 2400415 |
| 13 | 9 | 2129552 |
| 12 | 8 | 1923864 |

Use COUNT, SUM, TOTAL, AVG, MIN or MAX with SQLite’s default frame.
Without an ORDER BY in the window, every row gets the result for the whole partition.
With one, the running result includes every row tied on all ordering keys.
For example, `count(*) OVER (ORDER BY AlbumId)` returns 10 for **all ten tracks**
on the first album, even if the outer query shows only the first three.

[Try](https://rattlesql.dev/coverage.html#ties) a tie for fifth place. `rank()` gives
the next song seventh place. `dense_rank()` gives it sixth. `row_number()` assigns
a unique number to each row. Use a unique final key when that numbering matters.

The same two tracks tie for 2,037th in the full catalogue. Compute both ranks
before filtering to the album. Putting the WHERE inside the CTE would leave
only 23 tracks for the second ranking.

```sql
WITH q(id, title, album, ms, place, overall) AS (
  SELECT TrackId, Name, AlbumId, Milliseconds,
         rank() OVER (PARTITION BY AlbumId ORDER BY Milliseconds DESC),
         rank() OVER (ORDER BY Milliseconds DESC)
  FROM Track
)
SELECT title, ms, place, overall FROM q
WHERE album = 24 ORDER BY place, id LIMIT 3 OFFSET 4;
```

For a partition of N tracks, `percent_rank()` divides the number of tracks before
the tie by N − 1, returning 0.0 for a single track. `cume_dist()` includes all the
tied tracks and divides by N. Both return REAL values.

Use `ntile(4)` to split an ordered list into four buckets. Give it a positive
integer literal. Larger buckets come first and a tie can cross a bucket boundary.
On album 24 the buckets hold 6, 6, 6 and 5 tracks.

```sql
WITH q(bucket) AS (
  SELECT ntile(4) OVER (ORDER BY Milliseconds DESC, TrackId)
  FROM Track WHERE AlbumId = 24
)
SELECT bucket, count(*) AS tracks FROM q GROUP BY bucket ORDER BY bucket;
```

To compare elapsed time with the full album length, give each total its own frame.

```sql
SELECT TrackId,
       sum(Milliseconds) OVER (ORDER BY TrackId ROWS UNBOUNDED PRECEDING) AS elapsed,
       sum(Milliseconds) OVER (ORDER BY TrackId
         ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS total
FROM Track WHERE AlbumId = 24 ORDER BY TrackId LIMIT 4;
```

For running aggregates, start the frame at UNBOUNDED PRECEDING. The end
defaults to CURRENT ROW. ROWS advances one row at a time. RANGE and GROUPS
include all ties. Extend the frame to UNBOUNDED FOLLOWING for a partition
total. All six aggregates also accept [moving windows](#moving-windows).
Ranking functions ignore the frame.

Define a window after HAVING and before ORDER BY. Reuse its name with OVER or write
the definition inline. Window names ignore ASCII case but keep their quotes.
Use `OVER "play"` for `WINDOW "play" AS (...)`. The last definition of a name wins.

To get the first four tracks from the longest albums, order by the album total
and use the track ID to break ties. Only the two selected columns come back.

```sql
SELECT TrackId, Name FROM Track
ORDER BY sum(Milliseconds) OVER (PARTITION BY AlbumId) DESC, TrackId
LIMIT 4;
```

`SELECT DISTINCT` removes duplicate outputs after evaluating the window and before
pagination. Order those rows by a selected column, alias or position.
`count(DISTINCT x) OVER (...)` is unsupported.

Up to 16 functions can share a window or use different ones on a rowid table,
a [query result](#reading-a-query-result) or a join. Each partition or order list accepts up
to eight [keys](#window-collations). Use a unique key to make row order within ties predictable.
Ranking table rows requires ORDER BY. A scalar aggregate has at most one
row to rank. On a subquery result, omitting ORDER BY uses delivery order.
The [sort limits](#inspect-and-query) cover the input and results together, including
one extra slot per row for the rowid and one for each window result.
Use at most 16 definitions. Window inheritance and EXCLUDE are unsupported.

### Windows over joins

On main, a window sees the pairs that survive ON and WHERE. With GROUP BY it sees
the groups left by HAVING. To find the running time of the Grunge playlist, join
its track IDs to the catalogue and add each duration in ID order.

```sql
SELECT t.TrackId, t.Name, t.Milliseconds,
       sum(t.Milliseconds) OVER play AS elapsed
FROM PlaylistTrack p JOIN Track t ON t.TrackId = p.TrackId
WHERE p.PlaylistId = 16
WINDOW play AS (ORDER BY t.TrackId)
ORDER BY t.TrackId DESC LIMIT 3;
```

The last three songs come back in reverse order. The running time at “Hunger Strike”
includes all 15 songs, a total of 4,122,018 ms. [Compare](dialect.md#join-checks)
the work for this query and two empty playlists.

Qualify shared column names. When one row can match several others, use a key
from each side to break ties. LIMIT applies after the window. It cannot reduce
the [join limit](#joining-tables) of 65,536 candidate pairs.

<a id="comparing-albums-on-main"></a>

### Comparing albums

[Try](https://rattlesql.dev/coverage.html#albums) changing the song count. With all eight albums, album 4 precedes album 5.
Set a minimum of ten tracks and the answer changes to album 1.
HAVING removes albums 2, 3 and 4 before LAG looks back one row.

```sql
SELECT AlbumId, count(*) AS songs,
  lag(AlbumId) OVER w AS previous,
  lag(count(*)) OVER w AS previous_songs
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId HAVING count(*) >= 10
WINDOW w AS (ORDER BY AlbumId)
ORDER BY AlbumId;
```

Use group columns or simple aggregates as window inputs, partition keys and order keys.
Write `count(*)` inside the window call, since the alias `songs` is defined in the same SELECT.
On main, the query above reads [two index pages](indexes.md#counting-a-range-of-albums).
All groups that pass HAVING must fit in the window buffer, even with LIMIT 1.
The reader refuses more than 65,536 groups. Field and payload limits also apply.

You can show a filtered count or a calculation beside a window.
In the example, replace the first count with
`count(*) FILTER (WHERE Milliseconds >= 240000) AS long_songs` and use
`HAVING long_songs >= 3`. Album 4 has seven long songs. On the next row
`lag(count(*))` still reports all eight songs on album 4.
Put the grouping in a subquery to pass a calculated result to the window.

### Counting summary rows

On `main`, a window can read a single aggregate result without GROUP BY.

```sql
SELECT max(Milliseconds) AS longest,
       count(*) AS tracks, count(*) OVER () AS summaries
FROM Track WHERE AlbumId = 999;
```

The album is missing. The result is `[null,0,1]`. No tracks matched, but
the aggregate produced one summary row. Add `HAVING count(*) > 0` and
that row disappears before the window runs. [Compare](dialect.md#counting-summary-rows)
the same query on album 1. A window can also take an aggregate as its
input, as in `first_value(count(*)) OVER ()`. Leave bare columns out of
this SELECT and its window definition.

### Window collations

On main, use `COLLATE` on a window’s `PARTITION BY` or `ORDER BY` key.
For example, compare two ways to alphabetize artists.

```sql
SELECT Name,
  rank() OVER (ORDER BY Name COLLATE NOCASE) -
  rank() OVER (ORDER BY Name COLLATE BINARY) AS shift
FROM Artist ORDER BY shift DESC, ArtistId LIMIT 4;
```

JET moves down seven places. BINARY compares UTF-8 bytes. NOCASE folds ASCII
letters only. RTRIM ignores trailing spaces, keeping tabs and other whitespace.
All three leave BLOBs unchanged. A window key inherits the column’s collation,
including through a direct projection in a subquery or CTE. An explicit COLLATE
[overrides](dialect.md#title-spellings) the declaration. An unknown declaration
needs a supported override. The outer ORDER BY chooses its own collation.

<a id="previous-and-next-tracks-on-main"></a>

### Previous and next tracks

[Step](https://rattlesql.dev/coverage.html#neighbors) through album 1. Track 6 follows
track 1 because the window sees only the songs that passed the album filter.

```sql
SELECT TrackId, Name,
  lag(Name) OVER play AS previous,
  lead(Name) OVER play AS next
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId)
ORDER BY TrackId;
```

On main, choose **Change** to compare each song’s length with the previous one.

```sql
SELECT TrackId, Name, Milliseconds,
  Milliseconds - lag(Milliseconds) OVER play AS change_ms
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId)
ORDER BY TrackId;
```

Track 1 has no predecessor, so its change is NULL. Track 6 is 138,057 ms shorter.
One window result can participate in a single arithmetic operation on either
side of a numeric column, literal or parameter. For example, subtract each
duration from `max(Milliseconds) OVER ()` to find the gap to the longest song.
On main, both operands can be window results. To add the lengths of the two
songs on either side, use a zero for a missing song.

```sql
SELECT TrackId,
  lag(Milliseconds, 1, 0) OVER play + lead(Milliseconds, 1, 0) OVER play AS around_ms
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId)
ORDER BY around_ms DESC, TrackId;
```

The two calls can use different windows. They count twice toward the limit of
16 calls. DISTINCT and ORDER BY see one calculated value. Chained operations
and arithmetic on text are unsupported.

Use `lead(Name, 2, 'End')` to look two songs ahead. The default applies only
when the destination row is missing. A NULL stored in that row stays NULL.
Both functions ignore the frame within each partition.
The offset defaults to one and the fallback to NULL. Both can be literals,
parameters or columns on the current row. Use integral numeric offsets.
Zero selects the current row. NULL gives the fallback. Like SQLite, LAG can
look forward one row with -1, but smaller offsets give the fallback.

On main, each argument can include one arithmetic operation on numeric values.
The first argument reads the destination row. The other two read the current row.
[Try](https://rattlesql.dev/coverage.html#neighbors) **Jump** to skip one song per
full minute. Track 1 lasts 343,719 ms, so integer division gives five places ahead.

```sql
SELECT TrackId, lead(TrackId, Milliseconds / 60000) OVER play
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId)
ORDER BY TrackId;
```

### Conditional track names

On main, show the previous song only if it lasted at least four minutes.

```sql
SELECT TrackId,
       lag(CASE WHEN Milliseconds >= 240000 THEN Name END, 1, 'opening')
         OVER play AS previous
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId)
ORDER BY TrackId LIMIT 4;
```

| TrackId | previous |
|---:|---|
| 1 | opening |
| 6 | For Those About To Rock (We Salute You) |
| 7 | NULL |
| 8 | NULL |

Track 1 has no predecessor, so LAG supplies its default. Track 7 follows a
205,662 ms song. LAG finds it, then CASE returns NULL. Filtering with WHERE
would remove that song from the sequence.

LAG, LEAD, FIRST_VALUE, LAST_VALUE and NTH_VALUE accept one
`CASE WHEN condition THEN value [ELSE fallback] END` as their first argument.
Both branches can use a column, a literal, a parameter or one numeric operation.
The condition and the selected branch read the same row.

<a id="album-openers-and-closers-on-main"></a>

### Album openers and closers

The default frame ends at the last row tied with the current song. With a unique
TrackId, `last_value(Name)` gives the current title. To see the closing song
from every track, extend the frame through the end of the album.

```sql
SELECT DISTINCT AlbumId,
  first_value(Name) OVER play AS opening,
  nth_value(Name, 2) OVER play AS second,
  last_value(Name) OVER play AS closing
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId
  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING);
```

Album 1 closes with “Spellbound”. Album 2 has a single track, so its second
song is NULL. `nth_value` counts rows from one, including duplicates and NULLs.
A column, literal or parameter can supply the value. On main, one arithmetic
operation can [convert durations](dialect.md#track-lengths-in-seconds) or combine
two numbers from the selected row. A simple aggregate can supply the first
operand on grouped input.

The position is a positive integer from the current row, a literal or a parameter.
A missing row gives NULL. A zero, NULL or fractional position on an evaluated row
is an error.

### Functions on window results

On main, wrap one window call in `typeof`, `length`, `octet_length`, `upper`, `lower`, `round`, `time`, `quote` or `hex`.
Here the longest title on album 1 has 39 characters. Track 6 follows it.

```sql
SELECT TrackId, Name, length(lag(Name) OVER play) AS previous
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId)
ORDER BY previous DESC, TrackId LIMIT 3;
```

The first song has no predecessor, so its length is NULL. An empty title gives zero.
Use `typeof` to distinguish empty text from an empty BLOB. The same
[column function limits](#column-functions) apply, including the refusal of REAL
inputs to `length` and `octet_length`. The window value and any new text share the 16 MiB sort budget.
DISTINCT and ORDER BY see the function result.

You can also test a window value for NULL. In `lag(Name) OVER play IS NULL missing`,
`missing` names the result. A direct window test accepts IS NULL, IS NOT NULL,
ISNULL, NOTNULL and NOT NULL.

<a id="moving-windows-on-main"></a>

### Moving windows

[Try](https://rattlesql.dev/coverage.html#neighbors) the five-song view.
Track 1 has no earlier songs, so its window contains just three tracks.

```sql
SELECT TrackId, Name,
  first_value(Name) OVER five AS opening,
  last_value(Name) OVER five AS closing,
  count(*) OVER five AS songs
FROM Track WHERE AlbumId = 1
WINDOW five AS (ORDER BY TrackId
  ROWS BETWEEN 2 PRECEDING AND 2 FOLLOWING)
ORDER BY TrackId;
```

To time the last three songs, add the duration of the current track and its two predecessors.

```sql
SELECT TrackId, sum(Milliseconds) OVER w AS elapsed,
       avg(Milliseconds) OVER w AS mean
FROM Track WHERE AlbumId = 1
WINDOW w AS (ORDER BY TrackId ROWS 2 PRECEDING)
ORDER BY TrackId;
```

The first result is 343,719 ms. Track 6 brings the time to 549,381 ms and the
mean to 274,690.5 ms. Track 1 drops out when the fourth song starts.

Replace SUM and AVG with MIN and MAX to see the shortest and longest songs.
At track 8, track 1 has left the frame. The longest duration falls from 343,719 ms
to 233,926 ms. [Measurements](measurements.md#moving-counts) cover wider frames.

To count songs at least four minutes long among the last three, put FILTER before OVER.

```sql
SELECT TrackId, Milliseconds,
  count(*) FILTER (WHERE Milliseconds >= 240000) OVER w AS long_tracks
FROM Track WHERE AlbumId = 1
WINDOW w AS (ORDER BY TrackId ROWS 2 PRECEDING)
ORDER BY TrackId;
```

At track 12 the frame holds tracks 10, 11 and 12. Only 10 and 12 count.
Moving the duration test into WHERE removes shorter tracks before the window
runs. Track 1 takes the open spot, bringing the count to three.

COUNT, SUM, AVG, TOTAL, MIN and MAX each accept a separate filter. Only true
inputs contribute. The predicate can use source columns, parameters and
grouping keys. A sibling alias, a subquery or an aggregate inside the predicate
is unsupported. In v0.2.0, FILTER requires an aggregate window function.
For grouped and scalar calls on main see [grouping and totals](#grouping-and-totals).

On main, pass a comparison directly to any of the six window aggregates.
[Try](https://rattlesql.dev/coverage.html#filter) replacing the count above with
`sum(Milliseconds >= 240000) OVER w`. Each true comparison adds 1, a false
one adds 0 and a NULL adds nothing. COUNT counts both 1 and 0.
Use `avg(Milliseconds BETWEEN 240000 AND 300000) OVER w` for the fraction
of known lengths between four and five minutes.

Start with a column comparison, BETWEEN, IN list, LIKE, GLOB or NULL test.
The same limits as [table filters](#tables-and-filters) apply. A separate FILTER can still
exclude inputs. For examples without OVER see [counting comparisons](#counting-comparisons).

Bounded ROWS also works with FIRST_VALUE, LAST_VALUE and NTH_VALUE.
Offsets can be nonnegative integer literals or integer parameters.
On main, a caller can supply a total width of three with
`ROWS (? - 1) PRECEDING` and bind 3. SQLite includes the current row.
The result must be a nonnegative integer. `6.0 / 3` works and `3.0 / 2`
fails. Decimal integer text such as `'2'` works as a literal or parameter.
Column references, function calls and fractional widths are unsupported.
`ROWS 2 PRECEDING` includes the current row and up to two earlier rows.
For only the two earlier rows, use `ROWS BETWEEN 2 PRECEDING AND 1 PRECEDING`.
An empty frame gives zero for COUNT, 0.0 for TOTAL and NULL for the other functions.
Numeric aggregates skip NULLs. A frame never crosses into another partition.
Once a REAL enters the accumulator, SUM stays REAL for later nonempty results
in that partition. This can include a value before the first FOLLOWING frame.
The [conversion rules](#numbers-stored-as-text) apply when a value leaves as well as when it enters.
On main, `sum(Name) OVER (ORDER BY TrackId ROWS UNBOUNDED PRECEDING)`
gives a [running total](https://rattlesql.dev/coverage.html#totals) of track numbers on album 100.

MIN and MAX skip NULLs and require BINARY collation. When INTEGER 1 and REAL 1.0
tie, a moving start keeps the newest equal value. With UNBOUNDED PRECEDING,
the first one wins. Use a unique ordering key to make the choice reproducible.

<a id="constant-expressions-on-main"></a>

### Constant expressions

```sql
SELECT 7 / 2, 7.0 / 2, 1 / 0, x'00ff';
SELECT TrackId FROM Track ORDER BY TrackId LIMIT (2 + 1) * 4;
```

The first query returns `[3,3.5,null,{"hex":"00ff"}]`. It reads the schema
when the database opens and visits no data tree. Without FROM, project up
to 64 expressions, optionally with AS labels and a single constant WHERE test.
Use decimal or hexadecimal numbers, TRUE, FALSE, NULL, text, BLOB literals
and parameters. The same arithmetic works in LIMIT and OFFSET. Bind integers
for pagination. Negative counts leave the result size unrestricted.

The [evaluator](../src/scalar.rt) supports parentheses, arithmetic, shifts,
bitwise operators and comparisons. Integer overflow promotes to REAL.
Division by zero returns NULL. For text operands `'12e2' + 0` gives 1200.0
while `'12e2' & 255` gives 12. BLOB arithmetic is unsupported.
A read can end with a `--` line comment after whitespace or a semicolon.
Inline comments, block comments and additional statements are unsupported.
A constant can also appear as a WHERE term in a table query.
`CAST('12e2' AS INTEGER)` returns 12. The cast reads a signed decimal prefix
from text or BLOB input, truncates REALs toward zero and clips results to signed
64-bit bounds. NULL stays NULL. Only INT and INTEGER targets are supported.

```sql
SELECT CASE WHEN 1 THEN NULL ELSE 'skipped' END, CASE 2 WHEN 2 THEN 'two' END;
SELECT TrackId FROM Track ORDER BY TrackId LIMIT coalesce(?, 10);
```

Constant expressions support both forms of CASE, COALESCE and IFNULL. CASE chooses
the first matching arm, including a NULL result. COALESCE chooses the first
non-NULL argument. IFNULL takes exactly two arguments. Bind every placeholder
in order, including those in skipped branches. A bound NULL can choose an integer
fallback for LIMIT. A bare NULL limit is still an error. Use at most 64 WHEN
clauses or 64 COALESCE arguments. Branches cannot refer to table columns.

```sql
SELECT ident, elevation_ft * 0.3048 AS metres FROM airports WHERE ident = 'EGLL';
```

Apply one of `+`, `-`, `*`, `/`, `%`, `&`, `|`, `<<` or `>>` to a numeric column.
On main, the other operand can be a number, NULL, an integer parameter or
another numeric column. Either operand can come first. Sort by the calculation,
alias or position. GROUP BY and DISTINCT can use the calculated value.
For a UNION with a constant operand, order by alias or position.

### Filling a radio slot

[Try](https://rattlesql.dev/coverage.html#radio) picking a track that finishes
as close as possible to the news. With three minutes left, the best fit in
Chinook is *Time Is On My Side*. It ends 17 milliseconds early.

```sql
SELECT t.TrackId, t.Name, a.Title,
       t.Milliseconds,
       180000 - t.Milliseconds AS spare_ms
FROM Track t JOIN Album a ON t.AlbumId = a.AlbumId
WHERE t.Milliseconds <= 180000
ORDER BY spare_ms, t.TrackId LIMIT 3;
```

Try 195000 in both places. *Heart Of Gold* and *É Fogo* each leave 127 ms.
Track ID puts them in a consistent order. To group by whole minutes, use
integer division. The most common track length is three to just under four
minutes, with 982 tracks.

```sql
SELECT Milliseconds / 60000 AS minutes, count(*) AS n
FROM Track GROUP BY minutes ORDER BY n DESC, minutes LIMIT 5;
```

### One track or 207

[Try](https://rattlesql.dev/coverage.html#parentheses) searching for “live” in a track
name or its album title. Track 86 is *Show Me How to Live* by Audioslave.

```sql
SELECT t.TrackId, t.Name, a.Title
FROM Track t JOIN Album a
  ON a.AlbumId = t.AlbumId
WHERE t.TrackId = 86
  AND (t.Name LIKE '%live%'
       OR a.Title LIKE '%live%')
ORDER BY t.TrackId;
```

Remove the parentheses and the ID applies only to the track name test.
All 206 tracks on albums with “live” in the title now qualify too.

| Chinook search | Rows | Data page visits | Records decoded |
| --- | ---: | ---: | ---: |
| [Previous build](https://github.com/RattleSQL/RattleSQL/commit/56c40f5), with parentheses | 1 | 62 | 3,850 |
| On main, with parentheses | 1 | 4 | 2 |
| Either build, without parentheses | 207 | 62 | 3,850 |

With parentheses, both branches require the same ID. RattleSQL looks up the
track and album before evaluating the full condition. A key inside an OR or
NOT cannot drive that lookup. The reader skips this optimization for a
condition containing CASE.

`make catalogue` checks both scans on the pinned Chinook file with the checked
CLI. Counts exclude schema reads. `make turso-compare` compares all 828 rows for
four IDs with and without parentheses. The CLI, Python, Node and Turso 0.8.4
matched SQLite 3.53.1, including the empty result for track 1267.

### Comparing recordings

[Try](https://rattlesql.dev/coverage.html#rates) ranking four versions of the same
song by the space they take per second. This query runs on main.

```sql
SELECT a.Title, t.Bytes, t.Milliseconds,
       t.Bytes / t.Milliseconds AS kBps
FROM Track t JOIN Album a
  ON a.AlbumId = t.AlbumId
WHERE t.Name = 'Fear Of The Dark'
ORDER BY kBps, t.TrackId;
```

The studio track lasts 5.643 seconds longer than the version on *A Real Live One*
and takes 10,577,711 more bytes. Dividing bytes by milliseconds gives decimal
kilobytes per second. Integer division drops the fraction, giving 40 and 16 kB/s.

If you know the track IDs, ask for the difference directly.

```sql
SELECT other.Bytes - t.Bytes AS extra_bytes,
       other.Milliseconds - t.Milliseconds AS extra_ms
FROM Track t JOIN Track other ON t.Name=other.Name
WHERE t.TrackId=1234 AND other.TrackId=1267;
```

Run with `--stats` on Chinook. Each ID takes two data page visits and one
decoded record. The [previous plan](https://github.com/RattleSQL/RattleSQL/tree/035a72cd9fc3e0b68eac59af0c53ddb8844ffdd317287eeb58c90e9623fa09b6)
read all 3,503 tracks twice in 116 visits. Run `make catalogue` to check
both lookups separately with the checked CLI, excluding schema reads.
The result matched SQLite 3.53.1 in the CLI, Python and Node.

Integer overflow in addition, subtraction or multiplication promotes to REAL.
Division by zero and NULL inputs give NULL. Text, BLOBs and chained operations
are unsupported.

### Filtering on a calculation

[Try](https://rattlesql.dev/coverage.html#rates) keeping only the recordings
under 25 kB/s. Two of the four versions of *Fear Of The Dark* qualify.
For a breakdown of all 3,503 tracks, test the rate inside each count.

```sql
SELECT count(*) FILTER (WHERE Bytes / Milliseconds < 20) AS light,
       count(*) FILTER (WHERE Bytes / Milliseconds BETWEEN 20 AND 39) AS medium,
       count(*) FILTER (WHERE Bytes / Milliseconds >= 40) AS heavy
FROM Track;
```

The counts are 309, 2,871 and 323. RattleSQL reads Track once, visiting
58 pages. The [test](../tools/catalogue.py) checks all three counts against
SQLite and Turso.

On main, WHERE, JOIN ON and FILTER can test one arithmetic operation on
numeric columns. Use a numeric bound, test for NULL or use the result
as a condition. A nonzero value passes. If `x/y` is NULL, both `WHERE x/y`
and `WHERE NOT x/y` skip that row. Use `WHERE x/y IS NULL` to keep it.

```sql
SELECT TrackId, Name, Milliseconds / 60000 AS minutes
FROM Track WHERE AlbumId = 1 AND Milliseconds / 60000 >= 5
ORDER BY minutes DESC, TrackId;
```

One track qualifies. The AlbumId index narrows the scan to ten tracks in
four page visits. With `NOT INDEXED`, the reader decodes all 3,503 records
on 58 pages. The arithmetic test runs after the lookup in the indexed plan.

### Floating-point remainder

`mod(x,y)` converts both numbers to REAL before division. For example,
`SELECT mod(5.75,2.25), 5.75 % 2.25` gives `[1.25,1.0]`. The `%` operator
truncates both inputs to integers. A negative dividend gives a negative
remainder. A zero divisor or a NULL input gives NULL.

Use finite numbers or NULL in constant expressions. In a table query use
two numeric columns, or one column with a number, integer parameter or NULL
in either position. Sort, group or use DISTINCT on the result. WHERE, ON
and FILTER can test it directly. A bare remainder passes when it’s nonzero.
With a zero divisor neither `mod(x,y)` nor `NOT mod(x,y)` passes. Use
`mod(x,y) IS NULL` to include that row. Text and BLOB inputs are unsupported.
For aggregate results, use two numeric aggregates or one with a constant.
Each can have its own FILTER. Use an alias to test the result in HAVING.
Mixing a bare column with an aggregate inside `mod()` is unsupported.

```sql
SELECT AlbumId, sum(Milliseconds) / 60000 AS minutes,
       mod(sum(Milliseconds), 60000) AS ms
FROM Track GROUP BY AlbumId ORDER BY AlbumId LIMIT 4;
```

[Try](https://rattlesql.dev/coverage.html#duration) comparing whole minutes with a cutoff of 2,400,000 ms.

<a id="column-functions-on-main"></a>

### Column functions

```sql
SELECT TrackId, upper(Name), length(Name), concat('Track ', TrackId) AS label
FROM Track ORDER BY TrackId LIMIT 5;
```

Use at most one column per call. A row can produce up to 16 MiB of new text per projection.

On main, sort rows or remove duplicates using lengths, times, substrings,
pattern matches, byte comparisons, NULL tests and JSON column calls. Use
the expression, its alias or its position. Keep at most eight distinct
computed keys. These keys cannot share a sort with window functions.
For other column functions, use an ungrouped SELECT without DISTINCT
and order by a source column.

* `upper` and `lower` change ASCII letters only. They preserve embedded NULs.
* `concat` skips NULLs. Add single-quoted strings before or after the column
  with up to 64 arguments in total. These three functions take text or integers.
* `glob(pattern, column)` and `like(pattern, column)` return 1, 0 or NULL.
  Put the pattern first in a call, last in `Name GLOB ?`. Use either
  form as a group key. Both forms use the [same limits](#pattern-matching).
* `length` counts characters before the first NUL in text, all bytes in a BLOB
  or characters in a decimal integer. A stored REAL is unsupported.
* `typeof` returns the SQLite storage class, including `null`.
* `round` takes one numeric value and returns the nearest whole number
  as a REAL. Halfway values round away from zero. NULL stays NULL.
* `coalesce` returns the first non-NULL value among two to 64 arguments.
  `ifnull` takes exactly two. In a table SELECT, use one column with literals
  or parameters, or just constants. The chosen value keeps its type. Bind
  every parameter, even after a non-NULL literal.

```sql
SELECT TrackId, coalesce(Composer, 'Uncredited') AS credit
FROM Track WHERE TrackId IN (1, 63, 64) ORDER BY TrackId;
```

Use `length(column)` in WHERE, ON and GROUP BY. A bare length in WHERE
selects nonempty values. The length of NULL is NULL, so `NOT length(Name)`
selects empty names and skips NULLs.

```sql
SELECT length(Name) AS characters, count(*) AS tracks
FROM Track GROUP BY characters
ORDER BY tracks DESC, characters LIMIT 4;
```

A length group key can be a function call, its alias or its position.
The reader computes each length once per input row for grouping. These keys
use the regular sort budget. A length condition alone requires a table scan.
A separate indexed equality can narrow the input before checking the length.

#### Filtering by storage class

On main, `typeof(column)` works in table and join filters and on rows
returned by a CTE or subquery. It returns one of five text labels
(`null`, `integer`, `real`, `text`, `blob`). Use `typeof(value) = 'blob'`
to find binary data in a column that also holds text.

A missing match in a LEFT JOIN gives the right-hand columns SQL NULL.
Here the filter keeps the first five artists with no albums in Chinook.

```sql
WITH q AS (
  SELECT Artist.ArtistId, Artist.Name, Album.AlbumId
  FROM Artist LEFT JOIN Album ON Artist.ArtistId = Album.ArtistId
  ORDER BY Artist.ArtistId, Album.AlbumId LIMIT 500
)
SELECT ArtistId, Name FROM q
WHERE typeof(q.AlbumId) = 'null'
ORDER BY ArtistId LIMIT 5;
```

The quotes matter. `typeof(q.AlbumId) IS NULL` returns no rows because
the function always returns text. For a simple missing-value check,
`q.AlbumId IS NULL` gives the same five artists.

#### Character and byte limits

On main, use `length` and `octet_length` in table, CTE and subquery filters.
This Chinook query finds six tracks whose names fit a five-character label
but exceed a five-byte field.

```sql
WITH q AS (SELECT TrackId, Name FROM Track ORDER BY TrackId LIMIT 3503)
SELECT TrackId, Name FROM q
WHERE length(Name) <= 5 AND octet_length(Name) > 5
ORDER BY TrackId;
```

“Álibi” has five Unicode code points and takes six UTF-8 bytes.
`octet_length` counts every byte of text, including embedded NULs
and anything after them. Both functions count all bytes in a BLOB,
count the decimal digits and sign of an integer, return NULL for NULL
and reject REAL inputs.

### SQL literals and hexadecimal

On main, `quote` returns the SQL spelling of a value as text. It doubles apostrophes
and stops at the first NUL in text. `hex` returns uppercase hexadecimal, including
bytes after a NUL. Numbers use their decimal text. Use bound parameters for SQL inputs.

| Value | Result of quote | Result of hex |
|---|---|---|
| NULL | `NULL` | empty string |
| Empty text | `''` | empty string |
| Empty BLOB | `X''` | empty string |
| `X'00FF'` | `X'00FF'` | `00FF` |
| 42 | `42` | `3432` |

```sql
SELECT TrackId, quote(lag(Name, 1) OVER play) AS previous
FROM Track WHERE AlbumId = 1
WINDOW play AS (ORDER BY TrackId)
ORDER BY TrackId LIMIT 4;
```

Use a constant expression, one column, one aggregate or a window call.
Both functions accept REALs only in multiples of 1/64 with absolute value below
10¹² and at most 12 significant decimal digits. SQLite versions can disagree
outside that range. For example, SQLite 3.46.1 quotes 0.324475587486 as
`3.24475587485999972e-01` and 3.53.1 returns `0.324475587486`.

### Billing day

A billing day starts at 04:00 UTC. Which invoices count toward Sunday,
March 30, 2025, and when is their Monday payment run?

```sql
SELECT InvoiceId, date(InvoiceDate, '-4 hours') AS day,
       date(InvoiceDate, '-4 hours', 'weekday 1') AS monday
FROM Invoice
WHERE date(InvoiceDate, '-4 hours') = '2025-03-30'
ORDER BY InvoiceId;
```

Invoices 350 and 351 arrived at midnight on March 31. Subtracting four
hours puts them on Sunday's billing day. The next Monday is March 31.
If the shifted timestamp already falls on Monday, `weekday 1` keeps it.

### Julian invoice dates

A calendar export gives Julian day 2460765, noon on Sunday, March 30,
2025. Which invoices arrived on the following Monday?

```sql
SELECT InvoiceId, InvoiceDate FROM Invoice
WHERE date(InvoiceDate) = date(2460765, 'weekday 1')
ORDER BY InvoiceId;
```

Chinook returns invoices 350 and 351. On this Sunday, `'+1 day'`
gives the same result. On a Monday, `'weekday 1'` keeps the original date.

### Convert invoice timestamps to Julian days

A log records Unix second 1743379200. Which invoices share that instant,
and what Julian day should a noon report use?

```sql
SELECT InvoiceId, julianday(InvoiceDate) AS issued,
       julianday(InvoiceDate, '+12 hours') AS noon
FROM Invoice
WHERE julianday(InvoiceDate) = julianday(1743379200, 'unixepoch')
ORDER BY InvoiceId;
```

| InvoiceId | issued | noon |
| ---: | ---: | ---: |
| 350 | 2460765.5 | 2460766.0 |
| 351 | 2460765.5 | 2460766.0 |

[Julian days](dialect.md#julian-day-numbers) start at noon UTC.
Midnight on March 31 falls halfway through the preceding Julian day.

### Import Julian days

An export stores midnight as the string `'2460765.5'`. To match only numeric
Julian days, put `'julianday'` first. An ISO date in the same field yields NULL.

```sql
SELECT InvoiceId, InvoiceDate
FROM Invoice
WHERE datetime(InvoiceDate) = datetime('2460765.5', 'julianday')
ORDER BY InvoiceId;
```

Invoices 350 and 351 both show `2025-03-31 00:00:00`. If the export
records noon instead, `date(2460766, 'julianday', '-12 hours')` gives the
same date. Check the [input limits](dialect.md#explicit-julian-input)
before applying a shift near the end of year 9999.

### Invoices in the same period

Julian day 2460766 falls on March 31, 2025. To find the invoices for
that month, compare the first day of the month on both sides.

```sql
SELECT InvoiceId, InvoiceDate FROM Invoice
WHERE date(InvoiceDate, 'start of month') = date(2460766, 'start of month')
ORDER BY InvoiceId;
```

Chinook returns seven invoices. Change both modifiers to `start of day`
for invoices 350 and 351, or to `start of year` for all 80 invoices in 2025.
The [comparison](dialect.md#calendar-dates) checks every row in all three results.

### Invoices in the same ISO week

The week of Julian day 2460766 starts on Monday, March 31, 2025,
and runs through April 6. Match the ISO year and week together.

```sql
SELECT InvoiceId, InvoiceDate FROM Invoice
WHERE strftime('%G-W%V', InvoiceDate) = strftime('%G-W%V', 2460766)
ORDER BY InvoiceId;
```

Chinook returns five invoices. Using `%G-W%V-%u` on both sides narrows
the result to Monday's two invoices. See [invoice labels](dialect.md#invoice-labels).

### Invoice dates in UTC

On main, `date(column)` accepts text beginning with YYYY-MM-DD. Add a
time after a space or T, with optional milliseconds and a Z or signed
HH:MM offset. A local March timestamp can belong on a February invoice.

```sql
SELECT date('2024-03-01T00:30+01:00');  -- 2024-02-29
```

Without modifiers, `date(column)` also accepts a Julian day or a time
on January 1, 2000. For example, `date(2440587.5)` gives `1970-01-01`
and `date('23:30-01:00')` gives `2000-01-02`. Use the
[`unixepoch` modifier](#unix-seconds) for timestamps in seconds.

The last month in Chinook has seven invoices on six dates. Keep the
invoice ID to see both purchases on December 4.

```sql
WITH q AS (
  SELECT InvoiceId, InvoiceDate FROM Invoice ORDER BY InvoiceId LIMIT 412
)
SELECT InvoiceId, date(InvoiceDate) AS day FROM q
WHERE date(q.InvoiceDate) BETWEEN '2025-12-01' AND '2025-12-31'
ORDER BY InvoiceId;
```

Which invoice comes due in January on 14-day terms? Only invoice 412,
due January 5. Change both shifts to try other payment terms.

```sql
SELECT InvoiceId, date(InvoiceDate, '+14 days') AS due
FROM Invoice
WHERE date(InvoiceDate, '+14 days') BETWEEN '2026-01-01' AND '2026-01-31'
ORDER BY InvoiceId;
```

### Monthly invoice counts

Chinook has seven invoices in 54 of its 60 months. Find the six quieter
months by grouping on the first day of each month. February and April
2025 tie for the lowest count with five invoices each.

```sql
SELECT date(InvoiceDate, 'start of month') AS period, count(*) AS n
FROM Invoice
GROUP BY 1 HAVING count(*) < 7
ORDER BY 1;
```

### Monday payments

Suppose you pay invoices every Monday. An invoice issued on Monday
gets paid that day. Which invoices would you pay on December 8, 2025?

```sql
SELECT InvoiceId, InvoiceDate, date(InvoiceDate, 'weekday 1') AS monday
FROM Invoice
WHERE date(InvoiceDate, 'weekday 1') = '2025-12-08'
ORDER BY InvoiceId;
```

Chinook returns invoices 406 through 409. Use `weekday 0` for Sunday
through `weekday 6` for Saturday.

### Monday payments after 14 days

Give customers 14 days to pay, then collect on the first Monday on or
after the due date. Those same four invoices now fall on December 22.

```sql
SELECT InvoiceId, InvoiceDate, date(InvoiceDate, '+14 days', 'weekday 1') AS monday
FROM Invoice
WHERE date(InvoiceDate, '+14 days', 'weekday 1') = '2025-12-22'
ORDER BY InvoiceId;
```

### Previous month end

Which Chinook invoices came in the month after February 29, 2024?
Start at the first day of each invoice month and step back one day.
The query returns invoices 264 through 270.

```sql
SELECT InvoiceId, InvoiceDate, date(InvoiceDate, 'start of month', '-1 day') AS prior
FROM Invoice
WHERE date(InvoiceDate, 'start of month', '-1 day') = '2024-02-29'
ORDER BY InvoiceId;
```

### Current month end

To close the books on February 29, select invoices from February itself.
Move to the first of the next month, then step back a day.
Chinook returns invoices 257 through 263.

```sql
SELECT InvoiceId, InvoiceDate,
       date(InvoiceDate, 'start of month', '+1 month', '-1 day') AS closing
FROM Invoice
WHERE date(InvoiceDate, 'start of month', '+1 month', '-1 day') = '2024-02-29'
ORDER BY InvoiceId;
```

### Adjacent months

When does the next billing period start? For Chinook’s final seven
invoices, December rolls into January 2026.

```sql
SELECT InvoiceId, date(InvoiceDate, 'start of month', '+1 month') AS following
FROM Invoice
WHERE date(InvoiceDate, 'start of month', '-1 month') = '2025-11-01'
ORDER BY InvoiceId;
```

### Annual invoice counts

Chinook issued 83 invoices a year from 2021 through 2024, then 80 in 2025.
Group by the last day of each year to see the change.

```sql
SELECT date(InvoiceDate, 'start of year', '+1 year', '-1 day') AS closing,
       count(*) AS n
FROM Invoice
GROUP BY 1 ORDER BY 1;
```

Use a [whole-month offset](dialect.md#calendar-dates) after `start of month`
or a whole-year offset after `start of year`.
Append `-1 day` to get the preceding close. A whole-day shift can also
follow `start of month` or precede `weekday N`.
Hour, minute and second shifts work alone or before `weekday N` on ISO dates.
Standalone modifiers also include day shifts, `weekday N`, `start of day`,
`start of month` and `start of year`. Clock reads, BLOBs and fractions
finer than milliseconds are unsupported. NULL stays NULL.

### Settlement month

Invoices settle one day after issue. Which ones settle on April 1, 2025,
and which month should the report count them in?

```sql
SELECT InvoiceId, strftime('%Y-%m', InvoiceDate, '+1 day') AS period
FROM Invoice
WHERE strftime('%Y-%m-%d', InvoiceDate, '+1 day') = '2025-04-01'
ORDER BY InvoiceId;
```

Chinook invoices 350 and 351 were issued on March 31. Both return
`2025-04` because the shift happens before the month is extracted.
For weekly reports, `strftime('%G-W%V', '2021-01-03', '+1 day')`
similarly moves Sunday in week 53 of 2020 to Monday in week 01 of 2021.

### Invoice labels

Which February? Grouping by `%m` combines every February in the database.
Use `%Y-%m` to give each month its own row.

```sql
SELECT strftime('%Y-%m', InvoiceDate) AS period, count(*) AS n
FROM Invoice GROUP BY 1 ORDER BY 1;
```

In Chinook, the row for `2024-02` counts seven invoices (257 through 263).
Switch to `%Y` for five annual totals.

### Invoices on the 31st

Seven Chinook invoices fell on the 31st, across just six dates.
Use `%d` to select a day of the month and `%Y-%m-%d` to see the full date.

```sql
SELECT InvoiceId, strftime('%Y-%m-%d', InvoiceDate) AS issued
FROM Invoice WHERE strftime('%d', InvoiceDate) = '31' ORDER BY InvoiceId;
```

Invoices 350 and 351 share March 31, 2025. To count invoices by
[weekday](dialect.md#invoice-labels), use `%u` in the grouped query above.
Monday leads with 60 invoices.

### Day 60

Day 60 is February 29 in a leap year and March 1 otherwise.
Which date appears on the only Chinook invoice issued on day 60?

```sql
SELECT InvoiceId, strftime('%Y-%m-%d', InvoiceDate) AS issued
FROM Invoice WHERE strftime('%j', InvoiceDate) = '060' ORDER BY InvoiceId;
```

Invoice 345 was issued on March 1, 2025. The leading zero matters because
`%j` returns three characters. Use `%Y-%j` to keep years separate or
[group by week](dialect.md#invoice-labels) with `%W` or `%U`.

### ISO weeks

Why does a database of invoices from 2021 to 2025 have a week in 2020?
ISO weeks start on Monday and belong to the year of their Thursday.
The first three Chinook invoices share a week with Thursday, December 31, 2020.

```sql
SELECT InvoiceId, strftime('%Y-%m-%d', InvoiceDate) AS issued
FROM Invoice WHERE strftime('%G-W%V', InvoiceDate) = '2020-W53'
ORDER BY InvoiceId;
```

To see all 202 weeks with invoices, group by `strftime('%G-W%V', InvoiceDate)`.
Grouping by `%V` alone combines the same week number across years.
See [format limits and hour 24](dialect.md#invoice-labels).

### Find the week of a Unix timestamp

An event log records New Year’s Day 2021 as `1609459200`. Which invoices
share its ISO week? Derive the week from the event itself.

```sql
SELECT InvoiceId, strftime('%Y-%m-%d', InvoiceDate) AS issued
FROM Invoice
WHERE strftime('%G-W%V', InvoiceDate) = strftime('%G-W%V', 1609459200, 'unixepoch')
ORDER BY InvoiceId;
```

The result contains the same three invoices as the [2020-W53 query](#iso-weeks).
Use `%Y-%m` on both sides to match the calendar month instead.

### Matching invoices by timestamp

A New York payment at 8 pm on March 30, 2025 falls on March 31 in UTC.
Use `datetime()` on both sides to find invoices recorded at that instant.

```sql
SELECT InvoiceId, datetime(InvoiceDate) AS issued
FROM Invoice
WHERE datetime(InvoiceDate) = datetime('2025-03-30 20:00-04:00')
ORDER BY InvoiceId;
```

Chinook returns invoices 350 and 351, both at `2025-03-31 00:00:00`.
The zone offset comes from the input. Live clock reads are unsupported.

### Invoice deadlines

Which Chinook invoices fall due on April 14 under 14-day payment terms?

```sql
SELECT InvoiceId, datetime(InvoiceDate, '+14 days') AS due
FROM Invoice
WHERE datetime(InvoiceDate, '+14 days') = '2025-04-14 00:00:00'
ORDER BY InvoiceId;
```

Invoices 350 and 351 both qualify. Bind the offset as text to change the
terms without changing the SQL. Use a negative [whole-day offset](dialect.md#time-of-day)
to count back from a deadline.

### Invoice reminders

Which invoices have a 90-minute grace period ending at 01:30 UTC on March 31?
Schedule a reminder an hour before each invoice starts.

```sql
SELECT InvoiceId, datetime(InvoiceDate, '-1 hour') AS reminder
FROM Invoice
WHERE datetime(InvoiceDate, '+90 minutes') = '2025-03-31 01:30:00'
ORDER BY InvoiceId;
```

Chinook invoices 350 and 351 start at midnight. Both reminders fall on
the previous day at `2025-03-30 23:00:00` UTC.

### Mixed integer timestamps

One export uses Unix second 1743379200. Another uses Julian day 2460766
at noon. To match the same midnight invoices, subtract 12 hours from noon.

```sql
SELECT InvoiceId, InvoiceDate FROM Invoice
WHERE datetime(InvoiceDate) = datetime(2460766, 'auto', '-12 hours')
ORDER BY InvoiceId;
```

Replacing the right side with `datetime(1743379200, 'auto')` also returns
invoices 350 and 351. Both show `2025-03-31 00:00:00`.

**For known Unix seconds, use [unixepoch](#unix-seconds).** SQLite gives
Julian days priority in the [overlap](dialect.md#automatic-integer-timestamps).
For example, `datetime(0, 'auto')` gives `-4713-11-24 12:00:00`, while
`datetime(0, 'unixepoch')` gives `1970-01-01 00:00:00`. The same modifier
can also read [timestamp text](#match-text-and-integer-timestamps).

### Fractional Julian days

A Julian day starts at noon. The fraction in 2460765.75 puts the clock
at 06:00 UTC the next morning. Subtract six hours to find the invoices
issued at midnight.

```sql
SELECT InvoiceId, InvoiceDate FROM Invoice
WHERE datetime(InvoiceDate) = datetime(2460765.75, 'auto', '-6 hours')
ORDER BY InvoiceId;
```

Invoices 350 and 351 match. Using `datetime(2460765.5, 'auto')` gives the
same result. Pass a [REAL in range](dialect.md#automatic-julian-days)
or use [julianday](#import-julian-days) for a decimal string.

### Match text and integer timestamps

A log stores Unix seconds and Chinook stores invoice dates as text.
Use `'auto'` on both sides to match the same instant.

```sql
SELECT InvoiceId, datetime(InvoiceDate, 'auto') AS issued
FROM Invoice
WHERE datetime(InvoiceDate, 'auto') = datetime(1743379200, 'auto')
ORDER BY InvoiceId;
```

Invoices 350 and 351 return `2025-03-31 00:00:00`. Binding the string
`'1743379200'` gives the same two invoices. If an export records noon as
a Julian day, `datetime('2460766', 'auto', '-12 hours')` finds that midnight too.
For [clock readings](dialect.md#automatic-text-timestamps), a nonzero
zone offset converts the result to UTC. For example,
`time('00:30+01:00', 'auto')` returns `23:30:00`.

### Unix seconds

Which Chinook invoices match a timestamp from an event log? If the log
stores seconds since January 1, 1970 UTC, use the `unixepoch` modifier.
Convert both sides to UTC text before comparing them.

```sql
SELECT InvoiceId, InvoiceDate
FROM Invoice
WHERE datetime(InvoiceDate) = datetime(1743379200, 'unixepoch')
ORDER BY InvoiceId;
```

Invoices 350 and 351 both match midnight on March 31, 2025.
Bind integer seconds as a number or a decimal integer string.
For just the clock reading,
`time(-1, 'unixepoch')` returns `23:59:59`, one second before 1970.

### Delayed logs

A billing job records an event 90 minutes after issuing each invoice.
Which invoices produced the log entry at Unix second 1743384600?

```sql
SELECT InvoiceId, InvoiceDate
FROM Invoice
WHERE unixepoch(InvoiceDate) = unixepoch(1743384600, 'unixepoch', '-90 minutes')
ORDER BY InvoiceId;
```

The log says 01:30 UTC on March 31, 2025. Subtracting the delay gives
midnight, when invoices 350 and 351 were issued. Bind the timestamp as
an integer and put the shift after `'unixepoch'`. Use `datetime()` on
both sides for the same comparison in UTC text.

### Reporting day

A job finishes at midnight on April 1, 2025 UTC. Which invoices belong
to the day that just ended? Subtract one second before taking the date.

```sql
SELECT InvoiceId, InvoiceDate
FROM Invoice
WHERE date(InvoiceDate) = date(1743465600, 'unixepoch', '-1 second')
ORDER BY InvoiceId;
```

The cutoff moves back to March 31 at 23:59:59 UTC. Invoices 350 and 351
match. For a monthly report, `strftime('%Y-%m', 1743465600, 'unixepoch', '-1 second')`
returns `2025-03`. Bind the timestamp as an integer.

### Filter by Unix seconds

Which invoices fall inside a log window covering March 31, 2025 UTC?
Bind both ends as integers. By default `unixepoch()` returns whole seconds, so 2 sorts before 10.

```sql
SELECT InvoiceId, unixepoch(InvoiceDate) AS seconds
FROM Invoice
WHERE unixepoch(InvoiceDate) BETWEEN 1743379200 AND 1743465599
ORDER BY unixepoch(InvoiceDate), InvoiceId;
```

Invoices 350 and 351 both return 1743379200. The bounds include midnight
and the last second of the day. Use [formatted seconds](#export-unix-seconds) for text output.

### Invoice due times

Which invoices come due on April 30, 2025 UTC with 30-day payment terms?
The billing system supplies the first and last second of the day as integers.

```sql
SELECT InvoiceId, unixepoch(InvoiceDate, '+30 days') AS due
FROM Invoice
WHERE unixepoch(InvoiceDate, '+30 days') BETWEEN 1745971200 AND 1746057599
ORDER BY due, InvoiceId;
```

Invoices 350 and 351 are both due at 1745971200, midnight UTC.
Use one whole day, hour, minute or second offset. For example,
`unixepoch('1970-01-01', '-1 second')` returns −1.

### Export Unix seconds

A log records the timestamp `1743379200`. Which invoices share it?
Convert the invoice dates to the same unit as the log.

```sql
SELECT InvoiceId, strftime('%s', InvoiceDate) AS seconds
FROM Invoice
WHERE strftime('%s', InvoiceDate) = '1743379200'
ORDER BY InvoiceId;
```

Invoices 350 and 351 both return `'1743379200'`. Bind the log value as
text for this comparison. Lowercase `%s` counts whole seconds since 1970.
Uppercase `%S` gives the second within the minute, here `'00'`.

### Fractional Unix seconds

To sort by time and export a label with three decimal places, request
both forms of [fractional seconds](dialect.md#subsecond-modifiers).

```sql
SELECT InvoiceId, unixepoch(InvoiceDate, 'subsec') AS seconds,
       strftime('%s', InvoiceDate, 'subsecond') AS label
FROM Invoice
WHERE unixepoch(InvoiceDate, 'subsecond') BETWEEN 1743379200 AND 1743465599
ORDER BY InvoiceId;
```

Invoices 350 and 351 both return the number `1743379200.0` and the text
`'1743379200.000'`. For a timestamp just before 1970, compare the two
numeric results directly.

```sql
SELECT unixepoch('1969-12-31 23:59:59.999'),
       unixepoch('1969-12-31 23:59:59.999', 'subsec');
-- -1, -0.001
```

### Match an event by day

What if the log records noon and the invoices record midnight? Compare
the UTC dates to find invoices from the same day.

```sql
SELECT InvoiceId, date(InvoiceDate) AS issued
FROM Invoice
WHERE date(InvoiceDate) = date(1743422400, 'unixepoch')
ORDER BY InvoiceId;
```

The noon event still matches invoices 350 and 351 on March 31.
For a daily report, group by `date(InvoiceDate)`. The 412 invoices
fall on 354 different dates.

### Match an event by minute

A log entry arrives 59 seconds after midnight. Which Chinook invoices
were issued in the same UTC minute? Include the date in both formats
so midnight on another day cannot match.

```sql
SELECT InvoiceId, strftime('%Y-%m-%dT%H:%M:%S', InvoiceDate) AS issued
FROM Invoice
WHERE strftime('%Y-%m-%d %H:%M', InvoiceDate)
    = strftime('%Y-%m-%d %H:%M', 1743379259, 'unixepoch')
ORDER BY InvoiceId;
```

Invoices 350 and 351 both show `2025-03-31T00:00:00`.
For an hourly count across days, group integer timestamps by
`strftime('%H', stamp, 'unixepoch')`. The result uses UTC hours 00 to 23.

### Daily reminder schedule

How many reminders go out at each hour and minute? Group by the UTC
clock reading to combine invoices from different days.

```sql
SELECT time(InvoiceDate, '-1 hour') AS reminder, count(*) AS n
FROM Invoice
GROUP BY 1 ORDER BY 1;
```

All 412 Chinook invoices start at midnight, so the query returns one row,
`23:00:00` and `412`. To keep each reminder on the correct calendar day,
use [datetime()](#invoice-reminders) instead.

### Timestamps across midnight

A payment recorded just after midnight on March 1 can land on leap day in UTC.
Keep the date and time together when you group payments by minute.

```sql
SELECT strftime('%Y-%m-%d %H:%M', '2024-03-01 00:30:45+01:00');
-- 2024-02-29 23:30
```

For seconds, use `%Y-%m-%d %H:%M:%S` or `%Y-%m-%dT%H:%M:%S`.
The latter puts a literal T between the date and time. Neither adds a zone suffix.
See [time inputs and hour 24](dialect.md#time-of-day).

### Reminder times

A billing job schedules reminders 90 minutes after each invoice.
Which reminders go out on March 31, 2025 at 01:30 UTC?

```sql
SELECT InvoiceId, strftime('%Y-%m-%dT%H:%M:%S', InvoiceDate, '+90 minutes') AS reminder
FROM Invoice
WHERE strftime('%Y-%m-%d %H:%M', InvoiceDate, '+90 minutes') = '2025-03-31 01:30'
ORDER BY InvoiceId;
```

Invoices 350 and 351 both return `2025-03-31T01:30:00`. The filter
compares whole minutes while the result includes seconds. A shift
applies after conversion to UTC, even when it crosses midnight.

### Millisecond exports

Which invoices were issued exactly at midnight on March 31? Use `%f`
for seconds with three fractional digits. Bind the same precision in the filter.

```sql
SELECT InvoiceId, strftime('%Y-%m-%dT%H:%M:%fZ', InvoiceDate) AS issued
FROM Invoice
WHERE strftime('%Y-%m-%d %H:%M:%f', InvoiceDate) = '2025-03-31 00:00:00.000'
ORDER BY InvoiceId;
```

Invoices 350 and 351 both return `2025-03-31T00:00:00.000Z`.
All 412 Chinook invoices have zero milliseconds. To see a nonzero
fraction survive midnight, try a [one-second shift](dialect.md#fractional-seconds).

```sql
SELECT strftime('%Y-%m-%dT%H:%M:%fZ', '1969-12-31 23:59:59.999', '+1 second');
-- 1970-01-01T00:00:00.999Z
```

### Subsecond receipts

For a receipt with separate timestamp and clock fields, use either spelling
of the [precision modifier](dialect.md#subsecond-modifiers).

```sql
SELECT InvoiceId, datetime(InvoiceDate, 'subsec') AS issued,
       time(InvoiceDate, 'subsecond') AS clock
FROM Invoice
WHERE datetime(InvoiceDate, 'subsecond') = '2025-03-31 00:00:00.000'
ORDER BY InvoiceId;
```

Invoices 350 and 351 show `00:00:00.000`. To keep a fractional part
across midnight, try `time('23:59:59.123', 'subsec', '+1 second')`.
It returns `00:00:00.123`. Always supply a timestamp. The reader rejects
`time('subsec')` because it would read the system clock.

### Morning invoice notices

Which notices go out at 9 am UTC for March 31? Chinook records invoices
at midnight. Use `%F` for the issue date and add nine hours to get the notice time.

```sql
SELECT InvoiceId, strftime('%F', InvoiceDate) AS issued,
       strftime('%I', InvoiceDate, '+9 hours') AS hour,
       strftime('%p', InvoiceDate, '+9 hours') AS period
FROM Invoice
WHERE strftime('%F', InvoiceDate) = '2025-03-31'
ORDER BY InvoiceId;
```

Invoices 350 and 351 both return `2025-03-31`, `09` and `AM`.
For [space padding](dialect.md#time-of-day), replace `%I` with `%l` (lowercase L).

### Clock labels

Which hour gets a payment made at 11:30 pm in a zone one hour behind UTC?
The offset puts it in the first hour of the next day.

```sql
SELECT strftime('%H', '23:30:45-01:00'), strftime('%H:%M', '23:30:45-01:00');
-- 00 | 00:30
```

Use uppercase `%M` for minutes. Lowercase `%m` means month.
Chinook records all 412 invoices at midnight, so this query gives one row.
Try it on a closed snapshot with [varied times](dialect.md#time-of-day)
to see the counts spread across hours.

```sql
SELECT strftime('%H', InvoiceDate) AS hour, count(*) AS n
FROM Invoice GROUP BY 1 ORDER BY 1;
```

### Time of day

```sql
SELECT time('23:30:45-03:00'), time(2460082.2), time('bad');
-- 02:30:45 | 16:48:00 | NULL

SELECT time(InvoiceDate) AS stamp, count(*) AS invoices
FROM Invoice GROUP BY time(InvoiceDate) ORDER BY stamp;
```

**On main** `time(value)` returns text in HH:MM:SS form. Use a literal,
a parameter, a column or an aggregate. A numeric value is a Julian day.
A date without a time starts at midnight. An invalid date or time string
returns NULL. A zone offset can [cross midnight](dialect.md#time-of-day).

On main, filter a table, subquery or CTE by time of day. Offsets apply
before the comparison. For example, `23:30-01:00` becomes `00:30:00`
and falls in the first hour of the next day.

```sql
WITH q AS (
  SELECT InvoiceId, InvoiceDate FROM Invoice ORDER BY InvoiceId LIMIT 412
)
SELECT InvoiceId, InvoiceDate FROM q
WHERE time(q.InvoiceDate) BETWEEN '00:00:00' AND '00:59:59'
ORDER BY InvoiceId LIMIT 5 OFFSET 407;
```

Chinook records all 412 invoices at midnight, so the last page contains
IDs 408 through 412. A bare `WHERE time(InvoiceDate)` selects none.
SQLite reads the leading hour as a number and zero is false.
Use `time(InvoiceDate) IS NOT NULL` to keep valid times including midnight.

Use YYYY-MM-DD, HH:MM or HH:MM:SS, or join a date to a time with a space
or T. A time can end in Z or a signed HH:MM offset. Seconds can include
up to three fractional digits. RattleSQL refuses clock reads, modifiers,
BLOBs, finer precision and Julian days near a rounding boundary.

### Grouping by a comparison

```sql
SELECT Composer = 'AC/DC' AS credited, count(*) AS tracks
FROM Track GROUP BY credited ORDER BY credited;
```

The three possible results are NULL for a missing composer, 0 for another
credit and 1 for an exact match. Use `=`, `==`, `!=` or `<>` on a BINARY
text, BLOB or untyped column with a string literal, NULL or a bound text,
BLOB or NULL value. A BLOB and a string with identical bytes are different.
Group by the expression, its alias or its position. For a bound comparison,
using the alias needs only one parameter. The same scan and buffer limits
as for a length key apply.

### Checking for missing values

On main, `IS NULL` and `IS NOT NULL` return an integer, either 1 or 0.
Empty text, an empty BLOB and zero all count as present. Test a column
in the SELECT list, GROUP BY or ORDER BY. To put missing credits first and
break ties by track ID, sort on the flag.

```sql
SELECT TrackId, Name, Composer IS NULL AS missing
FROM Track ORDER BY missing DESC, TrackId LIMIT 3;
```

For a NULL test followed by rowid, the reader scans in the requested rowid
direction. It can stop after finding LIMIT plus OFFSET rows with the preferred
flag. It saves up to that many rows with the other flag in case it needs them.
This works on a single rowid table, including a lookup on one fixed index key,
when LIMIT plus OFFSET is at most 32,768. DISTINCT, joins, more ordering terms
or a larger request skip this early stop. The field and byte limits still apply.

A missing composer can mean two things after a left join. Bind
`[54,63,9999]` on Chinook to see the difference.

```sql
SELECT w.value AS requested, t.Name,
       t.TrackId IS NULL AS absent, t.Composer IS NULL AS missing
FROM (SELECT key, value FROM json_each(?)) w
LEFT JOIN Track t ON t.TrackId = w.value
ORDER BY w.key;
```

```text
[54,"Bleed The Freak",0,0]
[63,"Desafinado",0,1]
[9999,null,1,1]
```

“Desafinado” has no composer listed. The catalogue has no track 9999.
Order by `absent, missing DESC, w.key` to put incomplete credits first
and missing tracks last. [Measurements](dialect.md#missing-composer-credits)
include both orders.

### Sorting by a match

On main, use `IS ?` to put the requested composer first while keeping the other tracks in the list.
The flag is always 0 or 1, even when the track has no credit.

```sql
SELECT TrackId, Name, Composer IS ? AS wanted,
       Composer IS DISTINCT FROM ? AS different
FROM Track WHERE TrackId BETWEEN ? AND ?
ORDER BY wanted DESC, TrackId LIMIT ?;
```

Bind `[null, null, 60, 70, 4]` for tracks 63 through 66. Each row ends in `1, 0`.
Change just the second argument to `""` and the same rows end in `1, 1`.
The missing credit matches NULL and differs from an empty string. Bind two empty strings
and all eleven tracks tie, so the first page starts at track 60.

The [issue tracker](../tools/workloads.py) uses two flags after a left join.
With `[null, 4, 8, 11]`, issue 8 belongs to Dev and issue 9 has no owner.

```sql
SELECT i.id, p.name, p.id IS ? AS selected,
       i.owner_id IS NOT DISTINCT FROM ? AS assigned
FROM issues i LEFT JOIN people p ON p.id = i.owner_id
WHERE i.id BETWEEN ? AND ? ORDER BY i.id;
```

```text
[8,"Dev",0,1]
[9,null,1,0]
[10,"Alice",0,0]
[11,"Brooke",0,0]
```

The [filter rules](#binding-null) apply to these flags in SELECT, GROUP BY and ORDER BY.
Use a column as the left operand. Compare it with [another column](#comparing-nullable-columns)
or a value. A window result still accepts only a direct NULL test.

### Sorting tracks by duration

Five of the eleven tracks from 60 to 70 fit a four-minute slot. On main, bind
`[240000, 300000, 60, 70]` to show them first and keep the other six on the page.

```sql
SELECT TrackId, Milliseconds, Milliseconds <= ? AS fits,
       Milliseconds > ? AS long_track
FROM Track WHERE TrackId BETWEEN ? AND ? ORDER BY fits DESC, TrackId;
```

Tracks 63, 65, 66, 68 and 70 come first. Only track 60 runs over five minutes.
Bind NULL for the first limit and the entire `fits` column becomes NULL.
Track 60 now comes first by ID and still has a 1 in the last column.

Use `=`, `==`, `<>`, `!=`, `<`, `<=`, `>` or `>=` with a numeric column, rowid or untyped
column and an integer or REAL literal. Parameters accept integers and NULL here.
The result is 1, 0 or NULL. Use `GROUP BY fits` with `count(*)` to count each group.
On `main`, the reader can count [a million rows](measurements.md#two-groups) this way.
Text and BLOB values support equality and inequality (`!=` or `<>`) on BINARY byte columns.
On main, a declared BINARY text column also supports [ordered comparisons and ranges](#counting-matches-misses-and-unknowns).

### Counting tracks in a range

Which tracks run between four and five minutes? On `main`, bind
`[240000, 300000, 60, 70]` to count both the matches and the misses.

```sql
SELECT ms BETWEEN ? AND ? AS fits, count(*) AS tracks
FROM (SELECT Milliseconds AS ms FROM Track WHERE TrackId BETWEEN ? AND ?) q
GROUP BY 1 ORDER BY 1;
```

| Lower bound | Upper bound | Fits | Outside | Unknown |
| ---: | ---: | ---: | ---: | ---: |
| 240000 | 300000 | 5 | 6 | 0 |
| 300000 | 240000 | 0 | 11 | 0 |
| 240000 | NULL | 0 | 5 | 6 |
| NULL | NULL | 0 | 0 | 11 |

Both endpoints count. With an unknown upper bound, the five tracks shorter
than four minutes still miss. The query returns `[null,6]` and `[0,5]`.
`NOT BETWEEN` flips 0 and 1 and leaves NULL alone. Empty groups have no row.

Use a numeric or untyped column or rowid with integer, REAL or NULL literals.
Bind integers or NULL. Column expressions as endpoints are unsupported.

### Playlist picks

On `main`, put the tracks you picked first and fill the remaining places in ID order.
Bind `[60, 70, 70, 65, 62, 4]` to get tracks 62, 65, 70 and 60.

```sql
SELECT TrackId, Name FROM Track WHERE TrackId BETWEEN ? AND ?
ORDER BY TrackId IN (?,?,?) DESC, TrackId LIMIT ?;
```

You can also return the flag or group by it. For tracks 60 through 70,
`TrackId IN (60,60,70)` gives two hits and nine misses. Replacing the duplicate
with NULL leaves the hits alone and turns all nine misses into NULL.
`NOT IN` reverses 0 and 1 and preserves NULL. An empty list always gives 0 for
`IN` and 1 for `NOT IN`, even when the column is NULL.

[Try](https://rattlesql.dev/coverage.html#playlist-lengths) grouping by both
`TrackId IN (60,65,70)` and `Milliseconds > 240000`. Of the three picks,
one runs longer than four minutes. Both shorter tracks lack a composer credit.

Use up to 64 constants or parameters with the same [types](#tables-and-filters)
as a WHERE list. Use 1 and 0 for Boolean literals in the SELECT list. A subquery
on the right of IN is supported only in filters.

### Integer labels

**On main** `printf` and `format` accept a text literal or bound template
and one value. For example, [these labels](dialect.md#integer-labels) start
with `Track 0001`.

```sql
SELECT printf('Track %04d',TrackId) AS label, Name
FROM Track WHERE AlbumId=1 ORDER BY TrackId LIMIT 3;
```

Use one conversion per template. Choose `%d` or `%i` for signed decimal,
`%u` for unsigned decimal, `%o` for octal or `%x` and `%X` for hexadecimal.
Unsigned conversions treat the value as 64 bits. Double a literal percent
sign. Templates allow 4,096 bytes without NUL, with widths up to 4,096.

A `0` flag pads with zeros after the sign. It takes priority over `-`,
which otherwise pads on the right. For signed decimal the last `+` or space
flag sets the prefix for nonnegative numbers. Precision, dynamic widths and
floating point output are unsupported.

A REAL truncates toward zero. Text and BLOB inputs contribute a leading
signed integer, so `'3e2'` prints as 3 and the number `3e2` prints as 300.
Out-of-range numbers saturate at the signed 64-bit limits. NULL and values
without an integer prefix print as zero.

### Functions on aggregate results

Apply a column function such as `length` to a single aggregate. For example,
measure the space a comma-separated list of titles would take in a player.

```sql
SELECT AlbumId, length(group_concat(Name, ', ')) AS characters
FROM Track GROUP BY AlbumId
ORDER BY characters DESC, AlbumId LIMIT 3;
```

Order by the output name or position to sort on the computed result.
Ordering by the original aggregate uses its raw value. HAVING accepts a
numeric output alias such as `characters`. Text results share the 16 MiB
group payload limit with the aggregates. Use `typeof`, `round` or an
[integer label](#integer-labels) on REAL aggregates. Nesting scalar functions
around an aggregate is unsupported except for [JSON reads](#reading-a-json-aggregate).

<a id="inline-rows-on-main"></a>

### Inline rows

Use `VALUES (1, 'first'), (2, 'second')` on its own or in a subquery.
Each row must have the same width. The columns are named `column1`,
`column2` and so on. A list holds up to 64 rows of 64 expressions and
16 MiB of text and BLOBs. Reading the list visits no data pages.

To request several tracks in one call, bind the IDs alongside their
positions. Order by the position to keep the caller's order.

```sql
SELECT w.column1 AS position, w.column2 AS requested, t.Name
FROM (VALUES (1, ?), (2, ?), (3, ?), (4, ?)) w
LEFT JOIN Track t ON t.TrackId = w.column2
ORDER BY w.column1;
```

Use integers or NULL for every requested ID. The reader seeks each
distinct integer once. A LEFT JOIN keeps missing IDs and duplicate
requests. [Compare](dialect.md#a-batch-of-track-ids) the same four
answers from a scan and three seeks. For a variable number of requests,
bind a [JSON list](#rows-from-json).

<a id="reading-a-query-result-on-main"></a>

### Reading a query result

```sql
SELECT count(*) FROM (SELECT DISTINCT ArtistId FROM Album);
WITH recent AS (SELECT TrackId, Name FROM Track ORDER BY TrackId DESC LIMIT 5)
SELECT upper(recent.Name) AS label FROM recent;
```

Use `recent.Name` to select a column of the query result. A subquery
or CTE has no schema, so `main.recent.Name` is invalid. On main,
`SELECT * FROM (SELECT 42 AS true)` exposes `column1`, as in SQLite.
Pick a descriptive alias such as `AS score`. In v0.3.2 an outer
`SELECT true` can read the stored 42 where SQLite returns 1.
In v0.4.0 the reader refuses that outer expression.

On main, `AS MATERIALIZED` stores the CTE result before the outer query
filters or limits it. For example, this query reads ten albums, then
returns albums 4 and 1.

```sql
WITH page AS MATERIALIZED (
  SELECT AlbumId, ArtistId, Title FROM Album ORDER BY AlbumId LIMIT 10
)
SELECT AlbumId, Title FROM page WHERE ArtistId=1 ORDER BY AlbumId DESC;
```

Each materialized page holds up to 65,536 rows, 1,048,576 fields and
16 MiB of text and blobs. An outer `LIMIT 1` still needs the page to fit.
Use `AS NOT MATERIALIZED` or plain `AS` to let the reader stream when it can.
Each CTE in a chain can use a different hint.

On main, a SELECT over a CTE or subquery can combine a numeric column
with a constant or parameter on either side. For example, convert track
lengths to whole seconds and rank the first ten tracks on album 1.

```sql
WITH tracks AS (
  SELECT TrackId, Name, Milliseconds FROM Track
  WHERE AlbumId=1 ORDER BY TrackId LIMIT 10
)
SELECT Name, Milliseconds / 1000 AS seconds FROM tracks
ORDER BY seconds DESC, TrackId LIMIT 3;
```

Use one of `+`, `-`, `*`, `/`, `%`, `&`, `|`, `<<` or `>>` per expression.
To return just the titles, select only `Name` and sort by
`ORDER BY Milliseconds / 1000 DESC, TrackId`. The sort expression can also
combine two numeric input columns. A bare alias such as `seconds` still works.
Add `WHERE Milliseconds / 1000 >= 270` before the sort to keep tracks
at least four and a half minutes long. Use `1000.0` for fractional seconds.
Text and blob operands raise an error.

For arithmetic filters over `DISTINCT` or `GROUP BY`, use `AS MATERIALIZED`
to filter the completed result. SQLite may otherwise filter before grouping.
For example, `1` and `1.0` group together but only `1.0` passes `x/2 > 0`.
RattleSQL rejects these filters on unbounded, unmaterialized groups.

A CTE can assign up to 64 unique column names. The list must name every output.
For example, number repeat requests while keeping the original queue order.

```sql
WITH wanted(id,seq) AS (VALUES (1,1),(14,2),(1,3),(7,4))
SELECT seq, id, row_number() OVER (PARTITION BY id ORDER BY seq) AS occurrence
FROM wanted ORDER BY seq;
```

The third request is the second occurrence of track 1. A window sees the inner
query’s completed page and the rows that pass the outer WHERE. The outer ORDER BY
and LIMIT run after the window. A subquery has no implicit rowid.

Nest up to two subqueries in FROM or chain up to three common table
expressions (CTEs) on main. Each step reads the immediately preceding result.
The first can be a [recursive walk](#how-large-is-each-level).
Each outer SELECT can apply the column functions above, rename columns with AS, expand
`*` or count the returned rows with `count(*)` or `count(1)`. On main, combine up to 64 tests
with `AND` and `OR`. Each can check a column, an arithmetic expression or a
[remainder](#floating-point-remainder). `AND` binds first. Use parentheses to group conditions
up to 16 levels deep. `NOT` applies to a test or a whole group. For example,
`WHERE NOT (parent=3 OR id=5)` skips rows with a NULL parent. A missing
parent leaves `parent=3` unknown, and negating an unknown result still gives NULL.

To find employees whose manager has a lower ID, compare two columns directly.

```sql
WITH staff AS (SELECT EmployeeId, ReportsTo, LastName FROM Employee)
SELECT EmployeeId, LastName FROM staff
WHERE ReportsTo < EmployeeId ORDER BY EmployeeId;
```

Both columns must use BINARY collation. Compare INTEGER and REAL columns
in any combination, or two TEXT columns. Mixed text and numeric comparisons
and columns computed by arithmetic are unsupported here.

To find artist names anywhere in a title, change the filter to
`Title LIKE concat('%', q.Name, '%')`. That returns 62 albums instead of 12.
For case-sensitive matching, use `Title GLOB concat('*', q.Name, '*')`.

Use one BINARY TEXT column and up to 63 text or NULL literals or parameters
in the pattern. CONCAT skips NULL arguments. If a missing name should
exclude the row, add `q.Name IS NOT NULL` before the match. Otherwise
the two percent signs match any non-NULL text.

#### Finding titles that differ in case

The two-argument functions take the pattern first. In the album query
above, replace the WHERE clause with this filter to see which two titles
drop out when the search becomes case-sensitive.

```sql
WHERE like(concat('%', Name, '%'), Title) = 1
  AND glob(concat('*', Name, '*'), Title) = 0
```

The results are “House of Pain” and “LOST, Season 4”. A miss returns 0.
A NULL pattern or input returns NULL, so use `like(Name, Title) IS NULL`
to find missing data. On main, `like(Name, Title, '~')` treats a tilde in
the pattern as an escape for the following character.

#### Lists and ranges

On main, a CTE or subquery can mix columns and constants in an `IN` list
of up to 64 items. Use numeric columns together or compare BINARY TEXT
columns. For example, `EmployeeId NOT IN (ReportsTo, 6)` excludes employee 6
and anyone with a NULL manager. A match wins even if an earlier item
was NULL. Without a match, a NULL item makes the result unknown.

On main, `LIKE` and `GLOB` can take a pattern from another BINARY TEXT
column in the same result row. Try this on Chinook to find self-titled albums.

```sql
WITH q AS (
  SELECT AlbumId, Title, Name FROM Album
  JOIN Artist ON Album.ArtistId = Artist.ArtistId
  ORDER BY AlbumId LIMIT 347
)
SELECT AlbumId, Title FROM q WHERE Title LIKE q.Name ORDER BY AlbumId;
```

The artist name acts as a pattern, so any wildcard in it is active.
Use `=` for exact equality. A NULL pattern makes even `NOT LIKE` unknown.
Patterns over 50,000 bytes and BLOB patterns raise an error.

On main, either bound in `score BETWEEN minimum AND maximum` can come from
a column on the same row. Use INTEGER and REAL columns together, or use
TEXT columns with BINARY collation. For example, `label BETWEEN lo AND hi`
compares the full text, including bytes after an embedded NUL. A BLOB
stored in a text bound raises an error.

A parameter can replace either bound, as in `EmployeeId BETWEEN ReportsTo AND ?`.
A score of 8
passes `NOT BETWEEN minimum AND maximum` when the maximum is 7, even
if the minimum is NULL. The known upper bound rules out a match.

To keep the opener plus tracks of at least four minutes with IDs 2 through 10, use

```sql
WITH tracks AS (
  SELECT TrackId, Name, Milliseconds FROM Track WHERE AlbumId=1
)
SELECT Name FROM tracks
WHERE TrackId=1 OR Milliseconds / 1000 >= 240 AND TrackId BETWEEN 2 AND 10
ORDER BY Milliseconds / 1000 DESC, TrackId;
```

The opener and “Evil Walks” qualify. Put parentheses around the first two tests
and the ID range now applies to both. Only “Evil Walks” remains.

```sql
WHERE (TrackId=1 OR Milliseconds / 1000 >= 240) AND TrackId BETWEEN 2 AND 10
```

Bind parameters in the order written. An outer projection can use DISTINCT
and ORDER BY. To list the five largest albums in ID order, choose them
inside the CTE and sort them outside it.

```sql
WITH leaders AS (
  SELECT AlbumId, count(*) AS tracks FROM Track
  GROUP BY AlbumId ORDER BY tracks DESC, AlbumId LIMIT 5
)
SELECT AlbumId, tracks FROM leaders ORDER BY AlbumId;
```

Outer sorting and DISTINCT use a separate bounded buffer.
Order by a result name, position or inner column. Qualify the inner column
when its name is also an output alias. DISTINCT still requires BINARY.
An ordering column omitted from the result still counts against the buffer,
and DISTINCT compares only the visible fields. Omit ORDER BY on an outer count.

```sql
WITH sizes AS (
  SELECT AlbumId, count(*) AS tracks FROM Track GROUP BY AlbumId ORDER BY AlbumId
)
SELECT AlbumId, tracks FROM sizes WHERE tracks >= 20 LIMIT 5 OFFSET 1;
```

The inner query finishes grouping, ordering and pagination before the outer
filter sees a row. The example skips the first qualifying album and returns the
next five. A plain outer projection combines both page ranges without collecting
another copy. A streaming scan stops as soon as the outer LIMIT is satisfied.
Sorting, grouping, join inputs and membership sets can still require a full scan.
See [measured requests](dialect.md#filtering-a-query-result).

To add the five largest customer totals, group and rank invoices inside
the CTE. The outer sum sees just the five amounts returned by LIMIT.

```sql
WITH leaders AS (
  SELECT CustomerId, sum(Total) AS sales FROM Invoice
  GROUP BY CustomerId ORDER BY sales DESC, CustomerId LIMIT 5
)
SELECT sum(sales), avg(sales) FROM leaders;
```

Without an outer GROUP BY, an empty inner result still yields one row
of aggregates before HAVING and pagination. A single `count(*)` or
`count(1)` without HAVING can stream, even inside `length` or `typeof`.
On `main`, COUNT, SUM, AVG and TOTAL can also [stream](measurements.md#a-million-rows-one-summary)
together, including with FILTER, HAVING and a window on the summary.
DISTINCT on a [comparison](#counting-comparisons) and [distinct counts](#counting-unique-values)
on BINARY columns can stream too. Other DISTINCT arguments, MIN, MAX and list
aggregates on a derived input still require a buffer.

To count albums of each size, group twice. The CTE emits one row per
album. The outer query groups those rows by their track count.

```sql
WITH albums AS (
  SELECT AlbumId, count(*) AS tracks FROM Track GROUP BY AlbumId
)
SELECT tracks, count(*) AS albums FROM albums
GROUP BY tracks ORDER BY albums DESC, tracks LIMIT 3;
```

An outer GROUP BY accepts named input columns, their aliases or positions,
aggregate functions and HAVING. Each grouping uses a separate bounded
buffer. The outer group sees only the named fields in the inner result.
A hidden rowid is unavailable unless the inner query selects it explicitly.

Chain two CTEs to filter and rename the first 100 tracks, then take four
of the resulting titles.

```sql
WITH sample AS (
  SELECT TrackId, Name FROM Track ORDER BY TrackId LIMIT 100
), titles AS (
  SELECT TrackId, upper(Name) AS title FROM sample WHERE Name LIKE 'B%'
)
SELECT TrackId, title FROM titles LIMIT 4;
```

The last SELECT sees only TrackId and title. It can stop the scan on the
fourth match. Add `ORDER BY title, TrackId` before LIMIT to request the
first four alphabetically. [Compare](dialect.md#two-ctes) the page counts.

Use up to 64 fields per result and distinct names for inner results.
Parameters in an unused independent CTE still need values. The reader
checks the definition during preparation and skips its scan.
The inner query preserves the spelling of a column reference. For example,
`SELECT rowid FROM Track` exposes `rowid` to the outer query even though
TrackId aliases that key. CTEs that hide an existing table are unsupported.

### Reading JSON

```sql
SELECT json_array_length(ids), json_type(ids, '$[9]'), json_type(ids, '$[10]')
FROM (SELECT json_group_array(TrackId) AS ids FROM Track WHERE AlbumId = 1);
```

Chinook returns `[10,"integer",null]`. Array positions start at zero.
The [ten IDs](dialect.md#json-track-lists) fit in two index pages.

* `json_valid(x)` returns 1 for strict JSON, 0 for malformed text and SQL NULL for SQL NULL.
* `json_type(x, path)` returns the type name. JSON null gives the text `'null'`.
  A missing field, SQL NULL input or NULL path gives SQL NULL.
* `json_array_length(x, path)` counts the elements of an array. Other JSON values give 0.
  A missing field gives SQL NULL. Both functions also work without a path.
* With one path, `json_extract(x, path)` returns the selected SQL value. Booleans become
  integers, strings are unescaped, and missing values and JSON null become
  SQL NULL. Arrays and objects come back as compact JSON text.
* With two to sixteen paths, `json_extract` returns a JSON array in request
  order. Repeated paths repeat their values. Missing fields give JSON null.
  A NULL path makes the entire result SQL NULL. With no paths the result is NULL.
* `json(x)` removes whitespace outside strings. It keeps duplicate names,
  number spelling and escapes. It can also quote bare keys and remove a single
  trailing comma after the last member of an object or array.

For example, bind `{ids:[54,2,54,9999,],}` to both parameters in
`SELECT json(?), json_valid(?)`. The first column is `{"ids":[54,2,54,9999]}`.
The second is 0 because the input fails strict validation. Use
`json_each(json(?), '$.ids')` to read the four [requests](dialect.md#a-batch-of-track-ids).

Bare keys start with an ASCII letter, `_` or `$`. Digits can follow.
Quote literal names like `true`, `false`, `null`, `Inf` and `NaN`, including
before `_` or `$`. Direct path reads, edits and table functions require strict JSON.

`json()` also accepts single quotes, line and block comments, hexadecimal integers,
leading plus signs and omitted zeros next to a decimal point. For example,
`[/*pick*/0x36,+2,54.,.5,NaN,Infinity]` becomes `[54,2,54.0,0.5,null,9e999]`.
`9e999` preserves infinity in the document. Extracting it as an SQL number is unsupported.
In strings, `\x41` becomes `\u0041`. Use `\u000b` for a vertical tab.
SQLite versions disagree on `\v`, a zero escape followed by a digit and raw control
characters in strings. RattleSQL rejects all three.

```sql
SELECT json_extract(titles, '$[0]'), json_extract(titles, '$[9]')
FROM (SELECT json_group_array(Name ORDER BY TrackId) AS titles
      FROM Track WHERE AlbumId = 1);
```

Chinook returns “For Those About To Rock (We Salute You)” and “Spellbound”.
[Four examples](dialect.md#json-track-lists) include a nested title lookup.

Use `->` for a JSON fragment and `->>` for an SQL value.

```sql
SELECT '{"items":[true,null]}' -> 'items' -> 0,
       '{"items":[true,null]}' -> 'items' ->> 0;
```

The result is `["true",1]`. A JSON null gives the text `'null'` with `->`
and SQL NULL with `->>`. A missing field gives SQL NULL with either.
Pass an integer for an array index or a string for an object label.
For example, `doc -> 1` reads the second element and `doc -> '$.1'` reads
a field named 1. SQLite 3.45 and 3.46 interpret a bare `'1'` differently,
so the reader rejects all-digit labels in shorthand. Other short labels accept ASCII letters, digits, spaces,
dots, hyphens and underscores. Use up to eight arrows with `->>` last.
Use `typeof` on a constant expression to inspect its result type.

Start at `$`. Use dot names with ASCII letters, digits or underscores and zero-based
array positions, as in `$.tracks[0]`. Quote a name containing dots or spaces,
as in `$."disc.one"`. Quoted names allow printable ASCII except quotes and backslashes.
`$[#-1]` selects the last element. `$[#]` and `$[#-0]` point just past the end.
Counting from the end can scan up to 64 MiB of extra input per call.
The first duplicate name wins. Bind a text path with `?` or write a string literal.
Paths allow 4,096 bytes and up to 1,000 steps.

A document may be a constant, parameter or BINARY text or untyped column.
Filter or group by the result, as in `GROUP BY json_type(doc, '$.artist')`.
The reader accepts at most 16 MiB per document and 1,000 nested arrays or objects.
A zero byte ends the document. An escaped `\u0000` survives extraction.
The computed text budget is 16 MiB per row. Supply fractional numbers
inside JSON text. SQL REAL inputs to `json` and `json_extract`, non-finite
numeric results, unpaired surrogates in decoded strings, other JSON5 syntax, BLOBs
and JSONB are unsupported.

### Formatting JSON

`json_pretty(x)` accepts the same text as `json(x)`. It puts each member on a
new line and keeps empty arrays and objects on one line. Pass a second argument
to set the indentation. The default and NULL mean four spaces. An empty string
keeps just the line breaks. Text, integers and UTF-8 BLOBs work as constant indents.
Use whitespace if another program will parse the result.

```sql
SELECT json_pretty(json_group_array(TrackId ORDER BY TrackId), '  ')
FROM Track WHERE AlbumId = 2;
```

The result is ordinary SQL text. A surrounding `json_array` quotes it.
[Try](https://rattlesql.dev/coverage.html#elements) formatting three albums
before and after grouping to see what changes. Indentation counts toward
the 16 MiB limit. At the 1,000th level only an empty container can be formatted.

Existing queries may call `json(jsonb(x))` or `json_pretty(jsonb(x), '  ')`.
RattleSQL reads the input once and returns the final text directly. For example,
`json(jsonb('{id:0x36}'))` gives `{"id":54}`. This works with text, integers
and SQL NULL. Standalone `jsonb()` and binary JSON columns remain unsupported.

### Rows from JSON

On main, use one text parameter for a whole batch. Bind `[54,2,54,9999]`
to this query on Chinook.

```sql
SELECT w.key AS position, w.value AS requested, t.Name
FROM (SELECT key, value FROM json_each(?)) w
LEFT JOIN Track t ON t.TrackId = w.value
ORDER BY w.key;
```

```text
[0,54,"Bleed The Freak"]
[1,2,"Balls to the Wall"]
[2,54,"Bleed The Freak"]
[3,9999,null]
```

Use integers or NULL for the join keys. This [lookup](dialect.md#a-batch-of-track-ids)
reads three data pages even when the four IDs repeat 1,024 times.
With `json_each(?, '$.ids')` the list can sit inside
a larger document.

`json_each` returns one row per immediate child. A scalar, including JSON null,
gives one row. SQL NULL, a missing path or an empty container gives none.

| Column | Contents |
| --- | --- |
| `key` | Zero-based array position, object label or NULL for a scalar |
| `value` | SQL value, or compact JSON text for a container |
| `atom` | Same as value, with NULL for containers |
| `type` | JSON type, including true and false |
| `path`, `fullkey` | Selected root and the path to this value |
| `id` | Integer position in SQLite's encoded document |
| `parent` | NULL for `json_each` |

Use `json_tree` to visit the selected root and all its descendants, in document
order. Empty arrays and objects each get a row. SQL NULL and a missing path
give none. For example, find the track IDs under the second disc.

```sql
SELECT fullkey, atom
FROM json_tree('{"disc":[[54,2],[54,9999]]}', '$.disc[1]')
WHERE type = 'integer';
```

```text
["$.disc[1][0]",54]
["$.disc[1][1]",9999]
```

`fullkey` stays absolute. Each descendant's `path` names its parent.
For the starting row SQLite can report `$` as the path even under a nested
root. Use `fullkey` to identify its location. Duplicate labels can share a path.

Both tables support `SELECT *` in SQLite column order. In `json_tree` the
starting row has a NULL `parent`. Every other row points to its parent's `id`.
Even two identically named objects have different IDs.

```sql
SELECT id, parent, fullkey FROM json_tree('{"a":[1],"a":[2]}') ORDER BY id;
```

```text
[0,null,"$"]
[1,0,"$.a"]
[4,1,"$.a[0]"]
[6,0,"$.a"]
[9,6,"$.a[0]"]
```

Use IDs within a query. Their values depend on the JSON spelling and SQLite
version. RattleSQL measures the encoded sizes of strict JSON text using
SQLite 3.45–3.53 conventions. A subtree keeps its original IDs.

Both tables prepare up to 65,536 rows and 16 MiB of text before filters or
LIMIT. Each container's JSON and each path count toward the limit. A plain
projection can feed a CTE or join. Correlated inputs, hidden columns,
`rowid` and JSON aggregation in the same statement are unsupported.

### Removing JSON fields

On main, `json_remove` returns a new JSON string. The source file stays unchanged.
Use up to sixteen paths. They run from left to right, skipping missing fields.

```sql
SELECT json_remove('["A","B","C","D"]', '$[1]', '$[1]');
```

This returns `["A","D"]`. After the first removal, C moves into B’s place.
With just a document, the function compacts it. Removing the root `$` or
passing a NULL path returns SQL NULL. The reader still validates the document.
See [Removing tracks](dialect.md#removing-tracks) for an ordered aggregate.

### Editing JSON values

On main, each of these functions returns JSON text. Pass a document followed by
up to sixteen path and value pairs. Each pair sees the result of the last one.

| Function | Existing field | Missing field |
| --- | --- | --- |
| `json_replace` | Replace | Skip |
| `json_insert` | Keep | Create |
| `json_set` | Replace | Create |

```sql
SELECT json_set('{}', '$.tracks', json_array(1, 6), '$.tracks[#]', 7);
```

The result is `{"tracks":[1,6,7]}`. Use `[#]` or the current length to append.
A path may create missing objects and arrays. It cannot leave a gap in an
array or add a field to a scalar. A NULL path skips the pair. A NULL value
writes JSON null into the result.

Values can be integers, text, NULL or constant expressions with parameters.
Text like `'[1,2]'` becomes a JSON string. Use `json('[1,2]')` to embed the array.
Only the document can refer to a column. Each intermediate document must
fit within 16 MiB and 1,000 levels. SQL REAL and BLOB values are unsupported.

### Merging JSON objects

On main, `json_patch(target, patch)` applies [JSON Merge Patch](https://www.rfc-editor.org/rfc/rfc7396)
to the result of a query. Pass the patch as JSON text or a constant expression.

```sql
SELECT json_patch('{"title":"Mix","tracks":[1,6]}',
                  '{"title":null,"tracks":[7,8]}');
```

The result is `{"tracks":[7,8]}`. A null member deletes a field. An array
replaces the entire list. To keep a field with a null value, use `json_set`.
A patch of `'null'` replaces the whole document with JSON null. SQL NULL
returns SQL NULL.

The first matching field keeps its position and spelling. If the patch deletes it,
a repeated key can match the next occurrence. The reader visits up to 65,536
object members across the two documents. It skips over the contents of arrays.
[Try the query](dialect.md#changing-a-title-map) on Chinook’s first album.

### Building JSON

On main, use `json_array`, `json_object` and `json_quote` with constants and bound parameters.

```sql
SELECT json_object('tracks', json_array(1, 2), 'title', '[1,2]');
-- {"tracks":[1,2],"title":"[1,2]"}
```

The track IDs form an array. The title stays a string. Use `json(?)` to embed
a JSON document supplied as text. Use `json_quote(?)` to encode a single
SQL value, including NULL. Duplicate keys retain their order.

Each call accepts up to 64 arguments. Object keys must be text. Values
can be integers, text, NULL or the direct output of another JSON call.
Nested calls share a 16 MiB budget for computed text in one expression.
The reader rejects BLOBs and SQL REALs as constructor values.

<a id="json-aggregates-on-main"></a>

### JSON aggregates

```sql
SELECT json_group_array(TrackId ORDER BY TrackId) AS ids,
       json_group_object(TrackId, Name ORDER BY TrackId) AS titles
FROM Track WHERE AlbumId = 1;
```

Each result column is TEXT. Parse it once in the application. The CLI
escapes that string in its JSON Lines output. The [ID list](dialect.md#json-track-lists)
can come straight from the index.

Both functions accept text, integers and NULL as values. NULL becomes
JSON `null`. Stored text stays quoted, even when it contains valid JSON.
An empty input yields `[]` or `{}`. Without an inner ORDER BY, elements
follow scan order. Use DISTINCT on a single array column to remove duplicates.
On main, each object in an array can have up to 16 fields.

```sql
SELECT json_group_array(
  json_object('id', TrackId, 'title', Name, 'ms', Milliseconds)
  ORDER BY TrackId
) AS tracks
FROM Track WHERE AlbumId = 1;
```

Use literal text keys. Each value can be a column or a JSON read on a column.
Duplicate keys keep their order. DISTINCT on constructed objects is unsupported.
[Try](https://rattlesql.dev/coverage.html#records) adding titles to a playlist of IDs.

On main, a JSON read can supply each array element or object value.
[Try](https://rattlesql.dev/coverage.html#elements) the two arrows on the same track lists.

```sql
SELECT json_group_array('{"a":[1,2]}' -> 'a') AS nested,
       json_group_array('{"a":[1,2]}' ->> 'a') AS quoted;
```

The two strings are `[[1,2]]` and `["[1,2]"]`.
`json`, the JSON editing functions, `->` and containers from `json_extract` keep their JSON
structure when used directly. `->>` returns an SQL value. Crossing a subquery
also turns a JSON fragment into ordinary text. Use `json(column)` to parse it
again. A missing path contributes JSON null. DISTINCT compares extracted
SQL values and keeps the first qualifying row’s representation.
Use SQLite 3.45 or newer for comparisons involving ordered JSON fragments.

In `json_group_object`, keys can be a string literal, a text or integer column, or a column
cast to TEXT. Repeated keys appear in the output. A zero byte ends a key
but survives in a value as `\u0000`. The reader refuses NULL keys, REALs,
BLOBs and raw JSONB. Escaped text counts toward the 16 MiB group limit.

#### Reading a JSON aggregate

**On main** use `json_extract`, `json_array_length`, `json_type`,
`json_valid`, `json`, `json_remove`, `json_set`, `json_insert`, `json_replace` or `json_patch` directly
on a JSON array or object aggregate.

```sql
SELECT json_extract(
  json_group_array(Name ORDER BY TrackId),
  '$[0]', '$[9]'
) AS titles
FROM Track WHERE AlbumId = 1;
```

One path returns an SQL value. Several paths return a JSON array in
the requested order. The [playlist](dialect.md#one-album-three-plans)
uses two paths into an array of records. FILTER goes inside the outer
call, after the aggregate. Paths can be parameters. The encoded list
and any new text extracted from it share the 16 MiB group budget.

`json(jsonb_group_array(...))` and `json(jsonb_group_object(...))` return
compact text directly. The reader validates the completed document and
reuses its bytes. It cannot return raw JSONB or read binary JSON columns.
On empty input SQLite 3.45.1 and 3.46.1 return TEXT for the raw aggregate
and 3.53.1 returns a BLOB. All three agree on `[]` and `{}` after `json()`.

<a id="joining-tables-on-main"></a>

### Joining tables

```sql
SELECT t.TrackId, t.Name
FROM PlaylistTrack p JOIN Track t ON t.TrackId = p.TrackId
WHERE p.PlaylistId = 1 ORDER BY t.TrackId LIMIT 8;
```

Join up to four sources. On main, either or both of the first two can be named query results.
Later sources must be rowid tables.
For example, fetch a [track credit](dialect.md#track-credits) by following two keys.

```sql
SELECT t.Name AS track, a.Title AS album, r.Name AS artist
FROM Track t JOIN Album a USING(AlbumId) JOIN Artist r USING(ArtistId)
WHERE t.TrackId = 1;
```

Each ON condition can refer to the tables up to that point. Qualify names
shared with a later table. The reader matches from left to right, filling
in missing values after each outer join. WHERE sees the complete row.

With equality tests joined by AND, the reader can use one per input to
narrow the search. It prefers a [rowid lookup](#comparing-recordings).
It skips this step for the right side of a LEFT JOIN and for the entire
query if a RIGHT or FULL JOIN can introduce missing rows.

On main you can join a [Django foreign key](django.md) declared `bigint`
to an `INTEGER PRIMARY KEY`. SQLite gives both columns integer affinity.
The join still requires stored integer keys or NULL. For example, a
fractional value in a `bigint` column can cause a refusal.

For a single equality key match INTEGER with INTEGER,
BINARY text with BINARY text, or BLOB and untyped columns with each
other. If two rows on the left match three on the right, all six pairs
appear. Use `*` for all tables, `a.*` for one side, or qualify ambiguous
column names. A qualified `a.rowid`, `a.oid` or `a._rowid_` can refer to
a declared rowid alias unless a column shadows that name. Give each side
of a self join a separate alias.

On main, join on two text prefixes. [Compare](dialect.md#matching-text-prefixes)
the first two characters of each artist name and album title.

```sql
SELECT a.Name, b.Title FROM Artist a JOIN Album b
ON lower(substr(a.Name,1,2)) = lower(substr(b.Title,1,2))
ORDER BY a.ArtistId, b.AlbumId LIMIT 4;
```

Use `substr(column, start, length)` or `substring` in SELECT and GROUP BY too.
Start at 1 or later. Omit the length for the rest of the text or supply a
nonnegative length. Both take signed 32-bit integer literals or parameters.
The reader counts Unicode characters up to the first NUL. The optional
`lower` and `upper` wrappers change only ASCII letters. Use TEXT columns with stored text or NULL.
For joins the equality must be the entire ON clause. Both sides need a substring.

To find the three longest track lists, group the tracks first. Only three
rows from the subquery enter the join. The final ORDER BY sets the display order.

```sql
SELECT a.Title, q.tracks
FROM Album a JOIN (
  SELECT AlbumId, count(*) AS tracks FROM Track
  GROUP BY AlbumId ORDER BY tracks DESC, AlbumId LIMIT 3
) q USING(AlbumId)
ORDER BY q.tracks DESC, a.AlbumId;
```

Use an alias for each inline query or name up to two independent CTEs.
On main, a named result can itself join up to four rowid tables.
A single table can use its [index](indexes.md#filtering-before-a-join) to fetch matching rows.
The outer join sees only the projected columns after each side applies its own LIMIT and OFFSET.
A projected primary key can repeat and has no implicit rowid. A subquery cannot refer to the outer row
or contain another derived join input. Joining a CTE to itself still requires a two-way join.
See [how SQLAlchemy loads keywords](applications.md#loading-keywords-for-an-order).
See the [three results](dialect.md#joining-the-largest-albums) or [join a hierarchy](#who-reports-to-adams).

On main, you can also join a page to itself. Which of the first ten
Chinook albums share the artist of album 1?

```sql
WITH page AS (
  SELECT AlbumId, ArtistId, Title FROM Album ORDER BY AlbumId LIMIT 10
)
SELECT b.Title FROM page a JOIN page b ON a.ArtistId=b.ArtistId
WHERE a.AlbumId=1 ORDER BY b.AlbumId;
```

The two AC/DC records are *For Those About To Rock We Salute You* and
*Let There Be Rock*. Both aliases read the same ten rows. Filtering
`a` to album 1 leaves the other nine available to `b`. CTE self-joins
require an equality key and allow up to 65,536 input rows and 65,536
candidate pairs. Duplicate keys produce every matching pair.

For a joined CTE on main, replace `page AS (` above with
`page AS MATERIALIZED (` to buffer the page before applying outer filters.
The entire page must fit, even if the filter selects one row.
`AS NOT MATERIALIZED` lets the reader choose. Both aliases of a self-join
still share one scan. The same hints work [without a join](#reading-a-query-result).

To find the previous ID, add an integer offset to one side of an equality
between two declared rowid aliases.

```sql
SELECT t.TrackId, p.Name
FROM Track t LEFT JOIN Track p ON t.TrackId = p.TrackId + 1
ORDER BY t.TrackId LIMIT 10;
```

A gap leaves the previous name NULL. Use `+` or `-` with a signed integer
literal or parameter. If the expression would go below the smallest signed
64-bit integer, the join refuses the input before emitting rows. SQLite
can round that difference back to the smallest rowid as a REAL.

`JOIN ... USING(k, v)` requires both keys to match and returns one copy of
each in `SELECT *`. The right keys remain available by name, as in `b.k`.
`NATURAL JOIN` uses all shared names. Each step accepts up to 64 shared keys.
With no shared names a natural join behaves like a cross join. `CROSS JOIN`, a comma or a join without a condition pairs each
left row with every right row.

#### Keeping unmatched rows

A join on `a.k = b.k` skips NULL keys. Use [IS](#comparing-nullable-columns) to match them.
LEFT JOIN keeps unmatched
left rows. **On main** RIGHT JOIN keeps unmatched right rows and FULL JOIN
keeps both. Use ON with RIGHT or FULL. The OUTER keyword is optional.

```sql
SELECT a.ArtistId, a.Name
FROM Album b RIGHT JOIN Artist a ON a.ArtistId = b.ArtistId
WHERE b.AlbumId IS NULL ORDER BY a.ArtistId;
```

This finds the [71 artists](dialect.md#join-checks) without an album in Chinook.
For each artist with no match, the album columns are NULL. An artist with two
albums has two matches. WHERE discards both, leaving no row for that artist.

Use [table filters](#tables-and-filters) in ON, including inequalities,
parentheses, AND, OR and NOT. An equality required by every matching pair can
still drive the join. For example, this counts self-titled albums per artist,
including zeroes. [Try](https://rattlesql.dev/coverage.html#self-titled) moving
the title comparison to WHERE or switching to RIGHT or FULL to see which rows remain.

```sql
SELECT a.ArtistId, count(b.AlbumId)
FROM Artist a LEFT JOIN Album b
  ON a.ArtistId = b.ArtistId AND a.Name = b.Title
GROUP BY a.ArtistId ORDER BY a.ArtistId;
```

The [join](../src/join.rt) buffers each input before pairing rows. With INNER or LEFT it can
combine [rowid bounds and IN lists](measurements.md#adjacent-ids) joined by AND on an input
that cannot be padded with NULLs. It checks WHERE again on each result. A term inside
OR or NOT cannot narrow a scan on its own. A chain with RIGHT or FULL skips this optimization.
Those steps scan the full right input and track matches by position so that duplicates remain distinct.
For INNER and LEFT, an equality on a right table’s primary rowid can use
up to 64 distinct non-NULL IDs on one [shared path](indexes.md#looking-up-several-keys).
An empty key list skips the tree. Duplicates keep their positions in the result.
With more distinct IDs the reader scans from the smallest to the largest requested ID.
This can still exceed the input limit if the keys are far apart. [Offset joins](measurements.md#adjacent-ids)
use the same lookup after shifting the keys. If arithmetic on the right side could underflow,
the reader scans that side to check it.
For a left primary key with multiple right references, the outer join
sorts those references by key and merges them with the left rows.
With two non-unique keys, the reader sorts positions on the right and
looks up every run of equal keys.

Each input and intermediate result has the bounds of a buffered sort. The entire chain considers
up to 65,536 candidate pairs, including failed ON tests and NULL extensions, and copies up
to 16 MiB of text and BLOB payload, including computed substring keys. A late error can follow
earlier rows. `--stats` reports visits for each source in FROM order.
Without a usable equality the reader can test every combination of the inputs.
A rowid offset must be the only condition in its ON clause. Join index hints are unsupported.

<a id="removing-duplicates-on-main"></a>

### Removing duplicates

```sql
SELECT DISTINCT AlbumId, GenreId FROM Track ORDER BY 1, 2 LIMIT 10;
```

`DISTINCT` compares the complete projected row before ordering and pagination.
NULLs compare equal here. An integer and an equal real count as one value.
Text and BLOBs remain separate even when the bytes match. The reader keeps
the first representation it sees. Use BINARY columns and order by projected
keys. Up to 64 outputs are supported. Forced indexes are unavailable with DISTINCT.

On `main`, a table scan returning only one or two comparison flags can process
[a million inputs](measurements.md#distinct-pairs). Each flag can be 0, 1 or NULL,
so there are at most nine distinct pairs. The scan keeps the first occurrence of
each pair, discards the source values and finishes the scan before returning rows.
For repeatable pages, order by every flag. An index can change which pair appears first.

```sql
SELECT DISTINCT TrackId IN (60,65,70) AS picked, Milliseconds > 240000 AS long_song
FROM Track WHERE TrackId BETWEEN 60 AND 70
ORDER BY 2 DESC,1 LIMIT 2 OFFSET 1;
```

The four combinations are `[0,1]`, `[1,1]`, `[0,0]` and `[1,0]`. The page contains
the middle two. DISTINCT over a subquery or with a raw column in the result
still uses the sort buffer, even without ORDER BY.

<a id="grouping-and-totals-on-main"></a>

### Grouping and totals

```sql
SELECT AlbumId, count(*) AS tracks, sum(Milliseconds) AS duration
FROM Track GROUP BY AlbumId ORDER BY duration DESC, AlbumId LIMIT 10;
```

Group by up to eight columns or their one-based output positions.
See [grouping by spelling](#grouping-by-spelling) for NOCASE and RTRIM limits.
Order groups by a group key, aggregate, output name or position. The ordering key can
stay outside the result. Pagination applies to groups.
NULL keys form one group. An empty input produces no groups.

`count(column)` skips NULLs. `min` and `max` compare non-NULL values in BINARY
order. With no non-NULL input, `count` returns 0, `total` returns 0.0 and
the other numeric aggregates return NULL. Without GROUP BY an aggregate returns
one row even when the filter removes every input row.

#### Which row supplied the maximum?

```sql
SELECT AlbumId, TrackId, Name, max(Milliseconds) AS ms
FROM Track GROUP BY AlbumId ORDER BY AlbumId;
```

**On main** a plain column outside the GROUP BY list can come from the
row that supplies a single MIN or MAX. Here each title and track ID belongs
to a [longest track](dialect.md#longest-tracks) on that album. For a reliable
tie-breaker use [row_number](#numbering-tracks-within-an-album) with a second
ordering key. SQLite can choose a different row when the scan order changes.

RattleSQL keeps the first winner on a tie, the last qualifying row when
every candidate is NULL and the first input row when FILTER skips them all.
Without MIN or MAX it takes the first row it scans in each group. With no
input rows a scalar aggregate gives NULL for every bare column.

Use plain projected columns. Multiple distinct MIN or MAX calls, computed
bare expressions and windows over bare columns are unsupported. A hidden
sort column or a column tested by a grouped CASE must still be a group key.

#### Labels for groups

```sql
SELECT Country || ' · ' || count(*) AS label
FROM Customer GROUP BY Country
HAVING label LIKE 'U%'
ORDER BY count(*) DESC, Country;
```

**On main** use `||` to combine one plain grouping column and one aggregate in either order.
The optional separator can be a text literal, a text parameter or NULL. A NULL operand makes
the label NULL. Use the expression directly in ORDER BY or with LIKE, GLOB, NOT LIKE or
NOT GLOB in HAVING. For a filtered aggregate, select the label and refer to its alias.

Labels accept text and integers. For [consistent decimal spelling](dialect.md#group-labels),
REAL values must be zero or have magnitude from 0.001 up to but excluding 10¹², with at most
12 significant digits. BLOB values are unsupported. Labels share the aggregate text limit.

#### Counting comparisons

How many tracks are new since track 10? [Try](https://rattlesql.dev/coverage.html#new-tracks)
changing the cutoff or setting it to NULL.

```sql
SELECT AlbumId, count(TrackId > 10) AS known, sum(TrackId > 10) AS added
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId ORDER BY AlbumId;
```

Album 1 has ten tracks. COUNT returns 10 because every comparison has an answer.
SUM returns 4 because only four comparisons are true. Album 2 has one track,
already imported. Its results are 1 and 0. With a NULL cutoff, both albums
have zero known comparisons and a NULL sum.

What fraction of the album is left? For album 1, `avg(TrackId > 10)` gives
0.4 and `total(TrackId > 10)` gives 4.0. AVG divides by the number of known
answers. With a NULL cutoff, AVG returns NULL and TOTAL returns 0.0.

Adding DISTINCT changes the question. Album 1 has both answers, 0 and 1.
`count(DISTINCT TrackId > 10)` returns 2 and `avg(DISTINCT TrackId > 10)`
returns 0.5. The same is true whether one track or nine tracks remain.
A NULL cutoff gives zero distinct answers and a NULL average.

On main, SUM, COUNT, AVG and TOTAL accept a single column comparison,
IS, BETWEEN, IN list, LIKE or GLOB. The same [type limits](#tables-and-filters)
apply with or without GROUP BY. Each call can have its own FILTER.
If no inputs survive, SUM and AVG return NULL, COUNT returns 0 and TOTAL
returns 0.0. DISTINCT applies after FILTER. A compound condition inside
the call or DISTINCT with OVER is unsupported. The [album index](indexes.md#which-albums-have-no-new-tracks)
covers both sides of a comparison between AlbumId and TrackId.
The same pass can [count albums and measure the share left](indexes.md#one-track-left).

#### Filtering aggregate inputs

**On main** each aggregate can have its own FILTER. This keeps every
album, even when all its songs are short.

```sql
SELECT AlbumId, count(*) AS tracks,
       count(*) FILTER (WHERE Milliseconds >= 240000) AS long_tracks,
       sum(Milliseconds) FILTER (WHERE Milliseconds >= 240000) AS long_ms
FROM Track GROUP BY AlbumId ORDER BY AlbumId;
```

COUNT, SUM, AVG, TOTAL, MIN, MAX, GROUP_CONCAT, STRING_AGG and both JSON
aggregates accept FILTER. A false or NULL predicate skips the row for that
call before DISTINCT or sorting. Use an alias or position in ORDER BY.

```sql
SELECT count(*) AS tracks,
       group_concat(Name, ' / ' ORDER BY Milliseconds DESC, TrackId)
         FILTER (WHERE Milliseconds >= 240000) AS long_tracks
FROM Track WHERE AlbumId = 1;
```

With no qualifying songs the count still covers the whole album. The list
is NULL. JSON_GROUP_ARRAY and JSON_GROUP_OBJECT would return `[]` and `{}`.
List aggregates don't accept REAL values or OVER.

On main, use a numeric result alias in HAVING or write the
[filtered aggregate](indexes.md#which-album-should-finish-next) directly.
With a LEFT JOIN, FILTER sees the [completed rows](dialect.md#counting-long-songs),
including NULLs for missing tracks. FILTER also works on WITHOUT ROWID tables.
[Windows](#comparing-albums) can read the surviving groups. Repeated filtered
MIN or MAX on the same grouped column is unsupported.

On main, CASE can decide whether to show the finished aggregate. [Try](https://rattlesql.dev/coverage.html#picks)
changing the track length. An album with fewer than ten songs gets NULL at any cutoff.

```sql
SELECT AlbumId, count(*) AS songs,
  CASE WHEN count(*) >= 10 THEN
    json_group_array(TrackId ORDER BY TrackId)
      FILTER (WHERE Milliseconds >= 360000)
  END AS picks
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId ORDER BY AlbumId;
```

Use one WHEN to compare a numeric GROUP BY column, COUNT, SUM, AVG or TOTAL
with a number. THEN takes an aggregate. ELSE takes a literal or parameter
and defaults to NULL. Every group computes the aggregate, so CASE cannot
prevent an overflow. Use FILTER to exclude rows before summing. Order a
CASE result by alias or position. HAVING on that alias is unsupported.

```sql
SELECT CustomerId, sum(Total) AS sales FROM Invoice
GROUP BY CustomerId HAVING sales > 40 ORDER BY sales DESC, CustomerId LIMIT 5;
```

#### Numbers stored as text

On main, `sum`, `avg` and `total` accept text and BLOBs alongside
integers and finite REALs. They skip NULL. [Try](https://rattlesql.dev/coverage.html#totals)
summing the titles of nine songs.

| Input | Contribution to SUM | Type |
|---|---:|---|
| `' 42 '` | 42 | INTEGER |
| `'42 km'` | 42.0 | REAL |
| `'4.2e1'` | 42.0 | REAL |
| `x'3432'` | 42.0 | REAL |
| `'unknown'` | 0.0 | REAL |

A complete signed decimal integer in text stays exact within 64 bits.
Other values use the leading decimal number, or zero if there is none.
A BLOB always takes the REAL path. FILTER and DISTINCT see the original
cells, so `'1'` and `'01'` can both contribute to `sum(DISTINCT v)`.

SQLite versions disagree on some conversions. The reader rejects an integer
followed by a zero byte in text. For fractions and exponents it accepts up
to 15 significant digits and a decimal exponent from −22 to 22 after
subtracting the number of fractional digits. Out-of-range integer strings
must fit 19 digits and round the same with the last digit set to zero.

The first REAL switches the running total to compensated floating-point
addition. Results can depend on input order. Non-finite sums fail the query.
DECIMAL does not give exact decimal arithmetic.

Until the first REAL, `sum` requires a signed 64-bit running sum and returns
an integer if every input was an integer. For `avg` and `total`, each integer
and partial sum before that switch must be between −2⁵³ and 2⁵³ inclusive.
Their non-NULL results are always REAL.

#### Distinct values and track lists

`count(DISTINCT GenreId)` counts unique non-NULL genres. Each aggregate
can remove duplicates independently within its group. The same comparison
rules apply as for SELECT DISTINCT. On main, a single summary can also
[count adjacent keys](indexes.md#counting-distinct-albums) in an ordered index.
On one rowid table, `count(DISTINCT rowid)` counts each qualifying row once.
This also works for an INTEGER PRIMARY KEY alias. A join can repeat an ID,
so its count still checks for duplicates.

```sql
SELECT AlbumId, group_concat(Name, ' • ' ORDER BY TrackId) AS tracks
FROM Track GROUP BY AlbumId ORDER BY AlbumId LIMIT 3;
```

`group_concat` joins text and integer values, skipping NULLs and keeping
empty strings. The inner ORDER BY sets the track order within each album.
The outer ORDER BY sorts the albums. Use up to eight BINARY source columns
inside each aggregate. Include a unique tie breaker when order matters.

The default separator is a comma. Use a quoted string, a column or NULL
for no separator. With a column, each value after the first supplies the
separator that comes before it. Literal strings can be joined with `||`.
`string_agg` requires a separator. REAL and BLOB values are unsupported.

`group_concat(DISTINCT Name ORDER BY TrackId)` keeps the first occurrence
of each name and orders those rows by TrackId. DISTINCT requires the
default separator. A constant string in GROUP BY puts all input rows
in one group. On empty input that query returns no rows.

Use one of `+`, `-`, `*`, `/`, `%`, `&`, `|`, `<<` or `>>` between two numeric aggregates.
For example, `max(Milliseconds) - min(Milliseconds)` gives the range
of track lengths. Either aggregate can have a leading plus or minus.
On `main`, each side can also have a [separate FILTER](dialect.md#subtracting-filtered-counts).
Use `count(*) - count(*) FILTER (WHERE Milliseconds >= 240000)`
to count the songs outside the cutoff, including any missing durations.
Negating −2⁶³ produces a REAL. Text and BLOB extrema are unsupported
in arithmetic, including unary signs.
In the SELECT list, either operand can instead be a number, NULL or
an integer parameter. For example, bind a capacity and playlist ID to
find how many more songs will fit.

```sql
SELECT ? - count(*) AS places FROM PlaylistTrack WHERE PlaylistId = ?;
```

Division of
integers truncates toward zero. Division or remainder by zero returns NULL.
#### Aggregate comparisons

On main, compare two numeric aggregates in the SELECT list, including over
a join, a subquery or a JSON table. A comparison returns 1 or 0. A comparison
with NULL returns NULL. Order by an alias or position to sort by the computed value.

```sql
SELECT count(*) AS tracks, count(Composer) = count(*) AS complete,
       count(*) - count(Composer) AS missing
FROM (SELECT Composer FROM Track ORDER BY TrackId LIMIT 100);
```

Chinook returns `[100,0,14]`. Fourteen tracks in that batch have no composer.
The CLI and both SDKs check the result on three data page visits. The inner
LIMIT defines the batch before the outer query counts it.

```sql
SELECT GenreId, count(*) - count(Composer) AS missing
FROM Track GROUP BY GenreId
ORDER BY missing DESC, GenreId LIMIT 4;
```

A lone `count(*)`, `count()` or `count(1)` can use the count shortcut
even with a numeric operand, as in `count(*) - 1`. On `main`, a single summary
using COUNT, SUM, AVG or TOTAL can exceed 65,536 input rows. With DISTINCT,
[comparison arguments](#counting-comparisons) can stream, as can a
[count of indexed values or rowids](indexes.md#counting-distinct-albums)
and [distinct counts without an index](#counting-unique-values).
On a rowid table the summary can include [MIN and MAX of the rowid](indexes.md#resuming-an-import)
or its INTEGER PRIMARY KEY alias. Each FILTER can leave its own result NULL.
On a [forced index range](indexes.md#a-million-entries-two-winning-rows),
use numeric bounds or a BINARY TEXT key with a text upper bound
(`<`, `<=`, paired comparisons or `BETWEEN`).
COUNT, MIN and MAX of the indexed key can stream together. Each FILTER can
test the indexed key and rowid independently.
[Measurements](measurements.md#a-million-rows-one-summary) cover a table and a subquery.
Counts, sums, averages, totals and rowid bounds can also
[stream by one or two comparisons](measurements.md#two-comparisons),
including separate FILTER clauses. Only the observed groups appear. A NULL group
is possible, and a filter that rejects every row leaves the group in the result.
For a single indexed key, [grouped counts](indexes.md#counting-tracks-per-album)
can read the index in order and keep the current key, count and two rowids.
COUNT, MIN and MAX of the rowid or its INTEGER PRIMARY KEY alias can use this path.
With `GROUP BY k`, `count(DISTINCT k)` returns 1 for a non-NULL group with at least one
qualifying row and 0 otherwise. Each FILTER makes that decision independently.
An aggregate [FILTER](indexes.md#which-albums-have-no-new-tracks) can test the same
key and rowid. If no rows pass, the group keeps a zero count and NULL extrema.
Use [BETWEEN or IN](indexes.md#counting-a-range-of-albums) on the same key to limit the scan.
Add a rowid range with AND to drop rows before grouping. An entire group can disappear
before HAVING or OFFSET. [Try](https://rattlesql.dev/coverage.html#new-tracks) both forms on Chinook.
Windows and SELECT DISTINCT need all qualifying groups. Otherwise, in index order,
only the [requested page](measurements.md#a-million-groups) has to fit the sort
buffer. For other orders, a LIMIT plus OFFSET of at most 65,536 bounds the
number of retained candidates.

On `main`, grouping by one or two unindexed columns with `count(*)` or
`count(column)` keeps one row per distinct combination of typed values.
Either or both keys can hold [text or BLOBs](measurements.md#ten-labels) with BINARY collation.
Text `'a'` and BLOB `X'61'` remain separate. So do `('a','bc')` and `('ab','c')`.
[Repeated REAL values](measurements.md#numeric-ties) share a counter. Integer 1 and REAL 1.0
use two counters until sorting combines them into one group with the first value’s type.
The [million-row example](measurements.md#eight-buckets-without-an-index)
uses eight rows for one key and 32 for two keys out of 65,536 available. HAVING and LIMIT apply after counting.
Each counted column skips its own NULLs. Empty strings and empty BLOBs
count as values. Up to 16 filtered counts can stream together, including
those used only in HAVING or ORDER BY. A group with no matches returns
zero for that count. With `GROUP BY a,b`, both `count(DISTINCT a)` and
`count(DISTINCT b)` also stream for BINARY, NOCASE and RTRIM keys.
A later row can qualify even when the first row fails the filter.
One or two grouping columns can also share a distinct count on one
other column, as in [tracks by region](measurements.md#tracks-by-region).
Wider filter lists or distinct counts on two different columns outside
GROUP BY require the original rows.

Other grouped queries use the sort limits above for input and output separately,
with up to 64 explicit outputs. Extra ordering and filter fields count toward
the buffer limits.

On main, [filtered aggregates](indexes.md#which-album-should-finish-next) can
appear directly in HAVING and grouped ORDER BY. Each FILTER sees the source
columns and applies only to its aggregate. Use count, sum, total, avg or rowid
min and max. For repeated filtered minima or maxima of the same grouped column,
select the result once and refer to its alias.

**A tie can change the type of a key.** Suppose an untyped column `k`
holds integer 1 at rowid 1 and real 1.0 at rowid 2. Both rows belong to
the same group. In this query the minimum supplies the key, so SQLite
and RattleSQL both return the integer. Swap min and max to get the real.

```sql
SELECT k FROM t GROUP BY k HAVING min(rowid) > 0 ORDER BY max(rowid);
```

Join up to eight HAVING conditions with AND. On main you can also use [OR](#combining-having-conditions).
Compare a count, sum, total, average, rowid minimum or maximum, or a numeric aggregate alias with
an integer, a finite REAL literal or an integer parameter. On main, `BETWEEN` and
`NOT BETWEEN` accept the same bounds. `IN` and `NOT IN` take up to 64 such values,
including NULLs. An empty list never matches, so even NULL passes `NOT IN ()`.
[Try](https://rattlesql.dev/coverage.html#album-sizes) a list with a missing value.
Subqueries in these lists are unsupported. A direct comparison to NULL gives an
unknown result and drops the group. On main, use [`IS ?`](indexes.md#matching-a-missing-track-id)
to match a missing value when the parameter is NULL. `IS NOT`, `IS DISTINCT FROM`
and `IS NOT DISTINCT FROM` also accept numeric values and NULL. On main, see
[Boolean tests](#testing-an-aggregate-for-zero) for TRUE and FALSE.
The short forms `ISNULL`, `NOTNULL` and `NOT NULL` also work.
The aggregate can include one arithmetic operation, as in
`HAVING sum(Milliseconds)/60000 >= 90`. HAVING runs before ordering and
pagination.

```sql
SELECT AlbumId, count(*) AS tracks, round(avg(Milliseconds)) AS mean_ms
FROM Track GROUP BY AlbumId
HAVING tracks >= 10 AND avg(Milliseconds) > 300000
ORDER BY avg(Milliseconds) DESC, AlbumId LIMIT 3;
```

This sorts by the original average and displays whole milliseconds.
A grouped query can also sort by a function of an aggregate without
displaying the result. For example, rank albums by the length of their
track list and show only the album ID and track count.

```sql
SELECT AlbumId, count(*) AS tracks
FROM Track GROUP BY AlbumId
ORDER BY length(group_concat(Name, ', ')) DESC, AlbumId LIMIT 3;
```

A numeric aggregate sort key accepts a sign or a left integer factor such
as `? * sum(Milliseconds)`. A negative factor preserves NULL, so ascending
order still puts groups with NULL first. Hidden sort keys share the group
buffer limit. With DISTINCT, order by a projected alias or position instead.

With a single numeric or BINARY equality on a rowid table,
`INDEXED BY` can force a [grouped lookup](indexes.md#aggregating-one-key).
Use `NOT INDEXED` to compare the table scan.

```sql
SELECT ArtistId, count(*) AS albums FROM Album
GROUP BY ArtistId HAVING count(*) >= 10 ORDER BY albums DESC, ArtistId;
```

#### Counting unique values

On `main`, a count-only query without GROUP BY can count several distinct
columns in one scan. [One million plays](measurements.md#unique-artists)
fit without an index.

```sql
SELECT count(*), count(DISTINCT artist), count(DISTINCT region),
       count(DISTINCT artist) FILTER (WHERE rowid <= 2)
FROM events;
```

A row takes a slot only if it adds a new non-NULL value to at least one
qualifying count. Filters on the same column share the value but record
matches independently. Different spellings and integer and REAL versions
of a number can take separate slots before the final comparison.

The scan shares the existing 65,536-row, field and 16 MiB payload limits
across columns. It supports up to 64 internal outputs, including hidden
counts used by HAVING or ORDER BY. Wider plans and mixtures with other
aggregates can still require the full input buffer.

#### Grouping by spelling

On `main`, each plain GROUP BY column inherits its declared collation.
Override it with BINARY, NOCASE or RTRIM. NOCASE folds ASCII letters.
RTRIM ignores trailing spaces but keeps tabs. Neither changes BLOBs.

On a BINARY column, this query groups `Echo` with `ECHO` and counts two
distinct spellings. The ORDER BY term only changes result order.

```sql
SELECT artist, count(*), count(DISTINCT artist) FROM plays
GROUP BY artist COLLATE NOCASE ORDER BY artist COLLATE BINARY;
```

Declare `artist TEXT COLLATE NOCASE` and the same query counts one artist.
`count(DISTINCT artist)` uses the column declaration after applying FILTER.
[Compare both queries](measurements.md#grouping-by-spelling) on a million plays.

Grouped counts keep one slot per exact spelling before sorting combines
equivalent keys. For [tracks per artist](measurements.md#tracks-per-artist),
each exact artist and track pair takes one slot. When every distinct
track count has a filter, only tracks that pass at least one filter
need their own slot. An artist with no matches still appears with zero
distinct tracks. NULL tracks stay separate so `count(track)` skips them.
The 65,536-row and 16 MiB limits still apply.
[Compare a million different tracks](measurements.md#six-matches-in-a-million).

Explicit grouping overrides, non-BINARY grouping and non-BINARY distinct
counts require one rowid table without windows. Use `FROM plays NOT INDEXED`
if the table has indexes. Joins and derived inputs are unsupported here.
Other DISTINCT aggregates and MIN or MAX still require BINARY arguments.

#### Comparing two aggregates

Which albums have tracks without a composer? On main, run this on [Chinook](corpus.md).

```sql
SELECT AlbumId, count(*) AS tracks, count(Composer) AS credits
FROM Track WHERE AlbumId BETWEEN 36 AND 43
GROUP BY AlbumId HAVING tracks > credits ORDER BY AlbumId;
```

*Heart of the Night* (38) has credits on 0 of 12 tracks. *Meus Momentos* (41)
has 6 of 14. Add `AND credits > 0` to find just the partial album.
[Try](https://rattlesql.dev/coverage.html#album-credits) the filters.

Either side can use a numeric aggregate or its alias, with one arithmetic
operation per side. Ordinary comparisons drop a group when either side is NULL.
`IS` and `IS NOT DISTINCT FROM` match two NULLs. `IS NOT` and `IS DISTINCT FROM`
do the reverse. Ungrouped columns and window results are unsupported here.
The comparison runs before windows, ordering and pagination.

Each side can filter its own inputs. Which albums have more than half
their tracks imported after processing the first ten track IDs?

```sql
SELECT AlbumId FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId
HAVING count(*) FILTER (WHERE TrackId <= 10) > count(*) FILTER (WHERE TrackId > 10)
ORDER BY AlbumId;
```

Albums 1, 2 and 3 qualify. The album index contains both IDs, so the checked
CLI reads 76 entries on two pages. The credits query needs the Composer
column and reads 3,503 records on 58 table pages. `make catalogue` checks
both paths against SQLite 3.53.1, excluding schema visits.

#### Filtering by a group key

Which of the first eight albums have at least 12 tracks and an ID of 5 or higher?

```sql
SELECT AlbumId, count(*) AS tracks FROM Track
WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId HAVING AlbumId >= 5 AND tracks >= 12
ORDER BY AlbumId;
```

On main this returns albums 5 through 8 with 15, 13, 12 and 14 tracks.
The album index supplies all 76 entries in two page visits. Omit
`AlbumId,` from SELECT and the same four counts come back in order.
You can also compare a key to a count, as in `HAVING tracks < AlbumId`.
Only album 2 qualifies with one track.

Use a column declared INTEGER with BINARY collation in GROUP BY. Its
alias works too. A NULL key passes `IS NULL` and fails to satisfy `= NULL`.
Text and BLOB values in an INTEGER column cause an error when tested.
Rowid keys and arbitrary ungrouped columns are unsupported.

#### Grouping invoices by state

Of 412 Chinook invoices, 21 list California. Why does this query on main
account for only 189 of the remaining 391?

```sql
SELECT BillingState AS state, count(*) AS orders
FROM Invoice
GROUP BY state
HAVING state <> 'CA'
ORDER BY state;
```

The 202 invoices without a state form one group. Comparing NULL to
`'CA'` with `<>` gives an unknown result. HAVING keeps only true results.
[Try](https://rattlesql.dev/coverage.html#billing-states) each filter and
compare the sum of the order counts.

| HAVING | Groups | Invoices |
| --- | ---: | ---: |
| `state <> 'CA'` | 24 | 189 |
| `state IS NOT 'CA'` | 25 | 391 |
| `state IS NULL` | 1 | 202 |
| `state NOT IN ('CA', NULL)` | 0 | 0 |

You can omit the grouping key from SELECT or combine it with a count.
Group by BillingCountry and use `HAVING BillingCountry IN ('Brazil','USA') AND orders >= 50`.
Only USA qualifies with 91 orders. Brazil has 35. Each query reads 412 invoices in ten page visits.

Use a declared text column with BINARY collation. Equality, IS, IN, LIKE and GLOB
accept text or NULL. Two such keys can also be ordered against each other.
For ordered comparisons against constants, see [country ranges](#country-ranges).
Arithmetic, NOCASE and RTRIM are unsupported here.
A BLOB parameter fails at binding. A BLOB in a tested text key fails when read.
See [a million text codes](measurements.md#a-million-text-codes) for an indexed example.

#### Country ranges

Which countries from Brazil through France have at least 35 orders?

```sql
SELECT BillingCountry AS country, count(*) AS orders
FROM Invoice
GROUP BY country
HAVING country BETWEEN 'Brazil' AND 'France' AND orders >= 35
ORDER BY country;
```

On main, seven countries fall in the range. Three pass the count test.
Brazil and France each have 35 orders. Canada has 56.
Moving the range to WHERE gives the same counts for those countries.

To check both sides of the boundary in one pass, bind the same two
values twice. The [Chinook comparison](dialect.md#three-engines) checks
the totals against the individual country counts.

```sql
SELECT count(*) FILTER (WHERE BillingCountry BETWEEN ? AND ?) AS inside,
       count(*) FILTER (WHERE BillingCountry NOT BETWEEN ? AND ?) AS outside
FROM Invoice;
```

| Bounds | Inside | Outside | Unknown |
| --- | ---: | ---: | ---: |
| Brazil through France | 161 | 251 | 0 |
| NULL through France | 0 | 223 | 189 |

With a missing lower bound, only countries after France are definitely outside.
Neither count includes the other 189 orders.

Use `<`, `<=`, `>`, `>=`, `BETWEEN` or `NOT BETWEEN` on declared BINARY text in
WHERE, FILTER or HAVING. Bounds can be text or NULL, either literal or bound.
The comparison uses every UTF-8 byte, including embedded zeroes.
A WHERE filter can [seek a covering index](indexes.md#seeking-a-range-of-titles)
with `<`, `<=` or `BETWEEN` and text bounds. Pair a lower and upper bound on
the same column with AND to include or exclude each end independently.
For example, `Name >= 'The ' AND Name < 'The!'` selects titles beginning with
the exact bytes `The` followed by a space. A covering index can also
[exclude an ID](indexes.md#skipping-a-result-before-offset) before pagination.
A stored BLOB sorts above the upper endpoint and falls outside those filters.
Other ordered text comparisons require stored text or NULL.

#### Counting matches, misses and unknowns

[Try](https://rattlesql.dev/coverage.html#country-ranges) removing one end
of the range. Put the comparison in SELECT to see the invoices that
neither FILTER counted.

```sql
SELECT BillingCountry BETWEEN ? AND ? AS inside, count(*) AS orders
FROM Invoice
GROUP BY 1 ORDER BY 1;
```

Bind `'Brazil'` and `'France'` to get two groups, 251 outside (0) and 161 inside (1).
Bind NULL and `'France'` and the rows change to **(NULL, 189)** and **(0, 223)**.
Reverse the original bounds and every invoice is outside. Two NULL bounds
instead put all 412 in the unknown group.

A missing value in the column also makes the comparison unknown.
Group by `BillingState BETWEEN 'CA' AND 'CA'` to see 21 matches,
189 misses and 202 missing states. `NOT BETWEEN` exchanges matches and
misses while the 202 stay together.

On main, try `sum(BillingState >= 'CA')` to count matches and
`count(BillingState >= 'CA')` to count all 210 known states.
The same comparisons work in DISTINCT, GROUP BY and ORDER BY.
See [a million codes](measurements.md#grouping-by-two-text-comparisons) for the scan costs.

#### Testing an aggregate for zero

[Try](https://rattlesql.dev/coverage.html#credits-true) changing `IS TRUE` to `= TRUE`
in this query on main. The result drops from seven albums to zero.

```sql
SELECT AlbumId, count(Composer) AS credits
FROM Track WHERE AlbumId BETWEEN 36 AND 43
GROUP BY AlbumId HAVING credits IS TRUE ORDER BY AlbumId;
```

`HAVING credits` and `HAVING credits IS TRUE` keep any nonzero count.
`credits = TRUE` means exactly one, as does `credits IS ?` with the integer 1.
The smallest nonzero count here is six. If a column or alias is named TRUE
or FALSE, RattleSQL declines Boolean literals in HAVING.

Zero and NULL behave differently under NOT. After importing the first ten
tracks, albums 2 and 3 have no tracks left. For those albums a filtered
count is zero and the smallest remaining ID is NULL.

```sql
SELECT AlbumId FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId
HAVING min(TrackId) FILTER (WHERE TrackId > 10) IS NOT TRUE
ORDER BY AlbumId;
```

This returns albums 2 and 3, as does `NOT count(*) FILTER (WHERE TrackId > 10)`.
Use `NOT min(TrackId) FILTER (WHERE TrackId > 10)` and the result is empty.
NOT leaves a missing value unknown. `IS NOT TRUE` accepts both zero and NULL.

#### Combining HAVING conditions

Which albums have credits on **every track or none**? Replace the previous
credits query’s HAVING clause with `HAVING tracks = credits OR credits = 0`.
Seven of the eight albums qualify. Only *Meus Momentos* has partial credits.

On main, AND binds more tightly than OR. For example, pick albums with a
recently imported track, or a track coming up soon on a large album.

```sql
SELECT AlbumId FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId
HAVING max(TrackId) FILTER (WHERE TrackId <= 10) >= 5
    OR min(TrackId) FILTER (WHERE TrackId > 10) BETWEEN 11 AND 40
       AND count(*) >= 10
ORDER BY AlbumId;
```

The ten-track minimum applies only to the second choice. Album 3 qualifies
with just three tracks because it contains track 5. Albums 5 and 6 have no
tracks in the first ten, so their filtered maximum is NULL. The second
choice still admits them. Album 1 satisfies both and appears once.

Put parentheses around the two alternatives to apply the minimum to both.
Albums 1, 5 and 6 remain. Album 3 drops out.

#### Parentheses and NOT in HAVING

Why does *Heart of the Night* pass a 14-track minimum with just 12 tracks?
[Try](https://rattlesql.dev/coverage.html#credit-rule) the two rules on
albums 36–43 using the [credits query](#comparing-two-aggregates).

| HAVING condition | Album IDs |
|---|---|
| `credits = 0 OR credits = tracks AND tracks >= 14` | 36, 37, **38**, 39, 42 |
| `(credits = 0 OR credits = tracks) AND tracks >= 14` | 36, 37, 39, 42 |
| `NOT ((credits = 0 OR credits = tracks) AND tracks >= 14)` | **38**, 40, 41, 43 |

Album 38 has no composer credits. The first rule admits it regardless of
length. In the second, every album needs 14 tracks. NOT reverses the result
for those eight albums because both counts are always known.

A missing value changes that reasoning. `NOT (min(TrackId) FILTER
(WHERE TrackId > 10) <= 40 OR count(*) < 1)` keeps albums 7 and 8 from the
first eight albums. Albums 2 and 3 have no tracks after ID 10. Their minimum
is NULL, so even the negated test cannot admit them.

On main, HAVING allows eight conditions in total, 16 nested groups and
16 consecutive NOT operators. Each BETWEEN counts once. All aggregates
finish before these tests, so an overflowing sum still fails the query
even when the first choice would keep the group.

**An empty list can change the type of a result.** Suppose the same group
has integer 1 at ID 1 and real 1.0 at ID 2.

```sql
SELECT k, count(*) FROM t GROUP BY k
HAVING min(id) FILTER (WHERE id > 1) NOT IN ();
```

SQLite 3.46.1 simplifies the test to true and returns integer 1.
SQLite 3.53.1 and RattleSQL evaluate the minimum. ID 2 supplies the key,
so the result is real 1.0. The [regression](../tests/test_group.py) also checks
an overflowing sum in place of the minimum. It fails on 3.53.1 and RattleSQL
and succeeds on 3.46.1.

### Tables and filters

The [schema parser](../src/schema.rt) recognizes a subset of rowid tables.
It handles common sized types, REAL affinity, inline and table primary keys,
simple UNIQUE, NOT NULL, COLLATE and foreign key declarations. Only exact
INTEGER primary keys alias the rowid. Inline `INTEGER PRIMARY KEY DESC`
is an exception. Composite primary keys use separate fields.

Compare rowids and INTEGER, REAL, NUMERIC, DECIMAL or untyped columns with
integers and finite REAL literals. Use `=`, `==`, `!=`, `<>`, `<`, `<=`, `>`, `>=`
or `BETWEEN a AND b`. For example, `Total BETWEEN .99 AND 1.98` tests the
stored number. Exponents work too. Numeric parameters still require integers.

On main a column with NUMERIC affinity and BINARY collation can also
compare with text that stays text, such as `pub_date > '2005-07-27'`
on a DATETIME column. A scan compares stored numbers below text and
BLOBs above it. A numeric prefix is fine. Complete numeric strings
and strings containing a zero byte are refused on this path.

Use the integer `-9223372036854775808` to find the smallest possible rowid.
With a trailing `.0`, SQLite can give different answers for an equality lookup
and a scan. RattleSQL rejects that REAL value in rowid equality and IN lists.

Use `IS NULL` or `IS NOT NULL` on any recognized column. An ordinary comparison
with NULL never selects a row. The [covering index path](indexes.md) can also
order by that column with an optional rowid tie breaker. Use `INDEXED BY`
to require a particular eligible index. For a single integer, text or BLOB equality the
reader can fetch other columns by rowid. Use `X'00FF'` to match a two-byte
BLOB. Odd digit counts and non-hexadecimal digits are errors. On main a [missing key](indexes.md#missing-keys) can also locate table rows.
For a lookup, `--stats` reports
the index first and the table second, even on a miss.
A table scan decodes the predicate field even when it is omitted from the
output. Use `NOT INDEXED` after the table name to request a table scan for
these predicates. SQLite can store REAL, NULL, TEXT and BLOB values in an
ordinary INTEGER column. A bounded integer range includes fractional numbers
between its endpoints and excludes nonnumeric storage classes. An open lower
bound such as `k > 10` also matches stored TEXT and BLOB because they sort after numbers.

A table filter can compare two columns using the same eight operators or [IS](#comparing-nullable-columns).
Both must use BINARY collation. Compare INTEGER, rowid and REAL with each other,
text with text, or BLOB and untyped columns with each other. A comparison
between columns cannot drive an index seek. Qualify ambiguous names in joins.

This query lists [self-titled albums](dialect.md#comparing-columns).

```sql
SELECT a.Name, b.AlbumId
FROM Artist a JOIN Album b ON a.ArtistId = b.ArtistId
WHERE a.Name = b.Title
ORDER BY b.AlbumId LIMIT 5;
```

Use single quotes for text `=`, `!=` or `<>` on TEXT, BLOB or untyped columns with BINARY
collation. Double an embedded apostrophe, as in `WHERE Name = 'Guns N'' Roses'`.
A question mark inside a string is ordinary text.
On main, declared BINARY text columns also support [ordered comparisons and ranges](#country-ranges).

`IN` and `NOT IN` accept a list of up to 64 constants or parameters. Use numbers
with numeric columns or rowids, text or BLOBs with the BINARY columns above,
and either with untyped columns. A match wins even if the list contains NULL.
With no match, a NULL in the list makes both tests unknown. An empty list
makes IN false and NOT IN true, even for a NULL left operand.

On main, a table filter on a numeric column, rowid, BINARY text, BLOB or untyped
column accepts up to 500 items when every item is a parameter.
[Optuna](applications.md#can-optuna-find-the-best-trial-on-a-backup) loads trial
parameters in batches of 500 when listing tied winners through SQLAlchemy.
The [Wagtail tests](../tests/test_join.py) include two queries with 164 placeholders.
Mixed lists, projected expressions and grouped text comparisons keep the 64-item limit.

A single positive IN list can [seek each key](indexes.md#looking-up-several-keys)
on the rowid or a compatible index. For a secondary index, order by
the indexed field with an optional rowid tie breaker in the same direction.
Use integer, text or BLOB keys. REAL operands and NOT IN require a scan.

A subquery can supply the set instead.

```sql
SELECT name FROM people
WHERE id IN (SELECT owner_id FROM issues WHERE state = 'open')
ORDER BY name;
```

Use IN or NOT IN as the whole outer WHERE. Both tables must have rowids.
Select one column, with an optional filter on the inner table. Use two integer keys
(rowids or INTEGER columns) or [matching text or BLOB keys](#matching-text-with-a-subquery).
The reader scans that input once, keeping up to 65,536 qualifying rows before
deduplication. It tracks NULL separately.
`--stats` lists the inner scan before the outer one.

An integer subquery can read a complete single-column BINARY index in either
direction. The inner query can omit WHERE or test that key with IS NULL or
IS NOT NULL. The latter excludes NULLs before the row limit applies.
Use `INDEXED BY` or `NOT INDEXED` after the inner table or its
alias to compare plans. A count on the outer rowid can use a second index.
See [the job queue](dialect.md#priorities-without-jobs) for page counts.

**Known difference with SQLite.** Suppose the inner column contains NULL, 2 and 2.
For an outer key of 1, `NOT IN` is unknown and the row drops out. RattleSQL
keeps that result with either index direction. In the [reproduction](../tests/test_join.py),
SQLite 3.46.1 and 3.53.1 drop the row without an index or with an ascending
index, but return it with a descending index. Run
`PYTHONPATH=tests python3 -m unittest test_join.JoinTests.test_not_in_null_index_direction`
after `make build` to check your SQLite version.

For integer keys, one equality to a qualified outer key can restrict that set for each row.
On Chinook, this counts tracks whose album has a recording of at least
ten minutes in the same genre.

```sql
SELECT count(*) AS tracks FROM Track t
WHERE t.GenreId IN (
  SELECT s.GenreId FROM Track s
  WHERE s.AlbumId=t.AlbumId AND s.Milliseconds>=600000
);
```

The reader sorts (album, genre) pairs once. A NULL genre affects NOT IN
only within its own album. An outer NULL album matches no inner row,
so NOT IN succeeds even for a NULL genre. The [row limit](measurements.md#correlated-subqueries)
applies to the inner input after its own filters and before splitting it into groups.

#### Binding NULL

On main, use the same query for a known composer and a missing credit.
The first command finds “Desafinado” and three more tracks. The second returns no rows.

```sh
sql='SELECT TrackId, Name, Composer FROM Track WHERE Composer IS ? ORDER BY TrackId LIMIT 4'
rattlesql snapshot.db "$sql" null
rattlesql snapshot.db "$sql" text:
```

In Chinook, 977 tracks have a NULL composer, 2,526 have a name and none has an empty string.
`Composer = ?` with a NULL parameter would miss all 977. Bind `None` in Python and `null` in Node.js.

For an issue tracker, pass NULL to list unassigned issues and a number to list one person's work.
[All three clients](../tools/workloads.py) fetch the 14 unassigned issues in pages of five, five and four.

```sql
SELECT i.id, i.title, p.name
FROM issues i LEFT JOIN people p
  ON p.id = i.owner_id
WHERE i.owner_id IS ?
ORDER BY i.id LIMIT ? OFFSET ?;
```

`IS` and `IS NOT DISTINCT FROM` give the same answer. `IS NOT` and `IS DISTINCT FROM`
give the opposite answer, even inside `NOT`. For a literal or a parameter, use the same kind of value as the column.
Text respects BINARY, NOCASE or RTRIM. BLOBs compare byte for byte.
You can also [return a flag](#sorting-by-a-match).

`n IS TRUE` tests whether the numeric value is nonzero. `n IS 1` tests for exactly one.
NULL satisfies neither `IS TRUE` nor `IS FALSE`. If a column or alias shadows a Boolean keyword,
use an explicit comparison.

#### Comparing nullable columns

In Chinook, 210 invoices have a billing state that equals the customer's state.
Another 202 have no state on either side. Should those count as matches?

```sql
SELECT count(*) FILTER (WHERE c.State = i.BillingState) AS known,
       count(*) FILTER (WHERE c.State IS i.BillingState) AS agreed,
       count(*) FILTER (WHERE c.State IS DISTINCT FROM i.BillingState) AS changed
FROM Invoice i JOIN Customer c ON i.CustomerId = c.CustomerId;
```

On main this returns `[210,412,0]`. Use `IS` to count two NULLs as a match.
`IS NOT` detects a change even when only one value is NULL. Replacing it with
`<>` misses the transition to a missing composer on track 63.

[Try](https://rattlesql.dev/coverage.html#compare-credits) comparing each track with the previous ID.
This query returns 60, 61, 62 and 63. Switch to `<>` to see why *Desafinado* drops out.

```sql
SELECT t.TrackId, t.Name
FROM Track t JOIN Track p ON p.TrackId = t.TrackId - 1
WHERE t.TrackId BETWEEN 60 AND 70
  AND t.Composer IS DISTINCT FROM p.Composer
ORDER BY t.TrackId;
```

Move both comparisons to SELECT to inspect the result before filtering.

```sql
SELECT t.TrackId, t.Name, t.Composer <> p.Composer AS different,
       t.Composer IS DISTINCT FROM p.Composer AS changed
FROM Track t JOIN Track p ON p.TrackId = t.TrackId - 1
WHERE t.TrackId BETWEEN 62 AND 64 ORDER BY t.TrackId;
```

```text
[62,"Real Thing",1,1]
[63,"Desafinado",null,1]
[64,"Garota De Ipanema",null,0]
```

The same rule works in WHERE and ON. This [issue query](../tools/workloads.py)
finds the other 13 unassigned issues when you pass 9, the ID of an unassigned issue.

```sql
SELECT b.id, b.title, b.owner_id
FROM issues a JOIN issues b ON a.owner_id IS b.owner_id
WHERE a.id = ? AND b.id <> a.id ORDER BY b.id;
```

Both columns need [compatible types](#tables-and-filters) and BINARY collation.
If three rows on one side and two on the other have NULL keys, `IS` produces six
pairs. Each counts toward the [join limit](#joining-tables).

#### Matching text with a subquery

On main, 68 tracks in Chinook share a title with an album. Finding the first
five takes seven data page visits. Counting all 68 takes 62 visits.

```sql
SELECT TrackId, Name FROM Track
WHERE Name IN (SELECT Title FROM Album WHERE AlbumId <= 347)
ORDER BY TrackId LIMIT 5;
```

The first two are *Balls to the Wall* and *Restless and Wild*.
A match can come from any album in the list.

[Try](https://rattlesql.dev/coverage.html#credit-list) the reverse test on artist names.

```sql
SELECT count(*) FROM Artist
WHERE Name NOT IN (
  SELECT Composer FROM Track
  WHERE TrackId >= 1 AND Composer IS NOT NULL
);
```

228 names never appear as a complete composer credit. Remove `AND Composer IS NOT NULL`
and the count drops to zero. A missing credit makes every unsuccessful comparison
with the list unknown. WHERE keeps only true results.

Use two TEXT columns or two columns with BLOB or no affinity. For text the
left column supplies BINARY, NOCASE or RTRIM. BLOBs compare byte for byte and
stay distinct from text. The inner keys share a [16 MiB limit](measurements.md#matching-titles)
before duplicates are removed. Mixed affinities and correlated text keys are unsupported.

#### Pattern matching

```sql
SELECT TrackId, Name FROM Track
WHERE glob('*Rock*', Name) = 1 ORDER BY TrackId LIMIT 5;

SELECT Composer LIKE '%young%' AS credit, count(*) FROM Track
GROUP BY credit ORDER BY credit;
```

The first query stops at its fifth match. The second keeps unknown
credits in a [separate group](dialect.md#title-search). Use a text
literal, parameter or NULL as the pattern. In a table filter or join,
the pattern can also come from another column. A function call in a
filter can take a numeric test such as `= 1` or `IS NULL`.

```sql
SELECT a.Name, b.Title FROM Artist a JOIN Album b ON a.ArtistId = b.ArtistId
WHERE b.Title GLOB concat(a.Name, '*') ORDER BY b.AlbumId LIMIT 5;
```

The query finds album titles that begin with the artist name. The name
can itself contain wildcards. CONCAT accepts one column with literal
or bound text around it. It skips NULLs, so `concat(NULL, '*')` matches
any text. A direct `Title GLOB NULL` selects no rows.

Use `LIKE` or `GLOB` on stored text. Both support NOT. LIKE ignores ASCII
case and uses `%` for any run of characters and `_` for one Unicode character.
GLOB is case sensitive. It uses `*`, `?` and bracket sets such as `[a-z]`
and `[^0-9]`. For example, `Name GLOB '[A-C]*'` finds names beginning with
an uppercase A, B or C. An unclosed set matches nothing.

A zero byte ends the pattern or value. NULL matches neither the positive nor
the negative form. On main, use `name NOT LIKE 'sqlite~_%' ESCAPE '~'`
to exclude names starting with a literal `sqlite_`. This keeps `sqliteXdemo`.
The [SQLAlchemy example](applications.md) uses this filter for table discovery.
Supply one character as a literal or bound parameter. An escaped wildcard
matches itself. A trailing escape cannot match. A NULL escape makes the
result NULL. GLOB has no escape clause. Pattern inputs must be text.
Patterns allow 50,000 UTF-8 bytes. A match stops with an error after
four million steps per value, including wildcard retries.

Numeric comparisons and BETWEEN accept TRUE and FALSE as 1 and 0.
If a column or result alias shadows a Boolean name, use an integer literal.

Table filters combine up to 64 conditions. NOT applies to a predicate or group,
then AND binds before OR. Nest parentheses up to 16 levels deep and use up to
16 consecutive NOTs per term. On main, BETWEEN and NOT BETWEEN also accept
NULL bounds. For `id NOT BETWEEN NULL AND 3`, an id above 3 passes.
An id of 3 or less gives NULL and drops out of the result.
A required rowid bound can skip pages even beside an OR or NOT.
For example, `id=8 AND (x=1 OR y=2)` seeks row 8. In `id=8 OR y=2`,
other rows could pass. A row-dependent CASE disables this shortcut.
With no rowid bounds, a single-table SELECT can seek one required
indexed equality and test the remaining conditions on the fetched rows. See
[filtering index hits](indexes.md#filtering-index-hits) for limits and page counts.

Only true rows pass WHERE. For example, `NOT (AlbumId = 1)` skips tracks
with a NULL AlbumId because the comparison and its negation are both unknown.
To include those tracks, use `AlbumId <> 1 OR AlbumId IS NULL`.

```sql
SELECT TrackId, Name FROM Track
WHERE AlbumId = 1 AND (Milliseconds >= 240000 OR Composer IS NULL)
ORDER BY TrackId LIMIT 10;
```

[WITHOUT ROWID tables](indexes.md#without-rowid-is-a-different-layout) support
scans, projections, counts, numeric filters and ordering by the leading
primary key. There is no hidden rowid. Secondary seeks and explicit
collation overrides in primary-key terms are unsupported on these tables.

### Recursive integer series

On main, summarize a million integers in one pass. Two seeds generate
the even and odd numbers from 0 through 999,999.

```sql
WITH RECURSIVE seq(x) AS (
  VALUES(0), (1)
  UNION ALL
  SELECT x + 2 FROM seq WHERE x < 999998
)
SELECT count(*), min(x), max(x), sum(x) FROM seq;
```

The result is `[1000000,0,999999,499999500000]`. These four aggregates
keep running totals and endpoints when reading the series directly.
A separate sort or projection can still require buffering.

The WHERE test applies to the current row. Starting at 1 with a step of 3
and a test of `n < 6` gives **1, 4, 7**. The seed starts the series even
if it fails the test.

Use one named column, up to 64 integer seeds and a step that adds or subtracts
an integer. The comparison can use `<`, `<=`, `>` or `>=`. Bind integers
with `?` in statement order. As in [Turso’s series tests](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest#L9-L37),
the RECURSIVE keyword is optional.

You can name the column in the first SELECT instead of writing `seq(n)`.
This countdown returns **3, 2, 1**.

```sql
WITH seq AS (
  SELECT 3 AS n UNION ALL SELECT s.n - 1 FROM seq AS s WHERE s.n > 1
)
SELECT n FROM seq;
```

The alias `s` replaces `seq` inside the recursive step. A column list on
the CTE overrides the seed alias. The inner ORDER BY accepts
position 1, an explicit AS alias from either SELECT or the same expression
with a literal step, such as `s.n - 1`. Use an alias for a bound step.
Use the outer ORDER BY to sort the result.

Without an inner ORDER BY, new values join the back of the queue.
Here the first step adds 2 behind 10. The result is **1, 10, 2, 3**.

```sql
WITH seq(x) AS (
  VALUES(1), (10) UNION ALL SELECT x + 1 FROM seq WHERE x < 3
)
SELECT x FROM seq;
```

You can also start with `SELECT 1 UNION ALL SELECT 10`. Duplicates
keep their place. With one recursive term, each seed has at most one pending row.

An inner ORDER BY chooses which pending row to process next. Starting at
5 and 1, the largest pending value goes first.

```sql
WITH seq(x) AS (
  VALUES(5), (1) UNION ALL SELECT x + 1 FROM seq WHERE x < 7
  ORDER BY 1 DESC LIMIT 5
)
SELECT x FROM seq;
```

The result is **5, 6, 7, 1, 2**. Processing 5 adds 6 ahead of 1.
Processing 7 adds nothing, so 1 gets its turn.

A LIMIT inside the series can replace the WHERE test. To get the two
largest numbers on the second page, skip five steps and keep five rows.

```sql
WITH seq(x) AS (
  VALUES(1) UNION ALL SELECT x + 1 FROM seq LIMIT 5 OFFSET 5
)
SELECT x FROM seq ORDER BY x DESC LIMIT 2;
```

The inner query produces 6 through 10. The outer query returns **10, 9**.
Skipped rows count toward the million-row cap. An inner LIMIT 0 generates
nothing, even with a large offset. A negative LIMIT still requires a bounded series.

The reader checks the entire range before the first callback, even with
an outer LIMIT. It rejects nontermination, signed 64-bit overflow and
more than one million generated rows. Sorting still has its own buffer
limit. For a recursive join, see [Following edges](#following-edges).

### Branching from one row

Each recursive SELECT reads the same current value. Starting at 0, the
first SELECT adds 1 to the queue and the second adds 10.

```sql
WITH seq(x) AS (
  VALUES(0)
  UNION ALL SELECT x + 1 FROM seq WHERE x < 2
  UNION ALL SELECT x + 10 FROM seq WHERE x < 20
)
SELECT x FROM seq;
```

The result is **0, 1, 10, 2, 11, 20, 12, 21, 22**. The queue already
contains 10 when processing 1 adds 2 and 11. An inner ORDER BY can
change which value comes out next.

Use up to 16 recursive terms, all joined with the same operator.
The reader rejects a queue larger than 65,536 pending rows before
returning any results.

### Stopping a cycle

With `UNION`, a value can enter the queue only once. This query returns
**1, 3, 5**. The next step would return 1 again, so the queue empties.

```sql
WITH seq(x) AS (
  VALUES(1) UNION SELECT (x + 2) % 6 FROM seq
)
SELECT x FROM seq;
```

With `UNION ALL`, the sequence repeats. Add `LIMIT 6` inside the CTE
to get **1, 3, 5, 1, 3, 5**. For a remainder, put the addition or
subtraction in parentheses and use a nonzero integer divisor.

Recursive `UNION` remembers up to 65,536 distinct integers, including
skipped values. Use VALUES for multiple seeds or join seed SELECTs with
UNION ALL. The final UNION controls duplicate elimination during recursion.

### Following edges

Which nodes can you reach from 1? Each node enters the queue once, so
two paths to the same node produce one answer and a cycle terminates.

```sql
WITH RECURSIVE path(node) AS (
  VALUES(1)
  UNION
  SELECT child FROM edge JOIN path ON edge.parent = path.node
)
SELECT node FROM path ORDER BY node;
```

A rowid table can also carry a label, a weight or a BLOB. For example,
the same query works with `edge(id INTEGER PRIMARY KEY, child INTEGER,
info BLOB, parent INTEGER)`. The reader selects just the two endpoints.
Use distinct integer columns with binary collation. Either can be a
declared `INTEGER PRIMARY KEY`. A NULL join key never matches. A NULL
destination requires an explicit filter on the qualified destination.

For example, who manages Chinook employee 8? The chain includes employee 8,
their manager 6 and the top manager 1. The filter stops at the top manager,
whose `ReportsTo` is NULL.

```sql
WITH chain(n) AS (
  VALUES(8)
  UNION
  SELECT e.ReportsTo FROM Employee e JOIN chain ON e.EmployeeId = chain.n
  WHERE e.ReportsTo IS NOT NULL
)
SELECT n FROM chain ORDER BY n;
```

In a [three-edge test](../tests/test_sql.py) with two trailing 1 MB BLOBs,
`--stats` reports one table page for traversal and 489 for reading the BLOBs.
Both queries decode three records on the same 4 KiB page layout.

Use `UNION` to visit each node once. Use `UNION ALL` to keep every path.
If two paths reach node 4 and it leads to 5, both 4 and 5 appear twice.
For a cyclic graph, put the limit inside the recursive query.

```sql
WITH walk(n) AS (
  VALUES(1)
  UNION ALL
  SELECT e.child FROM walk w JOIN edge e ON w.n = e.parent
  ORDER BY 1 LIMIT 10
)
SELECT n FROM walk;
```

The reader scans up to 65,536 edges. A separate limit counts 65,536
queue entries including seeds, skipped rows and pending work. With
`UNION ALL`, each repeat counts again. Exceeding either limit fails
before the first result row, even with an outer `LIMIT 1`.

Use one equality join in either order. Swap the columns to walk backwards. Inside the CTE, `ORDER BY 1 DESC` visits the
largest pending node first. An inner `OFFSET` skips output while still
following those nodes’ edges. Use an outer `ORDER BY` for display order.

### How far from the root?

Chinook employee 1 has two direct reports and five people one level
further down. Start at depth zero and expand only the first two levels.

```sql
WITH team(id,depth) AS (
  VALUES(1,0)
  UNION ALL
  SELECT e.EmployeeId,t.depth+1
  FROM team t JOIN Employee e ON t.id=e.ReportsTo
  WHERE t.depth<2
  ORDER BY 2,1
)
SELECT id,depth FROM team;
```

| Queue order | Employee IDs in visit order |
| --- | --- |
| `ORDER BY 2,1` (breadth first) | 1, 2, 6, 3, 4, 5, 7, 8 |
| `ORDER BY 2 DESC,1` (depth first) | 1, 2, 3, 4, 5, 6, 7, 8 |

Start up to 64 roots at depth zero with `VALUES`. For example, replace
`VALUES(1,0)` with `VALUES(6,0),(2,0)` to explore two teams. With
`ORDER BY 2`, manager 6 enters the queue before manager 2, so their
reports 7 and 8 appear before 3, 4 and 5. With `ORDER BY 2,1`, employee
ID breaks ties instead. With `UNION ALL`, repeating a root repeats its paths.

To visit the smallest pending ID first, use `ORDER BY 1` inside the
recursive query. Start with `VALUES(1,0),(2,0)` and employee 2 appears
twice, once as a root and once as a report of employee 1. Add
`LIMIT 1 OFFSET 1` after the inner ordering to see which visit wins.

| Queue order | Employee ID | Depth |
| --- | ---: | ---: |
| `ORDER BY 1` (first queued wins) | 2 | 0 |
| `ORDER BY 1,2` (shallower first) | 2 | 0 |
| `ORDER BY 1,2 DESC` (deeper first) | 2 | 1 |

Without an inner `ORDER BY`, RattleSQL visits rows in queue order.
Use explicit tie breakers for repeatable pages across query plans
and an outer `ORDER BY` for presentation.

The cutoff tests the **parent** before adding one to its depth. Starting
from employee 1, these conditions give different results at zero.

| Inner condition | Employee IDs |
| --- | --- |
| `t.depth < 0` or `0 > t.depth` | 1 |
| `t.depth <= 0` or `0 >= t.depth` | 1, 2, 6 |
| `t.depth <= 1` or `1 >= t.depth` | 1 through 8 |

Use a signed integer or a bound `?` on either side. When walking up
the hierarchy, combine the cutoff with the check for a missing manager.

```sql
WITH managers(id,depth) AS (
  VALUES(8,0)
  UNION ALL
  SELECT e.ReportsTo,m.depth+1
  FROM managers m JOIN Employee e ON m.id=e.EmployeeId
  WHERE e.ReportsTo IS NOT NULL AND 0 >= m.depth
)
SELECT id,depth FROM managers ORDER BY depth;
```

This returns employee 8 at depth 0 and manager 6 at depth 1.

### Who reports to Adams?

Join the walk back to Chinook’s employee table to put names beside the
depths. A zero cutoff expands just the starting employee.

```sql
WITH RECURSIVE team(n,d) AS (
  VALUES(1,0)
  UNION ALL
  SELECT e.EmployeeId,t.d+1
  FROM team t JOIN Employee e ON t.n=e.ReportsTo
  WHERE t.d<=0
)
SELECT e.LastName,t.d
FROM team t JOIN Employee e ON t.n=e.EmployeeId
ORDER BY t.d,e.EmployeeId;
```

| LastName | d |
| --- | ---: |
| Adams | 0 |
| Edwards | 1 |
| Mitchell | 1 |

A walk or an [integer series](#recursive-integer-series) can appear on
either side of the outer join. The join reads the recursive result after
its own pagination. Repeated IDs retain their separate matches.

### How large is each level?

Start with Adams in Chinook. The first CTE follows reporting lines.
The second counts employees at each depth. Skip Adams with `OFFSET 1`.

```sql
WITH RECURSIVE team(n,d) AS (
  VALUES(1,0)
  UNION ALL
  SELECT e.EmployeeId,t.d+1
  FROM team t JOIN Employee e ON t.n=e.ReportsTo
  WHERE t.d<4
), levels(depth,people) AS (
  SELECT d,count(*) FROM team GROUP BY d
)
SELECT depth,people FROM levels ORDER BY depth LIMIT 3 OFFSET 1;
```

Two employees report directly to Adams and five report to those two.
On graphs with multiple paths, `UNION ALL` counts visits. Use `UNION`
to count each employee once per depth. Keep the depth bound on cyclic
graphs because the same employee can reappear at a new depth.

To pick the two largest levels with at least two people, add a third
CTE after `levels` and replace the final SELECT. The inner sort chooses
the largest groups. The outer sort lists them in reporting order.

```sql
, large(level,size) AS (
  SELECT depth,people FROM levels WHERE people>=2
  ORDER BY people DESC,depth LIMIT 2
)
SELECT level,size FROM large ORDER BY level;
```

### Which employees appear at two depths?

Start at Adams (1) and Edwards (2). Edwards is also a direct report of
Adams. Join the walk to itself to find employees who are both a starting
point and a direct report.

```sql
WITH RECURSIVE team(n,d) AS (
  VALUES(1,0),(2,0)
  UNION ALL
  SELECT e.EmployeeId,t.d+1
  FROM team t JOIN Employee e ON t.n=e.ReportsTo
  WHERE t.d<=0
)
SELECT a.n,a.d,b.d
FROM team a JOIN team b ON a.n=b.n
WHERE a.d=0 AND b.d=1;
```

The result is `2, 0, 1`. Both aliases read one buffered result. Each pair
of visits counts separately, so three visits to one employee yield nine
pairs before filtering. On main, recursive self-joins require an equality
key. The limits are 65,536 rows per input and 65,536 candidate pairs.
An outer LIMIT does not shrink the input buffer.

### Nearest root

How many steps does it take to reach each node from either 1 or 4?
This query searches up to four edges away.

```sql
WITH path(n,d) AS (
  VALUES(1,0),(4,0)
  UNION
  SELECT child,d+1 FROM edge JOIN path ON edge.parent=path.n
  WHERE path.d<4
)
SELECT n,min(d) FROM path GROUP BY n ORDER BY n;
```

`UNION` keeps one copy of each **pair**. Two paths reaching node 4 at
depth 2 produce one row. Node 4 at depth 0 remains a separate row.
A cycle can keep producing new depths, so use a cutoff. An inner page
can exclude the shortest route before `min` runs.

The reader admits up to 65,536 pairs, including skipped and pending rows.
It checks up to 1,048,576 outgoing edges across all expansions, including
duplicates. Exceeding either limit fails before any rows are returned.

### Stored views

On main, query a single-table view already defined in the SQLite file.
For example, the [compatibility fixture](features.md) defines
`large_moons` as `SELECT name FROM moons WHERE radius>1800`.

```sql
SELECT name FROM large_moons ORDER BY name;
```

The view exposes only `name`. The reader applies the stored radius filter
before the outer query orders the names. A view can rename its columns,
and the outer query can use parameters. Stored definitions cannot use
parameters, joins or other views. A view has no table page of its own,
so it stays out of `--tables` and `--scan`.

### Reading rows written before ADD COLUMN

SQLite can add a column without rewriting old rows. When a field is
absent, the reader on `main` supplies its default before filtering,
joining or sorting. A stored NULL stays NULL.

Try this in SQLite on a **disposable Chinook copy**.

```sql
ALTER TABLE Album ADD COLUMN score INTEGER DEFAULT -7;
UPDATE Album SET score = NULL WHERE AlbumId = 4;
```

Close SQLite and query that copy with a build from `main`.

```sh
rattlesql copy.db 'SELECT AlbumId,score FROM Album WHERE ArtistId=1 ORDER BY AlbumId'
```

```json
[1,-7]
[4,null]
```

The first album predates the column. The second has an explicit NULL.
Physical inspection with `--scan` shows the fields actually present.

Do tables from ordinary frameworks open? On 28 December 2026 we let Django 6.0 with Wagtail 8.1,
Rails 8.1, Laravel 13, SQLAlchemy 2.1, Peewee 4.5, Sequelize 6.37 and Optuna 5.1 create their own
databases. All 116 tables matched SQLite 3.46.1 on every row. v0.2.1 opened 51 of them.
[The scripts](../tools/frameworks.sh) install the current versions, so counts can change.

Any column type name works, as in SQLite. `BOOL`, `UUID` and `TIMESTAMP` get
numeric affinity and `VARCHAR(255)` text, from the
[letters in the name](https://sqlite.org/datatype3.html#determination_of_column_affinity).
On main, `INT` anywhere in the name gives integer affinity, even in
`CHARINT` and `FLOATING POINT`. Only `INTEGER` alone can name the rowid
as a primary key. Quoting that name works. Adding a size such as
`INTEGER(4)` or using inline `INTEGER PRIMARY KEY DESC` leaves a separate rowid.
v0.2.1 refuses tables with names it doesn't know.

Rowid tables support omitted defaults, `DEFAULT NULL`, signed 64-bit
decimal integers outside `REAL` and text columns, and single-quoted strings on
recognized text types such as `TEXT` and `VARCHAR`. Parentheses are allowed.
For example, `DEFAULT 'O''Brien'` supplies `O'Brien`. Both `''` and
`'NULL'` count as text in `count(label)`.

A `BLOB` column can supply raw bytes. With `DEFAULT X'00FF80'`, older
rows return three bytes, including the leading zero. The CLI prints
`{"hex":"00ff80"}`. An empty BLOB (`X''`) has length zero and counts as
a value. SQL NULL has no length and does not count.

Text and BLOB defaults share 64 KiB per table after decoding doubled
quotes and hex pairs. Floats, expressions such as `CURRENT_TIMESTAMP`,
double-quoted strings and conversions between types are not evaluated.
The table stays readable, since SQLite stores the default in each new row.
Only a row from before `ADD COLUMN` that needs such a default fails. A missing
required slot or truncated field body also fails. v0.2.1 refuses the whole
table for these defaults, and for `BOOLEAN DEFAULT 0`. The v0.2.0 release rejects short records.

The [integer default test](../tests/test_added_columns.py) compares
seven queries for each of 11 literals at three page sizes against SQLite.
It checks values and types, including both signed limits, indexed lookups
and counts grouped by the added column.

On a million older rows, the same test file compares groups by
`label IS NULL` with SQLite. It finds 999,900 inherited labels and
100 explicit NULLs. The scan skips an unused 65,520-byte default.
This streaming path handles the two possible results of the NULL test.
An [integer key](measurements.md#eight-buckets-without-an-index) can also group repeated values without an index.

The reader skips stored column and table `CHECK` expressions
when reading a schema. It never evaluates those constraints.

Unsupported SQL cases include generated columns, other default expressions, nested correlations and
custom collations in ORDER BY. Use `--scan` for physical inspection of a rowid table whose
DDL is unsupported. Neither scans nor queries constitute an integrity check.

<a id="case-in-filters-on-main"></a>

### CASE in filters

Count tracks at least five minutes long that have a composer credit.

```sql
SELECT count(*) FROM Track
WHERE CASE
  WHEN Composer IS NULL THEN 0
  WHEN Milliseconds >= 300000 THEN 1
  ELSE 0
END;
```

The first true WHEN wins, even if its THEN returns NULL. A missing
ELSE also returns NULL. Use `END IS NULL` to find those rows, or
compare the result with an integer. A bare CASE accepts nonzero results.

For a single column, use `CASE GenreId WHEN 1 THEN 1 WHEN 2 THEN 1 ELSE 0 END`.
Each WHEN uses equality, so NULL never matches NULL. Use a searched CASE
with IS NULL to test for missing values.

Table filters and ON accept numeric or NULL constant results, including
bound parameters. A WHEN can test a column but THEN and ELSE cannot return
one. CASE in the SELECT list is limited to [constant expressions](#constant-expressions).
[Results](dialect.md#case-filters) include both forms of CASE.

<a id="testing-for-a-related-row-on-main"></a>

### Testing for a related row

To check whether a related row exists, use `EXISTS` or `NOT EXISTS` as
the whole outer WHERE. This counts tracks with no sales on Chinook.

```sql
SELECT count(*) AS unsold FROM Track t
WHERE NOT EXISTS (SELECT 1 FROM InvoiceLine i WHERE i.TrackId=t.TrackId)
```

Use distinct table names or aliases and qualify the outer key. Both sources
must have rowids. The inner SELECT accepts `1`, `NULL`, `*` or one inner column.
On main it also accepts a bound parameter, an explicit AS label on a single
expression and LIMIT 1 without OFFSET. A bound limit must be the integer 1.
The projection parameter still occupies a slot.
[Django's lookup](django.md#one-inner-row) wraps its outer key in parentheses.
An uncorrelated test stops at the first qualifying row, even for `SELECT NULL`.
A correlated test accepts one equality between integer keys, optionally
joined by AND to inner filters. It has the same 65,536-row limit as IN.
NULL never satisfies that equality. An outer NULL therefore passes NOT EXISTS,
even when an inner key is NULL. The limit counts duplicates and NULLs before building the set.
For a bare equality the inner key can come from a complete single-column BINARY
index in either direction. Extra inner filters require the table. A count
correlated on the outer rowid can also read that ID from an index.
See the [index comparison](dialect.md#tracks-without-sales).

On main, a joined query can also require one correlated EXISTS or NOT EXISTS
alongside other conditions joined by AND. The inner WHERE can test one
independent integer IN or NOT IN subquery. In [Wagtail](applications.md),
the first set identifies successful task states. The next scan finds
the tasks with one of those states. NOT EXISTS then excludes those tasks
from the workflow. Each set has its own 65,536-row limit. The correlation
cannot cross OR, refer through two levels or depend on a second outer key.

## Consume results safely

* NULL maps to JSON null. Signed integers are exact decimal tokens. Use a
  lossless parser for values beyond JavaScript's safe integer range.
* A finite REAL has a decimal point or exponent. Infinite values use
  `{"real":"Infinity"}` or `{"real":"-Infinity"}`. Text uses JSON escapes.
  BLOBs use lowercase hexadecimal, for example `{"hex":"00ff"}`.
* Diagnostics go to stderr. `--stats` adds one line per tree with its root,
  distinct pages visited and records decoded. Counts can skip record bodies.
  Visiting a four-byte overflow link counts as one page. Projections
  need not read the rest of that page or any unneeded suffix of a chain.
* Exit 0 means the command succeeded. A normal CLI error exits 1. Treat
  **any nonzero status as failure and discard all output**. A later page or
  an output device can fail after complete rows have already been written.

For low-level debugging, `rattlesql --varint HEX [OFFSET]` prints one object
with an unsigned value and the next byte offset. Truncation is a valid probe
result with `null` and a failure cursor. See [the decoder proof](varint.md).
