"""Run fixed application requests against disposable issue and airport snapshots."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import catalogue
import corpus
from matrix import ROOT
from node_corpus import consumer

REPORT = ROOT / "site/workloads.json"
ISSUES = [
    ("issue detail", "SELECT id, title, state, priority FROM issues WHERE id=?", [7]),
    ("open queue", "SELECT id, title, priority FROM issues WHERE state IN (?, ?) "
     "ORDER BY priority DESC, id LIMIT ?", ["open", "reopened", 5]),
    ("my issues", "SELECT id, title FROM issues WHERE owner_id=? ORDER BY id DESC LIMIT ?", [2, 5]),
    ("unassigned", "SELECT i.id, i.title FROM issues i LEFT JOIN people p ON i.owner_id=p.id "
     "WHERE p.id IS NULL AND i.state<>? ORDER BY i.id LIMIT ?", ["closed", 5]),
    ("owner workload", "SELECT p.name, count(i.id) AS tickets, sum(i.minutes) AS minutes FROM people p "
     "LEFT JOIN issues i ON p.id=i.owner_id GROUP BY p.id, p.name ORDER BY tickets DESC, p.id", []),
    ("next comments", "SELECT id, body FROM comments WHERE issue_id=? AND id>? ORDER BY id LIMIT ?", [7, 10, 3]),
    ("quiet issues", "SELECT i.id, i.title FROM issues i LEFT JOIN comments c ON c.issue_id=i.id "
     "WHERE c.id IS NULL ORDER BY i.id LIMIT ?", [4]),
    ("closed by owner", "SELECT p.name, count(*) AS closed FROM people p JOIN issues i ON p.id=i.owner_id "
     "WHERE i.state=? GROUP BY p.id, p.name ORDER BY closed DESC, p.id", ["closed"]),
    ("frequent reporters", "SELECT author_id, count(*) AS reports FROM issues GROUP BY author_id "
     "HAVING count(*)>=? ORDER BY reports DESC, author_id", [20]),
    ("active owners", "SELECT name FROM people WHERE id IN (SELECT owner_id FROM issues WHERE state=?) "
     "ORDER BY name", ["open"]),
]
AIRPORTS = [
    ("heathrow", "SELECT ident, name, latitude_deg, longitude_deg FROM airports WHERE ident=?", ["EGLL"]),
    ("missing airport", "SELECT id, name FROM airports WHERE ident=?", ["NO_SUCH_AIRPORT"]),
    ("airport codes", "SELECT ident, iata_code, name FROM airports WHERE ident IN (?, ?, ?) ORDER BY ident",
     ["EGLL", "LFPG", "KJFK"]),
    ("city search", "SELECT ident, name FROM airports WHERE municipality=? AND scheduled_service=? "
     "ORDER BY name, id LIMIT ?", ["London", "yes", 6]),
    ("highest airports", "SELECT ident, name, elevation_ft FROM airports WHERE scheduled_service=? "
     "AND elevation_ft IS NOT NULL ORDER BY elevation_ft DESC, id LIMIT ?", ["yes", 5]),
    ("arctic airports", "SELECT ident, name FROM airports WHERE latitude_deg>=? AND scheduled_service=? "
     "ORDER BY latitude_deg DESC, id LIMIT ?", [66, "yes", 5]),
    ("flight regions", "SELECT DISTINCT iso_region FROM airports WHERE iso_country=? AND scheduled_service=? "
     "ORDER BY iso_region LIMIT ?", ["CA", "yes", 6]),
    ("airport types", "SELECT type, count(*) AS sites FROM airports WHERE iso_country=? "
     "GROUP BY type ORDER BY sites DESC, type", ["GB"]),
    ("mountain fields", "SELECT count(*) AS fields FROM airports WHERE elevation_ft BETWEEN ? AND ? "
     "AND type NOT IN (?, ?)", [8000, 10000, "closed", "heliport"]),
    ("elevation in metres", "SELECT ident, elevation_ft * 0.3048 AS metres FROM airports WHERE ident=?", ["EGLL"]),
]


BY_OWNER = """SELECT i.id, i.title, p.name
FROM issues i LEFT JOIN people p
  ON p.id = i.owner_id
