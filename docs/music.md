# A music catalogue in Python and TypeScript

Which artist has the most albums in Chinook? The first three are Iron Maiden (21),
Led Zeppelin (14) and Deep Purple (11). [See the rows](https://rattlesql.dev/coverage.html#artist-totals)
from the development reader.

```sql
SELECT r.ArtistId, r.Name, count(*) AS albums
FROM Artist r JOIN Album a ON a.ArtistId = r.ArtistId
GROUP BY r.ArtistId, r.Name
ORDER BY albums DESC, r.ArtistId LIMIT 10;
```

The reader scans 275 artists and 347 albums. It looks up each album's artist in
the buffered artist rows, groups the pairs and orders the counts. Artist ID
breaks ties. The [join](cli.md#joining-tables-on-main) needs an integer primary
key on one side. Both inputs must fit in memory.

## Try the four screens

The [Python](../examples/music.py) and [TypeScript](../examples/music.ts) examples
use the same SQL and parameters. Run them on the pinned [Chinook](corpus.md) snapshot
from the checkout. Use the [Linux setup](../CONTRIBUTING.md#development-loop),
Node.js 22 or 24, npm and TypeScript 5.9 with `tsc` on PATH. To use an existing
local compiler, set `RATTLESQL_TSC` to its absolute path.

```sh
make music
PYTHONPATH=bindings python3 examples/music.py .local/corpus/Chinook_Sqlite.sqlite
```

`make music` builds the native library, installs a local Node package in a temporary
directory and compiles the TypeScript example in strict mode. It runs the
[16 catalogue requests](dialect.md#music-catalogue), then measures four of them.
The first run needs network access for cached dependencies and the sample database.
The published v0.1.0 CLI predates these queries.

## How much work does each screen take?

Measurements on [80be0ba](https://github.com/RattleSQL/RattleSQL/commit/80be0ba)
with CPython 3.12.14, Node 24.22.3, TypeScript 5.9.3 and SQLite 3.53.1 on
a Linux x86-64 VM with an AMD EPYC 9V74 processor.

| Screen | Rows | Pages | Python median | Peak RSS | Node median | Peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Artists starting with A | 8 | 3 | 0.091 ms | 13.7 MiB | 0.479 ms | 29.5 MiB |
| Tracks on album 1 | 10 | 4 | 0.079 ms | 13.7 MiB | 0.383 ms | 29.5 MiB |
| First tracks in playlist 1 | 8 | 82 | 3.449 ms | 18.8 MiB | 4.013 ms | 34.6 MiB |
| Artists by album count | 10 | 7 | 0.304 ms | 13.9 MiB | 0.575 ms | 29.9 MiB |

The [runner](../tools/music_bench.py) starts a fresh process for each driver
and screen. After three warmups it times 31 synchronous calls. Each call opens
the file, reads the schema, binds values, executes the query, collects the rows
and closes the file. The timer excludes process startup and checking every result
against SQLite. The [Node runner](../tools/music_bench.js) checks integers as bigint.

Peak RSS is Linux `VmHWM` for the full process, including its runtime, loaded
libraries and validation. Page visits come from the checked CLI on the same file
and exclude three schema pages. The OS can serve them from cache. The album query reads two index pages
and [two table pages](indexes.md#looking-up-columns-outside-the-index). The playlist
returns only eight tracks but decodes all 12,218 records in both input tables.
A small result can require a full scan.
