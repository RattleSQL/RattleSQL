# Which Django reads fail together?

For the latest comparison, including LIKE escapes, see the
[three application suites](applications.md). The measurements below cover earlier builds.

One comparison rule blocked **355 SELECTs** across many query shapes.
The most common SQL refusal outside Python functions occurred just 11 times
for any one shape. Recognizing `bigint` foreign keys as integers helped the
reader match 213 more results. Supporting
[Django's EXISTS](#one-inner-row) added another two.

We ran Django 6.0.11's own `basic`, `lookup`, `aggregation`, `expressions` and
`queries` suites with its SQLite backend. The [runner](../tools/application_shadow.py)
changes one import on a disposable copy and leaves the test expectations alone.
SQLite supplied every answer. We used the same [shadow module](../bindings/README.md#shadow-mode)
on main with three native libraries. The baseline came from the
[published wheel](release.md#checks-for-v022). The runs used Python 3.12.16,
SQLite 3.40.1, asgiref 3.14.0 and sqlparse 0.6.1 in a pinned Linux x86-64 container.

Django reported 1,041 tests, including 30 skips and three expected failures,
on each run. Of 1,787 observed SELECTs after the EXISTS change, **663 matched, 1,124 were
refused and none of the completed comparisons differed**. The native reader refused
614. The other 510 lacked a comparable result because of Python conversions,
unfinished cursors, unsupported parameters or snapshot failures.

| Outcome | v0.2.2 | [After bigint](https://github.com/RattleSQL/RattleSQL/commit/3b2b6ed9070186913fcb82f551b23aa0184708926b882d203b648ceeb6078da5) | After EXISTS | Python functions, each run |
| --- | ---: | ---: | ---: | ---: |
| Same names, types and values | 448 | 661 | 663 | 0 |
| Different | 0 | 0 | 0 | 0 |
| Native SQL refusal | 678 | 423 | 411 | 174 |
| Native parameter refusal | 81 | 20 | 20 | 9 |
| Python conversion | 174 | 220 | 230 | 0 |
| Cursor not drained | 154 | 211 | 211 | 0 |
| Unsupported Python parameters | 54 | 54 | 54 | 7 |
| Snapshot unavailable | 8 | 8 | 8 | 0 |
| Total | 1,597 | 1,597 | 1,597 | 190 |

The three library columns exclude the 190 SELECTs in the last column.
The function column counts SELECTs containing a registered function name,
including infix REGEXP. It doesn't count invocations. Other SELECTs can include
queries Django uses for setup or diagnostics. The wrapper reports each successful
SQLite `execute` that it recognizes as a SELECT, including WITH queries.
It checks ordering only for an outer ORDER BY. The counts cover these tests alone.

## Most frequent SQL refusals on v0.2.2

The following ten shapes led the native SQL refusals outside the Python function
group. Descriptions abbreviate the masked shapes. Ties use their text order.
Different tables and literal values can share a shape.

| Shape | SELECTs |
| --- | ---: |
| Count distinct pairs from a four-table join | 11 |
| Six columns filtered by a correlated EXISTS with LIMIT | 10 |
| LIKE with ESCAPE and two sort keys | 8 |
| Count a filtered inner join | 8 |
| Add a constant to one column and sort | 6 |
| One aliased column from a filtered inner join | 6 |
| Six columns from a sorted four-table join | 5 |
| Two columns with NOT EXISTS and two predicates | 5 |
| One sorted aliased column from a filtered join | 5 |
| Two distinct columns with NOT EXISTS and two sort keys | 5 |

## Remaining SQL refusals on main

The same ranking after the two changes puts LIKE with ESCAPE first.
The reader refuses 12 fewer SQL statements after the EXISTS change alone.
Ten more results hit a Python conversion the shadow can't compare.

| Shape | SELECTs |
| --- | ---: |
| LIKE with ESCAPE and two sort keys | 8 |
| Two columns with NOT EXISTS and two predicates | 5 |
| Two distinct columns with NOT EXISTS and two sort keys | 5 |
| Sum of three columns with nine group keys | 4 |
| Inner join filtered by LIKE with ESCAPE | 4 |
| Three columns filtered by LIKE with ESCAPE and LIMIT | 4 |
| Parenthesized expression before five columns, sorted with LIMIT | 3 |
| Correlated count alongside a grouped count | 3 |
| MAX with nine group keys and LIMIT | 3 |
| Six tables joined with a disjunction of two filters | 3 |

The runner counts fixed error categories across both groups. One statement
can hit a new refusal after the first one disappears.

| Native diagnostic | v0.2.2 | After bigint | After EXISTS |
| --- | ---: | ---: | ---: |
| Comparison affinity | 355 | 1 | 1 |
| SQL syntax or schema | 100 | 101 | 103 |
| Unknown column | 72 | 72 | 75 |
| Expected identifier | 52 | 53 | 35 |
| Expected column arithmetic | 46 | 46 | 46 |
| Other native errors | 317 | 353 | 354 |
| Total | 942 | 626 | 614 |

## One inner row

[The type tests](../tests/test_types.py) reduce the four-table count to three
`bigint` foreign keys. On main those keys have integer affinity and keep their
own storage. That lets a child match its parent while leaving `BIGINT PRIMARY KEY`
distinct from SQLite's rowid.

What else can block a related-row lookup? Try this smaller example with
the parameter bound to 1.

```sql
CREATE TABLE a(id INTEGER PRIMARY KEY);
CREATE TABLE b(k BIGINT);
INSERT INTO a VALUES (2),(3);
INSERT INTO b VALUES (NULL),(3),(3);
SELECT a.id FROM a WHERE EXISTS (
  SELECT ? AS flag FROM b u WHERE u.k=(a.id) LIMIT 1
) ORDER BY a.id;
```

SQLite and the reader on main return 3 once. LIMIT 1 applies to each
outer row. Stopping the inner scan after its first key would miss 3.
[The test](../tests/test_join.py) checks both a table scan and a covering
index. It also checks that the projected parameter still takes its
place before any parameters in the filter or outer LIMIT.

## Repeat the run

Use `make django-shadow` for the checkout's native library. The runner now
also checks the same tests with ordinary sqlite3. See the [three projects](applications.md)
for the combined ranking. This needs Docker
and downloads the pinned image and three digest-checked Python packages.
Tests run without network access. To repeat the baseline from the repository root
with the published native library, use a new directory under `.local`.

```sh
mkdir -p .local
base=$(mktemp -d .local/django-baseline.XXXXXX)
echo 'RattleSQL==0.2.2 --hash=sha256:cc288956858386cd57b709e836ac9d37e6c04c49390b78c22db599f49ffaf39d' > "$base/pin"
python3 -m pip install --only-binary=:all: --require-hashes --no-deps -r "$base/pin" --target "$base"
RATTLESQL_LIB="$base/rattlesql/librattlesql.so" python3 tools/django_shadow.py
```

Both commands print the library digest, counts and ten leading shapes per
native error code and group. These are the SHA-256 digests of the three
native libraries used here.

| Library | SHA-256 |
| --- | --- |
| v0.2.2 | `eec2b2ae355d5164e9f21ae04dd6cdd62a966d2f24bccc3a98a8755bd7e022db` |
| After bigint | `0b8b2ea565d0a2890702226f6e8ea0c1a1b296020ac190a6d3296c0ff4eeb0da` |
| After EXISTS | `414a836077565af15c0e88d38c3cfcbb2dc6c382c79c8ad668d6a23593594e9f` |

Reports stay local. Compare like versions and
suite selections before drawing conclusions about regressions.
