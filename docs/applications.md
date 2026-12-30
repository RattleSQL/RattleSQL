# What did Python applications ask SQLite to do?

Can a researcher use RattleSQL to check which experiment won?
[Optuna's best trial](#can-optuna-find-the-best-trial-on-a-backup)
now runs directly on the development wheel, as does an [order report](#which-customers-got-a-discount).

Which article comes after the last of three published at the same time?
Django compares the date and uses the article ID to break ties. On main
RattleSQL now accepts all 14 [next and previous reads](#next-and-previous-articles)
in the pinned example. Only one of those 14 counts as a confirmed match
in the application run. The other 13 returned Python objects.

SQLite supplied every answer in the separate Django, Wagtail and SQLAlchemy shadow suites.
On a private copy of each database, [shadow mode](../bindings/README.md#shadow-mode) checked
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

## Can Optuna find the best trial on a backup?

**Yes, on main.** Change `sqlite:///study.db` to
`sqlite+rattlesql:///study.db`. Optuna 5.1.0 returns trial **2**,
score **0.1** and `{"x": 0.1}` through SQLAlchemy 2.1.10.
[Try three outcomes](https://rattlesql.dev/coverage.html#optuna).
The v0.3.1 wheel on PyPI lacks this dialect.

### Check your own settings

Choose one unconstrained, single-objective study from a trusted database
created with this Optuna version. The script prints every winning trial.
On Linux x86-64 with AVX2, glibc 2.34+ and CPython 3.12, run from a
[source checkout](../CONTRIBUTING.md#development-loop) in a private directory.

```sh
make bindings-wheel
python3 -m venv .local/report
.local/report/bin/python -m pip install .local/wheels/rattlesql-0.0.dev2-*.whl optuna==5.1.0 SQLAlchemy==2.1.10
copy=$(python3 examples/snapshot.py study.db) &&
.local/report/bin/python -I examples/best_trial.py "$copy"
```

If the backup contains multiple studies, give the exact, case-sensitive name.

```sh
.local/report/bin/python -I examples/best_trial.py "$copy" --study "model-A"
```

The [backup command](cli.md#make-a-snapshot) uses SQLite to copy committed
data, including WAL contents, into a new private directory. Only point
[the report](../examples/best_trial.py) at the closed backup. Keep the path
and contents unchanged until exit. The reader takes no lock or transaction.
Protect the copy like the original and discard it when done. If the report
refuses a query or needs a schema upgrade, use your original SQLite URL.
Keep training, migrations and writes on SQLite. No independent user has
confirmed this workflow yet.

**Ties matter.** Enqueue the five trials below, start all five and finish
them in reverse order with the same score of 0.1. Optuna orders by value
type and score, with no final key. SQLite 3.53.1 picked trial 0 and
RattleSQL picked trial 4. Running `ANALYZE` on a separate SQLite copy
also produced trial 4. The check requires the same winning score and
parameters belonging to the selected trial. It does not count those
two parameter sets as a match.

### Which settings should I keep?

The example calls `get_trials` for completed trials, checks the minimum
or maximum against `best_trial`, then lists every equal winner by trial
number. Both engines returned all five settings in the tie above. The
helper loads completed trials into memory. On the 1,000-trial study the
first fetch of 500 related keys exceeded the old 256-parameter limit.
[Direct filters](cli.md#tables-and-filters) now accept that batch size.

**Which study?** A backup with two studies used to fail with an unpacking
error. In `make optuna-report`, interleaved trials start at number 0 in
each study. For `model-A` both drivers return trials 1 and 2 with score
0.1 and x values 0.1 and 0.3. For `model-a` they return trial 1 with score
0.9 and x = 0.9. Omitting the name or using `Model-A` gives a command-line
error before any settings print. A third study ties a feasible setting
with one that violates a named constraint. The helper refuses that study.
Keep constrained and multi-objective reports on Optuna with SQLite.

### What ran directly

`make optuna-report` installs the local wheel and [pinned packages](../tools/optuna-report.lock)
in a new environment outside the checkout. [The runner](../tools/direct_reports.py)
creates each study with Optuna, closes it and uses the backup helper above.
SQLite and RattleSQL run in separate processes. The candidate blocks
`sqlite3.connect` before importing Optuna, checks the DB-API and cursor
for each statement and disallows shadow mode. Both reopen the file in
another process. The checks compare results, types, database bytes and
sidecars. The [driver test](../bindings/dialect_check.py) also rejects
writes, missing files and journal or WAL sidecars.

| Study | Result through both drivers |
| --- | --- |
| Minimize 0.8, 0.4, 0.1, 0.7, 0.5 | Trial 2, x = 0.1 |
| Maximize the same scores | Trial 0, x = 0.8 |
| Prune trial 2, add failed, running and waiting trials | Trial 1, x = 0.4 |
| Minimize and maximize with both infinities | Trials 1 and 2, scores −∞ and +∞ |
| Empty study | `ValueError` with the same message |

The minimum case ran 50 statements per open. A separate
[shadow task](../bindings/README.md#which-operation-failed) reused one
storage instance. Its 18 SELECT comparisons covered setup (4), lookup
(4), load (3) and ranking (7). Only that diagnostic pass lets SQLite
serve the candidate's answers. It excludes PRAGMAs.

### Cost of a report

Run `make optuna-bench`. The [measured wheel source](https://github.com/RattleSQL/RattleSQL/commit/71d5abd595e89308cd90c64b933245ca097d2fb939ca60a6f8c1ad1e30f9a139)
used the unproved foreign interface on Linux x86-64, CPython 3.12.14,
SQLite 3.53.1 and an Intel Xeon Platinum 8370C. Each driver got the
same closed backup, with 114,688 or 380,928 bytes. The larger study adds
995 completed trials whose scores cannot beat 0.1. Both returned trial 2.

| Trials | Driver | First result (ms) | Warm p95 (ms) | Peak RSS (KiB) |
| ---: | --- | ---: | ---: | ---: |
| 5 | SQLite | 404.49 | 4.26 | 69,564 |
| 5 | RattleSQL | 401.83 | 7.53 | 69,328 |
| 1,000 | SQLite | 335.24 | 5.60 | 68,616 |
| 1,000 | RattleSQL | 291.33 | 7.30 | 71,920 |

The first timer covers name lookup, storage initialization, study load
and the first checked answer after importing Optuna. It excludes backup,
installation and Python startup. One warmup on the open study precedes
40 timed `best_trial` calls. The 38th sorted time is p95. Peak RSS is
the whole worker's Linux VmHWM. This was one run pinned to one logical
CPU with SQLite first. First-result times include driver loading and are
sensitive to caching. RattleSQL had higher warm p95 at both sizes.
These timings include the ORM and test instrumentation. They exclude
the example's extra pass over all completed trials to check ties.

### Before the driver switch

The query that picks the winner was the only refusal on the
[previous engine](https://github.com/RattleSQL/RattleSQL/commit/48b7a5173a48d59695f32e87b525d1a5b69d3979d476a86a06603606ac58f2d9).
Both earlier wheels raised `NoSuchModuleError` on the new URL before
the first query. Replay compares the statements separately.

| On the same five-trial study | [v0.3.1](release.md) | Previous engine | Main |
| --- | ---: | ---: | ---: |
| Table inspections matched | 28/28 | 28/28 | 28/28 |
| SELECTs matched | 15/22 | 21/22 | 22/22 |
| SQL refusals | 7 | 1 | 0 |
| Completed the Optuna task directly | No | No | Yes |

### Repeat the study

Use a new private directory and Optuna 5.1.0 with SQLAlchemy 2.1.10.
Save this as `seed.py` and run `python seed.py` once. It creates a
study with Optuna's own schema. Keep the file closed between runs.

```python
import optuna

study = optuna.create_study(storage="sqlite:///study.db", direction="minimize")
for x in (0.8, 0.4, 0.1, 0.7, 0.5):
    study.enqueue_trial({"x": x})
study.optimize(lambda trial: trial.suggest_float("x", 0, 1), n_trials=5)
```

Save this as `read.py` and run `python read.py`. SQLite should return
trial 2, value 0.1 and parameter `x` equal to 0.1. To test the driver
directly, install the wheel, change the URL in a copy of `read.py` as
shown above and run the copy in a new process.

```python
import optuna

url = "sqlite:///study.db"
name, = optuna.study.get_all_study_names(storage=url)
study = optuna.load_study(study_name=name, storage=url)
best = study.best_trial
print(best.number, best.value, best.params)
```

### What the replay checks

We captured statements and positional arguments at SQLAlchemy's
`before_cursor_execute` event on SQLite 3.53.1, Python 3.12.14, Linux
x86-64. We ran the captured reads unchanged through SQLite and each
installed wheel's `rattlesql.connect` cursor on the same closed file.
A match requires the same column names, rows, Python types and order
before ORM conversion. File bytes were unchanged. These counts exclude
connection setup outside the event and are separate from the shadow
totals below.

Optuna joins `trials` to `trial_values` and uses `ORDER BY CASE` to
rank value types before sorting by score. The previous build
reported `unknown join column`. In a diagnostic run, ordering just
by score matched SQLite on this all-finite input. Removing the CASE
would change the question for other inputs. The original query is
the one in the [regression](../tests/test_join.py).

<details>
<summary>Replay the 50 statements with an installed wheel</summary>

Run `python replay.py` with the original `read.py` beside it. Use a
fresh environment per wheel, with `RATTLESQL_LIB` unset. Use only
the disposable study above. The replay keeps bindings in memory.

```python
from collections import Counter
from contextlib import closing
import runpy
import sqlite3

import rattlesql
from sqlalchemy import event, Engine

reads = []
@event.listens_for(Engine, "before_cursor_execute")
def capture(conn, cursor, sql, args, context, many):
    assert not many and sql.split()[0] in ("PRAGMA", "SELECT")
    reads.append((sql, args))

runpy.run_path("read.py")
counts = Counter()
with closing(sqlite3.connect("file:study.db?mode=ro", uri=True)) as reference, \
     closing(rattlesql.connect("study.db")) as candidate:
    for sql, args in reads:
        kind = sql.split()[0]
        expected = reference.execute(sql, args)
        rows = expected.fetchall()
        try:
            cursor = candidate.execute(sql, args)
            result = cursor.fetchall()
        except rattlesql.Error as error:
            counts[kind, error.code] += 1
            continue
        assert [c[0] for c in expected.description] == [c[0] for c in cursor.description]
        assert rows == result
        assert [tuple(map(type, r)) for r in rows] == [tuple(map(type, r)) for r in result]
        counts[kind, "matched"] += 1
print(counts)
```

</details>

## Which customers got a discount?

`make order-report` loads the original models from SQLAlchemy 2.1.10's
[verified source](../tools/sqlalchemy-shadow.lock), in
`examples/association/basic_association.py`. SQLite creates a disposable
two-order store. The [report](../tools/order_report.py) changes only the
driver URL. It loads John Smith's order, the Python datetime including
123456 microseconds and all three related items and prices. A three-table
join finds John paid 10.99 for a 16.99 crowbar, Alice got the discounted
hat and nobody got a discount on the mug. All five SELECTs ran directly
through each driver, including on reopen. Only the read side is tested.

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

In one run **6,974 of 9,439 SELECTs matched**. None of the completed
comparisons differed. The remaining 2,465 couldn't be compared. A passing
upstream test can include many refusals or never execute a SELECT.

The [previous build](https://github.com/RattleSQL/RattleSQL/tree/9e080b8b54b0b8a9a903116bceb4f446be5c651161c67dadb95f82b7f3889f33)
matched 6,970. Django had 19 fewer native bind refusals this time.
Two became matches, 15 reached Python conversion and two cursors
were left undrained. Wagtail gained two more matches on a nine-column
query with a similar OR filter, descending order and LIMIT. SQLAlchemy
had the same outcomes.

| Outcome | SQLAlchemy | Django | Wagtail | With Python functions |
| --- | ---: | ---: | ---: | ---: |
| Matched | 2,125 | 676 | 4,173 | 0 |
| Different | 0 | 0 | 0 | 0 |
| Native SQL refusal | 163 | 376 | 56 | 174 |
| Native bind refusal | 4 | 2 | 0 | 9 |
| Python conversion | 0 | 263 | 663 | 0 |
| Cursor left undrained | 44 | 218 | 409 | 0 |
| Unsupported Python parameters | 0 | 54 | 10 | 7 |
| Snapshot unavailable | 0 | 8 | 5 | 0 |
| SELECTs | 2,336 | 1,597 | 5,316 | 190 |
| Distinct masked shapes | 475 | 812 | 308 | 78 |

The last column is separate. All 190 SELECTs containing a registered
Python function came from Django. That includes infix REGEXP. The leading
shapes were a less-than comparison with a function (21), the corresponding
less-than-or-equal comparison (12) and REGEXP with two sort keys (10).
See [Django's earlier results](django.md) for changes across reader builds.

## Next and previous articles

In Django 6.0.11, `tests/lookup/tests.py` calls
`test_get_next_previous_by` on seven articles. IDs 2, 3 and 7 share
a publication time. The next article after 3 is 7. The one after 7
is 4, published a day later. Here is the filter with short names.

```sql
SELECT id, pub_date FROM article
WHERE (pub_date = ? AND id > ?) OR pub_date > ?
ORDER BY pub_date, id LIMIT 1
```

Bind the same timestamp twice. DATETIME has NUMERIC affinity in
SQLite. The first four digits of `2005-07-27 00:00:00` are a number,
but the entire string stays text. The [reader](../src/scalar.rt)
uses [Turso's whitespace rules](../third_party/turso/README.md)
to check the whole spelling. It can compare this text on a BINARY
scan. It still refuses a text parameter such as `'2005'` that would
need numeric conversion.

The [native regression](../tests/test_types.py) compares all five
fields with SQLite before Python converts any dates. It runs each
OR arm alone and both together, reverses the comparisons and sort
for the previous article, and tries an extra LIKE filter.

In shadow mode the seven forward reads produced one empty match
and six conversions. All six reverse reads and the one with LIKE
also reached conversion. SQLite hands Django a Python `datetime`
where the native reader returns text. The [shadow test](../bindings/test_shadow.py)
checks that only SQLite calls the converter, that an empty result
still counts and that the report omits the timestamp.

## Which task comes next?

In the [small example](../tests/test_join.py) using [Turso's fixture](../third_party/turso/in-correlated-subquery.sql),
parent 3 has no children. Parent 2 has a child, but that child fails the
inner IN filter. Both engines return 2 and 3 when asked for parents with
no qualifying child.

The same test builds a seven-task workflow. Review was approved,
check was skipped and sign is inactive. The next task is **vote**.
Its approval in a different run doesn't count. Here is the query with
short names and literal values for the first run.

```sql
SELECT t.id, t.name, t.kind, t.active
FROM task t JOIN link w ON t.id = w.task_id
WHERE t.active AND w.workflow_id = 4
  AND NOT EXISTS (
    SELECT 1 FROM state v
    WHERE v.id IN (
      SELECT f.id FROM state f
      WHERE f.run_id = 8 AND (f.status = 'approved' OR f.status = 'skipped')
    ) AND v.task_id = t.id LIMIT 1
  )
ORDER BY w.sort_order LIMIT 1
```

The reader first collects successful state IDs and then their task IDs.
Each set accepts up to 65,536 rows before removing duplicates. The join
checks the finished set after accounting for missing rows. This covers
[one correlated equality](cli.md#testing-for-a-related-row) and one
independent integer IN or NOT IN inside it.

## Most frequent native refusals

Rank the combined SQL and bind refusals by masked shape, breaking ties
by the shape's text. Count Python functions separately. Each row abbreviates
one shape. Identifiers and literal values are hidden, so different statements
can fall into the same row. A shape alone doesn't identify the missing feature.

| Shape | SQLAlchemy | Django | Wagtail |
| --- | ---: | ---: | ---: |
| Two columns, NOT EXISTS with equality and LIMIT | 0 | 5 | 0 |
| Two columns and COUNT, grouped by many columns | 0 | 0 | 5 |
| Two distinct columns, NOT EXISTS with LIMIT, sorted | 0 | 5 | 0 |
| Twelve columns, left join and IN over a joined subquery | 0 | 0 | 4 |
| Twelve columns and a single column as the filter | 0 | 0 | 4 |
| Grouped SUM of three columns with an equality filter | 0 | 4 | 0 |
| Five columns, joined with an extra equality and filtered by IN | 4 | 0 | 0 |
| Four columns, two joins with an extra equality and filtered by IN | 4 | 0 | 0 |
| Four columns, one join with an extra equality and filtered by IN | 4 | 0 | 0 |
| Four aliases, a subquery and two joins with an extra equality | 4 | 0 | 0 |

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

Measured on 2026-12-30 with Python 3.12.16, SQLite 3.40.1 and the native
reader with [timestamp filters](https://github.com/RattleSQL/RattleSQL/tree/bef0a6d037178ec43415815ee3d5e734fac896374691f24f774357c47423a464)
(SHA-256 `2ec6ac002b8b918c619674ca4bf4fa9e157798b65b3ce2a993a4cc0a791399a1`).
