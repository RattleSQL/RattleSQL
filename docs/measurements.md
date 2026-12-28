# How much of the file did we read?

Run `make matrix` to generate all eight files from scratch. Run `make verify` to
repeat the comparison with the proof-checked executable. No downloaded datasets
or system SQLite CLI are required.

## Comparing rows

[The generator](../tools/matrix.py) inserts the same 8,192 rows in signed
rowid order into a fresh database at each page size. The keys run from
−2⁶³ to 2⁶³−1 with gaps around zero. Each row also has a short text name,
a REAL price in quarter units, and an 80-byte BLOB to force page splits.

The Python SQLite connection records the expected rows, then closes. A new
RattleSQL process runs each query. We compare the ordered values for a scan
and 32 individual lookups per file, including 8 misses. We also run eight
inclusive rowid ranges in both directions with a 97-row limit, for 128 range
queries overall. Each query selects
`id, name, price`. Separate tests cover BLOB data and overflow chains.

| Page bytes | File bytes | Table pages scanned | Max table pages per lookup |
| ---: | ---: | ---: | ---: |
| 512 | 1,077,760 | 2,104 | 4 |
| 1,024 | 1,005,568 | 981 | 3 |
| 2,048 | 935,936 | 456 | 3 |
| 4,096 | 917,504 | 223 | 2 |
| 8,192 | 925,696 | 112 | 2 |
| 16,384 | 950,272 | 57 | 2 |
| 32,768 | 983,040 | 29 | 2 |
| 65,536 | 1,048,576 | 15 | 2 |

These results used SQLite 3.53.1 on x86-64 Linux. SQLite version, row width,
insertion order and free space can all affect page layout. There are no indexes,
overflow pages or free pages in these fixtures. The one schema page is excluded
from the table counters. A lookup uses binary search inside each page and
visits only the chosen subtree. A miss can finish without decoding a record.

## Moving counts

