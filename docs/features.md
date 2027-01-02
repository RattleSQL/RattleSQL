# 24 SQLite reads

![Matches out of 24 for each release, main, Turso and SQLite](../.github/reads.svg)

Each square corresponds to one statement below, in order. [Try them](https://rattlesql.dev/coverage.html#releases).
A match requires identical values, storage types and row order. A refusal returns an error
without rows. Unexpected output fails the run. SQLite supplies the reference for every row.

These examples cover one small database. A match says nothing about other forms of the same
feature, performance, writes, locking or recovery. See the [replacement goals](../PLAN.md#sqlite-replacement-gates)
and the separate [application comparison](dialect.md#three-engines).

Run `make features` on Linux x86-64. The [runner](../tools/features.py) creates a disposable
snapshot and verifies the release archives and the pyturso wheel by SHA-256. It compares
their results and the checked CLI with local SQLite. The original reference was SQLite 3.53.1.
The SQLite build needs JSON support. Column labels are outside this check.

## Can an application write?

| Operation | RattleSQL SDK | SQLite | Turso 0.8.4 |
| --- | --- | --- | --- |
| Create a table and commit an insert | Read-only | Pass | Pass |
| Roll back a transfer and reopen | Read-only | Pass | Pass |

The Python drivers start with 100 credits, verify a pending 60/40 split and roll it back.
Reopening must show only the original 100. Each driver uses its own temporary database.
RattleSQL tests its [experimental writer](update.md) separately on disposable files.
The read counts below exclude these operations.

## Unmatched reads

**v0.1.0** 23 → **v0.2.0** 9 → **v0.2.1** 0 → **v0.2.2** 0 → **v0.3.0** 0 → **v0.3.1** 0 → **v0.3.2** 0 → **v0.4.0** 0 → **main** 0

## Lookups

| Example | v0.1.0 | v0.2.0 | v0.2.1 | v0.2.2 | v0.3.0 | v0.3.1 | v0.3.2 | v0.4.0 | main | Turso 0.8.4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Rowid | Match | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Range | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Pagination | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Pattern | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Descending index | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |
| View | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |

## Relations

| Example | v0.1.0 | v0.2.0 | v0.2.1 | v0.2.2 | v0.3.0 | v0.3.1 | v0.3.2 | v0.4.0 | main | Turso 0.8.4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Left join | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Anti-join | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Membership | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Union | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |
| CTE | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Recursive CTE | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |

## Reports

| Example | v0.1.0 | v0.2.0 | v0.2.1 | v0.2.2 | v0.3.0 | v0.3.1 | v0.3.2 | v0.4.0 | main | Turso 0.8.4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Grouping | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Having | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Distinct count | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Filtered sum | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |
| Ranking | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Running total | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |

## Functions

| Example | v0.1.0 | v0.2.0 | v0.2.1 | v0.2.2 | v0.3.0 | v0.3.1 | v0.3.2 | v0.4.0 | main | Turso 0.8.4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NULL fallback | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| Text | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |
| JSON value | Refused | Match | Match | Match | Match | Match | Match | Match | Match | Match |
| JSON rows | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |
| Date arithmetic | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |
| Formatting | Refused | Refused | Match | Match | Match | Match | Match | Match | Match | Match |

## Reproduce in SQLite

```sql
CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT, planet INTEGER, radius INTEGER);
CREATE INDEX by_planet ON moons(planet DESC);
CREATE TABLE planets(id INTEGER PRIMARY KEY, name TEXT);
INSERT INTO planets VALUES (1,'Jupiter'),(2,'Saturn'),(3,'Mars');
INSERT INTO moons VALUES (-1,'Io',1,1822),(2,'Europa',1,1561),(7,'Titan',2,2575),(8,'Unknown',NULL,NULL);
CREATE VIEW large_moons AS SELECT name FROM moons WHERE radius>1800;

-- Rowid
SELECT name FROM moons WHERE id=7;
-- Range
SELECT id FROM moons WHERE radius BETWEEN 1500 AND 1900 ORDER BY id;
-- Pagination
SELECT name FROM moons ORDER BY radius DESC LIMIT 2 OFFSET 1;
-- Pattern
SELECT name FROM moons WHERE name LIKE 'e%' ORDER BY id;
-- Descending index
SELECT id FROM moons INDEXED BY by_planet WHERE planet=1 ORDER BY id;
-- View
SELECT name FROM large_moons ORDER BY name;
-- Left join
SELECT p.name,m.name FROM planets p LEFT JOIN moons m ON p.id=m.planet ORDER BY p.id,m.id;
-- Anti-join
SELECT id FROM planets p WHERE NOT EXISTS (SELECT 1 FROM moons m WHERE m.planet=p.id) ORDER BY id;
-- Membership
SELECT id FROM planets WHERE id NOT IN (SELECT planet FROM moons WHERE planet IS NOT NULL) ORDER BY id;
-- Union
SELECT name FROM moons UNION ALL SELECT name FROM planets ORDER BY name;
-- CTE
WITH q AS (SELECT name FROM moons WHERE planet=1) SELECT name FROM q ORDER BY name;
-- Recursive CTE
WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<3) SELECT n FROM q ORDER BY n;
-- Grouping
SELECT planet,count(*) FROM moons GROUP BY planet ORDER BY planet;
-- Having
SELECT planet,count(*) FROM moons GROUP BY planet HAVING count(*)>1 ORDER BY planet;
-- Distinct count
SELECT count(DISTINCT planet) FROM moons;
-- Filtered sum
SELECT sum(radius) FILTER (WHERE planet=1) FROM moons;
-- Ranking
SELECT name,row_number() OVER (ORDER BY radius DESC) FROM moons ORDER BY id;
-- Running total
SELECT id,sum(radius) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING) FROM moons ORDER BY id;
-- NULL fallback
SELECT coalesce(radius,0) FROM moons ORDER BY id;
-- Text
SELECT upper(substr(name,1,2)) FROM moons ORDER BY id;
-- JSON value
SELECT json_extract('{"moon":"Io"}','$.moon');
-- JSON rows
SELECT value FROM json_each('[1,2,3]') ORDER BY key;
-- Date arithmetic
SELECT date('2024-02-28','+1 day');
-- Formatting
SELECT printf('%04d',id) FROM moons ORDER BY id;
```
