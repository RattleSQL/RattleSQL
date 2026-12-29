# What did three Python projects ask SQLite to do?

Wagtail asked SQLite to search a list of 164 IDs. The old reader
stopped at 64. On main, RattleSQL can bind up to 256 parameters in
[a table filter](cli.md#tables-and-filters). That change added **26 matches**
across Wagtail, Django and SQLAlchemy. The [test results](#same-tests-two-drivers)
include every SELECT the applications attempted.

SQLite supplied every answer to the applications. On a private copy of
each database, [shadow mode](../bindings/README.md#shadow-mode) checked
the column names, types and values that the application actually fetched.
It compared the sequence for an outer ORDER BY and counted duplicate rows
otherwise. The counts include setup and introspection. They describe only
the tests below.

## Which tables belong to the application?

SQLAlchemy lists application tables by excluding names that start with
`sqlite_`. All 202 executions of this query shape match. The
[build before LIKE escapes](https://github.com/RattleSQL/RattleSQL/tree/0e84d11854261f3bbce3333bc26905bc769bb753714789d4b44db776619493c2)
refused all 202.

```sql
SELECT name FROM sqlite_master
WHERE type = 'table' AND name NOT LIKE 'sqlite~_%' ESCAPE '~'
ORDER BY name;
```

The tilde quotes the underscore. Without it, `_` matches any character
and the filter hides a valid table named `sqliteXdemo`. The
[regression test](../tests/test_sql.py) keeps that table and hides
`sqlite_sequence` with both literal and bound operands.
A [Turso pattern test](../third_party/turso/README.md) adapted to SQLite
compares 53,040 combinations of text, pattern and escape character.

## Loading a relationship

SQLAlchemy 2.1.10 can put a parameter first when it loads an item's keywords
through a link table. This [reduced example](../tests/test_join.py) now runs on main.

```sql
SELECT t.id, t.name
FROM tags t, links l
WHERE ? = l.owner AND t.id = l.tag
ORDER BY t.id;
```

Give owner 7 three links, to tags 2, 1 and 2. Binding 7 returns tags
1, 2 and 2 in that order. Binding an absent owner or NULL gives an empty result.
The reader uses the column's comparison rules and keeps each parameter
in its original slot. The change covers a bare parameter and a column
with `=` or `==` in a filter.

In the [v0.3.1 run](release.md), the same masked shape appeared 274 times
and every execution was refused. In the [build before LIKE escapes](https://github.com/RattleSQL/RattleSQL/tree/0e84d11854261f3bbce3333bc26905bc769bb753714789d4b44db776619493c2),
all 348 executions matched. Execution counts vary even with the same test
IDs, so compare outcomes for individual shapes as well as the totals.

## Loading keywords for an order

A second SQLAlchemy loader needs four tables. First find the items in an
order, then follow each item's links to its keywords. Try this shortened
form with the [test fixture](../tests/test_join.py).

```sql
SELECT t.id AS tag, t.name AS label, q.k AS item
FROM (
    SELECT i.id AS k FROM items i, orders o
    WHERE ? = o.owner AND i.id = o.item
) AS q
JOIN links l ON q.k = l.item
JOIN tags t ON t.id = l.tag
ORDER BY t.id;
```

All 12 executions of this shape now match. Bind 7 in the test. The order
contains item 10 twice and that item links to tag 2 twice. All four copies of the pair survive. The subquery exposes only
`k`. Each of the four tables takes one page visit on this fixture.
The [progress test](../bindings/test_progress.py) checks cancellation
across the inner and outer scans on larger tables.

A different loader orders by item ID alone. Our first attempt produced
six differences. The rows and types agreed but three purchases of one
item came back in order 1, 3, 2. SQLite visited the link table first and
returned 1, 2, 3. For an inner join on a declared primary key that aliases
the rowid, the [reader](../src/join.rt) can now look up matches in the
smaller joined result as it reads the links. That preserves the observed
order here, even with LIMIT and OFFSET. SQL leaves ties unspecified.
To require a particular order, sort by item ID and then by purchase ID.

In the [Python tests](../bindings/test_parameters.py), `test_join_prefix_pages`
compares 864 paginated queries with SQLite across 24 generated databases.
It varies the number of links on each side, NULLs, repeated keys and ON
filters. A total order lets the test check which rows survive pagination.

## Same tests, two drivers

The [runner](../tools/application_shadow.py) runs each selection twice in
fresh containers. On the second pass it changes just the SQLite backend's
DB-API import on a disposable copy. Both passes must succeed and produce
the same sorted test IDs and outcomes. Their SHA-256 fingerprints matched
on all three projects.

| Project | Selection | Passed | Skipped | Expected failures |
| --- | --- | ---: | ---: | ---: |
| [SQLAlchemy 2.1.10](../tools/sqlalchemy-shadow.lock) | Core select and query, ORM query, select-in and subquery relationships | 1,024 | 1 | 0 |
| [Django 6.0.11](../tools/django-shadow.lock) | basic, lookup, aggregation, expressions, queries | 1,008 | 30 | 3 |
| [Wagtail 8.1.1](../tools/wagtail-shadow.lock) | Page querysets, collections, locales and revisions with Django 6.0.11 | 127 | 0 | 0 |

In one run **6,958 of 9,439 SELECTs matched**. None of the completed
comparisons differed. The remaining 2,481 couldn't be compared. A passing
upstream test can include many refusals or never execute a SELECT.

The [previous build](https://github.com/RattleSQL/RattleSQL/tree/15dde15fb88af4fe3047af7c2cb1b7e376c3f0a7ad0b06fdb78d17292ed4a426)
matched 6,932 on the same number of SELECTs. Six masked query shapes
went from refused to matched on every execution. SQLAlchemy gained six
matches on lists of 99 and 100 items, Django four on lists of 104, and
Wagtail sixteen on lists of 164. The other outcomes were unchanged.

| Outcome | SQLAlchemy | Django | Wagtail | With Python functions |
| --- | ---: | ---: | ---: | ---: |
| Matched | 2,122 | 669 | 4,167 | 0 |
| Different | 0 | 0 | 0 | 0 |
| Native SQL refusal | 166 | 381 | 64 | 174 |
| Native bind refusal | 4 | 21 | 2 | 9 |
| Python conversion | 0 | 248 | 659 | 0 |
| Cursor left undrained | 44 | 216 | 409 | 0 |
| Unsupported Python parameters | 0 | 54 | 10 | 7 |
| Snapshot unavailable | 0 | 8 | 5 | 0 |
| SELECTs | 2,336 | 1,597 | 5,316 | 190 |
| Distinct masked shapes | 475 | 812 | 308 | 78 |

The last column is separate. All 190 SELECTs containing a registered
Python function came from Django. That includes infix REGEXP. The leading
shapes were a less-than comparison with a function (21), the corresponding
less-than-or-equal comparison (12) and REGEXP with two sort keys (10).
See [Django's earlier results](django.md) for changes across reader builds.

## Most frequent native refusals

Rank the combined SQL and bind refusals by masked shape, breaking ties
by the shape's text. Count Python functions separately. Each row abbreviates
one shape. Identifiers and literal values are hidden, so different statements
can fall into the same row. A shape alone doesn't identify the missing feature.

| Shape | SQLAlchemy | Django | Wagtail |
| --- | ---: | ---: | ---: |
| Four columns, inner join and nested NOT EXISTS | 0 | 0 | 8 |
| Five columns, lower bounds joined by OR, sorted with LIMIT | 0 | 7 | 0 |
| Five columns, upper bounds joined by OR, reverse sort with LIMIT | 0 | 6 | 0 |
| Two columns, NOT EXISTS with equality and LIMIT | 0 | 5 | 0 |
| Two columns and COUNT, grouped by many columns | 0 | 0 | 5 |
| Two distinct columns, NOT EXISTS with LIMIT, sorted | 0 | 5 | 0 |
| Twelve columns, left join and IN over a joined subquery | 0 | 0 | 4 |
| Twelve columns and a single column as the filter | 0 | 0 | 4 |
| Grouped SUM of three columns with an equality filter | 0 | 4 | 0 |
| Five columns, joined with an extra equality and filtered by IN | 4 | 0 | 0 |

The first shape asks which parents lack a child that passes another
filter. In the [reduced test](../tests/test_join.py) on [Turso's fixture](../third_party/turso/in-correlated-subquery.sql),
only parent 3 has no children. Apply the inner IN filter and parent 2
also qualifies. SQLite returns 2 and 3. RattleSQL handles the correlated
check and the inner IN separately and refuses their combination. This
example isolates one obstacle in the larger joined Wagtail query.

## Repeat before a release

Use Linux x86-64, Docker and the [build tools](../CONTRIBUTING.md).
The first run downloads the pinned image and digest-checked packages.
The tests run offline with read-only mounts and temporary storage.
No application data or database from the host is required.

```sh
make bindings-test
make application-shadow
```

For one project use `make sqlalchemy-shadow`, `make django-shadow` or
`make wagtail-shadow`. Each successful comparison writes a local
`.local/<project>-shadow/report.json` with all shape counts, the test
fingerprint and the library digest. The combined command ranks all shapes
from the current run before taking the top ten. It fails on a different
answer, a changed test outcome or a project with no completed matches.

Measured on 2026-12-29 with Python 3.12.16, SQLite 3.40.1 and the native
reader with [longer parameter lists](https://github.com/RattleSQL/RattleSQL/tree/bd4f77dca5325b854f749b09edf7fef6b45104e93e29b870238b1956144937e6)
(SHA-256 `80e40e6d7e5d077f2093e10244c09f12b4cd1c9f4f6f67284da2d6361c339b73`).
