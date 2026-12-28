"""Exercise Linux package upgrades from integer-only drivers or the published SDK."""
import argparse
from contextlib import closing
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from runpy import run_path
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import corpus
from node_corpus import tagged
from package import LIB, ROOT
from python_wheel import TAG, VERSION

OLD_PYTHON = "0.0.dev0"
OLD_NODE = "0.0.0-dev.0"
PREVIEW_PYTHON = "0.0.dev1"
PREVIEW_NODE = "0.0.0-dev.1"
NODE = json.loads((ROOT / "bindings/node/package.json").read_text())["version"]


def check_baseline(wheel, tarball):
    # The same dev0 version also shipped in local builds with typed parameters.
    # Check the source files at 585941e before importing either old package.
    with ZipFile(wheel) as py, tarfile.open(tarball) as js:
        if sha256(py.read("rattlesql/__init__.py")).hexdigest() != (
                "f6555d5384d769ee82657eb316c110b221e9004fb0d0f5413c6309b2ce4cfbab"):
            raise ValueError("expected the integer-only Python module at 585941e")
        if sha256(js.extractfile("package/index.js").read()).hexdigest() != (
                "31049fb72f105911b3900bca626649b13a32d4ad8e0c08a04c30b01dce913f71"):
            raise ValueError("expected the integer-only Node module at 585941e")
        if py.read("rattlesql/librattlesql.so") != js.extractfile("package/librattlesql.so").read():
            raise ValueError("old packages contain different engines")


def released_packages(app):
    # Verify the tag's pinned digest before reading either installer. A
    # local build with the same dev1 version need not be the public binary.
    from driver_preview import STEM, contents
    from release_compare import sdk_archive
    files = dict(contents(sdk_archive(), STEM))
    folder = app / "release"
    for kind, name in (("wheels", f"rattlesql-{PREVIEW_PYTHON}-{TAG}.whl"),
                       ("node", f"rattlesql-{PREVIEW_NODE}.tgz")):
        (folder / kind).mkdir(parents=True)
        (folder / kind / name).write_bytes(files[name])
    (folder / "rattlesql.h").write_bytes(files["c/include/rattlesql.h"])
    return folder, files["c/lib/librattlesql.so"]


def check_engines(wheel, tarball, expected):
    # Version numbers can stay the same across local builds.
    with ZipFile(wheel) as py, tarfile.open(tarball) as js:
        if py.read("rattlesql/librattlesql.so") != expected:
            raise ValueError(f"{wheel.name} contains a different engine")
        if js.extractfile("package/librattlesql.so").read() != expected:
            raise ValueError(f"{tarball.name} contains a different engine")


def sqlite_case(db, sql, params, expected=None, *, shared=False):
    cursor = db.execute(sql, params)
    rows = cursor.fetchall()
    if expected is not None and rows != expected:
        raise ValueError(f"review SQLite result for {sql}: {rows}")
    return dict(sql=sql, shared=shared, params=list(map(tagged, params)),
                rows=[list(map(tagged, row)) for row in rows],
                columns=[d[0] for d in cursor.description])


