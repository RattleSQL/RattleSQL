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
and 32 individual lookups per file, including 8 misses. Each query selects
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

## Checking the counters against Linux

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
