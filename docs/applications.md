# What did Python applications ask SQLite to do?

Which settings should I use to retrain a classifier that fits in
64 KiB? In v0.4.0, the [Optuna command](#which-model-fits-in-64-kib)
exports a three-tree forest's settings from a SQLite backup.
The same wheel runs a [discount report](#which-customers-got-a-discount)
and follows [Django article links](#next-and-previous-articles).
All three run with SQLite connections blocked during the RattleSQL reads.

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

**Yes, with the v0.4.0 wheel.** Change `sqlite:///study.db` to
`sqlite+rattlesql:///study.db`. Optuna 5.1.0 returns trial **2**,
score **0.1** and `{"x": 0.1}` through SQLAlchemy 2.1.10.
[Try three outcomes](https://rattlesql.dev/coverage.html#optuna).
The v0.3.1 wheel on PyPI lacks this dialect.

### Check your own settings

Use a trusted Optuna 5.1.0 database. Start with one objective.
For two, [compare the trade-offs](#when-is-a-larger-model-worth-it).
On Linux x86-64 with AVX2, glibc 2.34+ and CPython 3.12, start in a private directory.
The optional extra installs Optuna and SQLAlchemy. The base wheel needs neither.

```sh
python3 -m venv .local/report
.local/report/bin/python -m pip install 'rattlesql[optuna]==0.4.0'
copy=$(.local/report/bin/rattlesql-snapshot study.db) &&
.local/report/bin/rattlesql-study "$copy" --list
```

Pick the exact name from the list. Omit `--study` if there is just one.

```sh
.local/report/bin/rattlesql-study "$copy" --study "model-A" --json
```

The JSON names the study and direction. Each entry in `winners` includes
the trial number, score (`value`), parameters and constraints. Conditional
parameters appear only if the model used them. JSON requires finite numbers.
Omit `--json` for one line of text per winner, including infinite scores.
Keep these outputs private. Names and parameter values may identify your work.

The installed [backup command](cli.md#make-a-snapshot) uses SQLite to copy committed
data, including WAL contents, into a new private directory. Only point
[the report](../bindings/rattlesql/study.py) at the closed backup. Keep the path
and contents unchanged until exit. The reader takes no lock or transaction.
Protect the copy like the original and discard it when done. If the report
refuses a query or needs a schema upgrade, use your original SQLite URL.
Keep training, migrations and writes on SQLite. No independent user has
confirmed this workflow yet.

### Can I compare trials after changing the search space?

A lower learning rate helped one model tie the previous winner. Can the report
still show the old settings after you resume training? In the
[Optuna 5.1.0 test](../tools/resume_report.py), we closed the study after
two trials and reopened it in a fresh process. We lowered the rate range
from 0.1–0.5 to 0.01–0.05, changed depth from 1–6 to even values from 8–16
and added a sampling fraction. Patience applies only with early stopping.

| Trial | Rate | Depth | Early stopping | Patience | Fraction | Memory |
| ---: | ---: | ---: | --- | ---: | ---: | ---: |
| 0 | 0.1 | 5 | true | 4 | — | 384 MiB |
| 3 | 0.02 | 12 | false | — | 0.5 | 512 MiB |

Trial 0 won before the change. Both trials above had loss 0.1 after it.
Trial 2 reached 0.05 but used 640 MiB against a 512 MiB limit.
The full and compact reports on v0.3.2 and main matched Optuna's
`best_trials` on both 114,688-byte backups. We compared JSON types as well
as values, including the booleans and absent settings. Neither report
changed the backups or created a sidecar. Run `make optuna-report`.

### Can I read an older Optuna study?

Yes for the [Optuna 4.5.0 example](../tools/legacy_report.py) in `make optuna-report`.
The [pinned producer](../tools/optuna-legacy.lock) runs in its own environment.
It records memory use against a 512 MiB limit with `TPESampler.constraints_func`.
The database reports schema 12, Alembic revision `v3.2.0.a`. Don't run a migration
on the original. This particular schema needed no upgrade.

| Trial | Settings | Loss | Memory | Decision |
| ---: | --- | ---: | ---: | --- |
| 0 | linear, rate 0.01 | 0.1 | 384 MiB | Keep |
| 1 | tree, rate 0.02, depth 3 | 0.1 | 640 MiB | Over budget |
| 2 | tree, rate 0.03, depth 7 | 0.05 | 768 MiB | Over budget |
| 3 | tree, rate 0.04, depth 5 | 0.1 | 512 MiB | Keep |
| 4 | linear, rate 0.05 | — | 320 MiB | Pruned |

The v0.3.1 wheel lacks both commands and raises `NoSuchModuleError` before
the first query on the new URL. With v0.3.2, Optuna 5.1.0 and both drivers
agree with the producer's `best_trials`, including both settings and types.
The first positional constraint now appears under key `"0"` in the JSON.
Each driver ran 55 reads per open on its own 114,688-byte snapshot.
Reopening and exporting left the source and copies unchanged, without sidecars.
Other Optuna versions may require migration. Try a separate copy with SQLite first.

### Can training continue during the report?

Yes for the tested WAL study. The two commands run in separate processes.
Only `rattlesql-snapshot` opens the source with SQLite. The installed
`rattlesql-study` reads one private, closed rollback-mode file. No source
checkout is needed after installing the wheel and the optional dependencies.
Take a new backup for a more recent result.

In [the live test](../tools/live_report.py), trial 0 finishes with loss
0.4. Trial 1 reports 0.1 while still running. The first backup picks
trial 0. After Optuna commits trial 1 at 0.1 the next backup picks it.
Reopening the first backup still returns trial 0. Run `make optuna-report`
to check both snapshots and the database and WAL bytes around each copy.
This checks one training sequence. The reader cannot read a live WAL file
directly or refresh an existing backup.

### Which settings should I keep?

**Ties matter.** Enqueue the five trials below, start all five and finish
them in reverse order with the same score of 0.1. Optuna orders by value
type and score, with no final key. SQLite 3.53.1 picked trial 0 and
RattleSQL picked trial 4. Running `ANALYZE` on a separate SQLite copy
also produced trial 4. The check requires the same winning score and
parameters belonging to the selected trial. It does not count those
two parameter sets as a match.

The example calls `get_trials` for completed trials, checks the minimum
or maximum against `best_trial`, then lists every equal winner by trial
number. Both engines returned all five settings in the tie above. The
helper loads completed trials into memory. On the 1,000-trial study the
first fetch of 500 related keys exceeded the old 256-parameter limit.
[Direct filters](cli.md#tables-and-filters) now accept that batch size.

**Which study?** In `make optuna-report`, 16 studies share one file.
Interleaved trials start at number 0 in each study. For `model-A` both
drivers return trials 1 and 2 with score 0.1 and x values 0.1 and 0.3.
For `model-a` they return trial 1 with score 0.9 and x = 0.9. Omitting
the name or using `Model-A` gives an error before any settings print.

**What fits?** The previous helper refused a constrained study. On main,
`limits` records memory used minus 512 MiB. Every constraint must be
zero or negative for a completed trial to qualify. The same two settings
win when minimizing loss and maximizing accuracy in `limits-max`.

| Trial | Model | Rate | Depth | MiB | Loss | Accuracy | Outcome |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 0 | Linear | 0.01 | – | 384 | 0.10 | 0.90 | Wins |
| 1 | Tree | 0.02 | 6 | 576 | 0.10 | 0.90 | Ties but exceeds budget |
| 2 | Tree | 0.05 | 10 | 768 | 0.05 | 0.95 | Better but exceeds budget |
| 3 | Tree | 0.03 | 4 | 512 | 0.10 | 0.90 | Wins at the limit |
| 4 | Linear | 0.04 | – | – | – | – | Pruned before measurement |

These are [test inputs](../tools/optuna_report.py). The command uses
Optuna's recorded constraints. It cannot infer a budget from other fields.
Completed trials must agree on names or use older positional lists of
equal length. A study without constraints still works. Ten malformed or
inconsistent cases and a study without feasible trials are refused. The test below uses measurements from trained models.

### Which model fits in 64 KiB?

Run `make digits-report` or [move the budget slider](https://rattlesql.dev/coverage.html#digits).
Of 24 classifiers, 13 fit. Trial 19 got 345 of 360 validation digits
right, but used 776,592 bytes. Trial **21** got **304 of 360** right
with 64,080 bytes. It won under the 65,536-byte cap. A fresh process
read only the exported settings, repeated the training and reproduced
both numbers. It then classified **293 of 360** held-out digits correctly
(81.4%). The first study uses a fixed 64 KiB cap. The site recomputes
other limits locally from the [recorded trials](../site/digits.json).

The [experiment](../tools/digits_report.py) uses [pinned packages](../tools/optuna-digits.lock)
and scikit-learn 1.8.0’s bundled digits. Two stratified splits with seeds 17
and 19 leave 1,077 training examples, 360 validation examples and 360
for testing. The grid combines a decision tree or a forest of 3, 9 or 27
trees with depth 4, 6 or 9 and feature fractions 0.25 or 1.0. The models
use seed 23. Trial 21 uses three trees, depth 9 and all features.

Each trial stores the byte count of the trees' node and value arrays
minus the cap in `tree_bytes`. The cap excludes Python, temporary memory
and serialization overhead. It measures one part of the trained model.
Both drivers read the backup twice, with 55 statements per open, and
returned identical trials and winners. Only SQLite wrote the study.

### When is a larger model worth it?

A **27,216-byte** tree got 303 validation digits right. Moving from
that tree to the **64,080-byte** forest bought one more correct answer.
If you haven't chosen a budget yet, a two-objective study can show
the alternatives. After the [backup step](#check-your-own-settings),
choose a study with exactly two objectives.

```sh
.local/report/bin/rattlesql-study "$copy" --study "digits" --pareto
```

This emits JSON with `study`, `directions` and `frontier`. Each trial
has its `number`, both `values` in the original objective order, `params`
and `constraints`. A trial stays on the frontier if no feasible alternative
does at least as well on both objectives and strictly better on one.
Equal pairs keep all tied settings. The output is ordered by trial number.
The command checks Optuna's `best_trials` against a separate sorted pass
over feasible, completed trials. It requires finite scores. The default
single-objective command continues to reject this study.

`make digits-report` copies the validation scores and measured array sizes
into a second Optuna study with two objectives, maximizing correct answers
and minimizing bytes. Neither objective uses test accuracy. Both drivers
found **11 of 24** settings on the frontier. The [comparison](../tools/optuna_report.py)
checks every pair directly. The six-study backup used 301 statements
per open on each driver. A second case reverses the directions,
keeps both copies of a tie and excludes a faster, more accurate setting
that exceeds a recorded limit. The report refuses incomplete constraints
even if Optuna alone would select a trial with missing measurements.

### What ran directly

`make optuna-report` installs the local wheel and [pinned packages](../tools/optuna-report.lock)
in a new environment outside the checkout. [The runner](../tools/direct_reports.py)
creates each fixture with Optuna and uses the backup helper above.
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

Run `make optuna-bench digits-report`. The [measured build](https://github.com/RattleSQL/RattleSQL/commit/fe8a552011224ea73af027d90f020e58b6bc21ac5ba1fa5d9331393325a9784d)
used the unproved foreign interface on Linux x86-64, CPython 3.12.14,
SQLite 3.53.1 and an Intel Xeon Platinum 8370C. These measurements precede
the two-objective mode. All times are milliseconds, peak memory is KiB.
Read each pair left to right. The first comparison ran SQLite then
RattleSQL. The second reversed that order on the same private backup.

| Trials | Driver | Full JSON command (ms) | Command peak (KiB) | First lookup (ms) | Warm p95 (ms) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 5 | SQLite | 873 / 823 | 67,772 / 66,944 | 301 / 330 | 5.31 / 3.31 |
| 5 | RattleSQL | 869 / 893 | 69,008 / 68,784 | 355 / 326 | 5.63 / 5.59 |
| 1,000 | SQLite | 946 / 1,464 | 76,896 / 75,104 | 301 / 426 | 3.60 / 9.82 |
| 1,000 | RattleSQL | 1,094 / 1,326 | 78,228 / 77,524 | 299 / 448 | 7.81 / 12.75 |
| 24 models | SQLite | 967 / 1,245 | 68,168 / 67,276 | – | – |
| 24 models | RattleSQL | 899 / 967 | 69,836 / 70,816 | – | – |

The [timing harness](../tools/report_cost.py) starts a fresh interpreter
and runs the full report through exit. It includes imports, name lookup,
storage setup, loading every completed trial to find ties and JSON output.
The SQLite control changes the URL in a temporary copy of the command.
Peak is Linux VmHWM sampled before exit. The measurements exclude package
installation, training, backup and refitting. The process was pinned to
one logical CPU. Whole-command times varied substantially between runs.

For the separate lookup test the two backups had 114,688 and 380,928
bytes. The larger study adds 995 completed trials whose scores cannot
beat 0.1. Both engines returned trial 2 in both orders. First lookup
starts after imports and includes opening the study and checking the
answer. After one warmup, the 38th sorted time of 40 `best_trial` calls
is p95. RattleSQL was slower on this measure in both orders at both sizes.

### Ten thousand trials

For a single objective, try
`rattlesql-study "$copy" --study "model-A" --compact --json`.
It reads finished scores and constraints first and skips losing parameters.
The default command loads every trial and checks the result against Optuna’s
`best_trial`. Choose that mode for an independent score check.
Both modes keep scores in memory. Join and input limits still apply.

**How many settings tied?** [v0.3.2](release.md#checks-for-v032) makes a separate
lookup for each winner. On main the [report](../bindings/rattlesql/study.py)
asks for up to 128 winners at a time. It uses Optuna 5.1.0’s internal trial
decoder for conditional and categorical settings. It checks every returned ID,
trial number, state, score and constraint before printing any results.

| Feasible winners | v0.3.2 compact | Main compact | Full, either build |
| ---: | ---: | ---: | ---: |
| 2 | 40 / 2 | 34 / 1 | 148 / 20 |
| 20 | 148 / 20 | 34 / 1 | 148 / 20 |
| 200 | 1,228 / 200 | 40 / 2 | 148 / 20 |

Each cell shows **SQL statements / parameter queries** through SQLAlchemy,
including setup. Both drivers gave the same counts. With 128 and 129 winners,
main issued one and two parameter queries respectively. Each batch reads the
trials and five related tables. At 200 winners, 26 of the 40 statements were SELECTs.
The other 14 were PRAGMAs.

`make long-report` builds [10,000 completed trials](../tools/long_report.py)
with 25,000 parameters. The first snapshot is 5,263,360 bytes. Trial 0
(linear, rate 0.001) and trial 9,999 (tree, rate 1.0, depth 20) scored 0.1.
Trial 1 scored better and trial 2 tied, but both exceeded the memory budget.
For N winners we also set trials 3 through N to 0.1 in a private copy.
All exports preserved each backup and directory. Every ordered winner,
parameter and constraint matched the producer.

We ran the same [counting wrapper](../tools/report_cost.py) against the
[public wheel](https://pypi.org/project/RattleSQL/0.3.2/) before changing the
lookup. For example, run `python -I tools/report_cost.py sqlite+rattlesql --count "$copy" --compact --json`
on the generated fixture. Standard error reports peak KiB, statements, SELECTs
and parameter queries. With 200 winners, the released reader took 9.86 s
and 81,992 KiB in compact mode and 14.94 s and 180,324 KiB in full mode.

**Development wheel** on the same backups, in seconds / peak KiB.
Read the first pass down and the second up within each group.

| Winners | Driver and mode | First pass | Reverse pass |
| ---: | --- | ---: | ---: |
| 2 | SQLite full | 8.49 / 185,316 | 7.69 / 185,300 |
| 2 | RattleSQL full | 12.62 / 185,272 | 13.85 / 183,740 |
| 2 | RattleSQL compact | 3.56 / 84,100 | 2.61 / 85,092 |
| 2 | SQLite compact | 2.50 / 79,116 | 2.57 / 79,088 |
| 20 | SQLite full | 7.25 / 186,196 | 8.21 / 186,104 |
| 20 | RattleSQL full | 15.09 / 185,496 | 14.36 / 184,644 |
| 20 | RattleSQL compact | 3.23 / 86,820 | 2.09 / 85,764 |
| 20 | SQLite compact | 2.27 / 80,248 | 2.19 / 80,308 |
| 200 | SQLite full | 9.25 / 185,292 | 7.39 / 184,280 |
| 200 | RattleSQL full | 14.08 / 185,368 | 12.67 / 185,900 |
| 200 | RattleSQL compact | 2.83 / 87,012 | 2.92 / 86,888 |
| 200 | SQLite compact | 2.41 / 80,168 | 2.74 / 81,076 |
| 128 | RattleSQL compact | 2.62 / 85,816 | 2.56 / 87,816 |
| 128 | SQLite compact | 2.16 / 81,932 | 2.16 / 80,916 |
| 129 | RattleSQL compact | 2.69 / 87,888 | 2.72 / 85,964 |
| 129 | SQLite compact | 2.27 / 80,960 | 2.21 / 81,000 |

Each fresh process includes startup, imports, study discovery, SQL counting,
selection, JSON and exit. Peak RSS comes from Linux `VmHWM` after export.
Creation and backup time are excluded. The wrapper blocks SQLite connections
in the native reader. The SQLite control changes the URL. These are individual
observations on a shared x86-64 Xeon host with CPython 3.12.14, SQLite 3.53.1
and SQLAlchemy 2.1.10. Load varied considerably. Use the statement counts to
compare the amount of work across builds.

### Where lookup time went

On the 1,000-trial backup, replaying just the ranking statement through
the native API took 1.14 / 1.21 ms. Its six follow-up reads together
took 1.17 / 1.22 ms. An empty schema read took 0.046 / 0.045 ms.
These are medians of 40 replays after one warmup. Passing an in-memory
copy instead of the path took 1.13 / 1.22 ms for ranking. The image
API still copies bytes. Neither measure isolates physical disk time.

The [reader change](../src/join.rt) reserves field space up front
and checks the last rowid hit and its neighbor before binary search.
In a separate comparison, swap only the native library under the same
`direct_reports.py --worker large sqlite+rattlesql 40` worker using
`RATTLESQL_LIB`. The [earlier build](https://github.com/RattleSQL/RattleSQL/commit/f5c32f0852eb90a3798ca66bbecd5220b5990544bded66a005cb0f5a74a69f29)
and the measured build each ran four times against one 380,928-byte
study in order ABBA then BAAB. All eight runs returned trial 2 with
the same settings and no refusals. The median of the four ranking
medians fell from **1.333 to 1.226 ms**. The corresponding warm lookup
median fell from **6.86 to 6.55 ms**. Individual runs overlapped.
This small comparison gives no general latency guarantee.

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

With [v0.4.0](release.md#checks-for-v040) **6,977 of 9,439 SELECTs matched**. None of the completed
comparisons differed. The remaining 2,462 couldn't be compared. A passing
upstream test can include many refusals or never execute a SELECT.

The [v0.3.2 run](release.md#checks-for-v032) matched 6,974.
Three former refusals now match. Two Django queries use a column in
parentheses, one in a UNION. A Wagtail join selects a parenthesized
key with an alias, as in [Django’s prefetch](#fetch-a-page-of-tags-in-two-queries).
The SQLAlchemy counts stayed the same.

| Outcome | SQLAlchemy | Django | Wagtail | With Python functions |
| --- | ---: | ---: | ---: | ---: |
| Matched | 2,125 | 678 | 4,174 | 0 |
| Different | 0 | 0 | 0 | 0 |
| Native SQL refusal | 163 | 374 | 55 | 174 |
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

`make article-report` installs the optional Django 6.0.11
backend and uses Django's own [lookup models](../tools/article_report.py)
from the verified source archive. SQLite creates the example and takes
a private backup. Each backend reads that backup in two fresh processes.
The v0.4.0 wheel supports this read-only configuration for a separate
report process. Install it with the `[django]` extra in place of `[optuna]`
in the [setup above](#check-your-own-settings).

```python
DATABASES = {"default": {"ENGINE": "rattlesql.django", "NAME": "/absolute/path/to/backup.db"}}
USE_TZ = True
TIME_ZONE = "UTC"
```

Keep the backup closed and unchanged. With the application's models loaded,
use `article.get_next_by_pub_date()` or `article.get_previous_by_pub_date()`.
Django returned the sequence **1 → 2 → 3 → 7 → 4 → 6 → 5** in date order
and its reverse. Both endpoints raised `Article.DoesNotExist` as expected.
The first 18 SELECTs cover these links, the initial list, a headline filter, literal
percent and underscore in a biography, and a correlated `NOT EXISTS`
that finds author 3 without articles. The test checks all article fields,
including timezone-aware datetimes, and unchanged backup bytes and directory.

### Can Django restore the export?

Yes for authors, articles and tags. After the first 18 reads, Django groups
by author, including authors with no articles. Two more queries follow
the tag links in both directions. On main, four more prefetch articles
for every tag and filtered tags for a page of articles. The last seven feed Django's own
`dumpdata lookup.Author lookup.Article lookup.Tag`.

All **32 SELECTs** on main use native cursors in the candidate.
The v0.3.2 export takes 28 reads without the prefetch tests. The two exports
match byte for byte. Each has three authors, seven articles and four tags.
A fresh SQLite process runs `loaddata` on the reopened native export,
checks every foreign key and all eight tag links and repeats the summary below.
Articles 2 and 6 have no tags, Archive has no articles, and Science and Arts
share articles 3 and 7. The second dump reproduces all 5,612 bytes of JSON.
SQLite creates the destination schema and handles every write.

| Author | Articles | Most recent publication (UTC) |
| --- | ---: | --- |
| 1 | 4 | 2005-07-28 00:00 |
| 2 | 3 | 2005-08-01 09:00 |
| 3 | 0 | None |

The [backend](../bindings/rattlesql/django/base.py) uses Django's SQLite
compiler and field converters. Importing them loads the standard SQLite
module. An audit hook blocks SQLite connections and the runner checks
each native cursor. No migration, atomic block, row lock, schema editor
or test database management is supported. [Refusal tests](../tools/django_check.py)
exercise these limits. Use a separate process with the original backend for
normal operation. The v0.3.1 wheel lacks this backend. For these links
on v0.3.2 use `values_list()` or `dumpdata`.

### Fetch a page of tags in two queries

With the [wheel built on main](../bindings/README.md#local-wheel) and the
`[django]` extra, Django can fetch all the articles for four tags at once.

```python
tags = list(Tag.objects.order_by("pk").prefetch_related("articles"))
groups = [(tag.name, [article.pk for article in tag.articles.all()]) for tag in tags]
```

| Tag | Article IDs in model order |
| --- | --- |
| Science | 3, 7, 1 |
| Arts | 5, 3, 7 |
| Weather | 5, 4 |
| Archive | none |

Without prefetching, SQLite used five SELECTs for the first traversal and
four more for a second. With prefetching, both drivers used **two in total**.
Django gets the tags first. The second query joins the articles to their
tag IDs. The v0.3.2 reader refuses the parenthesized key in that query.
On main, [the parser](../src/sql.rt) recognizes a column in balanced
parentheses and keeps Django's alias `_prefetch_related_val_tag_id`.
The installed test checks both sets of column names and traverses the
cached results twice, including the empty group. Run `make article-report`.

**What about the other direction?** Show four articles with their tags,
leaving Weather out. The page starts inside a three-way tie on July 27.
Ordering by publication date and then ID skips only article 2.

```python
from datetime import datetime, timezone
from django.db.models import Prefetch

since = datetime(2005, 7, 27, tzinfo=timezone.utc)
tags = Tag.objects.exclude(name="Weather").order_by("name", "pk")
page = Article.objects.filter(pub_date__gte=since).order_by("pub_date", "pk")[1:5]
articles = list(page.prefetch_related(Prefetch("tag_set", queryset=tags, to_attr="visible_tags")))
```

Articles 3 and 7 each show Arts then Science. Article 4 had only Weather
and article 6 had no tags. Both still appear with empty lists. The second
query uses `_prefetch_related_val_article_id` to attach the tags.
v0.3.2 refuses that query. On main both drivers used two SELECTs across
two traversals. Without prefetching, SQLite needed nine on the restored export.

### How the date filter works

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

In the earlier shadow run the seven forward reads produced one empty match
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
reader with [derived column checks](https://github.com/RattleSQL/RattleSQL/tree/6a8abcc33a6aebae7204a524e46b199ca87d60d97b470f113b674941fb6608ea)
(SHA-256 `175fa7ee270feebd3ce126ec9ea9a107dd48e470227177fa872c1447975e0757`).
