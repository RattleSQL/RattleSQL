# Which Django reads fail together?

The most frequent refused SQL shape occurred just 11 times. One binding rule
blocked **355 SELECTs** across many shapes. It rejected a pair of columns
when it couldn't establish compatible affinities. A Django foreign key declared
`bigint` beside an `INTEGER PRIMARY KEY` is one example.

We ran Django 6.0.11's own `basic`, `lookup`, `aggregation`, `expressions` and
`queries` suites with its SQLite backend. The [runner](../tools/django_shadow.py)
changes one import on a disposable copy and leaves the test expectations alone.
SQLite supplied every answer. The [shadow module](../bindings/README.md#shadow-mode)
used the native **v0.2.2** library from the [published wheel](release.md#checks-for-v022).
The module itself is on main. The run used Python 3.12.16, SQLite 3.40.1,
asgiref 3.14.0 and sqlparse 0.6.1 in a pinned Linux x86-64 container.

Django reported 1,041 tests, including 30 skips and three expected failures.
Of 1,787 observed SELECTs, **448 matched, 1,339 were refused and none of the
completed comparisons differed**. A passing Django test says nothing about
a SELECT that the shadow could not check.

| Outcome | Ordinary SELECTs | Calls to Python functions |
| --- | ---: | ---: |
| Same names, types and values | 448 | 0 |
| Different | 0 | 0 |
| Native SQL refusal | 678 | 174 |
| Native parameter refusal | 81 | 9 |
| Python conversion | 174 | 0 |
| Cursor not drained | 154 | 0 |
| Unsupported Python parameters | 54 | 7 |
| Snapshot unavailable | 8 | 0 |
| Total | 1,597 | 190 |

The function column counts SELECTs containing a registered function name,
including infix REGEXP. It doesn't count invocations. Other SELECTs can include
queries Django uses for setup or diagnostics. The wrapper reports each successful
SQLite `execute` that it recognizes as a SELECT, including WITH queries.
It checks ordering only for an outer ORDER BY. The counts cover these tests alone.

## Most frequent refusals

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

The runner also checks fixed error categories across both groups. The five
named categories hit 355 comparison-affinity refusals, 100 syntax or schema
refusals, 72 unknown columns, 52 expected identifiers and 46 arithmetic errors.
Another 317 native failures fell outside these categories. Together they cover
942 native failures. The rest of the refusals arose in the Python comparison.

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

SQLite returns 3 once. The reader handles `SELECT 1 FROM b u WHERE u.k=a.id`
inside EXISTS. Adding the parameter, alias, parentheses or LIMIT individually
can still make it refuse. LIMIT 1 applies to each outer row. Stopping the inner
scan after its first key would miss 3.

## Repeat the run

Use `make django-shadow` for the checkout's native library. This needs Docker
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
native error code and group. Reports stay local. Compare like versions and
suite selections before drawing conclusions about regressions.