WHERE i.owner_id IS ?
ORDER BY i.id LIMIT ? OFFSET ?"""
OWNERS = [
    ("unassigned first", BY_OWNER, [None, 5, 0]),
    ("unassigned next", BY_OWNER, [None, 5, 5]),
    ("unassigned last", BY_OWNER, [None, 5, 10]),
    ("assigned to Dev", BY_OWNER, [4, 5, 0]),
    ("idle owner", BY_OWNER, [6, 5, 0]),
]


def tracker(folder):
    path = folder / "issues.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA page_size=1024;
            PRAGMA foreign_keys=ON;
            CREATE TABLE people(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE issues(id INTEGER PRIMARY KEY, title TEXT NOT NULL, state TEXT NOT NULL,
                priority INTEGER, owner_id INTEGER REFERENCES people(id), author_id INTEGER REFERENCES people(id),
                minutes INTEGER);
            CREATE TABLE comments(id INTEGER PRIMARY KEY, issue_id INTEGER REFERENCES issues(id), body TEXT);
            CREATE INDEX by_owner ON issues(owner_id);
            CREATE INDEX by_issue ON comments(issue_id);
        """)
        db.executemany("INSERT INTO people VALUES (?,?)",
                       enumerate(["Alice", "Brooke", "Cleo", "Dev", "Émile", "Faye"], 1))
        titles = ["Missing preview", "Failed upload", "Broken link", "Slow search", "Login timeout"]
        states = ["open", "closed", "reopened", "closed", "open", "closed", "closed"]
        # One idle owner. Every ninth issue is unassigned and every eighth has no comments.
        db.executemany("INSERT INTO issues VALUES (?,?,?,?,?,?,?)", [
            (i, f"{titles[(i // 7) % 5]} #{i}", states[i % 7], i % 4 + 1,
             None if i % 9 == 0 else 1 + i % 5, 1 + i % 6, (i * 7) % 90 + 1)
            for i in range(1, 129)])
        db.executemany("INSERT INTO comments(issue_id,body) VALUES (?,?)", [
            (i, body) for i in range(1, 129) if i % 8 != 0
            for body in ("Reproduced", "Patch ready", "Verified")])
        db.commit()
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("unexpected broken reference")
    return path


def run(app, env, *, record=False):
    previous = json.loads(REPORT.read_text()) if REPORT.exists() else {}
    report = {}
    node = consumer(app, env)
    for name, build, cases in (("issues", tracker, ISSUES), ("airports", corpus.airports, AIRPORTS)):
        with TemporaryDirectory() as tmp:
            path = build(Path(tmp))
            before, image = corpus.fingerprint(path), path.read_bytes()
            items = report[name] = []
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                for title, sql, params in cases:
                    if (db.execute(sql, params).fetchone() is None) != (title == "missing airport"):
                        raise ValueError(f"unexpected fixture for {title}")
                    result, work = catalogue.measure(app, env, node, db, path, image, sql, params)
                    items.append(dict(name=title, sql=sql, params=params, matched=result is not None,
                                      work=work, result=result))
                    print(f"{title:22}", work or "refused", flush=True)
                # Separate from the fixed release comparison. Sorting the whole
                # directory exceeds the row and field limits of a full buffer.
                if name == "issues":
                    unassigned = []
                    for title, sql, params in OWNERS:
                        result, work = catalogue.measure(app, env, node, db, path, image, sql, params)
                        if not result:
                            raise ValueError(f"refused {title}")
                        owner = params[0]
                        rows = [(i, person) for i, _, person in result["rows"]]
                        if owner is None:
                            unassigned.extend(rows)
                        elif rows != ([(i, "Dev") for i in (3, 8, 13, 23, 28)] if owner == 4 else []):
                            raise ValueError(f"unexpected owner for {title}: {rows}")
                        print(f"{title:22}", work, flush=True)
                    if unassigned != [(i, None) for i in range(9, 129, 9)]:
                        raise ValueError(f"missing or repeated issue: {unassigned}")
                if name == "airports":
                    sql = ("SELECT ident,name,latitude_deg FROM airports "
                           "ORDER BY latitude_deg DESC,id LIMIT ? OFFSET ?")
                    result, work = catalogue.measure(app, env, node, db, path, image, sql, [3, 0])
                    if (not result or [row[0] for row in result["rows"]] != ["CA-1252", "CA-0605", "CYLT"]
                            or work != {"rows": 3, "pages": 2977, "decoded": 86582}):
                        raise ValueError(f"unexpected northern airfields: {result}, {work}")
                    print("Northernmost three · supplemental", work, flush=True)
            if before != corpus.fingerprint(path):
                raise ValueError(f"{name} snapshot changed")
            print(f"SQLite {sqlite3.sqlite_version} · {sum(i['matched'] for i in items)}/{len(items)} {name} queries matched")
    for name, baseline in previous.items():
        for old, new in zip(baseline, report[name], strict=True):
            if any(old[k] != new[k] for k in ("name", "sql", "params")):
                raise ValueError(f"workload changed: {old['name']}")
            if old["matched"] and json.dumps(old["result"]) != json.dumps(new["result"]):
                raise ValueError(f"lost or changed result: {old['name']}")
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if record:
        REPORT.write_text(text)
    elif text != REPORT.read_text():
        raise ValueError("workload results changed. Review make workloads-record and the report diff.")