The checked CLI returned **65,536 rows** and read **169 table pages** for each
query. Widening the [frame](cli.md#moving-windows) from three rows to
the whole table moved the median for SUM from 55.41 to 56.03 ms.

Each cell shows the median in milliseconds with the full range in parentheses.

| Function | Up to 3 rows | Up to 257 rows | Up to 65,536 rows |
| --- | ---: | ---: | ---: |
| COUNT | 51.16 (42.62–63.45) | 53.48 (39.68–89.52) | 55.51 (40.67–79.59) |
| SUM | 55.41 (39.87–114.94) | 55.01 (48.21–83.25) | 56.03 (46.81–68.16) |
| MIN | 62.19 (42.06–418.11) | 51.36 (45.82–70.58) | 52.75 (44.20–66.21) |
| MAX | 61.49 (49.13–88.05) | 48.12 (39.94–58.30) | 51.75 (44.83–85.59) |

COUNT and SUM add a value when it enters and subtract it when it leaves.
MIN and MAX keep candidate positions in a deque. The values increase with
the row number, with NULL every third row. For MIN, each new number waits
behind smaller values. For MAX, the newest number immediately takes the lead.

Run `make proof` then `RATTLESQL_BIN=bazel-bin/rattlesql make window-scale`.
The [runner](../tools/window_scale.py) rotates 12 queries after one warmup each.
Each timing includes process startup, sorting and all output. Values, types
and page visits are checked outside the timer. The ranges cover nine runs per
query on x86-64 Linux with SQLite 3.53.1 and a fresh 4 KiB page database.
The ranges overlap. The slowest MIN run took 418 ms. The input size is fixed.
The reader still buffers the table.

### Filtering each frame

[Try](https://rattlesql.dev/coverage.html#filter) a three-song example. On the
65,536-row fixture every third row stays in the frame but contributes nothing.

```sql
SELECT sum(i) FILTER (WHERE v IS NOT NULL)
  OVER (ORDER BY i ROWS BETWEEN 32768 PRECEDING AND 32768 FOLLOWING)
FROM t ORDER BY i;
```

`RATTLESQL_BIN=bazel-bin/rattlesql make window-filter-scale` uses the same
table, widths and timing method as above. SQLite 3.53.1 supplies the expected
results by aggregating `v`, which holds the rowid `i` except at multiples of
three, where it is NULL. RattleSQL checks the filter once per input row and
reuses that decision when the row leaves.

| Filtered call | Up to 3 rows | Up to 257 rows | Up to 65,536 rows |
| --- | ---: | ---: | ---: |
| COUNT(*) | 42.72 (38.97–58.86) | 50.45 (37.86–58.23) | 52.08 (40.03–57.64) |
| SUM(i) | 46.34 (41.53–53.14) | 49.37 (41.06–58.42) | 56.53 (43.74–160.37) |
| MIN(i) | 49.44 (40.97–66.49) | 44.14 (39.72–58.90) | 47.25 (41.77–54.72) |
| MAX(i) | 47.75 (39.00–54.78) | 45.61 (40.33–67.16) | 50.38 (39.02–58.46) |

Each query returned 65,536 matching integers and visited 169 table pages.
The entries are medians in milliseconds and ranges for nine runs. The widest
SUM took 160.37 ms on its slowest run. The two tables come from separate runs,
so they cannot isolate the cost of evaluating FILTER.

### Counting true values

On the same table, how many values fall between 16,385 and 49,152?
At row 32,768 the widest frame covers all 65,536 rows.
**21,845** pass the test. Another **21,846** fail it and **21,845** are NULL.
`SUM(test)` counts the passes. `COUNT(test)` counts all **43,691** known answers.

```sql
SELECT sum(v BETWEEN 16385 AND 49152)
  OVER (ORDER BY i ROWS BETWEEN 32768 PRECEDING AND 32768 FOLLOWING)
FROM t ORDER BY i;
```

Run `make proof` then `RATTLESQL_BIN=bazel-bin/rattlesql make window-predicate-scale`.
Each call runs separately. Every frame has a known value here, so the first
two calls agree. With only NULLs, SUM would give NULL and COUNT would give 0.

| Call | Up to 3 rows | Up to 257 rows | Up to 65,536 rows |
| --- | ---: | ---: | ---: |
| SUM(test) | 61.08 (53.06–98.72) | 63.08 (44.92–94.89) | 66.71 (47.14–92.30) |
| COUNT(*) FILTER (WHERE test) | 54.37 (49.44–85.32) | 50.68 (41.06–61.01) | 54.89 (43.49–84.25) |
| COUNT(test) | 60.57 (50.10–93.31) | 66.27 (49.29–83.68) | 58.30 (55.91–65.42) |
| COUNT(v) | 56.77 (45.34–101.37) | 52.14 (39.91–115.64) | 52.14 (47.05–73.73) |

Each query visited 169 table pages and returned 65,536 integers matching
SQLite 3.53.1. The table shows median milliseconds and ranges across nine
warm runs on x86-64 Linux, including startup, sorting and output. The
[runner](../tools/window_scale.py) checks the results outside the timer.
The ranges overlap. Each predicate argument uses an extra field per buffered row.

### Summing text

`RATTLESQL_BIN=bazel-bin/rattlesql make window-text-scale` stores the same
rowids as integers, decimal text, text with a trailing ` ms`, and ASCII bytes.
Every third row is NULL in all four columns. Each moving SUM visited 406 table
pages and matched all 65,536 SQLite 3.53.1 results, including the storage
class. Digits alone give integer sums. The suffix and BLOB give real sums.

| Input to SUM | Up to 3 rows | Up to 257 rows | Up to 65,536 rows |
| --- | ---: | ---: | ---: |
| Integer | 49.74 (40.78–54.12) | 53.35 (43.52–59.76) | 60.35 (43.83–185.04) |
| Digits | 45.90 (44.46–76.60) | 48.00 (45.81–61.24) | 58.64 (47.97–170.16) |
| Digits + unit | 51.49 (50.25–67.03) | 58.90 (50.05–89.45) | 54.39 (52.01–128.75) |
| BLOB | 53.92 (48.49–111.27) | 64.57 (52.26–102.90) | 57.65 (51.28–77.37) |

Times are medians in milliseconds with the range of nine warm CLI runs,
including startup and output. The engine parses values as they enter and
leave the frame. The ranges overlap, so these runs give little evidence
that any one representation is faster.

## Checking the counters against Linux

![The scan reads all 224 pages. The lookup reads only pages 1, 2 and 116.](../.github/page-map.svg)

`make trace` runs the same [4 KiB fixture under strace](../tools/trace.py).
It filters by database path and checks the page offsets and the byte counts
returned by `read`. To use the checked binary after `make proof`, run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/trace.py`.

```text
SELECT id, name, price FROM sample
  225 reads, 917,604 bytes including header and schema
SELECT id, name, price FROM sample WHERE id = 0
  4 reads, 12,388 bytes including header and schema
  Page path: 1 → 2 → 116
```

The header is read once up front. The schema scan then reads all of page 1,
including those first 100 bytes again. That explains why the scan reads
100 bytes more than the file's length. No elapsed-time comparison or
physical disk measurement is implied.


## A million rows

`make scale` creates a new [events table](../tools/scale.py) with 1,000,000
odd-numbered keys, a text label and 80 bytes of BLOB data per row. It needs
about 103 MB of temporary disk space. The following run used the checked
executable, SQLite 3.53.1, and 4,096-byte pages. The database occupied
102,666,240 bytes. All twenty result sets matched SQLite.

| Query | Results | Table pages | Records decoded |
| --- | ---: | ---: | ---: |
| Count all rows | 1 | 25,064 | 0 |
| [Count with a label](cli.md#ranking-tables) | 1 | 25,064 | 0 |
| [Numeric summary](#a-million-rows-one-summary) | 1 | 25,064 | 1,000,000 |
| Summary over a subquery | 1 | 25,064 | 1,000,000 |
| Find id 800001 | 1 | 3 | 1 |
| [Compare the first and last IDs](#two-distant-ids) | 1 | 6 | 2 |
| [Compare 11 adjacent pairs](#adjacent-ids) | 11 | 8 | 22 |
| Same pairs with two inequalities | 11 | 8 | 22 |
| Select three pairs from an IN list | 3 | 8 | 6 |
| Join a run of 256 IDs | 256 | 20 | 512 |
| Between 800000.5 and 800001.5 | 1 | 3 | 1 |
| Find id 800001.5 | 0 | 0 | 0 |
| Find missing id 800002 | 0 | 3 | 0 |
| [Batch of 64 requests](cli.md#inline-rows) | 64 | 4 | 16 |
| [One JSON parameter](cli.md#rows-from-json) | 4,096 | 4 | 16 |
| Four IDs through three aliases of events | 4 | 21 | 12 |
| Last ten by id | 10 | 3 | 10 |
| Largest three labels | 3 | 25,064 | 1,000,000 |
| Between 888000 and 889999, descending | 1,000 | 28 | 1,000 |
| Limit zero | 0 | 0 | 0 |

`COUNT(*)` adds the number of qualifying leaf slots. The result is 1,000,000.
This path does not decode record bodies or follow overflow pages. The table
counts above come from `--stats` and exclude the separate schema scan.

Adding a label used to make the reader decode every record. This query now
visits the same 25,064 data pages and decodes zero records.

```sql
SELECT 'events' AS entity, count(*) AS n FROM events;
```

| Checked CLI | Records decoded | Median time | Range |
|---|---:|---:|---:|
| [Before](https://github.com/RattleSQL/RattleSQL/commit/b83696b) | 1,000,000 | 152.47 ms | 135.85–665.93 ms |
| With the label applied once | 0 | 39.33 ms | 35.25–47.98 ms |

Both builds returned `["events",1000000]`. The [test](../tools/scale.py) warms
each executable once and alternates their order for eight pairs on one file.
Times include process startup on x86-64 Linux and vary with the host and cache.
To repeat, save the checked CLI from b83696b and run the following on main.

```sh
make proof
RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/scale.py --count-baseline /path/to/saved/rattlesql
```

### Two distant IDs

```sql
SELECT a.label, b.label, b.id - a.id AS gap
FROM events a JOIN events b ON a.id < b.id
WHERE a.id = 1 AND b.id = 1999999;
```

This returns `["evt-000000","evt-999999",1999998]`. The reader looks up each
ID before testing the pair. Each lookup visits the root, an interior page
and a leaf. The [earlier build](https://github.com/RattleSQL/RattleSQL/commit/b83696b)
hit the join input limit before returning a row. The limit is unchanged.

`make summaries` runs the same query with the checked CLI, Python and Node.
The [Chinook example](cli.md#comparing-recordings) compares the sizes of two
recordings this way.

### Adjacent IDs

The million-row fixture uses odd IDs, so the previous event is two IDs away.

```sql
SELECT a.id, b.id, a.label = b.label AS same
FROM events a JOIN events b ON b.id = a.id - 2
WHERE a.id BETWEEN 800001 AND 800021
  AND a.label IS DISTINCT FROM b.label
ORDER BY a.id;
```

The [previous reader](https://github.com/RattleSQL/RattleSQL/commit/a2e56cc) hit the join input limit.
On main the first scan reads 11 events. The second looks up 11 IDs starting at 799999.
Together they visit eight pages. A left join on 256 consecutive event pairs visits 20 pages
and decodes 256 records from each side. Run `make scale summaries` for the CLI and both SDKs.

Using `a.id >= 800001 AND a.id <= 800021` in place of `BETWEEN` takes the same eight visits.
Replace the range with these terms to leave three pairs.

```sql
a.id IN (1, 800001, 800005, 800009, 800005, 800010, NULL, 1999999)
AND a.id > 1 AND a.id < 1999999
```

The bounds remove the first and last IDs before the cursor seeks. The repeated ID gets
one lookup. ID 800010 is absent. The two scans decode six records in total.

[Try](https://rattlesql.dev/coverage.html#compare-credits) the same idea on Chinook.
Four comparisons check tracks 60–70 against 59–69. Each used to decode 7,006 rows on 116 page visits.
Each now decodes 22 rows on four visits. The query returning all four flags dropped from 3,514 rows
on 60 visits to the same 22 rows on four visits. `make catalogue` checks each scan separately.

### Repeated lookups

The 64-row batch asks for IDs 800001 through 800032 twice in shuffled order.
Only the odd keys exist. [Earlier](https://github.com/RattleSQL/RattleSQL/commit/d257958),
32 distinct probes visited 96 pages including repeats. Sorted probes now
share a path. One root, one interior page and two leaves cover the entire batch.
The reader decodes 16 rows, then restores all 64 positions with a LEFT JOIN.
The 32 missing labels are NULL.

Bind the same sequence 64 times in one JSON array and the query returns
4,096 rows, including 2,048 missing labels. It still visits four pages.
The lookup budget counts distinct IDs. The reader still has to parse the
larger input and return every position. With 65 distinct IDs the planner
scans the span from the smallest to the largest ID. Wide spans can exceed the 65,536-row join buffer.

The three-way join asks for IDs 1, 800001, 800002, 800003 and 1999999,
a repeated 1 and NULL. The first table supplies four hits. Each of the
next two lookups decodes just those four records. All three aliases have
independent cursors, even though they read the same tree.

Single-table scans stream. The reader retains the schema, current
traversal path, a set of visited page numbers and the current record.
The batch also buffers its two join inputs and the requested order.
A query that fails partway through can have emitted rows already. Check its
exit status before using the result.

## Eight JSON paths

Run `make json-reads` to compare two filters on 4,096 events. Each event has 16 sensor readings.
[The generator](../tools/json_reads.py) changes only the last requested reading on half the rows.
Both filters must inspect all eight readings. SQLite 3.53.1 and the checked RattleSQL CLI returned
the same 2,048 ordered integer IDs.

| RattleSQL filter | Table page visits | Rows decoded | Median | Range |
| --- | ---: | ---: | ---: | ---: |
| Eight calls to `json_extract`, joined by AND | 589 | 4,096 | 231.99 ms | 196.18–261.79 ms |
| One `json_extract` with eight paths | 589 | 4,096 | 52.41 ms | 40.57–56.61 ms |

One call scans each document once and compares the resulting array as text. The separate calls
each parse the whole document and compare integers. Those filters are equivalent on this fixture.
A JSON number spelled `1.0` can compare equal to integer 1 while producing different array text.

These are seven warm runs per filter on a shared x86-64 Linux host, alternating order after a warmup
for each. Times include process startup and output. The runner checks the results after timing.
Page visits count requests to the reader. The OS may serve them from cache.

## Turso regression fixtures

The [overflow tests](../tests/test_turso.py) run the setup SQL from three
[pinned Turso cases](../third_party/turso/README.md) with 512-byte pages.
They compare all fields of 40, 521 and 521 rows respectively. One fixture has
62 columns and makes the record header itself cross into overflow storage.
These 1,082 rows are separate from the eight-size matrix.

## Skipping a 4 MiB BLOB

This optimization shipped in v0.2.0. Run `make projection` on Linux
with `strace`, or after `make proof` run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/projection.py`. To collect
the baseline, set that variable to an absolute v0.1.0 binary path and add
`--report-only` to the Python command.

[The experiment](../tools/projection.py) uses SQLite 3.53.1 to store one
row in a 4,206,592-byte file with 4 KiB pages. Its fields are an id, the
title Titan, a 4 MiB zero BLOB and the tail Saturn. Each query runs in a
fresh process. We compare the answer with SQLite, then count successful
read bytes for the database file only. The checked builds produced these results.

| SELECT list | v0.1.0 bytes | Projected bytes | Full pages read | 4-byte links read |
| --- | ---: | ---: | ---: | ---: |
| `*` | 4,206,692 | 4,206,692 | 1,027 | 0 |
| `title` | 4,206,692 | 8,292 | 2 | 0 |
| `tail` | 4,206,692 | 16,484 | 3 | 1,024 |
| `tail, title, title` | 4,206,692 | 16,484 | 3 | 1,024 |

Byte counts include the 100-byte file header. Full pages include the schema
and table root. The last two columns refer to the projected reader.
A field at the beginning can avoid the chain. A field after the BLOB still
needs its linked list, so the number of pages touched remains linear.
Reading only four bytes can still cause the OS to fetch an entire disk block.
This experiment measures requested bytes, without making a latency claim.

As in Turso's [HeaderColumns](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/btree.rs#L1254-L1275),
the reader calculates body intervals in physical order. It validates every
serial type and declared width, follows links only as far as required and
emits projected fields in SQL order. A visited page, even for one link, counts
toward cycle detection. Unvisited data can contain undetected errors. Use
SQLite's integrity checks when the goal is to validate the entire snapshot.

### Overflow arithmetic

The [`overflow_stop` contract](../wire/src/lib.rt) checks the exclusive end
of a single overflow interval for all machine-word inputs. If bytes remain
and usable space exceeds the four-byte pointer, the end strictly advances,
never passes the record length and uses all available data space unless
the record ends earlier. The clauses state additions as mathematical sums,
including cases where adding a full page to the offset would overflow a
machine word. The implementation subtracts first. Exhausted offsets and
unusable sizes leave the cursor unchanged.

`make proof-wire` checks the arithmetic. `make mutation` shortens a nonfinal
page by one byte and requires rejection on the full-page equation. On
512-byte pages the correct first interval starting at 39 ends at 547 when
the record is at least that long. The mutant ends at 546 for a longer record.
The contract does not establish page ownership, I/O correctness, or that a
chain is complete. Those assumptions are tested in the [reader](../tests/test_projection.py).

## Peak resident memory

`make footprint` uses Linux, a C compiler and Python's SQLite with
[dbstat](https://sqlite.org/dbstat.html). After `make proof`, reproduce
the checked run with `RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py`.
For the first column use the absolute path to the extracted v0.1.0 executable.

The [runner](../tools/footprint.py) creates a new million-row database with
**512-byte** pages, 80-byte BLOBs and five B-tree levels. This is a different
file from the 4 KiB scale test. SQLite 3.53.1's dbstat reports 204,076 table
pages. The second file is the 4 MiB single-row projection fixture above.

| Statement | v0.1.0 peak KiB | Projected reader with bitmap, peak KiB |
| --- | ---: | ---: |
| One id through five levels | 172 | 184 |
| Count a million rows | 2,308 | 312 |
| Stream a million ids | 2,092 | 312 |
| Full row with 4 MiB BLOB | 17,284 | 13,112 |
| Title before BLOB | 8,836 | 256 |
| Tail after BLOB | 8,836 | 184 |

Each cell is the median of three fresh CLI processes on Linux x86-64.
A [small C launcher](../tools/peak.c) uses wait4 to obtain the child's
peak RSS in KiB without inheriting the Python generator's high-water mark.
Scans still encode each result and write to /dev/null. We validate traversal
counts here. Separate comparisons check the field values. RSS varies with
the kernel, allocator and load. Small differences can be noise.

### A million labels, three results

On the [4 KiB fixture](#a-million-rows), each new label sorts ahead of
every earlier label. Once the heap fills, every remaining row replaces
one entry. The [previous reader](https://github.com/RattleSQL/RattleSQL/commit/12271f0)
hit the 65,536-row sort limit before returning a row.

```sql
SELECT id, label FROM events ORDER BY label DESC, id LIMIT 3;
```

The checked CLI returned `evt-999999`, `evt-999998` and `evt-999997` in order.
Increasing OFFSET changes which three labels come back and how many candidates
must stay in memory. All three runs decoded 1,000,000 records in 25,064 table
page visits, excluding the schema. SQLite 3.53.1 checked each answer.

| OFFSET | Candidates retained | Median peak RSS, KiB | Repeat, KiB |
| ---: | ---: | ---: | ---: |
| 0 | 3 | 1,944 | 2,008 |
| 4,093 | 4,096 | 2,848 | 2,912 |
| 65,533 | 65,536 | 16,104 | 16,176 |

Reproduce on Linux after `make proof` with
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --sort`.
The [same launcher](#peak-resident-memory) measures three fresh processes per offset in each run.
RSS includes the executable, allocator and scan buffers. The row, field and
payload limits apply to retained candidates.

### Two million candidates

The second part of `tools/footprint.py --sort` reads the same million labels twice.
The SELECT tagged A comes last, but wins every tie.

```sql
SELECT 'B' AS kind, id, label FROM events
UNION ALL SELECT 'A', id, label FROM events
ORDER BY label DESC, kind, id LIMIT 3 OFFSET 0;
```

The first page contains A and B for `evt-999999`, then A for `evt-999998`.
Each request decoded 2,000,000 rows in 50,128 data page visits. The runner
checks both traversals and compares all three rows with SQLite 3.53.1 and
the expected sequence of alternating labels.

| OFFSET | Candidates retained | Median peak RSS, KiB | Repeat, KiB |
| ---: | ---: | ---: | ---: |
| 0 | 3 | 1,940 | 2,060 |
| 4,093 | 4,096 | 2,916 | 3,040 |
| 65,533 | 65,536 | 15,960 | 15,960 |

Each median covers three fresh checked CLI processes on Linux x86-64.
The [Chinook search](cli.md#sorting-a-combined-result) uses the same sorter.

### Repeated prefixes

How much memory does UNION need when a million rows repeat a thousand keys?
The last part of `tools/footprint.py --sort` selects seven characters from each label.
A thousand records share each prefix from `evt-000` through `evt-999`.
The second SELECT scans the same table and sends 100,000 matches to the set operation.

```sql
SELECT substr(label,1,7) AS prefix FROM events
INTERSECT
SELECT substr(label,1,7) FROM events WHERE label LIKE 'evt-4%'
ORDER BY prefix DESC LIMIT 3;
```

| Operator | Distinct prefixes before LIMIT | First prefix | Median peak RSS, KiB |
| --- | ---: | --- | ---: |
| UNION | 1,000 | evt-999 | 2,200 |
| INTERSECT | 100 | evt-499 | 2,212 |
| EXCEPT | 900 | evt-999 | 2,176 |

Each query decoded 2,000,000 records in 50,128 data page visits. The runner compares
the page with SQLite 3.53.1 and checks both root traversals in three fresh checked CLI
processes on Linux x86-64. RSS includes the whole process. Changing the number of distinct
keys changes storage needs. This fixture never holds more than 1,000 keys.

### Counting eight million rows

The same query reads a million-row table eight times with `UNION ALL`.
Where you put LIMIT determines how many trees the reader visits.
Here is the two-scan version with the other six SELECTs omitted.

```sql
SELECT count(*) FROM (
  SELECT id FROM events
  UNION ALL SELECT id FROM events
  LIMIT 1000000 OFFSET 1000000
);
```

| Page | Count | Records decoded | Data page visits | Median peak RSS, KiB |
| --- | ---: | ---: | ---: | ---: |
| Inner LIMIT 0 | 0 | 0 | 0 | 1,636 |
| Inner LIMIT 1000000 | 1,000,000 | 1,000,000 | 25,064 | 1,852 |
| Inner LIMIT 1000000 OFFSET 1000000 | 1,000,000 | 2,000,000 | 50,128 | 1,836 |
| Outer LIMIT 1 | 8,000,000 | 8,000,000 | 200,512 | 1,852 |

An outer LIMIT 1 keeps the count. All eight scans have to finish to compute it.
The counter consumes rows as they arrive. Adding a sort or removing duplicates
can require a [buffer](#two-million-candidates).

Run `RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --compound` on Linux.
With `--compound 16`, the outer LIMIT 1 counted 16,000,000 records in 401,024 visits.
The three peak readings were 1,788, 1,852 and 1,964 KiB. The inner limits kept exactly
the same counts and visits as with eight SELECTs.

Each measurement uses three fresh checked CLI processes on x86-64 and 4,096-byte pages.
The runner compares counts with SQLite 3.53.1 and checks every traversal against `dbstat`.
Visits exclude the schema and include repeated pages. RSS covers the whole process.

### A million rows, one summary

On `main`, the checked reader keeps one accumulator per numeric aggregate.
This query reads the [million-row table](#a-million-rows) once.

```sql
SELECT count(label), count(*) FILTER (WHERE id <= 1000000),
       sum(id), avg(id), total(id), count(*) OVER ()
FROM events;
```

The IDs are the first million positive odd integers. Half are below the cutoff.
Their sum is 1,000,000,000,000. The last column counts one summary row.
At [7a8a37e](https://github.com/RattleSQL/RattleSQL/commit/7a8a37e)
both million-row queries hit the sort limit before returning a result.

| Input | Rows decoded | Table pages | Median peak RSS, KiB |
|---|---:|---:|---:|
| First 65,536 at 7a8a37e | 65,536 | 1,645 | 16,080 |
| First 65,536 on main | 65,536 | 1,645 | 1,828 |
| Full table on main | 1,000,000 | 25,064 | 1,836 |
| Subquery on main | 1,000,000 | 25,064 | 1,772 |

The first two runs add `WHERE id <= 131071` to the same SQL. The subquery
reads just the IDs, then computes COUNT, SUM, AVG and the window count.
Each row reports the median of three fresh checked CLI processes on x86-64
Linux. The [launcher](#peak-resident-memory) measures the whole process.
The page counts exclude the schema. SQLite 3.53.1 checked all answers.

Run `make proof` and then
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --summary`.
Pass `--baseline /path/to/older/rattlesql` to compare the smaller input.
`make summaries` checks both full scans and the labelled count through the CLI
and the file and image APIs in Python and Node. The memory table covers the CLI alone.

Bare columns, MIN and MAX of stored columns and list aggregates still need [buffer space](cli.md#inspect-and-query).
On a rowid table a summary can track [rowid bounds](indexes.md#resuming-an-import) as it scans.
DISTINCT can stream on a comparison or when [counting indexed values or rowids](#counting-distinct-tickets).
An inner sort or join keeps its own limits. Each copied subquery row can
contain up to 16 MiB of text and BLOBs, including repeated columns.

### Tracks by region

How many different tracks did each artist play in each region?
The same track can count once in the UK and once in the US.

```sql
SELECT artist, region, count(*), count(track), count(DISTINCT track),
       count(DISTINCT track) FILTER (WHERE rowid > 999996)
FROM plays GROUP BY artist, region ORDER BY artist, region;
```

| Artist | Region | Plays | With track | Distinct tracks | In last four plays |
| --- | --- | ---: | ---: | ---: | ---: |
| Echo | UK | 375,000 | 375,000 | 2 | 0 |
| Echo | US | 375,000 | 375,000 | 2 | 1 |
| Solo | NULL | 125,000 | 0 | 0 | 0 |
| Solo | UK | 125,000 | 125,000 | 1 | 1 |

The million plays in this unindexed table repeat eight combinations.
NOCASE groups Echo and ECHO. RTRIM groups the UK labels with and without
a trailing space. In the US, numeric track IDs `1` and `1.0` count once.
The reader at `116ea78` hit the row limit. The new reader keeps eight
rows and sorts them by artist and region. The [limits](cli.md#counting-unique-values)
still apply to the retained rows.

On SQLite 3.53.1 with 4 KiB pages, the checked CLI read all 4,756 table
pages once. Peak RSS was 2,352, 2,500 and 2,492 KiB in three runs,
excluding fixture creation and driver copies.

Run `make summaries` to compare the CLI, Python and Node with SQLite.
The [memory check](#tracks-per-artist) includes this query as `Regional`.

### Six matches in a million

Give each play a different track ID. How many distinct tracks did each
artist have in the first two plays and in the last four?

```sql
SELECT artist, count(*), count(track),
       count(DISTINCT track) FILTER (WHERE rowid > 999996),
       count(DISTINCT track) FILTER (WHERE rowid <= 2)
FROM plays GROUP BY artist ORDER BY artist;
```

| Artist | Plays | With track | Last four | First two |
| --- | ---: | ---: | ---: | ---: |
| First | 2 | 2 | 0 | 2 |
| Last | 500,000 | 500,000 | 4 | 0 |
| Middle | 499,998 | 499,998 | 0 | 0 |

The reader at `6fa0a0e` exhausted its 65,536 slots. On `main`, the
reader uses seven. Six hold qualifying tracks and one keeps the count
for Middle. For Last, the first qualifying track reuses the slot
that counted the preceding 499,996 plays.

On this unindexed SQLite 3.53.1 fixture with 4 KiB pages, the checked CLI
read all 4,163 table pages once. Peak RSS was 2,348, 2,348 and 2,264 KiB
in three runs, excluding fixture creation and driver copies. An unfiltered
distinct count would still exceed the [limit](cli.md#counting-unique-values).

Run `make summaries` to compare the CLI, Python and Node with SQLite.
The [same memory check](#tracks-per-artist) includes this query as `Sparse`.

### Tracks per artist

A million plays fit in eight exact artist and track pairs on this
unindexed table. The reader counts repeats as it scans, then sorts
those eight pairs by artist.

```sql
SELECT artist, count(*), count(track), count(DISTINCT track),
       count(DISTINCT track) FILTER (WHERE rowid <= 2),
       count(DISTINCT track) FILTER (WHERE rowid > 999996)
FROM plays GROUP BY artist ORDER BY artist;
```

| Artist | Plays | With track | Distinct tracks | In first two plays | In last four |
| --- | ---: | ---: | ---: | ---: | ---: |
| Band | 500,000 | 500,000 | 3 | 0 | 3 |
| Echo | 375,000 | 375,000 | 2 | 1 | 0 |
| Solo | 125,000 | 0 | 0 | 0 | 0 |

Band's numeric `1` and `1.0` count once. Text `'1'` and the blob `X'31'`
each add another track. NOCASE groups Echo with ECHO, while RTRIM ignores
the space at the end of `'Blue '`. Solo has only NULL tracks.

The checked CLI read all 3,898 table pages once on a SQLite 3.53.1
fixture with 4 KiB pages. Peak RSS was 2,260, 2,312 and 2,324 KiB in
three runs, excluding fixture creation and driver copies. The reader
still caps retained pairs at 65,536 and the input buffer at 16 MiB.

Run `make summaries` to compare the CLI, Python and Node with SQLite.
For peak memory, run `make proof` followed by
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --groups`.
See [limits](cli.md#counting-unique-values).

### Unique artists

How many artists and regions appear in a million plays? On `main`, the
reader answers both questions and two filtered counts in a single table
scan. Neither fixture has an index.

```sql
SELECT count(*), count(DISTINCT artist), count(DISTINCT region),
       count(DISTINCT artist) FILTER (WHERE rowid <= 2),
       count(DISTINCT region) FILTER (WHERE rowid > 999998)
FROM events;
```

| Column rules | Artists | Regions | Artists in first two plays | Regions in last two |
| --- | ---: | ---: | ---: | ---: |
| BINARY on both | 4 | 3 | 2 | 1 |
| NOCASE artist, RTRIM region | 3 | 2 | 1 | 1 |

The first two plays name `Echo` and `ECHO`. Only NOCASE treats them as one.
The final two plays add no new regions to the full count, but both still
qualify for the last count. The reader keeps the first four rows, which
contain all four artist spellings and both UK spellings, plus the first US
row. Later matches update the filters without taking another slot.

The checked CLI visited all 3,868 table pages once per SQLite 3.53.1
fixture with 4 KiB pages. Peak RSS in three runs was 2,452, 2,260 and
2,260 KiB for BINARY and 2,260, 2,324 and 2,324 KiB for NOCASE and RTRIM.
This excludes fixture creation and driver copies. Run `make summaries`
to compare the CLI, Python and Node with SQLite. After `make proof`, run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --groups`
for memory. See [limits](cli.md#counting-unique-values).

### Grouping by spelling

A million plays repeat eight artist and region pairs. The table declares
`artist TEXT COLLATE NOCASE` and `region TEXT COLLATE RTRIM`.
The reader on `main` sorts eight rows and returns six groups.

```sql
SELECT artist, region, count(*), count(DISTINCT artist), count(DISTINCT region),
       count(DISTINCT artist) FILTER (WHERE rowid <= 1)
FROM events GROUP BY artist, region ORDER BY artist, region;
```

| Artist spellings | Region spellings | Plays per group | Groups |
| --- | --- | ---: | ---: |
| `Echo`, `ECHO` | `'UK '`, `'UK'` | 250,000 | 1 |
| `Echo`, `ECHO` | `'US'` | 250,000 | 1 |
| `Écho`, `écho` | UK and US | 125,000 | 4 |

NOCASE folds ASCII letters only. RTRIM ignores trailing spaces, so the
first group returns the original `'Echo'` and `'UK '` from the first play.
Both distinct counts return 1 in every group. The filtered count is 1
only in the first group and 0 everywhere else.

Now load the same plays into two BINARY text columns. Apply the
collations only in GROUP BY so DISTINCT can count the original spellings.

```sql
SELECT artist, region, count(*), count(DISTINCT artist), count(DISTINCT region),
       count(DISTINCT artist) FILTER (WHERE rowid <= 1)
FROM events
GROUP BY artist COLLATE NOCASE, region COLLATE RTRIM
ORDER BY artist, region;
```

The first group still has 250,000 plays. It contains two artist spellings
and two region spellings. The filter sees only the first play, so its
distinct artist count is 1. In the US group, the same two artist spellings
share a single region spelling.

Both queries visited all 3,868 table pages once on their SQLite 3.53.1
fixtures with 4 KiB pages. Peak RSS covers the checked CLI alone and
excludes fixture creation and driver copies.

| Collations | Peak RSS in three runs (KiB) |
| --- | ---: |
| Declared on columns | 2,256 · 2,300 · 2,300 |
| Applied in GROUP BY | 2,428 · 2,364 · 2,300 |

Run `make summaries` to
compare the CLI, Python and Node with SQLite. After `make proof`, run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --groups`
for memory. See [limits](cli.md#grouping-by-spelling).

### Numeric ties

Should a group containing `1.0` and `1` return an integer or a REAL?
On this table scan, SQLite keeps the first value it sees. A million
readings repeat the same eight values in a column with no declared type.
The first four are `1.0`, `1`, `2` and `2.0`. The reader on `main` retains
eight rows for sorting and returns six groups, including REAL `1.0`
and integer `2` with 250,000 readings each.

```sql
SELECT reading, count(*), count(*) FILTER (WHERE rowid <= 8),
       count(DISTINCT reading) FILTER (WHERE rowid > 999998)
FROM events GROUP BY reading ORDER BY reading;
```

The last two readings are `9007199254740992.0` and `9007199254740993`.
Converting both to doubles would merge them. Each gets its own group
with 125,000 rows and a 1 in the last column.

The checked CLI read all 3,465 table pages once on a SQLite 3.53.1
fixture with 4 KiB pages. Peak RSS was 2,360, 2,296 and 2,360 KiB in
three runs, excluding fixture creation and driver copies.
Run `make summaries` for the CLI, Python and Node comparisons.
After `make proof`, run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --groups`
to measure memory.

### Ten labels

A million events have ten distinct labels. Some look identical when
printed. Text `'a'` and BLOB `X'61'` contain the same byte, but SQLite
groups them separately. An empty string, an empty BLOB and NULL form
three more groups. The remaining labels are `A`, `雪` and two strings
that differ after an embedded zero, plus the BLOB `X'FF00'`.

```sql
SELECT label, count(*), count(label),
       count(DISTINCT label) FILTER (WHERE rowid > 999995)
FROM events GROUP BY label ORDER BY label;
```

Each group contains 100,000 rows. The last five events include NULL,
so only four groups return 1 in the last column. The reader on `main`
keeps ten rows for sorting. A repeated label uses no extra key storage.
The 16 MiB input limit still applies to retained payloads.

Add a channel to each event. Each of the four channel values (NULL, −1,
0 and 1) occurs 25,000 times with each label. The reader now sorts 40
rows. Only the nine non-NULL labels on the NULL channel score 1 in the
last column.

```sql
SELECT channel, label, count(*), count(label), count(channel),
       count(DISTINCT label) FILTER (WHERE channel IS NULL)
FROM events GROUP BY label, channel ORDER BY channel, label;
```

What if both columns contain text and BLOBs? Each source is one of
`''`, `'a'`, `X''` and `X'61'`. The first 40 events cover every pair once.
All 40 groups survive. The last column returns 25,000 for each of the
four groups with a NULL label and zero for the rest.

```sql
SELECT label, source, count(*),
       count(DISTINCT label) FILTER (WHERE rowid <= 40),
       count(source) FILTER (WHERE label IS NULL)
FROM events GROUP BY source, label ORDER BY label, source;
```

Each query read all 2,982 table pages once on the same SQLite 3.53.1
fixture with 4 KiB pages. Peak RSS covers the checked CLI alone and
excludes fixture creation and driver copies.

| Group by | Rows to sort | Peak RSS in three runs (KiB) |
| --- | ---: | ---: |
| Label | 10 | 2,364 · 2,300 · 2,300 |
| Label and channel | 40 | 2,300 · 2,424 · 2,332 |
| Label and source | 40 | 2,300 · 2,276 · 2,348 |

Run `make summaries` to compare the checked CLI, Python and Node with
SQLite on the same file. Measure native peak memory with
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --groups`
after `make proof`.

### Eight buckets without an index

A million events share seven integer keys and NULL. Each bucket contains
125,000 rows. In the NULL bucket, `count(bucket)` returns zero while
`count(label)` returns 62,500 and `count(payload)` returns 93,750.
Every non-NULL label is an empty string and every non-NULL payload is
an empty BLOB. Both count as values.

```sql
SELECT bucket, count(*), count(bucket), count(label), count(payload),
       count(label) FILTER (WHERE rowid <= 250000),
       count(label) FILTER (WHERE rowid > 250000),
       count(DISTINCT bucket),
       count(DISTINCT bucket) FILTER (WHERE label IS NOT NULL)
FROM events GROUP BY bucket ORDER BY bucket;
```

The first two filters split the NULL bucket’s labels into 15,625 early and
46,875 later entries. The last two counts show which buckets have labels.

| Bucket | Distinct keys | Distinct keys with a label |
| --- | ---: | ---: |
| NULL | 0 | 0 |
| Each of −3, −2, −1 | 1 | 1 |
| Each of 0, 1, 2, 3 | 1 | 0 |

The NULL bucket has labels, but `count(DISTINCT bucket)` skips NULL.
Buckets 0 through 3 have no labels and still appear in the result.

On `main` the reader evaluates each filter before reusing the row’s
fields as counters. Only eight rows need sorting.
The sort limit stays at 65,536 rows.

Add a second key to split each bucket across four channels.

```sql
SELECT channel, bucket, count(*), count(channel), count(DISTINCT bucket),
       count(label) FILTER (WHERE payload IS NULL)
FROM events GROUP BY bucket, channel ORDER BY channel, bucket;
```

Each of the 32 pairs has 31,250 events. For the pair where both keys are
NULL, the last four columns are `31250, 0, 0, 31250`. Every event in that
group has a label and lacks a payload.

The checked CLI visited all 2,911 table pages once per query (4 KiB pages,
SQLite 3.53.1). Peak RSS excludes fixture creation and driver copies.

| Group by | Rows sorted | Peak RSS in three runs (KiB) |
| --- | ---: | ---: |
| Bucket | 8 | 2,352 / 2,188 / 2,296 |
| Bucket and channel | 32 | 2,352 / 2,224 / 2,288 |

Run `make summaries` for the checked CLI, Python and Node comparison with SQLite.
Use `RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --groups`
after `make proof` to measure the native process on Linux.

### Two groups

Split [a million events](#a-million-rows) at ID 49,999. The IDs are odd, so 25,000
events fall on or before the cutoff. The checked CLI, Python and Node return
`[0,975000]` and `[1,25000]` with parameters `[49999, 1999999]`, matching SQLite 3.53.1.

```sql
SELECT id <= ? AS early, count(*) FROM events
WHERE id <= ? GROUP BY 1 ORDER BY 1;
```

The old reader sorted every input row and refused the 65,537th. On `main`, the
reader increments one of three counters for false, true or NULL, then discards the
row. Only groups that occurred appear in the result. The scan still reads every
qualifying event.

| Checked CLI | Input rows | Table pages | Peak RSS (KiB) |
| --- | ---: | ---: | ---: |
| [2b5b3d4](https://github.com/RattleSQL/RattleSQL/commit/2b5b3d4) | 65,536 | 1,645 | 22,052 |
| [4b88312](https://github.com/RattleSQL/RattleSQL/commit/4b88312) | 65,536 | 1,645 | 1,900 |
| 4b88312 | 65,537 | 1,645 | 1,972 |
| 4b88312 | 1,000,000 | 25,064 | 2,048 |

Memory is the median of three Linux process peaks with literal bounds. It excludes
fixture creation and SDK copies. Run `make summaries` for the bound query through
all three clients, including a check against two filtered counts. For memory,
save the earlier checked CLI and run the following on the same machine.

```sh
make proof
RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --groups --baseline /path/to/earlier-cli
```

### Five aggregates per group

This query puts 725,000 events in the middle group. None of them pass the
filter on `count(label)`. The group still contributes a row, including that zero.

```sql
SELECT id BETWEEN 50001 AND 1500000 AS middle, count(*),
       count(label) FILTER (WHERE id <= 49999), sum(id), avg(id), total(id)
FROM events GROUP BY 1 ORDER BY 1;
```

| Middle | Rows | Filtered labels | Sum of IDs |
| --- | ---: | ---: | ---: |
| 0 | 275,000 | 25,000 | 438,125,000,000 |
| 1 | 725,000 | 0 | 561,875,000,000 |

On `main`, both queries above read 25,064 table pages once. Repeating the
[measurement](#two-groups) with the five aggregates enabled gave a median
peak RSS of 2,040 KiB for the original count and 1,928 KiB for this query.
The small difference varies between runs. Both use a fixed number of
accumulators per group. `make summaries` checks every result and type against
SQLite 3.53.1 through the CLI, Python and Node on the same snapshot.

### Two comparisons

Three IDs from a million events appear on a list. Two fall in the middle range.
The list also contains a duplicate and a NULL, so every other ID has an unknown
membership result.

```sql
SELECT id IN (1,50001,NULL,50003,1) AS picked,
       id BETWEEN 50001 AND 1500000 AS middle,
       count(*), count(label) FILTER (WHERE id<=49999), sum(id)
FROM events GROUP BY 2,1 ORDER BY 1,2;
```

| Picked | Middle | Rows | Filtered labels | Sum of IDs |
| ---: | ---: | ---: | ---: | ---: |
| NULL | 0 | 274,999 | 24,999 | 438,124,999,999 |
| NULL | 1 | 724,998 | 0 | 561,874,899,996 |
| 1 | 0 | 1 | 1 | 1 |
| 1 | 1 | 2 | 0 | 100,004 |

Each flag can be 0, 1 or NULL. The reader keeps up to nine sets of totals and
returns only the four it used here. The checked CLI visited 25,064 table pages
and decoded 1,000,000 rows. Median peak RSS was 1,932 KiB across
[three Linux runs](#two-groups), excluding the fixture and SDK copies.

`make summaries` compares both driver paths and the CLI with SQLite 3.53.1.
Three grouping keys and DISTINCT on ordinary columns within these groups still use the
65,536-row sort buffer. [Try](https://rattlesql.dev/coverage.html#playlist-lengths)
the two comparisons on eleven songs.

### First and last IDs in each group

The same four groups can keep the IDs on either side of a cutoff. Each
filter can leave one side empty. For the two picked events in the middle
range, the previous ID is 50,001 and the next one is 50,003.

```sql
SELECT id IN (1,50001,NULL,50003,1) AS picked,
       id BETWEEN 50001 AND 1500000 AS middle,
       min(id), max(id),
       max(id) FILTER (WHERE id <= 50001) AS previous_id,
       min(id) FILTER (WHERE id > 50001) AS next_id
FROM events GROUP BY 2,1 ORDER BY 1,2;
```

At `8912832` this hit the 65,536-row limit. The checked CLI now scans all
1,000,000 rows on 25,064 table pages, tracking four signed IDs per group.
Median peak RSS was 2,216 KiB across [three Linux runs](#two-groups).
Add `HAVING next_id IS NULL` before ORDER BY to keep only the group
containing ID 1. Run `make summaries` for the CLI, Python and Node checks.

### Counting distinct tickets

One ticket is missing. How many different tickets are there?

```sql
SELECT count(DISTINCT ticket), count(ticket), count(*) FROM events;
```

The checked CLI at `5bd9a9c` hit the 65,536-row sort limit on the first three
queries below. The fourth hit that limit at `0eed954`.
On main the CLI, Python and Node read the same million-event
fixture as SQLite 3.53.1, using one index pass for each query.

| Query | Result | Entries decoded | Index pages | Median peak RSS, KiB |
| --- | --- | ---: | ---: | ---: |
| Tickets | 999999, 999999, 1000000 | 1,000,000 | 2,930 | 2,116 |
| Same counts for category | 1024, 965518, 1000000 | 1,000,000 | 2,644 | 2,108 |
| Categories 256–383, split at ID 370 | 111, 128, 120743 | 120,743 | 328 | 2,168 |
| Event share after ID 990,000 | 1024, 10000, 0.01, 0.5 | 1,000,000 | 2,644 | 2,180 |
| Categories 256–383, share after ID 370 | 120632, 120632/120743, 2 | 120,743 | 328 | 2,056 |
| Categories 256–383, category count and ID bounds | 128, 256, 999807 | 120,743 | 328 | 1,992 |
| Same range, event count and ID bounds | 120743, 256, 999807 | 120,743 | 328 | 2,176 |
| Categories, ID bounds for all events and for missing categories | 1024, 1, 1000000, 29, 999978 | 1,000,000 | 2,644 | 2,168 |

The third query counts distinct categories with an event at or before ID 370,
then those with a later event, then all events in the range. A category
can appear in both counts. The two filters keep independent state.

The fourth query counts distinct categories, sums `id > 990000` and averages that
comparison with and without DISTINCT. Only 1% of events pass. The two distinct
answers, 0 and 1, average to 50%. See the [Chinook example](indexes.md#one-track-left).

The fifth query uses the same category range as the third. It counts
events after ID 370, calculates their share and counts distinct answers.
The checked CLI at `e968bd2` read **4,529 table pages** and decoded all
one million rows. On main it reads **328 index pages** and decodes just
the 120,743 entries in range. Both return the same row.

```sql
SELECT sum(id > 370), avg(id > 370), count(DISTINCT id > 370)
FROM events WHERE category BETWEEN 256 AND 383;
```

The three queries with ID bounds hit the sort limit at `ee6bd77`. Each MIN or MAX now
keeps one signed ID across categories. A missing category contributes no
distinct value, but the event still has an ID. The first such event is 29.

```sql
SELECT count(DISTINCT category), min(id), max(id),
       min(id) FILTER (WHERE category IS NULL),
       max(id) FILTER (WHERE category IS NULL)
FROM events;
```

### Counting distinct rowids

```sql
SELECT count(DISTINCT category), count(DISTINCT id)
FROM events WHERE category BETWEEN 256 AND 383;
```

At `9040e7d` the reader hit the 65,536-row sort limit. A single scan of this
index visits each event once, so the second count needs no set of IDs.
The CLI, Python and Node matched SQLite 3.53.1 on the same million events.

| Counts | Result | Entries decoded | Index pages | Median peak RSS, KiB |
| --- | --- | ---: | ---: | ---: |
| Categories and IDs in range | 128, 120743 | 120,743 | 328 | 1,964 |
| IDs after 370 and all IDs in range | 120632, 120743 | 120,743 | 328 | 1,992 |
| All IDs, categories and IDs with no category | 1000000, 1024, 34482 | 1,000,000 | 2,644 | 2,168 |

The last query uses `count(DISTINCT id) FILTER (WHERE category IS NULL)`.
It counts 34,482 events that contribute nothing to the category count.

### Counting the group key

```sql
SELECT category, count(DISTINCT category), count(DISTINCT id),
       count(DISTINCT category) FILTER (WHERE id <= 370)
FROM events GROUP BY category ORDER BY category LIMIT 5;
```

At `6f75d4a` this hit the input limit. Each count now tracks whether a non-NULL
key has passed its filter in the current group. The first two rows show the difference. The NULL group has 34,482 IDs and
no category. Category 0 has 943 IDs but none in the first 370 events.
The checked CLI, Python and Node matched SQLite on all five rows. A full pass
read 1,000,000 entries on 2,644 pages. Median peak CLI memory was 2,036 KiB.

With `HAVING count(*) IN (NULL, 34482, 943, 943)` the first five groups are
NULL and categories 0 through 3. The checked CLI made the same 2,644 visits
and used 1,996 KiB median peak memory over three fresh Linux x86-64 runs.
Which categories have no ID in the first 370 events? Testing the filtered
minimum with `IS ?` bound to NULL returned 0, 29, 58, 87 and 116 on the first
page. The scan again used 1,996 KiB median peak memory.

Run `make proof summaries`, then `RATTLESQL_BIN=bazel-bin/rattlesql make indexes`
to compare with a SQLite table scan. For memory, run
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --index-groups`.
The medians cover three fresh CLI processes on Linux x86-64. Page counts
exclude schema reads and use 4 KiB pages.

### A million groups

To see how much memory a deep page needs, give each event a different ticket.
One ticket is NULL. The rest run from 1 to 999,999. These five rows come
after 999,995 groups.

```sql
SELECT ticket, count(*) AS n FROM events
GROUP BY ticket HAVING n >= 1
ORDER BY ticket DESC LIMIT 5 OFFSET 999995;
```

The last five tickets are 4, 3, 2, 1 and NULL, each with a count of one.
In ascending order the last five start at 999,995. A separate index on
category gives the [same events](indexes.md#counting-tracks-per-album)
1,025 groups of different sizes.

| Query | Groups returned | Index pages | Median peak RSS, KiB |
| --- | ---: | ---: | ---: |
| All categories | 1,025 | 2,644 | 2,172 |
| Last tickets in ascending order | 5 | 2,930 | 1,912 |
| Last tickets in descending order with HAVING | 5 | 2,930 | 2,044 |
| Largest batches after skipping two | 5 | 2,855 | 1,916 |
| Categories 256–383, ascending | 5 | 328 | 2,044 |
| Categories 256–383, descending | 5 | 328 | 2,044 |
| Same descending page with minimum and maximum rowids | 5 | 328 | 2,044 |
| Same descending page with three filters | 5 | 328 | 2,052 |
| Same page with comparisons, including DISTINCT | 5 | 328 | 2,044 |
| Categories 256–383 with WHERE id <= 370, descending | 5 | 328 | 2,044 |
| Categories 256–383 with a running total, descending | 5 | 328 | 2,044 |

The first four queries read all one million entries. The last seven decode
120,743 entries across 128 categories. Each skips two groups and returns five.
All except the rowid WHERE query require at least 944 events per group. The input buffer limit stays at
65,536 rows. For a plain page in index order the reader skips complete
groups after HAVING and retains only the page. It keeps checking the index
after the fifth result. A cancelled scan or a bad key order returns no partial page.

The filters split each count at event ID 370 and find the last ID at or below that cutoff.
Categories 373 and 371 have no early events. Both return zero, 944 and NULL.
Category 366 has a single early event, so its results are one, 943 and 366.

For categories 373 and 371, `sum(id <= 370)` is zero and `count(id <= 370)`
is 944. Every comparison is false. Adding `FILTER (WHERE id <= 370)`
removes every input. The filtered sum is NULL and the filtered total is 0.0.
For category 366, `avg(id <= 370)` gives 1/944 and the filtered total is 1.0.
With DISTINCT, the average for 366 jumps to 0.5. Each of the two answers
contributes once. Categories 373 and 371 still average 0.0.

On the separate million-event table in `make summaries`, the CLI, Python and
Node each evaluated `id > 49999` in one pass. SUM gave 975,000, COUNT gave
1,000,000, AVG gave 0.975 and TOTAL gave 975000.0. The same query counted
two distinct answers with an average of 0.5.

With `WHERE id <= 370` only early events reach the groups. Categories 373 and 371
disappear. OFFSET skips 370 and 369, leaving 368 through 364 on the page.

The running total needs all 39 groups that pass HAVING. It adds counts in
ascending order before returning the page in descending order. Category 373
comes first on the page and 37th in the window, so its total is 37 × 944 = 34,928.

What if the largest groups come last? The first 99,990 batches have 10 events
each. Four more have 25 each. This query needs the seven best candidates.

```sql
SELECT batch, count(*) AS n FROM events
GROUP BY batch HAVING n >= 10
ORDER BY n DESC, batch DESC LIMIT 5 OFFSET 2;
```

Every new batch can replace an earlier one. After skipping the two winners,
the result starts with batches 99,992 and 99,991 at 25 events apiece,
then 99,990, 99,989 and 99,988 at 10 each. The reader keeps seven groups in
a heap, sorts those seven, then returns the last five.

```sh
make proof
RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --index-groups
make summaries
```

The [fixture](../tools/indexes.py) uses SQLite 3.53.1 and 4 KiB pages.
The table reports data page visits and three Linux runs per query with the
checked CLI. Peak memory excludes the fixture generator and the drivers.
`make summaries` checks the paged queries through the CLI, Python and Node.

### Five tickets after 999,255 groups

Each ticket has one event. Remove 370 events at each end of the ID range,
then ask for the last five tickets in descending order.

```sql
SELECT ticket FROM events
GROUP BY ticket
HAVING count(*) FILTER (WHERE id > 370) IN (NULL, 1)
   AND min(id) FILTER (WHERE id > 999630) IS NULL
ORDER BY ticket DESC LIMIT 5 OFFSET 999255;
```

The first count is zero or one. One matches even with NULL in the list.
The minimum stays NULL until the event ID exceeds 999,630.
That leaves 999,260 groups. The checked CLI, Python and Node returned
**374, 373, 372, 371, 370**. One scan read all 1,000,000 entries across
2,930 index pages. Only the five results need to fit the 65,536-row buffer.
The checked CLI used 1,992 KiB median peak memory over three runs.

The [same checks](#a-million-groups) also rank categories by the number
of events after ID 370, keeping categories with events on both sides.
The first five keys are NULL, 5, 7, 9 and 14. The checked CLI visited
2,644 pages and used 1,916 KiB median peak memory.

### Comparing counts across a million rows

How many groups survive if each side of HAVING counts different events?
Here every ticket occurs once. Skipping the first 370 events leaves 999,630 groups.

```sql
SELECT ticket FROM events GROUP BY ticket
HAVING count(*) FILTER (WHERE id > 370) > count(*) FILTER (WHERE id <= 370)
ORDER BY ticket DESC LIMIT 5 OFFSET 999625;
```

The last five tickets are **4, 3, 2, 1, NULL**. The checked CLI read all
1,000,000 entries on 2,930 index pages once. It kept the requested five rows
within the existing 65,536-row limit. Peak RSS was 2,004 KiB (median of three).

The last page can span two disjoint ranges. Keep IDs 371 through 999,995
and the final three IDs. Only the second condition admits the NULL ticket.

```sql
SELECT ticket FROM events GROUP BY ticket
HAVING min(id) FILTER (WHERE id > 370) <= 999995 AND count(ticket) > 0
    OR count(*) FILTER (WHERE id <= 999997) = 0
ORDER BY ticket DESC LIMIT 5 OFFSET 999623;
```

The answer is **6, 5, 2, 1, NULL**. Tickets 4 and 3 fall in the gap. Page
visits stayed at 2,930 and median peak RSS was 2,040 KiB.

What happens when both ranges have to exclude NULL? Change the HAVING clause
and reduce the offset by one to keep the last five results.

```sql
HAVING (min(id) FILTER (WHERE id > 370) <= 999995
    OR count(*) FILTER (WHERE id <= 999997) = 0)
   AND count(ticket) > 0
ORDER BY ticket DESC LIMIT 5 OFFSET 999622
```

Now the page is **7, 6, 5, 2, 1**. Removing the NULL ticket brings ticket 7
back onto the last page. Median peak RSS was 2,004 KiB. A separate test
uses NOT around the excluded gap. The first 370 filtered minima are NULL,
so reversing the comparison still excludes those groups. That query returns
**6, 5, 2, 1, NULL** at offset 999,623 with the same median peak RSS.
Both queries visited all 2,930 pages once.

For categories, compare the two counts at ID 499,990 and rank by the later
count. Categories 284, 286, 295, 304 and 313 tie with 473 later events and
471 earlier ones. That scan visited 2,644 index pages and used 2,004 KiB
median peak RSS.

Which categories appear in the last five events?

```sql
SELECT category, count(*) FILTER (WHERE id > 999995) AS hits
FROM events GROUP BY category HAVING hits ORDER BY category LIMIT 5;
```

Categories 572 through 576 each occur once. The other groups have zero
hits and a NULL minimum event ID after the cutoff. This page crosses the gap.

```sql
SELECT category FROM events GROUP BY category
HAVING min(id) FILTER (WHERE id > 999995) IS NOT TRUE
   AND NOT count(*) FILTER (WHERE id > 999995)
ORDER BY category LIMIT 5 OFFSET 570;
```

The result jumps from **569, 570, 571** to **577, 578**. Each query visited
2,644 index pages. Median peak RSS was 2,004 and 2,040 KiB respectively.

### Using a ticket number in HAVING

One ticket in a million has a NULL number. Every group has one event,
so comparing the ticket number to the count excludes ticket 1.

```sql
SELECT ticket FROM events GROUP BY ticket
HAVING ticket > count(*) OR ticket IS NULL
ORDER BY ticket DESC LIMIT 5 OFFSET 999994;
```

The final page is **5, 4, 3, 2, NULL**. You can also filter on a key
that never appears in the result. Skip tickets 3 through 6 and ask
for the first event ID in each remaining group.

```sql
SELECT min(id) FROM events GROUP BY ticket
HAVING ticket NOT BETWEEN 3 AND 6 OR ticket IS NULL
ORDER BY ticket DESC LIMIT 5 OFFSET 999991;
```

Tickets 8, 7, 2, 1 and NULL map to events 999,992, 999,993, 999,998, 999,999
and 1,000,000. Each query read 1,000,000 entries on 2,930 index pages in
one pass. Median peak RSS was 1,912 and 1,876 KiB respectively.

`make summaries` compares all nine pages with SQLite 3.53.1 through the CLI,
Python and Node. Repeat the [memory measurement](#a-million-groups) with
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --index-groups`
on Linux x86-64. All nine queries read only the index. Page counts exclude schema visits.

### A million text codes

Can an empty string and NULL both survive a long OFFSET? Give each of a million
events a unique code. The last two events have an empty string and NULL.
The others run from `T999999` down to `T000002`.

```sql
SELECT code FROM events GROUP BY code
HAVING code NOT IN ('T000003','T000005') OR code IS NULL
ORDER BY code DESC LIMIT 5 OFFSET 999993;
```

The last page contains **T000006, T000004, T000002, '', NULL**. Now match
a prefix, keep the missing code and return only the event IDs.

```sql
SELECT min(id) FROM events GROUP BY code
HAVING code LIKE 't00000_' OR code IS NULL
ORDER BY code DESC LIMIT 5 OFFSET 4;
```

This time the page ends with event 999,998 followed by 1,000,000.
The empty string on event 999,999 fails the pattern.

Now exclude 999,993 adjacent codes. The two ends of the index meet
on one result page.

```sql
SELECT code FROM events GROUP BY code
HAVING code NOT BETWEEN 'T000004' AND 'T999996' OR code IS NULL
ORDER BY code DESC LIMIT 5 OFFSET 2;
```

The result jumps from **T999997** to **T000003**, then T000002, '' and NULL.
Each query visited all 3,919 pages of the covering index once and decoded
one million entries. HAVING filters completed groups, so even this large
exclusion saves no page reads.

| Query | Median peak RSS | Three runs (KiB) |
| --- | ---: | --- |
| NOT IN | 2,032 KiB | 2,052 / 2,032 / 2,008 |
| LIKE on the hidden key | 2,136 KiB | 2,052 / 2,136 / 2,136 |
| NOT BETWEEN | 1,992 KiB | 2,008 / 1,904 / 1,992 |

Measurements use the checked CLI on Linux x86-64 and 4 KiB pages.
The 65,536-row sort buffer limit still applies to plans that need it.

Run `make summaries` for comparisons with SQLite 3.53.1 through the CLI, Python
and Node. Repeat the [memory measurement](#a-million-groups) with
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --index-groups`.
Page counts exclude schema visits.

### Five groups from three index pages

Moving a positive range into WHERE lets the reader [seek both ends](indexes.md#ten-out-of-a-million)
before grouping. Each page below contains five codes in descending order.
The T4 query returns individual entries. The other five group by code.
All six use the same million rows, 4 KiB pages and ascending index on code.

| WHERE condition | Offset | Entries decoded | First and last codes | Peak RSS in three runs (KiB) |
| --- | ---: | ---: | --- | --- |
| `code BETWEEN 'T444440' AND 'T444449'` | 5 | 10 | T444444 to T444440 | 1,956 / 1,956 / 2,020 |
| `code >= 'T44444' AND code < 'T44445'` | 5 | 10 | T444444 to T444440 | 2,084 / 2,084 / 2,084 |
| `code <= 'T444449' AND code > 'T444439'` | 5 | 10 | T444444 to T444440 | 2,084 / 2,084 / 2,020 |
| [T4 except one ID](indexes.md#skipping-a-result-before-offset) | 4 | 10 | T499994 to T499990 | 2,084 / 1,956 / 1,948 |
| `code < 'T000010'` | 4 | 9 | T000005 to `''` | 2,148 / 2,020 / 2,084 |
| `code <= 'T000010'` | 4 | 10 | T000006 to T000002 | 2,212 / 2,148 / 2,212 |

Each query visited **three index pages** excluding the schema. The first
three all select the same ten codes, including the half-open prefix search.
Median peak RSS ranged from 1,956 to 2,212 KiB. Linux x86-64 `wait4` measures the
checked CLI process. Fixture creation and driver memory are excluded.

Run `make text-seeks` to compare the CLI, Python and Node with SQLite 3.53.1.
Repeat the memory check with
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --index-groups`.

### Grouping by two text comparisons

On the [same million events](#a-million-text-codes), how many codes land
exactly on the first value in the range?

```sql
SELECT code BETWEEN 'T000004' AND 'T999996' AS inside,
       code > 'T000004' AS later, count(*)
FROM events GROUP BY 1,2 ORDER BY 1,2 LIMIT 5 OFFSET 0;
```

| Inside | Later | Events |
| --- | --- | ---: |
| NULL | NULL | 1 |
| 0 | 0 | 3 |
| 0 | 1 | 3 |
| 1 | 0 | 1 |
| 1 | 1 | 999,992 |

One event is inside and no later than the first value. The empty string
is one of three codes before it. Only the missing code gets two NULLs.

The grouped query read **6,511 table pages**. A separate summary used
**3,919 index pages** to count distinct codes and both sides of the range.

```sql
SELECT count(DISTINCT code),
       sum(code BETWEEN 'T000004' AND 'T999996'),
       sum(code NOT BETWEEN 'T000004' AND 'T999996'),
       count(code > 'T000004')
FROM events;
```

That returns 999,999 distinct codes, 999,993 inside, six outside and 999,999
known comparisons. Both queries decoded a million entries. Median peak RSS
was **2,260 KiB** for each (three checked CLI runs, Linux x86-64, 4 KiB pages,
schema visits excluded from page counts). Repeat with `make summaries`
and `RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --index-groups`.
The CLI, Python and Node results matched SQLite 3.53.1.

### Distinct pairs

Which combinations occur? This query returns three rows on every prefix in
the table. No ID is both early and late.

```sql
SELECT DISTINCT id<=49999 AS early, id>99999 AS late
FROM events WHERE id<=131071 ORDER BY 1,2;
```

| Input rows | Last ID | Table pages | Earlier peak KiB | Current peak KiB |
| ---: | ---: | ---: | ---: | ---: |
| 65,536 | 131,071 | 1,645 | 21,792 | 1,904 |
| 65,537 | 131,073 | 1,645 | Refused | 1,856 |
| 1,000,000 | 1,999,999 | 25,064 | Refused | 2,060 |

The [earlier CLI](https://github.com/RattleSQL/RattleSQL/commit/2b5b3d4)
buffered the input and stopped at the 65,536-row limit. On `main`, a bit records
each observed pair. The reader keeps the first occurrence, drops the source
values and still checks every remaining row. A late error prevents any output.

Run the [group measurements](#two-groups) with that earlier checked CLI as
`--baseline`. Peak RSS is the median of three checked CLI runs on Linux.
The [test](../tools/footprint.py) uses SQLite 3.53.1 as the reference and
excludes setup and SDK copies. `make summaries` checks the CLI, Python and Node
on the [selection and range](#two-comparisons) above. DISTINCT returned exactly
the same four keys as GROUP BY in one pass over 25,064 pages.

### Correlated subqueries

Run `make membership` on Linux. For the checked CLI, run `make proof` and then
`RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/footprint.py --membership`.
The [fixture](../tools/footprint.py) has 65,536 items and 65,536 picks.
Each item belongs to one of 4,096 groups. Every eighth group has no picks.
Others have repeated keys or NULLs. SQLite has an index for its reference queries.

| Test on each item | Items returned by count | Median peak KiB |
| --- | ---: | ---: |
| Group has a pick (EXISTS) | 57,344 | 1,584 |
| Key in the group's picks (IN) | 27,747 | 2,608 |
| Key absent with no ambiguity (NOT IN) | 8,192 | 2,608 |

All three queries matched SQLite 3.53.1 and 3.46.1. Each RattleSQL run decoded 131,072 records
and visited 400 data pages of 4 KiB, excluding schema reads. The runner checks both roots
against dbstat. The memory figures use the same three-process method above with SQLite 3.53.1
as fixture producer. NULL makes some comparisons unknown, so IN and NOT IN counts need not sum
to the number of items. The [limit test](../tests/test_join.py) rejects a 65,537th inner row.

### Matching titles

The second fixture in `make membership` holds 65,536 distinct titles per table.
For half the pairs, only the case of the first four letters differs. The other
half also have a trailing exclamation mark. Reverse the two tables to change
the left column’s collation.

| Left column | Matches | Records decoded | Data pages | Median peak KiB |
|---|---:|---:|---:|---:|
| catalog.title (NOCASE) | 32,768 | 131,072 | 581 | 5,140 |
| imports.title (BINARY) | 0 | 131,072 | 581 | 5,076 |

Both counts matched SQLite 3.45.1, 3.46.1 and 3.53.1. The memory figures come
from three processes per query with the checked CLI and a SQLite 3.53.1 fixture.
The reader scans each table once. It moves the inner keys into a sorted set and
probes it for each outer row. Before deduplication, 16 MiB of text and BLOBs fit.
[One more identical 1 MiB BLOB](../tests/test_join.py) exceeds the limit.

### What consumes memory?

The old reader kept a set entry per visited page. In v0.2.0 each touched
group of 64 pages uses a map entry containing one bitmap word. The scan
above uses 3,189 words for 204,076 consecutive pages, plus map overhead.
Duplicate page checks still apply across group boundaries, including
four-byte link reads. Sparse access can cost one entry per page. A point
lookup allocates nothing for groups it never visits.

The reader also holds the schema, current traversal path, record header,
selected fields and JSON for one output row. It retains one overflow page
while assembling a field. A selected BLOB still costs space proportional
to its size and its hex encoding. Neither resident memory nor the number
of page visits has a universal constant bound.

## Streaming through the drivers

On one Linux x86-64 host, collecting 8,192 rows in Node 24.22.3 took
**157.9 ms** with one callback per row and **9.1 ms** with batched
`query`. For a single row the two calls took about the same time.

Run `make bindings-bench` to compare both methods in one process.
SQLite 3.53.1 writes a disposable table with signed integers, UTF-8 text
and real prices on 4 KiB pages. The [Python](../tools/driver_bench.py)
and [Node](../bindings/node/bench.js) consumers check results and types
before timing the unproved library. Each timed call opens the warm file,
prepares SQL and converts all returned fields.

| Operation | Rows | Python visit | Node visit | Node collect | Node query |
| --- | ---: | ---: | ---: | ---: | ---: |
| Point | 1 | 20.1 | 197.9 | 197.1 | 197.6 |
| Early stop | 1 | 17.0 | 190.6 | — | — |
| Scan | 8,192 | 20,830.7 | 155,610.3 | 157,900.7 | 9,054.9 |

All times are median microseconds per call with CPython 3.12.14 and
Node 24.22.3. Each of seven samples averages 50 calls for a single row or
one full scan. Python runs first. Node alternates the order of its tests.
On Node 22.14.0 the same full scan took 168.9 ms to collect individually
and 9.2 ms with `query`.

- **Visit** counts rows and can stop after the first. The point query binds
  one rowid. The early stop cancels an ordered scan inside the callback.
- **Collect** uses the [original implementation](https://github.com/RattleSQL/RattleSQL/blob/6994286/bindings/node/index.js).
  It appends rows in a JavaScript callback and returns them with column names.
- **Query** returns the same arrays. The [bridge](../bindings/node/bridge.c)
  copies up to 128 rows, 1,024 fields or 32 KiB of payload at a time.
  The Node thread fills the result array directly. A larger row travels alone.

These times include thread startup, scheduling and value conversion. They
cannot isolate any one cost. Installation, process startup and fixture
generation are outside the timer. No timing threshold gates a build.
