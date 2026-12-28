"""Replay the README's fixed read examples against SQLite and pinned Linux binaries."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import compatibility
import corpus
import dialect
from matrix import BINARY, ROOT
import release_compare
import turso_compare as turso

# Keep this panel fixed across releases. Each cell stands for exactly one statement.
SCHEMA = """
CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT, planet INTEGER, radius INTEGER);
CREATE INDEX by_planet ON moons(planet DESC);
CREATE TABLE planets(id INTEGER PRIMARY KEY, name TEXT);
INSERT INTO planets VALUES (1,'Jupiter'),(2,'Saturn'),(3,'Mars');
INSERT INTO moons VALUES (-1,'Io',1,1822),(2,'Europa',1,1561),(7,'Titan',2,2575),(8,'Unknown',NULL,NULL);
CREATE VIEW large_moons AS SELECT name FROM moons WHERE radius>1800;
"""
GROUPS = {
    "Lookups": [
        ("Rowid", "SELECT name FROM moons WHERE id=7"),
        ("Range", "SELECT id FROM moons WHERE radius BETWEEN 1500 AND 1900 ORDER BY id"),
        ("Pagination", "SELECT name FROM moons ORDER BY radius DESC LIMIT 2 OFFSET 1"),
        ("Pattern", "SELECT name FROM moons WHERE name LIKE 'e%' ORDER BY id"),
        ("Descending index", "SELECT id FROM moons INDEXED BY by_planet WHERE planet=1 ORDER BY id"),
        ("View", "SELECT name FROM large_moons ORDER BY name"),
    ],
    "Relations": [
        ("Left join", "SELECT p.name,m.name FROM planets p LEFT JOIN moons m ON p.id=m.planet ORDER BY p.id,m.id"),
        ("Anti-join", "SELECT id FROM planets p WHERE NOT EXISTS (SELECT 1 FROM moons m WHERE m.planet=p.id) ORDER BY id"),
        ("Membership", "SELECT id FROM planets WHERE id NOT IN (SELECT planet FROM moons WHERE planet IS NOT NULL) ORDER BY id"),
        ("Union", "SELECT name FROM moons UNION ALL SELECT name FROM planets ORDER BY name"),
        ("CTE", "WITH q AS (SELECT name FROM moons WHERE planet=1) SELECT name FROM q ORDER BY name"),
        ("Recursive CTE", "WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<3) SELECT n FROM q ORDER BY n"),
    ],
    "Reports": [
        ("Grouping", "SELECT planet,count(*) FROM moons GROUP BY planet ORDER BY planet"),
        ("Having", "SELECT planet,count(*) FROM moons GROUP BY planet HAVING count(*)>1 ORDER BY planet"),
        ("Distinct count", "SELECT count(DISTINCT planet) FROM moons"),
        ("Filtered sum", "SELECT sum(radius) FILTER (WHERE planet=1) FROM moons"),
        ("Ranking", "SELECT name,row_number() OVER (ORDER BY radius DESC) FROM moons ORDER BY id"),
        ("Running total", "SELECT id,sum(radius) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING) FROM moons ORDER BY id"),
    ],
    "Functions": [
        ("NULL fallback", "SELECT coalesce(radius,0) FROM moons ORDER BY id"),
        ("Text", "SELECT upper(substr(name,1,2)) FROM moons ORDER BY id"),
        ("JSON value", """SELECT json_extract('{"moon":"Io"}','$.moon')"""),
        ("JSON rows", "SELECT value FROM json_each('[1,2,3]') ORDER BY key"),
        ("Date arithmetic", "SELECT date('2024-02-28','+1 day')"),
        ("Formatting", "SELECT printf('%04d',id) FROM moons ORDER BY id"),
    ],
}
CASES = [case for group in GROUPS.values() for case in group]

# Frozen outcomes let the offline test redraw the chart without downloading binaries.
# make features replays the archived CLIs and wheel to verify these by name.
FIRST = compatibility.TAG
PREVIEW = release_compare.TAG
PATCH = release_compare.PATCH_TAG
RELEASES = (FIRST, PREVIEW, PATCH)
TURSO = f"Turso {turso.VERSION}"
BASELINES = {
    FIRST: {name for name, _ in CASES if name != "Rowid"},
    PREVIEW: {"Descending index", "View", "Union", "Recursive CTE", "Filtered sum",
              "Text", "JSON rows", "Date arithmetic", "Formatting"},
    PATCH: set(),
    TURSO: set(),
}


# Run the two writable drivers in isolation. Only the temporary directory
# contains the pinned wheel, and neither driver sees a user database.
TRANSACTION = """
from contextlib import closing
import os
import sqlite3
import sys
sys.path.insert(0, os.getcwd())
import turso

