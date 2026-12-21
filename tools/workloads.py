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


OWNER_FLAGS = """SELECT i.id, p.name, p.id IS ? AS selected,
       i.owner_id IS NOT DISTINCT FROM ? AS assigned
FROM issues i LEFT JOIN people p ON p.id = i.owner_id
WHERE i.id BETWEEN ? AND ? ORDER BY i.id"""
MARKED = [
    ("unassigned or Dev", OWNER_FLAGS, [None, 4, 8, 11]),
    ("Dev or unassigned", OWNER_FLAGS, [4, None, 8, 11]),
]


# Use the original issue as the key. Two unassigned issues share a queue.
PEERS = """SELECT b.id, b.title, b.owner_id
FROM issues a JOIN issues b ON a.owner_id IS b.owner_id
WHERE a.id = ? AND b.id <> a.id ORDER BY b.id LIMIT ? OFFSET ?"""
OTHER = """SELECT id, owner_id, author_id FROM issues
WHERE owner_id IS DISTINCT FROM author_id AND id BETWEEN ? AND ? ORDER BY id"""
ACCOUNTED = """SELECT count(*) FILTER (WHERE i.owner_id = p.id) AS owned,
       count(*) FILTER (WHERE i.owner_id IS p.id) AS accounted
FROM issues i LEFT JOIN people p ON p.id = i.owner_id WHERE i.id >= ?"""
ASSIGNMENTS = [
    ("unassigned peers", PEERS, [9, 7, 0]),
    ("remaining peers", PEERS, [9, 7, 7]),
    ("Dev's peers", PEERS, [3, 5, 0]),
    ("not the author", OTHER, [1, 12]),
    ("accounted issues", ACCOUNTED, [1]),
]


OWNER_AUDIT = """SELECT i.id, i.owner_id, p.id, i.owner_id = p.id AS known,
       i.owner_id IS p.id AS accounted, i.owner_id IS NOT i.author_id AS delegated
FROM issues i LEFT JOIN people p ON p.id = i.owner_id
WHERE i.id BETWEEN ? AND ? ORDER BY accounted, i.id"""
SELF_ASSIGNED = """SELECT owner_id = author_id AS assigned_self,
       owner_id IS author_id AS same, count(*) AS issues
FROM issues WHERE id >= ? GROUP BY 1, 2 ORDER BY 1, 2"""
AUDITS = [
    ("check assignees", OWNER_AUDIT, [7, 11]),
    ("self assignment", SELF_ASSIGNED, [1]),
]


TRIAGE = """SELECT id, title, priority
FROM issues
WHERE owner_id IS ?
  AND (priority >= ?
       OR state = ?)
ORDER BY id DESC LIMIT ? OFFSET ?"""
QUEUES = [
    ("Unassigned · page 1", TRIAGE, [None, 3, "reopened", 4, 0]),
    ("Unassigned · page 2", TRIAGE, [None, 3, "reopened", 4, 4]),
    ("Unassigned · page 3", TRIAGE, [None, 3, "reopened", 4, 8]),
    ("Dev", TRIAGE, [4, 3, "reopened", 4, 0]),
    ("Faye", TRIAGE, [6, 3, "reopened", 4, 0]),
]


def queues(app, env, node, db, path, image, record):
    pages = []
    roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
    missing = []
    # Candidates examined by each lookup and rows read by a scan.
    expected = [(7, 57), (13, 111), (14, 128), (5, 26), (0, 128)]
    for (title, sql, params), (hits, scanned) in zip(QUEUES, expected, strict=True):
        plans = []
        for hint in ("", " INDEXED BY by_owner", " NOT INDEXED"):
            query = sql.replace("FROM issues", "FROM issues" + hint)
            scans = []
            result, _ = catalogue.measure(app, env, node, db, path, image, query, params, scans)
            if not result:
                raise ValueError(f"refused {title}{hint}")
            plans.append((result, scans))
        (answer, seek), forced, (full, scan) = plans
        if forced != (answer, seek) or answer != full:
            raise ValueError(f"queue plans disagree for {title}")
        if [r[0] for r in seek] != [roots["by_owner"], roots["issues"]] or [r[0] for r in scan] != [roots["issues"]]:
            raise ValueError(f"wrong roots for {title}: {seek}, {scan}")
        if seek[0][2] != hits or seek[1][2] != hits or scan[0][2] != scanned or (not hits and seek[1][1]):
            raise ValueError(f"wrong queue work for {title}: {seek}, {scan}")
        if params[0] is None:
            missing.extend(row[0] for row in answer["rows"])
        pages.append(dict(name=title, params=params, rows=answer["rows"], index=seek[0][1:],
                          table=seek[1][1:], scan=scan[0][1:]))
        print(f"Queue {title} · index {seek[0][1:]} · table {seek[1][1:]} · scan {scan[0][1:]}", flush=True)
    if missing != [126, 99, 90, 72, 63, 54, 27, 18, 9]:
        raise ValueError(f"lost or repeated queue item: {missing}")
    demo = REPORT.with_name("queues.json")
    text = json.dumps(dict(sql=TRIAGE, pages=pages), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if record:
        demo.write_text(text)
    elif text != demo.read_text():
        raise ValueError("queue results changed. Review make workloads-record and the report diff.")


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
                # Supplemental requests stay outside the fixed release comparison.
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
                    for title, sql, params in MARKED:
                        result, work = catalogue.measure(app, env, node, db, path, image, sql, params)
                        flags = [[0, 1], [1, 0], [0, 0], [0, 0]]
                        if params[0] == 4:
                            flags = [pair[::-1] for pair in flags]
                        if not result or [row[2:] for row in result["rows"]] != flags:
                            raise ValueError(f"unexpected owner flags for {title}: {result}")
                        print(f"{title:22}", work, flush=True)
                    for title, sql, params in ASSIGNMENTS:
                        result, work = catalogue.measure(app, env, node, db, path, image, sql, params)
                        if not result:
                            raise ValueError(f"refused {title}")
                        rows = result["rows"]
                        if sql == PEERS:
                            source, size, start = params
                            ids = [i for i, _ in unassigned if i != source] if source == 9 else [8, 13, 23, 28, 33]
                            if [row[0] for row in rows] != ids[start:start + size]:
                                raise ValueError(f"unexpected peers for {title}: {rows}")
                        elif sql == ACCOUNTED and rows != [[114, 128]]:
                            raise ValueError(f"unexpected ownership totals: {rows}")
                        print(f"{title:22}", work, flush=True)
                    for title, sql, params in AUDITS:
                        result, work = catalogue.measure(app, env, node, db, path, image, sql, params)
                        if not result:
                            raise ValueError(f"refused {title}")
                        rows = result["rows"]
                        if sql == OWNER_AUDIT and rows[2] != [9, None, None, None, 1, 1]:
                            raise ValueError(f"missing owner was lost: {rows}")
                        if sql == SELF_ASSIGNED and rows != [[None, 0, 14], [0, 0, 92], [1, 1, 22]]:
                            raise ValueError(f"unexpected assignment counts: {rows}")
                        print(f"{title:22}", work, flush=True)
                    queues(app, env, node, db, path, image, record)
                if name == "airports":
                    # Sorting the whole directory exceeds the row and field limits of a full buffer.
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