def preview_probes(app, db):
    cases = []

    def record(sql, params, expected, *, shared=False):
        cases.append(sqlite_case(db, sql, params, expected, shared=shared))

    record("SELECT ?2,?1,?2,?", [b"\0", "雪", None], [("雪", b"\0", "雪", None)])

    # Cross the old buffer limit. One bucket is NULL and one has no
    # qualifying rows for its filtered count.
    db.executescript("""CREATE TABLE events(n INTEGER,bucket INTEGER,channel INTEGER);
        WITH RECURSIVE s(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM s WHERE i<65536)
        INSERT INTO events SELECT nullif(i,0),nullif(i%8,0)-4,nullif((i/8)%4,0)-2 FROM s;""")
    record("SELECT n BETWEEN ? AND ? AS fits,count(*) AS events,count(*) FILTER (WHERE n<=?) AS early "
           "FROM events GROUP BY 1 ORDER BY 1", [1, 50000, 10000],
           [(None, 1, 0), (0, 15536, 0), (1, 50000, 10000)])

    record("PRAGMA table_info(events)", [], [(i, name, "INTEGER", 0, None, 0)
                                              for i, name in enumerate(("n", "bucket", "channel"))])
    record("PRAGMA table_xinfo(no_such_table)", [], [])

    # Both signed limits are outside the safe integer range of a JS Number.
    first, last = -(1 << 63), (1 << 63) - 1
    title = "Snow\0雪"
    db.executescript("""CREATE TABLE titles(id INTEGER PRIMARY KEY, title TEXT COLLATE BINARY);
        CREATE INDEX by_title ON titles(title);
        CREATE INDEX reverse_title ON titles(title DESC);""")
    db.executemany("INSERT INTO titles VALUES (?,?)",
                   [(first, title), (last, title), (1, ""), (2, "Snow"), (3, None), (4, b"Snow")])
    db.commit()
    for index, endpoint in (("by_title", last), ("reverse_title", first)):
        source = f" FROM titles INDEXED BY {index} WHERE title BETWEEN ? AND ?"
        record("SELECT id,max(title) AS winner" + source, ["", title], [(endpoint, title)])
        record("SELECT id,max(title) AS winner,count(*) AS tracks" + source, ["", title], [(first, title, 4)])
        record("SELECT id,max(title) FILTER (WHERE id>?) AS winner" + source, [first, "", title], [(last, title)])
        record("SELECT id,max(title) AS winner,count(*) AS tracks" + source, [title, ""], [(None, None, 0)])
    # Repeat the last three fixed read gaps with bindings. A driver upgrade
    # alone cannot make these work against the released engine.
    db.execute("CREATE VIEW named_titles(key,label) AS SELECT id,title FROM titles WHERE id>0")
    record("SELECT label FROM named_titles WHERE key=?", [last], [(title,)])
    record("SELECT date(?,?) AS tomorrow", ["2024-02-28", "+1 day"], [("2024-02-29",)])
    record("WITH RECURSIVE q(n) AS (VALUES(?) UNION ALL SELECT n+? FROM q WHERE n<?) "
           "SELECT n FROM q ORDER BY n", [1, 3, 6], [(1,), (4,), (7,)])
    # Preserve 64-bit seeds across drivers. An empty page still has a header.
    series = ("WITH q AS (SELECT ? AS tick UNION ALL SELECT tick-1 AS step FROM q "
              "ORDER BY step LIMIT ? OFFSET ?) SELECT * FROM q ORDER BY tick")
    record(series, [last, 2, 1], [(last - 2,), (last - 1,)])
    record(series, [first, 0, 1], [])
    record("WITH seq(x) AS (VALUES(?) UNION ALL SELECT s.x+1 FROM seq AS s WHERE s.x<? "
           "ORDER BY s.x+1 DESC) SELECT x FROM seq", [first, first + 2], [(first,), (first + 1,), (first + 2,)])
    record("WITH seq(x) AS (VALUES(?),(?) UNION ALL SELECT x+1 FROM seq WHERE x<?) "
           "SELECT x FROM seq", [1, last, 3], [(1,), (last,), (2,), (3,)])
    record("WITH seq(x) AS (VALUES(?),(?) UNION ALL SELECT x+2 FROM seq WHERE x<? ORDER BY 1) "
           "SELECT count(*),min(x),max(x),sum(x) FROM seq", [0, 1, 99998],
           [(100000, 0, 99999, 4999950000)])
    record("WITH seq(x) AS (VALUES(?) UNION SELECT (x+?)%? FROM seq) SELECT x FROM seq",
           [1, 2, 6], [(1,), (3,), (5,)])
    record("WITH seq(x) AS (VALUES(?) UNION ALL SELECT x+1 FROM seq WHERE x<? "
           "UNION ALL SELECT x+10 FROM seq WHERE x<?) SELECT x FROM seq",
           [0, 2, 20], [(n,) for n in (0, 1, 10, 2, 11, 20, 12, 21, 22)])
    db.executescript("""CREATE TABLE edge(id INTEGER PRIMARY KEY, child INTEGER, tag TEXT, parent INTEGER);
        INSERT INTO edge(parent,child) VALUES(1,2),(1,3),(2,4),(3,4),(4,1);""")
    record("WITH path(node) AS (VALUES(?) UNION SELECT child FROM edge JOIN path ON edge.parent=path.node) "
           "SELECT node FROM path ORDER BY node", [1], [(1,), (2,), (3,), (4,)])
    db.executescript("""CREATE TABLE folders(id INTEGER PRIMARY KEY, parent INTEGER);
        INSERT INTO folders VALUES(-9,NULL),(0,-9),(5,0);""")
    record("WITH q(n) AS (VALUES(?) UNION SELECT f.parent FROM folders f JOIN q ON f.id=q.n "
           "WHERE f.parent IS NOT NULL) SELECT n FROM q ORDER BY n", [5], [(-9,), (0,), (5,)])
    record("WITH walk(n) AS (VALUES(?) UNION ALL SELECT e.child FROM walk w JOIN edge e "
           "ON w.n=e.parent ORDER BY 1 LIMIT ?) SELECT n FROM walk", [1, 5], [(1,), (2,), (3,), (4,), (1,)])
    record("WITH walk(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM walk JOIN edge "
           "ON walk.n=edge.parent WHERE walk.d<? ORDER BY 2 DESC,1) SELECT n,d FROM walk",
           [1, 2], [(1, 0), (2, 1), (4, 2), (3, 1), (4, 2)])
    record("WITH walk(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT child,d+1 FROM walk JOIN edge "
           "ON walk.n=edge.parent ORDER BY 2 LIMIT 4) SELECT n,d FROM walk",
           [3, 2], [(3, 0), (2, 0), (4, 1), (4, 1)])
    record("WITH walk(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT child,d+1 FROM walk JOIN edge "
           "ON walk.n=edge.parent ORDER BY 1,2 DESC LIMIT 1 OFFSET 1) SELECT n,d FROM walk",
           [1, 2], [(2, 1)])
    record("WITH walk(n,d) AS (VALUES(?,0),(?,0) UNION SELECT child,d+1 FROM walk JOIN edge "
           "ON walk.n=edge.parent WHERE walk.d<? ORDER BY 2,1) SELECT n,d FROM walk",
           [1, 1, 3], [(1, 0), (2, 1), (3, 1), (4, 2), (1, 3)])
    record("WITH walk(n,d) AS (VALUES(?,0) UNION ALL SELECT f.parent,w.d+1 FROM walk w JOIN folders f "
           "ON w.n=f.id WHERE ?>=w.d AND f.parent IS NOT NULL ORDER BY 2,1 LIMIT ? OFFSET ?) "
           "SELECT n,d FROM walk", [5, 0, 3, 1], [(0, 1)])
    record("WITH RECURSIVE tree(n,d) AS (VALUES(?,0) UNION ALL SELECT f.id,t.d+1 FROM tree t "
           "JOIN folders f ON t.n=f.parent WHERE t.d<=?) SELECT f.parent,t.d FROM tree t "
           "JOIN folders f ON t.n=f.id ORDER BY t.d,f.id", [-9, 1], [(None, 0), (-9, 1), (0, 2)])
    record("WITH tree(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT f.id,t.d+1 FROM tree t "
           "JOIN folders f ON t.n=f.parent WHERE t.d<=?) SELECT a.n,b.d FROM tree a "
           "JOIN tree b ON a.n=b.n WHERE a.d=? ORDER BY a.n,b.d", [-9, 0, 0, 1], [(0, 0), (0, 1), (5, 1)])
    record("WITH RECURSIVE q(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM edge "
           "JOIN q ON edge.parent=q.n WHERE q.d<?), levels(depth,people) AS MATERIALIZED "
           "(SELECT d,count(*) FROM q GROUP BY d) SELECT depth,people FROM levels ORDER BY depth LIMIT ? OFFSET ?",
           [1, 2, 2, 1], [(1, 2), (2, 2)])
    record("WITH RECURSIVE q(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM edge "
           "JOIN q ON edge.parent=q.n WHERE q.d<?), levels(depth,people) AS MATERIALIZED "
           "(SELECT d,count(*) FROM q GROUP BY d), large(level,size) AS "
           "(SELECT depth,people FROM levels WHERE people>=? ORDER BY depth LIMIT ?) "
           "SELECT level,size FROM large ORDER BY level DESC", [1, 2, 2, 2], [(2, 2), (1, 2)])
    record("WITH RECURSIVE seq(x) AS (VALUES(?) UNION ALL SELECT x+1 FROM seq WHERE x<?), "
           "scaled(y) AS (SELECT x*? FROM seq), labeled(z) AS (SELECT printf('v=%d',y) FROM scaled) "
           "SELECT z FROM labeled", [1, 3, 10], [("v=10",), ("v=20",), ("v=30",)])
    db.executescript("""CREATE TABLE dates(id INTEGER PRIMARY KEY,stamp TEXT);
        INSERT INTO dates VALUES(1,'2024-03-01T00:30+01:00'),(2,'2024-03-01'),(3,NULL);""")
    # The released engine rejects a negative bound count before either callback.
    for skip, rows in ((2, [(3, None)]), (3, [])):
        page = sqlite_case(db, "SELECT id,stamp FROM dates ORDER BY id LIMIT ? OFFSET ?", [-1, skip], rows)
        page["released_error"] = "RSQL_BIND"
        cases.append(page)
    record("SELECT id,stamp FROM dates ORDER BY id LIMIT -1 OFFSET 2", [], [(3, None)])
    record("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) "
           "SELECT id,date(stamp) AS day FROM q WHERE date(stamp)=? ORDER BY id",
           [3, "2024-02-29"], [(1, "2024-02-29")])
    record("SELECT id,date(stamp,?) AS due FROM dates WHERE date(stamp,?)=? ORDER BY id",
           ["+14 days", "-1 day", "2024-02-28"], [(1, "2024-03-14")])
    record("SELECT date(stamp,?) AS period,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1",
           ["start of month"], [(None, 1), ("2024-02-01", 1), ("2024-03-01", 1)])
    record("SELECT id,date(stamp,?) AS monday FROM dates WHERE date(stamp,?)=? ORDER BY id",
           ["weekday 1", "weekday 4", "2024-02-29"], [(1, "2024-03-04")])
    record("SELECT id,date(stamp,?,?) AS due FROM dates WHERE date(stamp,?,?)=? ORDER BY id",
           ["+14 days", "weekday 1", "-1 day", "weekday 3", "2024-02-28"], [(1, "2024-03-18")])
    record("SELECT id,date(stamp,?,?) AS prior FROM dates ORDER BY id",
           ["start of month", "-1 day"], [(1, "2024-01-31"), (2, "2024-02-29"), (3, None)])
    record("SELECT id,date(stamp,?,?,?) AS closing FROM dates ORDER BY id",
           ["start of month", "+1 month", "-1 day"], [(1, "2024-02-29"), (2, "2024-03-31"), (3, None)])
    record("SELECT id,date(stamp,?,?) AS following FROM dates ORDER BY id",
           ["start of month", "+1 month"], [(1, "2024-03-01"), (2, "2024-04-01"), (3, None)])
    record("SELECT id,date(stamp,?,?,?) AS closing FROM dates ORDER BY id",
           ["start of year", "+1 year", "-1 day"], [(1, "2024-12-31"), (2, "2024-12-31"), (3, None)])
    record("SELECT id,strftime(?,stamp) AS period FROM dates ORDER BY id",
           ["%Y-%m"], [(1, "2024-02"), (2, "2024-03"), (3, None)])
    record("SELECT id,strftime(?,stamp) AS day,strftime(?,stamp) AS weekday FROM dates ORDER BY id",
           ["%Y-%m-%d", "%w"], [(1, "2024-02-29", "4"), (2, "2024-03-01", "5"), (3, None, None)])
    record("SELECT id,strftime(?,stamp) AS ordinal FROM dates WHERE strftime(?,stamp)=? ORDER BY id",
           ["%Y-%j", "%j", "060"], [(1, "2024-060")])
    if sqlite3.sqlite_version_info >= (3, 46):
        record("SELECT strftime(?,?) AS day,strftime(?,?) AS hour,strftime(?,?) AS period",
               ["%F", 2460766, "%l", "13:00", "%p", "13:00"], [("2025-03-31", " 1", "PM")])
        record("SELECT id,strftime(?,stamp) AS issued FROM dates WHERE strftime(?,stamp)=? ORDER BY id",
               ["%G-W%V-%u", "%G-W%V", "2024-W09"], [(1, "2024-W09-4"), (2, "2024-W09-5")])
    db.executescript("""CREATE TABLE times(id INTEGER PRIMARY KEY,stamp TEXT);
        INSERT INTO times VALUES(1,'23:30-01:00'),(2,'00:15+01:00'),(3,'bad'),(4,NULL);""")
    record("SELECT id,strftime(?,stamp) AS clock FROM times ORDER BY id",
           ["%H:%M"], [(1, "00:30"), (2, "23:15"), (3, None), (4, None)])
    record("SELECT id,strftime(?,stamp) AS issued FROM times ORDER BY id",
           ["%Y-%m-%d %H:%M:%S"], [(1, "2000-01-02 00:30:00"), (2, "1999-12-31 23:15:00"), (3, None), (4, None)])
    record("SELECT id,datetime(stamp) AS issued FROM times WHERE datetime(stamp)>=datetime(?) ORDER BY id",
           ["2000-01-01"], [(1, "2000-01-02 00:30:00")])
    record("SELECT id,datetime(stamp,?) AS due FROM times WHERE datetime(stamp,?)>=? ORDER BY id",
           ["+1 day", "-1 day", "2000-01-01"], [(1, "2000-01-03 00:30:00")])
    record("SELECT id,datetime(stamp,?) AS due FROM times WHERE datetime(stamp,?)>=? ORDER BY id",
           ["+90 minutes", "-30 minutes", "2000-01-01"], [(1, "2000-01-02 02:00:00")])
    record("SELECT id,time(stamp,?) AS reminder FROM times WHERE time(stamp,?)=? ORDER BY id",
           ["-1 hour", "+90 minutes", "02:00:00"], [(1, "23:30:00")])
    record("SELECT datetime(?,?) AS issued,time(?,?) AS clock",
           [-1, "unixepoch", 1709164800, "unixepoch"], [("1969-12-31 23:59:59", "00:00:00")])
    record("SELECT date(?,?) AS previous,date(?,?) AS leap",
           [-1, "unixepoch", 1709164800, "unixepoch"], [("1969-12-31", "2024-02-29")])
    record("SELECT date(?,?) AS day,date(?,?) AS period,date(?,?) AS early",
           ["00:30+01:00", "start of day", 2460766, "start of month", 0, "start of day"],
           [("2000-01-01", "2025-03-01", None)])
    record("SELECT datetime(?,?) AS day,datetime(?,?) AS instant,unixepoch(?,?) AS seconds",
           [" +005373484 ", "auto", "5373485", "auto", "-0", "unixepoch"],
           [("9999-12-31 12:00:00", "1970-03-04 04:38:05", 0)])
    record("SELECT datetime(?,?) AS written,datetime(?,?,?) AS shifted,time(?,?) AS clock",
           ["2023-12-31 24:00", "auto", "2023-12-31 24:00", "auto", "+0 days", "00:30+01:00", "auto"],
           [("2023-12-31 24:00:00", "2024-01-01 00:00:00", "23:30:00")])
    record("SELECT datetime(2460765.5,?) AS midnight,time(2460765.75,?,?) AS shifted,unixepoch(2440587.5,?) AS epoch",
           ["auto", "auto", "-6 hours", "auto"], [("2025-03-31 00:00:00", "00:00:00", 0)])
    record("SELECT datetime(?,?) AS last_day,datetime(?,?) AS first_second,unixepoch(?,?) AS zero",
           [5373484, "auto", 5373485, "auto", 0, "auto"],
           [("9999-12-31 12:00:00", "1970-03-04 04:38:05", -210866760000)])
    record("SELECT datetime(?,?) AS midnight,date(?,?) AS missing,unixepoch(?,?) AS seconds",
           ["2440587.5", "julianday", "1970-01-01", "julianday", "2440587.5", "julianday"],
           [("1970-01-01 00:00:00", None, 0)])
    record("SELECT julianday(?) AS noon,julianday(?,?) AS midnight,julianday(?) AS missing",
           ["1970-01-01 12:00", 0, "unixepoch", "bad"], [(2440588.0, 2440587.5, None)])
    record("SELECT unixepoch(?,?) AS seconds,strftime(?,?,?) AS label,unixepoch(?,?,?) AS zero",
           ["1969-12-31 23:59:59.999", "subsecond", "%s", "1969-12-31 23:59:59.999", "subsec",
            0, "unixepoch", "subsec"], [(-0.001, "-0.001", 0.0)])
    record("SELECT datetime(?,?) AS issued,time(?,?,?) AS clock",
           ["2024-02-29 24:00", "subsec", "23:59:59.123", "subsecond", "+1 second"],
           [("2024-02-29 24:00:00.000", "00:00:00.123")])
    record("SELECT strftime(?,?,?) AS issued,strftime(?,?) AS fraction",
           ["%Y-%m-%dT%H:%M:%fZ", "1969-12-31 23:59:59.999", "+1 second", "%f", "00:00:00.01"],
           [("1970-01-01T00:00:00.999Z", "00.010")])
    record("SELECT strftime(?,?) AS ordinal,strftime(?,?) AS day,strftime(?,?) AS year",
           ["%j", "24:00", "%Y-%m-%d", 2460766, "%Y", 1721059], [("001", "2025-03-31", "-001")])
    record("SELECT date(?,?) AS friday,date(?,?) AS tomorrow",
           ["00:30+01:00", "weekday 5", 2460765, "1 day"], [("2000-01-07", "2025-03-31")])
    record("SELECT date(?,?) AS day,date(?,?,?) AS monday",
           ["2024-03-01", "-1 second", "2024-03-04 23:30", "+1 hour", "weekday 1"],
           [("2024-02-29", "2024-03-11")])
    record("SELECT strftime(?,?,?) AS month,strftime(?,?,?) AS day",
           ["%Y-%m", "2024-03-01", "-1 second", "%d", "2024-01-28 24:00", "0 days"], [("2024-02", "29")])
    record("SELECT strftime(?,?,?) AS midnight,strftime(?,?,?) AS prior",
           ["%H:%M", "24:00", "+0 seconds", "%s", "1970-01-01", "-1 second"], [("00:00", "-1")])
    record("SELECT date(?,?,?) AS issued,strftime(?,?,?,?) AS month",
           [-1, "unixepoch", "+1 second", "%Y-%m", 1709251200, "unixepoch", "-1 second"],
           [("1970-01-01", "2024-02")])
    record("SELECT unixepoch(?,?,?) AS shifted,datetime(?,?,?) AS midnight",
           [-1, "unixepoch", "+1 second", -1, "unixepoch", "+1 second"], [(0, "1970-01-01 00:00:00")])
    record("SELECT unixepoch(?,?) AS shifted,unixepoch(?,?) AS original",
           ["1969-12-31 23:59:59.999", "+1 second", -1, "unixepoch"], [(0, -1)])
    record("SELECT unixepoch(?) AS before_epoch,unixepoch(?) AS midnight",
           ["1969-12-31 23:59:59.999", "1969-12-31 24:00"], [(-1, 0)])
    record("SELECT strftime(?,?) AS before_epoch,strftime(?,?) AS midnight",
           ["%s", "1969-12-31 23:59:59.999", "%s", "1969-12-31 24:00"], [("-1", "0")])
    record("SELECT strftime(?,?,?) AS month,strftime(?,?,?) AS ordinal",
           ["%Y-%m", -1, "unixepoch", "%j", 1709164800, "unixepoch"], [("1969-12", "060")])
    record("SELECT strftime(?,?,?) AS issued,strftime(?,?,?) AS clock",
           ["%Y-%m-%dT%H:%M:%S", -1, "unixepoch", "%H:%M", 3661, "unixepoch"],
           [("1969-12-31T23:59:59", "01:01")])
    db.executescript("""CREATE TABLE bands(id INTEGER PRIMARY KEY,label TEXT,lo TEXT,hi TEXT);
        INSERT INTO bands VALUES(1,'a','A','a'),(2,'b',NULL,'a'),(3,'é','a','雪');""")
    record("WITH q AS (SELECT id,label,lo,hi FROM bands ORDER BY id LIMIT ?) "
           "SELECT id FROM q WHERE label BETWEEN lo AND hi ORDER BY id", [3], [(1,), (3,)])
    for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED "):
        record(f"WITH q AS {hint}(SELECT id,stamp FROM times ORDER BY id LIMIT ?) "
               "SELECT id FROM q WHERE time(stamp) BETWEEN ? AND ? ORDER BY id",
               [4, "00:00:00", "00:59:59"], [(1,)])
        record(f"WITH q AS {hint}(SELECT id,lo FROM bands ORDER BY id LIMIT ?) "
               "SELECT id FROM q WHERE typeof(lo)=? ORDER BY id", [3, "null"], [(2,)])
        record(f"WITH q AS {hint}(SELECT id,label FROM bands ORDER BY id LIMIT ?) "
               "SELECT id FROM q WHERE length(label)=? AND octet_length(label)>? ORDER BY id", [3, 1, 1], [(3,)])
        record(f"WITH q AS {hint}(SELECT id,label,lo FROM bands ORDER BY id LIMIT ?) "
               "SELECT id FROM q WHERE like(lo,label) IS NULL OR glob(?,label)=? ORDER BY id",
               [3, "a*", 1], [(1,), (2,)])
        record(f"WITH q AS {hint}(SELECT id,label,lo FROM bands ORDER BY id LIMIT ?) "
               "SELECT id FROM q WHERE label LIKE concat(?,lo,?) ORDER BY id", [3, "%", "%"], [(1,), (2,)])
        for predicate, rows in (("label LIKE lo", [(1,)]), ("label NOT GLOB hi", [(2,), (3,)])):
            record(f"WITH q AS {hint}(SELECT id,label,lo,hi FROM bands ORDER BY id LIMIT ?) "
                   f"SELECT id FROM q WHERE {predicate} ORDER BY id", [3], rows)
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page WHERE id NOT IN (parent,?) ORDER BY id", [3, 0], [(5,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page WHERE id BETWEEN parent AND ? ORDER BY id", [3, 1], [(0,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page WHERE parent<page.id AND id>=? ORDER BY id", [3, 0], [(0,), (5,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page WHERE NOT (parent=? OR id BETWEEN ? AND ?) ORDER BY id",
               [3, -9, -1, 1], [(5,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page WHERE (parent IS NULL OR id BETWEEN ? AND ?) AND parent<? ORDER BY id",
               [3, 0, 5, 0], [(0,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page WHERE parent IS NULL OR id BETWEEN ? AND ? AND parent<? ORDER BY id",
               [3, 0, 5, 0], [(-9,), (0,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page WHERE ?-parent>? ORDER BY id", [3, 1, 2], [(0,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ?) "
               "SELECT id FROM page ORDER BY ?-parent NULLS LAST,id", [3, 1], [(5,), (0,), (-9,)])
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ? OFFSET ?) "
               "SELECT parent FROM page ORDER BY id DESC", [2, 0], [(-9,), (None,)], shared=not hint)
        record(f"WITH page AS {hint}(SELECT id,parent FROM folders ORDER BY id LIMIT ? OFFSET ?) "
               "SELECT a.id,b.parent FROM page a JOIN page b ON a.id=b.parent ORDER BY a.id",
               [2, 1], [(0, 0)])
    # After the expected refusals both engines must still accept a lookup.
    for key in (first, last):
        record("SELECT id,title FROM titles WHERE id=?", [key], [(key, title)], shared=True)

    # Keep the application queries on an unmodified copy of the pinned file.
    music = app / "music.db"
    shutil.copyfile(corpus.chinook(), music)
    return {"test.db": cases, music.name: catalogue_cases(music)}


def catalogue_cases(music):
    requests = json.loads((ROOT / "site/catalogue.json").read_text())
    names = {r["name"] for r in requests}
    if len(requests) != 16 or len(names) != 16 or "artist albums" not in names:
        raise ValueError("review the Chinook upgrade cases")
    with closing(sqlite3.connect(music.as_uri() + "?mode=ro&immutable=1", uri=True)) as ref:
        songs = [sqlite_case(ref, r["sql"], r["params"], shared=True) for r in requests]
    if [r["name"] for r, case in zip(requests, songs) if not case["rows"]] != ["missing track"]:
        raise ValueError("unexpected empty catalogue result")
    for request, case in zip(requests, songs):
        case["name"] = request["name"]
    return songs


def schema_refresh(source, target, album):
    """Keep the rows fixed and change only the second column's name."""
    shutil.copyfile(source, target)
    with closing(sqlite3.connect(target)) as db:
        db.execute("ALTER TABLE Album RENAME COLUMN Title TO Label")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("invalid renamed catalogue")

    def cases(path, current, stale):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            sql = album["sql"]
            try:
                db.execute(sql.replace("Title", stale), [1])
            except sqlite3.OperationalError as error:
                if str(error) != f"no such column: {stale}":
                    raise
            else:
                raise ValueError("SQLite accepted stale column")
            rejected = dict(sql=sql.replace("Title", stale), params=album["params"], sql_error=True)
            projected = sqlite_case(db, sql.replace("Title", current), [1], shared=True)
            star = sqlite_case(db, "SELECT * FROM Album WHERE ArtistId = ? ORDER BY AlbumId", [1], shared=True)
            if projected["rows"] != album["rows"] or projected["columns"] != ["AlbumId", current]:
                raise ValueError("unexpected album projection")
            if star["columns"] != ["AlbumId", current, "ArtistId"]:
                raise ValueError("unexpected album schema")
            return [rejected, projected, star]

    original = cases(source, "Title", "Label")
    changed = cases(target, "Label", "Title")
    if original[-1]["rows"] != changed[-1]["rows"]:
        raise ValueError("rename changed album data")
    return dict(file=str(target), original=original, changed=changed)


def c_transfers(folder, runtime, exercise):
    def run(mode, path, sql):
        return subprocess.check_output(["./check", mode, path, sql], cwd=folder, env=runtime, timeout=10)

    def refuse(paths, sql):
        for path in paths:
            if run("--hot", path, sql):
                raise ValueError("C consumer emitted rows before recovery")

    def read(paths, sql):
        for path in paths:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                expected = "".join(f"{name} {value}\n" for name, value in db.execute(sql))
            if run("--recovered", path, sql) != expected.encode():
                raise ValueError("C consumer disagrees with SQLite after recovery")

    exercise(refuse, read)


def c_notes(folder, runtime, exercise, released):
    def field(value):
        if value is None:
            return b"N"
        if type(value) is int:
            return f"I{value};".encode()
        raw = value.encode()
        return f"T{len(raw)}:".encode() + raw

    def probe(path, stage, hot, queries):
        for sql, params, rows, shared in queries:
            if params not in ([], [7]):
                raise ValueError("unexpected notes binding")
            mode = "hot" if hot else "reject" if rows is None or released and not shared else "ok"
            expected = b""
            if mode == "ok":
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                    cursor = db.execute(sql, params)
                    header = [col[0] for col in cursor.description]
                    expected = b"H" + b"".join(map(field, header)) + b"\n"
                    expected += b"".join(b"R" + b"".join(map(field, row)) + b"\n" for row in cursor)
            result = subprocess.check_output(["./check", "--notes", mode, path, sql, str(len(params))],
                                             cwd=folder, env=runtime, timeout=10)
            if result != expected * 2:  # path, then the same closed snapshot as bytes
                raise ValueError(f"C consumer disagrees at {stage} on {sql}")

    exercise(probe)


def c_upgrade(app, release, old_lib, library, env, transfers, notes):
    # Copy the source away from its local quoted include. Each executable
    # must keep the layout it compiled with when we swap shared libraries.
    source = ROOT / "bindings"
    fixture = app / "fields.db"
    run_path(str(source / "fixture.py"))["create"](fixture)
    before = corpus.fingerprint(fixture)
    compiler = shlex.split(os.environ.get("CC", "cc"))
    for name, header, link in (("released", release, old_lib), ("current", source, library)):
        folder = app / name / "consumer"
        folder.mkdir(parents=True)
        shutil.copyfile(source / "test_consumer.c", folder / "check.c")
        shutil.copyfile(header / "rattlesql.h", folder / "rattlesql.h")
        subprocess.run([*compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "check.c",
                        "-L", link.parent, "-lrattlesql", "-o", "check"],
                       cwd=folder, env=env, timeout=60, check=True)
        for target in (old_lib, library):
            runtime = env | {"LD_LIBRARY_PATH": str(target.parent)}
            mapping = subprocess.check_output(["ldd", "./check"], env=runtime, cwd=folder, text=True, timeout=10)
            if f"librattlesql.so => {target} (" not in mapping:
                raise ValueError(f"unexpected library for {name} header: {mapping}")
            subprocess.run(["./check", fixture], cwd=folder, env=runtime, check=True, timeout=10)
            c_transfers(folder, runtime, transfers)
            c_notes(folder, runtime, notes, target == old_lib)
            if corpus.fingerprint(fixture) != before:
                raise ValueError("C consumer changed the snapshot")
    print("C11 · two headers × two libraries · v0 and v1 calls on paths and images passed")


def check_retry(app, command, env, fixtures, baseline, committed, second):
    # The driver only opens the path when SQLite has stopped. Each acknowledgement
    # fences the next transaction so a slow reader cannot race a writer.
    manifest = app / "retry.json"
    with subprocess.Popen([*command, "retry", manifest], cwd=app, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as driver:
        def send(path, stage, refusal, cases):
            manifest.write_text(json.dumps([str(path), stage, refusal, cases]))
            fixtures.crash.resume(driver)
            fixtures.crash.step(driver, stage)

        def inspect(path, stage, refusal):
            cases = {"retry": committed, "rollback": committed, "converted": second}.get(stage, baseline)
            if not refusal and catalogue_cases(path) != cases:
                raise ValueError(f"SQLite disagrees with the reference at {stage}")
            send(path, stage, refusal, cases)

        def notes(path, stage, hot, queries):
            if hot:
                # Never open SQLite or supply a detached image until the
                # driver has rejected the live pair and SQLite has recovered.
                cases = [dict(sql=sql, params=list(map(tagged, params))) for sql, params, _, _ in queries]
                send(path, stage, "hot", cases)
                return
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                cases = [sqlite_case(db, sql, params, expected, shared=shared) if expected is not None
                         else dict(sql=sql, params=list(map(tagged, params)), sql_error=True)
                         for sql, params, expected, shared in queries]
            send(path, stage, None, cases)

        try:
            fixtures.notes_retry(notes)
            fixtures.driver_retry(app / "catalogue", inspect)
            driver.stdin.close()
            if driver.wait(timeout=10) or driver.stdout.read():
                raise ValueError(f"unexpected retry exit: {driver.stderr.read()!r}")
        finally:
            if driver.poll() is None:
                driver.kill()


def verify(app, previous):
    preview = previous is None
    env = os.environ.copy()
    for key in ("PYTHONPATH", "NODE_PATH", "NODE_OPTIONS", "RATTLESQL_LIB", "LD_LIBRARY_PATH", "LD_PRELOAD"):
        env.pop(key, None)

    def run(*args, **overrides):
        subprocess.run(args, cwd=app, env=env | overrides, check=True, timeout=90)

    with closing(sqlite3.connect(app / "test.db")) as db:
        db.executescript("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, bytes BLOB);"
                         "INSERT INTO t VALUES(128,'Titan',X'00FF'),(42,NULL,NULL);")
        if preview:
            probes = preview_probes(app, db)
            # The old engine can prepare this query but exhausts the sort buffer during execution.
            db.executescript("""CREATE TABLE labels(k TEXT,c INTEGER,s TEXT,r);
                INSERT INTO labels SELECT CASE rowid%2 WHEN 0 THEN 'a' ELSE X'61' END,nullif((rowid/2)%2,0),
                    CASE (rowid/2)%2 WHEN 0 THEN '' ELSE X'' END,
                    CASE rowid%4 WHEN 1 THEN 1.0 WHEN 2 THEN 1 WHEN 3 THEN 2 ELSE 2.0 END FROM events;""")
            labels = sqlite_case(db, "SELECT k,count(*) FROM labels GROUP BY k ORDER BY k",
                                 [], [("a", 32768), (b"a", 32769)], shared=True)
            db.executescript("""CREATE TABLE plays(a TEXT COLLATE NOCASE,b TEXT COLLATE RTRIM);
                INSERT INTO plays SELECT CASE rowid%2 WHEN 1 THEN 'Echo' ELSE 'ECHO' END,
                    CASE rowid%2 WHEN 1 THEN 'UK ' ELSE 'UK' END FROM events;""")
            plays = sqlite_case(db, "SELECT a,b,count(*),count(DISTINCT a),count(DISTINCT b) "
                                "FILTER (WHERE rowid<=?) FROM plays GROUP BY a,b",
                                [1], [("Echo", "UK ", 65537, 1, 1)], shared=True)
            db.executescript("CREATE TABLE raw(a TEXT,b TEXT); INSERT INTO raw SELECT * FROM plays;")
            spellings = sqlite_case(db, "SELECT a,b,count(*),count(DISTINCT a),count(DISTINCT b) "
                                    "FILTER (WHERE rowid<=?) FROM raw GROUP BY a COLLATE NOCASE,b COLLATE RTRIM",
                                    [1], [("Echo", "UK ", 65537, 2, 1)], shared=True)
            by_channel = sqlite_case(db, "SELECT bucket,channel,count(n),count(DISTINCT n) FILTER (WHERE n>?) "
                                     "FROM events GROUP BY bucket,channel ORDER BY bucket,channel", [65533],
                                     [(k, c, 2048, int((k, c) in ((None, None), (2, 1), (3, 1))))
                                      for k in (None, *range(-3, 4)) for c in (None, -1, 0, 1)], shared=True)
            sparse = sqlite_case(db, "SELECT bucket,count(n),count(DISTINCT n) FILTER (WHERE n>?) "
                                 "FROM events GROUP BY bucket ORDER BY bucket", [65533],
                                 [(k, 8192, int(k in (None, 2, 3))) for k in (None, *range(-3, 4))], shared=True)
            regions = sqlite_case(db, "SELECT a,count(b),count(DISTINCT b),count(DISTINCT b) "
                                  "FILTER (WHERE rowid>?) FROM plays GROUP BY a",
                                  [65536], [("Echo", 65537, 1, 1)], shared=True)
            totals = sqlite_case(db, "SELECT count(*),count(DISTINCT a),count(DISTINCT b),"
                                 "count(DISTINCT a) FILTER (WHERE rowid>?) FROM raw",
                                 [65536], [(65537, 2, 2, 1)], shared=True)
            readings = sqlite_case(db, "SELECT r,count(*),count(*) FILTER (WHERE rowid<=?) "
                                   "FROM labels GROUP BY r ORDER BY r", [3],
                                   [(1.0, 32769, 2), (2, 32768, 1)], shared=True)
            dual = sqlite_case(db, "SELECT s,k,count(*),count(k) FILTER (WHERE rowid<=?) "
                               "FROM labels GROUP BY k,s ORDER BY s,k", [3],
                               [("", "a", 16384, 0), ("", b"a", 16385, 1),
                                (b"", "a", 16384, 1), (b"", b"a", 16384, 1)], shared=True)
            mixed = sqlite_case(db, "SELECT c,k,count(*),count(k) FILTER (WHERE rowid<=?) "
                                "FROM labels GROUP BY k,c ORDER BY c,k", [3],
                                [(None, "a", 16384, 0), (None, b"a", 16385, 1),
                                 (1, "a", 16384, 1), (1, b"a", 16384, 1)], shared=True)
            pairs = sqlite_case(db, "SELECT channel,bucket,count(*),count(n) FILTER (WHERE n<=?) "
                                "FROM events GROUP BY bucket,channel ORDER BY channel,bucket LIMIT ?",
                                [32, 3], [(None, None, 2049, 1), (None, -3, 2048, 1), (None, -2, 2048, 1)],
                                shared=True)
            buckets = sqlite_case(db, "SELECT bucket,count(*),count(bucket),count(n),"
                                  "count(n) FILTER (WHERE n<=?),count(DISTINCT bucket) FILTER (WHERE n>?) "
                                  "FROM events GROUP BY bucket ORDER BY bucket LIMIT ?", [32768, 65529, 3],
                                  [(None, 8193, 0, 8192, 4096, 0), (-3, 8192, 8192, 8192, 4096, 0),
                                   (-2, 8192, 8192, 8192, 4096, 1)], shared=True)
    if preview:
        sys.path.append(str(ROOT / "transactions"))
        import upgrade_cases
        seed = app / "transfers"
        producer = upgrade_cases.prepare(seed)
        transfers = partial(upgrade_cases.exercise, seed)
        music = app / "catalogue"
        upgrade_cases.prepare_music(music, app / "music.db")
        grown = app / "added.db"
        shutil.copyfile(app / "music.db", grown)
        with closing(sqlite3.connect(grown)) as db:
            db.executescript("ALTER TABLE Album ADD COLUMN score INTEGER;"
                             "UPDATE Album SET score=8 WHERE AlbumId=4;"
                             "ALTER TABLE Album ADD COLUMN rating INTEGER DEFAULT NULL;"
                             "ALTER TABLE Album ADD COLUMN note TEXT DEFAULT (NULL);"
                             "UPDATE Album SET rating=0, note='NULL' WHERE AlbumId=4;"
                             "ALTER TABLE Album ADD COLUMN floor_score INTEGER DEFAULT -9223372036854775808;"
                             "ALTER TABLE Album ADD COLUMN ceiling_score INTEGER NOT NULL DEFAULT (+9223372036854775807);"
                             "UPDATE Album SET floor_score=NULL, ceiling_score=0 WHERE AlbumId=4;"
                             "ALTER TABLE Album ADD COLUMN label TEXT DEFAULT 'O''Brien 🎵';"
                             "UPDATE Album SET label=NULL WHERE AlbumId=4;"
                             "ALTER TABLE Album ADD COLUMN artwork BLOB DEFAULT X'00ff80';"
                             "ALTER TABLE Album ADD COLUMN preview BLOB DEFAULT X'';"
                             "UPDATE Album SET artwork=NULL, preview=NULL WHERE AlbumId=4;")
            added = [sqlite_case(db, "SELECT AlbumId,score FROM Album WHERE ArtistId=? ORDER BY AlbumId",
                                 [1], [(1, None), (4, 8)], shared=True),
                     sqlite_case(db, "SELECT AlbumId,label FROM Album WHERE ArtistId=? ORDER BY AlbumId",
                                 [1], [(1, "O'Brien 🎵"), (4, None)], shared=True),
                     sqlite_case(db, "SELECT AlbumId,artwork,preview FROM Album WHERE ArtistId=? ORDER BY AlbumId",
                                 [1], [(1, bytes.fromhex("00ff80"), b""), (4, None, None)], shared=True),
                     sqlite_case(db, "SELECT count(*),count(preview) FROM Album WHERE ArtistId=?",
                                 [1], [(2, 1)], shared=True),
                     sqlite_case(db, "SELECT AlbumId FROM Album WHERE ArtistId=1 AND artwork=? ORDER BY AlbumId",
                                 [bytes.fromhex("00ff80")], [(1,)], shared=True),
                     sqlite_case(db, "SELECT AlbumId,floor_score,ceiling_score FROM Album "
                                 "WHERE ArtistId=? ORDER BY AlbumId", [1],
                                 [(1, -(2**63), 2**63-1), (4, None, 0)], shared=True),
                     sqlite_case(db, "SELECT AlbumId,rating,note FROM Album WHERE ArtistId=? ORDER BY AlbumId",
                                 [1], [(1, None, None), (4, 0, "NULL")], shared=True),
                     sqlite_case(db, "SELECT count(*),count(rating),count(note) FROM Album WHERE ArtistId=?",
                                 [1], [(2, 1, 1)], shared=True),
                     sqlite_case(db, "SELECT Title FROM Album WHERE ArtistId=? ORDER BY AlbumId",
                                 [1], shared=True)]
    original = {path: corpus.fingerprint(path) for path in app.glob("*.db")}
    venv = app / "venv"
    run(os.getenv("RATTLESQL_PYTHON", sys.executable), "-I", "-m", "venv", "--without-pip", venv)
    pip = [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", venv, "-q"]
    npm = ["npm", "--offline", "--ignore-scripts", "--no-fund", "--no-audit", "--no-update-notifier", "--silent"]
    python = [venv / "bin/python", "-I"]
    (app / "package.json").write_text('{"private":true}')
    shutil.copyfile(ROOT / "bindings/node/upgrade.js", app / "upgrade.js")

    def install(folder, py_version, js_version, engine=None):
        wheel = folder / "wheels" / f"rattlesql-{py_version}-{TAG}.whl"
        tarball = folder / "node" / f"rattlesql-{js_version}.tgz"
        if not wheel.is_file() or not tarball.is_file():
            raise SystemExit(f"Build both packages first. Expected {wheel} and {tarball}")
        if py_version == OLD_PYTHON:
            check_baseline(wheel, tarball)
        else:
            check_engines(wheel, tarball, engine)
        run(*pip, "install", "--upgrade", "--no-index", "--no-deps", "--no-cache-dir", wheel)
        run(*npm, "install", tarball)

    def check(py_version, js_version, mode, *probe, **overrides):
        def exercise(command):
            def refuse(paths, sql, reason="hot"):
                run(*command, reason, sql, *paths, **overrides)

            def read(paths, sql):
                clean = probes.copy()
                if probe == ("current",):
                    clean["added.db"] = added
                    clean["test.db"] = [*clean["test.db"], buckets, pairs, labels, mixed, dual, readings,
                                        plays, spellings, totals, regions, sparse, by_channel]
                for path in paths:
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                        clean[str(path)] = [sqlite_case(db, sql, [], shared=True)]
                with TemporaryDirectory() as refresh, \
                        upgrade_cases.recovered_music(music, refuse) as (restored, committed, cold_retry), \
                        upgrade_cases.wal_music(app / "music.db", refuse) as wal_paths, \
                        upgrade_cases.retry_music(app / "music.db", refuse) as retries:
                    clean[str(restored)] = catalogue_cases(restored)
                    clean[str(committed)] = catalogue_cases(committed)
                    clean[str(cold_retry)] = catalogue_cases(cold_retry)
                    if clean[str(cold_retry)] != clean[str(committed)]:
                        raise ValueError("retry after blocked commit disagrees with clean commit")
                    changed = {a["name"] for a, b in zip(clean["music.db"], clean[str(committed)]) if a != b}
                    expected = {"artist", "artist albums", "artist search", "album artist"}
                    if clean[str(restored)] != clean["music.db"] or changed != expected:
                        raise ValueError("expected only the commit to change the catalogue")
                    pinned, latest, checkpoint, *restarts = wal_paths
                    results = {p.stem.removeprefix("restart-"): p for p in restarts}
                    second = results["second"]
                    first_commit = (latest, checkpoint, results["pinned"], results["spilled"],
                                    results["short"], results["flipped"], results["released"])
                    for path in wal_paths:
                        clean[str(path)] = catalogue_cases(path)
                    if clean[str(pinned)] != clean["music.db"] or any(
                            clean[str(path)] != clean[str(committed)] for path in first_commit):
                        raise ValueError("WAL snapshots disagree with the rollback-mode controls")
                    changes = {a["name"] for a, b in zip(clean[str(committed)], clean[str(second)]) if a != b}
                    if changes != expected:
                        raise ValueError(f"unexpected second commit results: {changes}")
                    check_retry(app, [*command, *probe], env | overrides, upgrade_cases,
                                clean["music.db"], clean[str(committed)], clean[str(second)])
                    replacement = clean[str(results["replacement"])]
                    changes = {a["name"] for a, b in zip(clean[str(committed)], replacement) if a != b}
                    if changes != {"artist albums", "album artist"} or replacement != clean[str(results["trimmed"])]:
                        raise ValueError(f"unexpected savepoint results: {changes}")
                    stale, rolled, retried, reopened, pending, undone, durable, restarted, *takeovers = retries
                    for path in retries:
                        clean[str(path)] = catalogue_cases(path)
                    if clean[str(stale)] != clean[str(committed)] or clean[str(rolled)] != clean[str(second)]:
                        raise ValueError("stale or rolled-back results differ from the committed controls")
                    changes = {a["name"] for a, b in zip(clean[str(second)], clean[str(retried)]) if a != b}
                    if changes != {"artist albums", "album artist"} or clean[str(retried)] != clean[str(reopened)]:
                        raise ValueError(f"unexpected retry results: {changes}")
                    for path, control in ((pending, rolled), (undone, rolled), (durable, retried), (restarted, retried)):
                        if clean[str(path)] != clean[str(control)]:
                            raise ValueError(f"wrong retry boundary: {path}")
                    early, early_restart, late, late_restart, *reuse = takeovers
                    for fresh, restart, control in ((early, early_restart, undone), (late, late_restart, restarted)):
                        edits = {a["name"] for a, b in zip(clean[str(control)], clean[str(fresh)]) if a != b}
                        if edits != {"artist albums", "album artist"} or clean[str(fresh)] != clean[str(restart)]:
                            raise ValueError(f"unexpected takeover results: {fresh} {edits}")
                    if len(reuse) != 44:
                        raise ValueError("missing WAL reuse snapshots")
                    for start, control in ((0, early), (4, late), (8, reuse[1]), (12, reuse[5])):
                        checkpoint, edited, restarted, short = reuse[start:start+4]
                        baseline = clean[str(control)]
                        if any(clean[str(p)] != baseline for p in (checkpoint, short)):
                            raise ValueError("baseline or partial frame changed the last complete edit")
                        edits = {a["name"] for a, b in zip(baseline, clean[str(edited)]) if a != b}
                        if edits != {"artist albums", "album artist"} or clean[str(edited)] != clean[str(restarted)]:
                            raise ValueError(f"unexpected WAL reuse results: {edits}")
                    for start, prior in ((16, 8), (20, 12)):
                        held, partial_restart, released, full_restart = reuse[start:start+4]
                        if clean[str(held)] != clean[str(reuse[prior])]:
                            raise ValueError("partial checkpoint moved the pinned reader")
                        latest = clean[str(reuse[prior+1])]
                        if any(clean[str(p)] != latest for p in (partial_restart, released, full_restart)):
                            raise ValueError("PASSIVE lost the second edit")
                    for start, control in ((24, early), (28, late)):
                        held, partial_restart, released, full_restart = reuse[start:start+4]
                        first = clean[str(held)]
                        latest = clean[str(partial_restart)]
                        changes = {a["name"] for a, b in zip(clean[str(control)], first) if a != b}
                        if changes != {"artist", "artist search", "album artist"}:
                            raise ValueError(f"unexpected artist edit: {changes}")
                        changes = {a["name"] for a, b in zip(first, latest) if a != b}
                        if changes != {"artist albums", "album artist"}:
                            raise ValueError(f"unexpected album edit: {changes}")
                        if any(clean[str(p)] != latest for p in (released, full_restart)):
                            raise ValueError("distinct-page checkpoints disagree after restart")
                    replacements = []
                    for i, start in enumerate(range(16, 32, 4)):
                        held, restarted = reuse[start:start+2]
                        offset = 32 + 3 * i
                        torn, exact, damaged = reuse[offset:offset+3]
                        if any(clean[str(p)] != clean[str(held)] for p in (torn, damaged)):
                            raise ValueError("invalid second frame changed the first commit")
                        if clean[str(exact)] != clean[str(restarted)]:
                            raise ValueError("lost the complete second frame")
                        pair = []
                        for snapshot in (torn, exact):
                            album = next(c for c in clean[str(snapshot)] if c["name"] == "artist albums")
                            pair.append((str(snapshot), album))
                        old_album, new_album = (case["rows"] for _, case in pair)
                        if old_album[0] == new_album[0] or old_album[1:] != new_album[1:]:
                            raise ValueError("expected only the first album to change")
                        # Change only the journal mode on a private copy of the new catalogue.
                        wal = Path(refresh) / f"refresh-{i}.db"
                        shutil.copyfile(exact, wal)
                        with closing(sqlite3.connect(wal)) as db:
                            if db.execute("PRAGMA journal_mode=WAL").fetchone() != ("wal",):
                                raise ValueError("could not stage WAL refresh")
                        if any(wal.parent.glob(wal.name + "-*")) or wal.read_bytes()[18:20] != bytes((2, 2)):
                            raise ValueError("expected a closed WAL-mode file without sidecars")
                        if catalogue_cases(wal) != clean[str(exact)]:
                            raise ValueError("journal mode change altered catalogue results")
                        schema = schema_refresh(exact, Path(refresh) / f"renamed-{i}.db", pair[1][1])
                        replacements.append([*pair, str(wal), schema])
                    (app / "replacements.json").write_text(json.dumps(replacements))
                    (app / "probes.json").write_text(json.dumps(clean))
                    run(*command, *probe, **overrides)

            if preview:
                transfers(refuse, read)
            else:
                run(*command, **overrides)

        exercise([*python, ROOT / "bindings/upgrade.py", py_version, mode])
        exercise(["node", "upgrade.js", js_version, mode])

    if preview:
        py_version, js_version = PREVIEW_PYTHON, PREVIEW_NODE
        if py_version == VERSION or js_version == NODE:
            raise ValueError("an upgrade requires distinct package versions")
        folder, released = released_packages(app)
        install(folder, py_version, js_version, released)
        result = (f"SQLite {sqlite3.sqlite_version}, four driver/library combinations, "
                  "16 Chinook queries across 71 snapshots including 44 WAL reuse views, "
                  "four WAL refusals, same-process retry, WAL transitions, schema swaps and eight notes stages, "
                  f"65,537 events, eight text ranges, 15 transfer stops (SQLite writer {producer})")
    else:
        py_version, js_version = OLD_PYTHON, OLD_NODE
        result = "old ABI and stale library rejection"
        install(previous, OLD_PYTHON, OLD_NODE)
        bridge = app / "node_modules/rattlesql/bridge.node"
        imports = subprocess.check_output(["nm", "-D", "--undefined-only", bridge], text=True, env=env)
        symbols = [line.split()[-1] for line in imports.splitlines() if "rattlesql_" in line]
        if symbols != ["rattlesql_select_v0"]:
            raise ValueError(f"expected integer-only Node bridge, found {symbols}")
        check(OLD_PYTHON, OLD_NODE, "old")
    old = app / "previous"
    old.mkdir()
    old_lib = old / "librattlesql.so"
    shutil.copyfile(app / "node_modules/rattlesql/librattlesql.so", old_lib)
    if preview:
        if old_lib.read_bytes() != released:
            raise ValueError("expected the published SDK engine")
        check(py_version, js_version, "new", "released")
    # Keep the installed Python module and compiled Node bridge while
    # substituting the new C library. Then upgrade both packages in place.
    library = LIB.resolve(strict=True)
    if preview:
        c_upgrade(app, folder, old_lib, library, env, transfers, upgrade_cases.notes_retry)
    probe = ("current",) if preview else ()
    check(py_version, js_version, str(library), *probe,
          RATTLESQL_LIB=str(library), LD_LIBRARY_PATH=str(library.parent))
    install(ROOT / ".local", VERSION, NODE, library.read_bytes())
    if preview:
        check(VERSION, NODE, str(old_lib), "released", RATTLESQL_LIB=str(old_lib), LD_LIBRARY_PATH=str(old))
    else:
        stale_imports(run, python, old_lib)
    check(VERSION, NODE, "new", *probe)
    run(*pip, "uninstall", "-y", "rattlesql")
    run(*python, "-c", "import importlib.util; assert importlib.util.find_spec('rattlesql') is None")
    run(*npm, "uninstall", "rattlesql")
    if (app / "node_modules/rattlesql").exists() or any(corpus.fingerprint(p) != v for p, v in original.items()):
        raise SystemExit("Incomplete removal or modified snapshot")
    print(f"Python {py_version} → {VERSION} and Node {js_version} → {NODE} · {result}, upgrade and removal passed")


def stale_imports(run, python, old_lib):
    # A stale library must be a catchable import error, even before a first query.
    run(*python, "-c", """
try:
    import rattlesql
except ImportError as exc:
    if "rattlesql_select_v1" not in str(exc):
        raise
else:
    raise RuntimeError("loaded an incompatible engine")
""", RATTLESQL_LIB=str(old_lib))
    run("node", "-e", """
require('node:assert/strict').throws(() => require('rattlesql'), {
    code: 'ERR_DLOPEN_FAILED', message: /rattlesql_select_v1/
});
""", LD_LIBRARY_PATH=str(old_lib.parent))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="start from the published v0.2.0 SDK")
    preview = parser.parse_args().preview
    if not preview and not os.getenv("RATTLESQL_PREVIOUS"):
        raise SystemExit("Set RATTLESQL_PREVIOUS to the .local directory built at 585941e")
    with TemporaryDirectory(prefix="rattlesql-upgrade-") as tmp:
        verify(Path(tmp), None if preview else Path(os.environ["RATTLESQL_PREVIOUS"]).resolve())