for driver in (sqlite3, turso):
    path = driver.__name__ + ".db"
    with closing(driver.connect(path, isolation_level=None)) as db:
        db.execute("CREATE TABLE wallet(id INTEGER PRIMARY KEY, credits INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO wallet VALUES(1,100)")
        db.execute("COMMIT")
        db.execute("BEGIN")
        db.execute("UPDATE wallet SET credits=60 WHERE id=1")
        db.execute("INSERT INTO wallet VALUES(2,40)")
        if db.execute("SELECT * FROM wallet ORDER BY id").fetchall() != [(1,60),(2,40)]:
            raise ValueError("missing pending transfer")
        db.execute("ROLLBACK")
    with closing(driver.connect(path)) as db:
        if db.execute("SELECT * FROM wallet").fetchall() != [(1,100)]:
            raise ValueError("failed rollback")
"""


def measure(folder, binary, full=False):
    path = folder / "moons.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        expected = {name: db.execute(sql).fetchall() for name, sql in CASES}
    if len(expected) != 24 or [len(group) for group in GROUPS.values()] != [6] * 4 or not all(expected.values()):
        raise ValueError("expected 24 distinct examples with nonempty results")
    before = corpus.fingerprint(path)

    def run(cli):
        refused = set()
        for name, sql in CASES:
            result = subprocess.run([cli, path, sql], capture_output=True, text=True, timeout=10)
            try:
                verdict = dialect.compare(result, expected[name], sql)
            except ValueError as exc:
                raise ValueError(f"{cli}: {name}: {exc}") from exc
            if verdict is None:
                refused.add(name)
            elif verdict != "match":
                raise ValueError(f"{cli}: {name} changed row order")
        if corpus.fingerprint(path) != before:
            raise ValueError("example database changed")
        return refused

    if full:
        for tag, digest in [(FIRST, compatibility.SHA256), (PREVIEW, release_compare.CLI),
                            (PATCH, release_compare.PATCH_CLI)]:
            app = folder / tag
            app.mkdir()
            refused = run(compatibility.download(app, tag, digest))
            if refused != BASELINES[tag]:
                raise ValueError(f"{tag} changed: {refused ^ BASELINES[tag]}")
        wheel = corpus.source(turso.WHEEL, turso.DIGEST, origin="https://files.pythonhosted.org/packages/")
        with TemporaryDirectory() as work:
            with ZipFile(wheel) as package:
                package.extractall(work)
            subprocess.run([sys.executable, "-I", "-S", "-c", TRANSACTION], cwd=work, timeout=30, check=True)
        answers = turso.replay(wheel, path.read_bytes(), [(name, sql, []) for name, sql in CASES])
        for (name, _), answer in zip(CASES, answers, strict=True):
            wanted = [list(map(dialect.field, row)) for row in expected[name]]
            if (len(answer) != 3 or answer[0] != name
                    or [list(map(dialect.field, row)) for row in answer[2]] != wanted):
                raise ValueError(f"{TURSO} changed: {name}: {answer}")
    return {**{tag: BASELINES[tag] for tag in RELEASES}, "main": run(binary),
            TURSO: BASELINES[TURSO], "SQLite": set()}


def replay(results):
    """Keep the public replay on the frozen queries, independent of future changes to main."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        queries = [dict(name=name, sql=sql, rows=db.execute(sql).fetchall(),
                        matches=[name not in results[tag] for tag in RELEASES])
                   for name, sql in CASES]
    return json.dumps(dict(releases=RELEASES, queries=queries), indent=2, ensure_ascii=False) + "\n"


