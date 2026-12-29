# What did three Python projects ask SQLite to do?

RattleSQL matched SQLite on **all 348 executions** of a two-table
query shape in the SQLAlchemy tests. The previous release refused
every request with that shape. The most common remaining refusal
involves `NOT LIKE … ESCAPE`.

SQLite supplied every answer to the applications. On a private copy of
each database, [shadow mode](../bindings/README.md#shadow-mode) checked
the column names, types and values that the application actually fetched.
It compared the sequence for an outer ORDER BY and counted duplicate rows
otherwise. The counts include setup and introspection. They describe only
the tests below.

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
and every execution was refused. Across all 475 SQLAlchemy shapes, 11
went from SQL refusals only to matches only. Those shapes accounted
for 413 refusals then and 493 matches now. Execution counts vary even
with the same test IDs, so the change in total matches alone doesn't
measure how many requests the fix covers.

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

In one run **6,576 of 9,439 SELECTs matched**. None of the completed
comparisons differed. The remaining 2,863 couldn't be compared. A passing
upstream test can include many refusals or never execute a SELECT.

| Outcome | SQLAlchemy | Django | Wagtail | With Python functions |
| --- | ---: | ---: | ---: | ---: |
| Matched | 1,800 | 663 | 4,113 | 0 |
| Different | 0 | 0 | 0 | 0 |
| Native SQL refusal | 488 | 411 | 155 | 174 |
| Native bind refusal | 4 | 20 | 2 | 9 |
| Python conversion | 0 | 230 | 639 | 0 |
| Cursor left undrained | 44 | 211 | 392 | 0 |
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
| One column, equality and NOT LIKE with ESCAPE, sorted | 202 | 0 | 0 |
| Three columns, comma join in a subquery, two more joins and a sort | 12 | 0 | 0 |
| Five columns, LIKE with ESCAPE, equality and lower bound, sorted | 0 | 0 | 8 |
| The preceding shape with LIMIT | 0 | 0 | 8 |
| Five columns, LIKE with ESCAPE and two sort keys | 0 | 8 | 0 |
| Four columns, inner join and nested NOT EXISTS | 0 | 0 | 8 |
| Three columns, equality and a long IN list | 0 | 0 | 8 |
| Five columns, joined subquery and another join, sorted | 8 | 0 | 0 |
| Two columns, inner join and a long IN list | 0 | 0 | 8 |
| Four columns, lower bounds joined by OR, sorted with LIMIT | 0 | 7 | 0 |

SQLAlchemy's SQLite dialect uses this form to list application tables.

```sql
SELECT name FROM sqlite_master
WHERE type = 'table' AND name NOT LIKE 'sqlite~_%' ESCAPE '~'
ORDER BY name;
```

The escape makes the underscore literal. This should exclude
`sqlite_sequence` and keep `sqliteXdemo`. RattleSQL refuses the escape clause.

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
reader with [parameter-first equality](https://github.com/RattleSQL/RattleSQL/tree/5a550f37ab3e1dc02d03b20e094365803f39c4d27e1cb8d2695eecf636703827)
(SHA-256 `c6458a63afa17f50cf6b21099f22c483c9a79dc8bc4a571d0dfcf8a66f55d659`).
