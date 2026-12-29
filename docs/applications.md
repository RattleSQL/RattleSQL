# What did three Python projects ask SQLite to do?

SQLAlchemy lists application tables by excluding names that start with
`sqlite_`. RattleSQL now matches SQLite on **all 202 executions** of this
query shape. The [previous build](https://github.com/RattleSQL/RattleSQL/tree/0e84d11854261f3bbce3333bc26905bc769bb753714789d4b44db776619493c2)
refused all 202.

SQLite supplied every answer to the applications. On a private copy of
each database, [shadow mode](../bindings/README.md#shadow-mode) checked
the column names, types and values that the application actually fetched.
It compared the sequence for an outer ORDER BY and counted duplicate rows
otherwise. The counts include setup and introspection. They describe only
the tests below.

## Which tables belong to the application?

SQLAlchemy's SQLite dialect uses this form to list application tables.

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
and every execution was refused. In the [previous build](https://github.com/RattleSQL/RattleSQL/tree/0e84d11854261f3bbce3333bc26905bc769bb753714789d4b44db776619493c2),
all 348 executions matched. Execution counts vary even with the same test
IDs, so compare outcomes for individual shapes as well as the totals.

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

In one run **6,818 of 9,439 SELECTs matched**. None of the completed
comparisons differed. The remaining 2,621 couldn't be compared. A passing
upstream test can include many refusals or never execute a SELECT.

The previous build matched 6,576 on the same number of SELECTs. All 57
masked shapes whose outcomes changed contained `ESCAPE`. SQLAlchemy gained
202 matches, Django two and Wagtail 38. Some SELECTs that made it past
the parser still lacked a comparable result, for example when Python
converted a value or the caller stopped fetching rows.

| Outcome | SQLAlchemy | Django | Wagtail | With Python functions |
| --- | ---: | ---: | ---: | ---: |
| Matched | 2,002 | 665 | 4,151 | 0 |
| Different | 0 | 0 | 0 | 0 |
| Native SQL refusal | 286 | 385 | 80 | 174 |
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
| Three columns, comma join in a subquery, two more joins and a sort | 12 | 0 | 0 |
| Four columns, inner join and nested NOT EXISTS | 0 | 0 | 8 |
| Three columns, equality and a long IN list | 0 | 0 | 8 |
| Six columns, joined subquery and another join, sorted | 8 | 0 | 0 |
| Two columns, inner join and a long IN list | 0 | 0 | 8 |
| Five columns, lower bounds joined by OR, sorted with LIMIT | 0 | 7 | 0 |
| Five columns, upper bounds joined by OR, reverse sort with LIMIT | 0 | 6 | 0 |
| Three columns, simple subquery and three joins, sorted | 6 | 0 | 0 |
| Three columns, simple subquery and two joins, sorted | 6 | 0 | 0 |
| Three columns, filtered join in a subquery and three more joins | 6 | 0 | 0 |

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
reader with [LIKE escapes](https://github.com/RattleSQL/RattleSQL/tree/b014b914d00fd8bdc64759d899d559285f5194e7639dcbc88ed112069b38bc9b)
(SHA-256 `ec0b774a0f23f9d686c7d9fceaa96540503e29214afd72bb0e770deb772c07d2`).