def chart(results):
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="340" viewBox="0 0 760 340" role="img" aria-labelledby="title desc">',
           '<title id="title">24 SQLite reads across releases</title>',
           '<desc id="desc">' + '. '.join(f'{tag} matched {24-len(gaps)}' for tag, gaps in results.items()) + '.</desc>',
           '<rect width="760" height="340" rx="14" fill="#000621"/>',
           '<g font-family="Arial, Helvetica, sans-serif" font-size="20" fill="#ffecbc">',
           '<path d="M24 220H736" stroke="#364468"/>',
           '<text x="24" y="36" font-weight="bold">RattleSQL</text>',
           '<text x="734" y="36" text-anchor="end">Matched</text>']
    for i, group in enumerate(GROUPS):
        svg.append(f'<text x="{209+i*125}" y="36" text-anchor="middle">{group}</text>')
    for (tag, gaps), y in zip(results.items(), (70, 111, 152, 193, 248, 289), strict=True):
        color = "#ff823d" if tag == PATCH else "#ffecbc"
        svg.append(f'<g transform="translate(0 {y})" fill="{color}"><text x="24" y="7">{tag}</text>')
        for i, (name, _) in enumerate(CASES):
            x = 155 + (i // 6) * 125 + (i % 6) * 19
            style = ' fill="none" stroke="#8591ae" stroke-width="1.5"' if name in gaps else ''
            svg.append(f'<rect x="{x}" y="-7" width="14" height="14" rx="3"{style}/>')
        svg.append(f'<text x="734" y="7" text-anchor="end" font-weight="bold">{24-len(gaps)} / 24</text></g>')
    svg.append('<text x="24" y="324" font-size="19" fill="#bec9e2">Each square is one query. Empty squares are refusals.</text></g></svg>')
    return "\n".join(svg) + "\n"


def report(results):
    lines = ["# 24 SQLite reads", "",
             "Each square in the [README](../README.md) corresponds to one statement below, in order.",
             "A match requires identical values, storage types and row order. A refusal returns an error",
             "without rows. Unexpected output fails the run. SQLite supplies the reference for every row.", "",
             "These examples cover one small database. A match says nothing about other forms of the same",
             "feature, performance, writes, locking or recovery. See the [replacement goals](../PLAN.md#sqlite-replacement-gates)",
             "and the separate [application comparison](dialect.md#three-engines).", "",
             "Run `make features` on Linux x86-64. The [runner](../tools/features.py) creates a disposable",
             "snapshot and verifies the three release archives and the pyturso wheel by SHA-256. It compares",
             "their results and the checked CLI with local SQLite. The original reference was SQLite 3.53.1.",
             "The SQLite build needs JSON support. Column labels are outside this check.", "",
             "## Can an application write?", "",
             f"| Operation | RattleSQL public API | SQLite | {TURSO} |",
             "| --- | --- | --- | --- |",
             "| Create a table and commit an insert | Read-only | Pass | Pass |",
             "| Roll back a transfer and reopen | Read-only | Pass | Pass |", "",
             "The Python drivers start with 100 credits, verify a pending 60/40 split and roll it back.",
             "Reopening must show only the original 100. Each driver uses its own temporary database.",
             "RattleSQL tests its [experimental writer](transactions.md) separately on disposable files.",
             "The read counts below exclude these operations.", "",
             "## Unmatched reads", "",
             " → ".join(f"**{tag}** {len(results[tag])}" for tag in (*RELEASES, "main")), ""]
    for group, cases in GROUPS.items():
        lines.extend([f"## {group}", "", f"| Example | {FIRST} | {PREVIEW} | {PATCH} | main | {TURSO} |",
                      "| --- | --- | --- | --- | --- | --- |"])
        for name, _ in cases:
            marks = ["Refused" if name in gaps else "Match" for tag, gaps in results.items() if tag != "SQLite"]
            lines.append(f"| {name} | " + " | ".join(marks) + " |")
        lines.append("")
    lines.extend(["## Reproduce in SQLite", "", "```sql", SCHEMA.strip(), ""])
    for name, sql in CASES:
        lines.extend([f"-- {name}", sql + ";"])
    return "\n".join(lines + ["```", ""])


def readme(original, results):
    start, end = "<!-- reads -->", "<!-- /reads -->"
    if original.count(start) != 1 or original.count(end) != 1 or original.index(start) >= original.index(end):
        raise ValueError("missing or ambiguous README chart markers")
    counts = " → ".join(str(len(CASES) - len(results[tag])) for tag in RELEASES)
    alt = ", ".join(f"{tag} {24-len(refused)}/24" for tag, refused in results.items())
    missing = [name for name, _ in CASES if name in results["main"]]
    detail = "Open on main · " + ", ".join(missing) if missing else "One sample database. Reads only."
    return (original.split(start)[0] + start + "\n"
            f"Matches on [24 fixed reads](docs/features.md) · **{counts}** through {PATCH}. "
            "[Explore the queries](https://rattlesql.dev/coverage.html#releases)\n\n"
            f"![{alt}](.github/reads.svg)\n\n{detail}\n" + end + original.split(end)[1])


def check(results, record=False):
    intro = ROOT / "README.md"
    for path, content in [(ROOT / ".github/reads.svg", chart(results)), (ROOT / "docs/features.md", report(results)),
                          (ROOT / "site/versions.json", replay(results)),
                          (intro, readme(intro.read_text(encoding="utf-8"), results))]:
        if record:
            path.write_text(content, encoding="utf-8")
        elif path.read_text(encoding="utf-8") != content:
            raise ValueError(f"{path.name} is stale. Review changes with make features-record")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        results = measure(Path(folder), BINARY, full=True)
    print(f"SQLite {sqlite3.sqlite_version} · " + " · ".join(f"{k} {24-len(v)}/24" for k, v in results.items()))
    check(results, args.record)
