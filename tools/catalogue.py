"""Try the same catalogue requests through the CLI, Python and an installed Node package."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

import corpus
from dialect import compare
from matrix import ROOT, BINARY, arguments
from node_corpus import consumer
import rattlesql


def work(path, sql, params, db, roots=None):
    args = arguments(params)
    run = subprocess.run([BINARY, path, "--stats", sql, *args], capture_output=True, text=True,
                         check=True, timeout=10)
    lines = run.stderr.splitlines()
    if len(lines) < 2 or not lines[0].startswith("root=1 "):
        raise ValueError(f"missing page statistics for {sql}")
    pages = decoded = 0
    for i, line in enumerate(lines):
        stats = re.fullmatch(r"root=(\d+) pages_visited=(\d+) records_decoded=(\d+)", line)
        if stats is None:
            raise ValueError(f"unexpected diagnostics for {sql}: {line}")
        if i:  # Schema traversal is common to every invocation.
            if roots is not None:
                roots.append(tuple(map(int, stats.groups())))
            pages += int(stats.group(2))
            decoded += int(stats.group(3))
    run.stderr = ""
    if compare(run, db.execute(sql, params), sql) != "match":
        raise ValueError(f"stats changed result for {sql}")
    return {"rows": len(run.stdout.splitlines()), "pages": pages, "decoded": decoded}


def check_cli(path, sql, params, db, ok):
    args = arguments(params)
    result = subprocess.run([BINARY, path, sql, *args], capture_output=True, text=True, timeout=10)
    verdict = compare(result, db.execute(sql, params), sql)
    if verdict != ("match" if ok else None):
        raise ValueError(f"CLI and drivers disagree for {sql}")


def try_query(visit, source, sql, params, db):
    events = []
    try:
        done = visit(source, sql, events.append, params, on_columns=events.append)
    except rattlesql.OperationalError as exc:
        if exc.code != "RSQL_SQL" or events:
            raise
        return False
    cursor = db.execute(sql, params)
    expected = [tuple(column[0] for column in cursor.description), *cursor]
    if not done or events != expected or any(tuple(map(type, a)) != tuple(map(type, b))
                                              for a, b in zip(events, expected)):
        raise ValueError(f"wrong result from {visit.__name__} for {sql}")
    return True


def check_drivers(app, env, node, db, path, image, sql, params):
    """Check both SDKs, including inputs with no table visits or no legal result."""
    ok = try_query(rattlesql.visit, path, sql, params, db)
    if try_query(rattlesql.visit_image, image, sql, params, db) != ok:
        raise ValueError(f"Python path and image disagree on {sql}")
    if not ok:
        subprocess.run(["node", "corpus.js", path, sql, json.dumps(params), "RSQL_SQL"],
                       cwd=app, env=env, check=True, timeout=20)
    else:
        node(path, sql, db, params)
    return ok


def measure(app, env, node, db, path, image, sql, params, roots=None):
    """Every consumer must match the same SQLite input or refuse before output."""
    ok = check_drivers(app, env, node, db, path, image, sql, params)
    check_cli(path, sql, params, db, ok)
    if not ok:
        return None, None
    cursor = db.execute(sql, params)
    answer = {"columns": [c[0] for c in cursor.description], "rows": [list(row) for row in cursor]}
    return answer, work(path, sql, params, db, roots)


# Additional examples on the same snapshot. Keep the original 16 fixed.
PREFIXES = [
    ("most common openings", "SELECT upper(substr(Name,1,?)) AS opening,count(*) AS tracks FROM Track "
     "GROUP BY 1 ORDER BY -1 * count(1),opening LIMIT ?", [3, 5], (5, 58, 3503)),
    ("artist letters", "SELECT upper(substr(Name,1,?)) AS initial,count(*) AS artists FROM Artist "
     "GROUP BY 1 ORDER BY artists DESC,initial LIMIT ?", [1, 3], (3, 3, 275)),
    ("album prefixes", "SELECT upper(substr(a.Name,1,?)) AS prefix,count(*) AS pairs FROM Artist a JOIN Album b "
     "ON upper(substr(a.Name,1,?))=upper(substr(b.Title,1,?)) GROUP BY 1 ORDER BY pairs DESC,prefix LIMIT ?",
     [2, 2, 2, 3], (3, 7, 622)),
    ("same initials", "SELECT a.Name,b.Title FROM Artist a JOIN Album b ON "
     "lower(substr(a.Name,1,?))=lower(substr(b.Title,1,?)) ORDER BY a.ArtistId,b.AlbumId LIMIT ?",
     [2, 2, 4], (4, 7, 622)),
    ("prefix pairs", "SELECT count(*) AS pairs,count(DISTINCT a.ArtistId) AS artists FROM Artist a JOIN Album b "
     "ON lower(substr(a.Name,1,?))=lower(substr(b.Title,1,?))", [2, 2], (1, 7, 622)),
    ("unpaired artists", "SELECT count(*) AS misses FROM Artist a LEFT JOIN Album b ON "
     "lower(substr(b.Title,1,?))=lower(substr(a.Name,1,?)) WHERE b.AlbumId IS NULL", [2, 2], (1, 7, 622)),
    ("artist initials", "SELECT lower(substr(Name,1,?)) AS initial,count(*) AS artists FROM Artist "
     "GROUP BY 1 ORDER BY artists DESC,initial LIMIT ?", [1, 3], (3, 3, 275)),
]

FIRST_ALBUMS = """SELECT AlbumId,CASE WHEN AlbumId<=? THEN count(*) ELSE ? END AS songs
FROM Track{} WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId ORDER BY AlbumId"""
ALBUM_RANGE = """SELECT AlbumId,count(*) AS n FROM Track WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId HAVING n>=? ORDER BY AlbumId DESC LIMIT ? OFFSET ?"""
TRACK_IDS = """SELECT AlbumId,count(TrackId),min(TrackId),max(TrackId)
FROM Track{} WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId ORDER BY AlbumId"""
NEW_TRACKS = """SELECT AlbumId, count(*) AS songs,
  count(*) FILTER (WHERE TrackId > ?) AS added
FROM Track{} WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId ORDER BY AlbumId"""
REMAINING_TRACKS = """SELECT AlbumId, count(*) AS added
FROM Track{} WHERE AlbumId BETWEEN ? AND ?
  AND TrackId > ?
GROUP BY AlbumId ORDER BY AlbumId"""
COMPARED_TRACKS = """SELECT AlbumId,
  count(TrackId > ?) AS known,
  sum(TrackId > ?) AS added
FROM Track{} WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId ORDER BY AlbumId"""
TRACK_SHARES = """SELECT AlbumId,
  avg(TrackId > ?) AS share,
  total(TrackId > ?) AS added
FROM Track{} WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId ORDER BY AlbumId"""
TRACK_ANSWERS = """SELECT AlbumId,
  count(DISTINCT TrackId > ?) AS answers,
  avg(DISTINCT TrackId > ?) AS mean
FROM Track{} WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId ORDER BY AlbumId"""
TRACK_FILTERS = [
    ("new tracks", NEW_TRACKS.format(""), [10, 1, 8], (8, 2, 76)),
    ("track endpoints", "SELECT AlbumId,count(TrackId) FILTER (WHERE TrackId<=?) AS old_tracks,"
     "min(TrackId) FILTER (WHERE TrackId>?) AS first_new,max(TrackId) FILTER (WHERE TrackId>?) AS last_new "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId ORDER BY AlbumId DESC",
     [10, 10, 10, 1, 8], (8, 2, 76)),
    ("caught up", "SELECT AlbumId,count(*) FILTER (WHERE TrackId>?) AS added "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId HAVING added=? ORDER BY AlbumId",
     [10, 1, 8, 0], (2, 2, 76)),
    ("remaining tracks", REMAINING_TRACKS.format(""), [1, 8, 10], (6, 2, 76)),
    ("selected tracks left", "SELECT AlbumId,count(*) AS added FROM Track WHERE AlbumId IN (?,?,?,?,?,?) "
     "AND TrackId>? GROUP BY AlbumId ORDER BY AlbumId", [85, 8, None, 85, 1, 400, 10], (3, 8, 38)),
    ("comparison counts", COMPARED_TRACKS.format(""), [10, 10, 1, 8], (8, 2, 76)),
    ("unknown track ID", COMPARED_TRACKS.format(""), [None, None, 1, 8], (8, 2, 76)),
    ("new only", "SELECT AlbumId,count(TrackId>?) FILTER (WHERE TrackId>?) AS known,"
     "sum(TrackId>?) FILTER (WHERE TrackId>?) AS added FROM Track WHERE AlbumId BETWEEN ? AND ? "
     "GROUP BY AlbumId ORDER BY AlbumId", [10, 10, 10, 10, 1, 8], (8, 2, 76)),
    ("track shares", TRACK_SHARES.format(""), [10, 10, 1, 8], (8, 2, 76)),
    ("unknown track shares", TRACK_SHARES.format(""), [None, None, 1, 8], (8, 2, 76)),
    ("early track shares", "SELECT AlbumId,avg(TrackId>?) FILTER (WHERE TrackId<=?) AS share,"
     "total(TrackId>?) FILTER (WHERE TrackId<=?) AS added FROM Track WHERE AlbumId BETWEEN ? AND ? "
     "GROUP BY AlbumId ORDER BY AlbumId", [3, 10, 3, 10, 1, 8], (8, 2, 76)),
    ("distinct answers", TRACK_ANSWERS.format(""), [10, 10, 1, 8], (8, 2, 76)),
    ("no answers", TRACK_ANSWERS.format(""), [None, None, 1, 8], (8, 2, 76)),
    ("distinct split", "SELECT AlbumId,sum(DISTINCT TrackId > ?) FILTER (WHERE TrackId<=?) AS added,"
     "total(DISTINCT TrackId > ?) FILTER (WHERE TrackId>?) AS later FROM Track WHERE AlbumId BETWEEN ? AND ? "
     "GROUP BY AlbumId ORDER BY AlbumId", [3, 10, 10, 10, 1, 8], (8, 2, 76)),
]


def check_imports(app, env, node, db, path, image, index, unknown, missing_shares, missing_progress):
    """Keep slider positions separate from the fixed Turso comparison."""
    replay = {}
    for name, template in (("filter", NEW_TRACKS), ("where", REMAINING_TRACKS),
                           ("compare", COMPARED_TRACKS), ("share", TRACK_SHARES), ("distinct", TRACK_ANSWERS)):
        sql = template.format("")
        results = []
        for cutoff in range(77):
            params = {"filter": [cutoff, 1, 8], "where": [1, 8, cutoff]}.get(name, [cutoff, cutoff, 1, 8])
            roots = []
            answer, _ = measure(app, env, node, db, path, image, sql, params, roots)
            if roots != [(index, 2, 76)] or not answer:
                raise ValueError(f"unexpected index work at {name} {cutoff}: {roots}")
            rows = answer["rows"]
            if name == "distinct":
                # DISTINCT measures the different answers, not the track count.
                expected = [[album, 2, 0.5] if 0 < n < size else [album, 1, float(n > 0)]
                            for album, size, n in replay["filter"]["rows"][cutoff]]
                if rows != expected:
                    raise ValueError(f"DISTINCT lost an answer at {cutoff}")
                continue
            if sum(row[-1] for row in rows) != 76 - cutoff:
                raise ValueError(f"unexpected remaining tracks at {name} {cutoff}")
            if name == "filter":
                if [row[0] for row in rows] != list(range(1, 9)) or sum(row[1] for row in rows) != 76:
                    raise ValueError(f"FILTER dropped an album at {cutoff}")
            elif name == "compare":
                if rows != replay["filter"]["rows"][cutoff]:
                    raise ValueError(f"SUM and COUNT disagree with FILTER at {cutoff}")
            elif name == "share":
                if rows != [[album, n/size, float(n)] for album, size, n in replay["filter"]["rows"][cutoff]]:
                    raise ValueError(f"AVG and TOTAL disagree with FILTER at {cutoff}")
            elif rows != [[album, n] for album, _, n in replay["filter"]["rows"][cutoff] if n]:
                raise ValueError(f"WHERE disagrees with the nonzero counts at {cutoff}")
            results.append(rows)
        # DISTINCT on the comparison is a separate distribution check.
        if name == "distinct":
            continue
        # Only the NULL cutoff differs. Share all 77 checked sets of rows.
        if name == "compare":
            replay[name] = {"sql": sql, "unknown": unknown}
        elif name == "share":
            replay[name] = {"sql": sql, "unknown": missing_shares, "rows": results}
        else:
            replay[name] = {"sql": sql, "rows": results}
    # A partly imported album contributes to both DISTINCT counts. The
    # grouped FILTER rows identify each member of the two sets independently.
    totals = []
    progress = []
    for cutoff, albums in enumerate(replay["filter"]["rows"]):
        roots = []
        answer, _ = measure(app, env, node, db, path, image, IMPORT_SPLIT, [cutoff]*4 + [1, 8], roots)
        started = sum(left < size for _, size, left in albums)
        remaining = sum(left > 0 for _, _, left in albums)
        done = sum(size - left for _, size, left in albums)
        left = sum(n for _, _, n in albums)
        if (not answer or answer["rows"] != [[started, remaining, done, left]]
                or done + left != 76 or roots != [(index, 2, 76)]):
            raise ValueError(f"distinct albums or tracks disagree with per-album counts at {cutoff}")
        totals.append(answer["rows"])
        # Check the same DISTINCT counts per album. Track IDs partition
        # exactly, but a partly imported album must return two ones.
        roots = []
        groups, _ = measure(app, env, node, db, path, image, ALBUM_SPLIT, [cutoff]*4 + [1, 8], roots)
        expected = [[album, int(n < size), int(n > 0), size - n, n] for album, size, n in albums]
        if not groups or groups["rows"] != expected or roots != [(index, 2, 76)]:
            raise ValueError(f"distinct counts disagree within an album at {cutoff}")
        # Count every track for AVG but only the possible answers for
        # AVG(DISTINCT ...). A single remaining track still supplies a 1.
        roots = []
        answer, _ = measure(app, env, node, db, path, image, IMPORT_SHARE.format(""), [cutoff]*3 + [1, 8], roots)
        share = left / 76
        mean = 0.5 if 0 < left < 76 else share
        if not answer or answer["rows"] != [[len(albums), left, share, mean]] or roots != [(index, 2, 76)]:
            raise ValueError(f"import progress disagrees with track counts at {cutoff}")
        progress.append(answer["rows"])
    replay["totals"] = {"sql": IMPORT_SPLIT, "rows": totals}
    replay["progress"] = {"sql": IMPORT_SHARE.format(""), "unknown": missing_progress, "rows": progress}
    replay["resume"] = check_resume(app, env, node, db, path, image, index)
    if replay != json.loads((ROOT / "site/imports.json").read_text()):
        raise ValueError("review the album import replay in site/imports.json")
    print("Album imports · 6 views, distinct answers and per-album splits · 77 cutoffs each · 2 index pages, 76 entries")


def check_resume(app, env, node, db, path, image, index):
    """Derive both endpoints independently from the displayed album selections."""
    albums = [1, 3, 8]
    roots = []
    listing = "SELECT AlbumId, TrackId FROM Track WHERE AlbumId IN (?, ?, ?) ORDER BY AlbumId, TrackId"
    answer, _ = measure(app, env, node, db, path, image, listing, albums, roots)
    if not answer or roots != [(index, 6, 27)]:
        raise ValueError(f"unexpected track listing: {roots}")
    entries = answer["rows"]
    ids = [track for _, track in entries]
    if sorted({album for album, _ in entries}) != albums or len(set(ids)) != 27:
        raise ValueError("review the selected tracks")
    sql = RESUME_TRACKS.format("")
    rows = []
    for cutoff in range(77):
        roots = []
        answer, _ = measure(app, env, node, db, path, image, sql, [cutoff, cutoff, *albums], roots)
        previous = max((i for i in ids if i <= cutoff), default=None)
        following = min((i for i in ids if i > cutoff), default=None)
        if (not answer or answer["rows"] != [[len(albums), previous, following]]
                or roots != [(index, 6, 27)]):
            raise ValueError(f"wrong import position at {cutoff}: {answer}, {roots}")
        rows.append(answer["rows"][0])
    print("Resume import · 77 cutoffs · 6 index visits, 27 entries")
    return {"sql": sql, "albums": albums, "entries": entries, "rows": rows}


ALBUM_RANGES = [
    ("first albums", FIRST_ALBUMS.format(""), [4, "later", 1, 8], (8, 2, 76)),
    ("previous releases", ALBUM_RANGE, [60, 80, 14, 4, 1], (4, 3, 264)),
    ("backwards bounds", ALBUM_RANGE, [80, 60, 14, 4, 1], (0, 0, 0)),
    ("past the catalogue", ALBUM_RANGE, [348, 400, 1, 4, 0], (0, 2, 0)),
    ("selected releases", "SELECT AlbumId,count(*) AS n FROM Track WHERE AlbumId IN (?,?,?,?,?,?) "
     "GROUP BY AlbumId ORDER BY AlbumId DESC", [85, 8, None, 85, 1, 400], (3, 8, 38)),
    ("track bounds", TRACK_IDS.format(""), [1, 8], (8, 2, 76)),
]
UNIQUE_ALBUMS = "SELECT count(DISTINCT AlbumId) AS albums,count(*) AS tracks FROM Track"
IMPORT_COUNTS = """SELECT count(DISTINCT AlbumId)
         FILTER (WHERE TrackId <= ?)
         AS started,
       count(DISTINCT AlbumId)
         FILTER (WHERE TrackId > ?)
         AS remaining,
       count(*) AS tracks
FROM Track"""
IMPORT_RANGE = IMPORT_COUNTS + "\nWHERE AlbumId BETWEEN ? AND ?"
IMPORT_SPLIT = """SELECT
  count(DISTINCT AlbumId)
    FILTER (WHERE TrackId <= ?)
    AS started,
  count(DISTINCT AlbumId)
    FILTER (WHERE TrackId > ?)
    AS remaining,
  count(DISTINCT TrackId)
    FILTER (WHERE TrackId <= ?)
    AS done,
  count(DISTINCT TrackId)
    FILTER (WHERE TrackId > ?)
    AS todo
FROM Track
WHERE AlbumId BETWEEN ? AND ?"""
ALBUM_SPLIT = IMPORT_SPLIT.replace("SELECT", "SELECT AlbumId,", 1) + "\nGROUP BY AlbumId ORDER BY AlbumId"
IMPORT_SHARE = """SELECT count(DISTINCT AlbumId) AS albums,
  sum(TrackId > ?) AS remaining,
  avg(TrackId > ?) AS share,
  avg(DISTINCT TrackId > ?) AS mean
FROM Track{}
WHERE AlbumId BETWEEN ? AND ?"""
IMPORT_SUMMARIES = [
    ("import share", IMPORT_SHARE.format(""), [10, 10, 10, 1, 8], (1, 2, 76)),
    ("one track left", IMPORT_SHARE.format(""), [75, 75, 75, 1, 8], (1, 2, 76)),
    ("unknown progress", IMPORT_SHARE.format(""), [None, None, None, 1, 8], (1, 2, 76)),
    ("no albums", IMPORT_SHARE.format(""), [10, 10, 10, 8, 1], (1, 0, 0)),
    ("import split", "SELECT count(DISTINCT AlbumId) FILTER (WHERE TrackId<=?) AS started,"
     "avg(DISTINCT TrackId>?) FILTER (WHERE TrackId<=?) AS early,"
     "avg(DISTINCT TrackId>?) FILTER (WHERE TrackId>?) AS later,"
     "count(DISTINCT TrackId>?) AS answers FROM Track WHERE AlbumId BETWEEN ? AND ?",
     [10] * 6 + [1, 8], (1, 2, 76)),
]
ALBUM_ID_BOUNDS = """SELECT count(DISTINCT AlbumId) AS albums,
       min(TrackId) AS first_id, max(TrackId) AS last_id
FROM Track WHERE AlbumId BETWEEN ? AND ?"""
RESUME_TRACKS = """SELECT count(DISTINCT AlbumId) AS albums,
  max(TrackId) FILTER (WHERE TrackId <= ?) AS previous_id,
  min(TrackId) FILTER (WHERE TrackId > ?) AS next_id
FROM Track{}
WHERE AlbumId IN (?, ?, ?)"""
IMPORT_BOUNDS = [
    ("import bounds", ALBUM_ID_BOUNDS, [1, 8], (1, 2, 76)),
    ("interleaved albums", ALBUM_ID_BOUNDS, [1, 3], (1, 2, 14)),
    ("empty bounds", ALBUM_ID_BOUNDS, [8, 1], (1, 0, 0)),
    ("resume import", RESUME_TRACKS.format(""), [14, 14, 1, 3, 8], (1, 6, 27)),
    ("resume early", RESUME_TRACKS.format(""), [1, 1, 1, 3, 8], (1, 6, 27)),
    ("unknown bounds", RESUME_TRACKS.format(""), [None, None, 1, 3, 8], (1, 6, 27)),
    ("track interval", "SELECT count(*),min(TrackId),max(TrackId) FROM Track WHERE AlbumId BETWEEN ? AND ?",
     [1, 8], (1, 2, 76)),
]
ID_GROUPS = """SELECT TrackId <= ? AS imported, count(*) AS tracks,
  min(TrackId) AS first_id, max(TrackId) AS last_id
FROM Track WHERE TrackId <= ?
GROUP BY imported HAVING last_id >= ? ORDER BY imported"""
NEXT_PER_ALBUM = """SELECT AlbumId, min(TrackId) FILTER (WHERE TrackId > ?) AS next_id
FROM Track{} WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId HAVING next_id"""
UNFINISHED = NEXT_PER_ALBUM + " > ? ORDER BY AlbumId"
COMPLETE = NEXT_PER_ALBUM + " IS NULL ORDER BY AlbumId"
OPEN_ALBUMS = NEXT_PER_ALBUM + " IS NOT NULL ORDER BY AlbumId"
IMPORT_CHECKS = [
    ("remaining group", ID_GROUPS, [14, 76, 15], (1, 3, 76)),
    ("both groups", ID_GROUPS, [14, 76, 1], (2, 3, 76)),
    ("null group", ID_GROUPS, [None, 76, 1], (1, 3, 76)),
    ("unfinished", UNFINISHED.format(""), [10, 1, 8, 10], (6, 2, 76)),
    ("finished", UNFINISHED.format(""), [76, 1, 8, 76], (0, 2, 76)),
    ("last album", ALBUM_ID_BOUNDS + " HAVING max(TrackId)>?", [1, 8, 75], (1, 2, 76)),
    ("nothing left", ALBUM_ID_BOUNDS + " HAVING max(TrackId)>?", [1, 8, 76], (0, 2, 76)),
    ("complete albums", COMPLETE.format(""), [10, 1, 8], (2, 2, 76)),
    ("open albums", OPEN_ALBUMS.format(""), [10, 1, 8], (6, 2, 76)),
    ("all albums done", COMPLETE.format(""), [76, 1, 8], (8, 2, 76)),
    ("last to finish", OPEN_ALBUMS.format(""), [75, 1, 8], (1, 2, 76)),
]
NEXT_ID_TESTS = [
    (name, NEXT_PER_ALBUM.format("") + f" {op} ? ORDER BY AlbumId", [10, 1, 8, value], (rows, 2, 76))
    for op, cases in (
        ("=", (("equals null", None, 0), ("equals 11", 11, 1))),
        ("!=", (("differs from null", None, 0), ("differs from 11", 11, 5))),
        ("IS", (("is complete", None, 2), ("is 11", 11, 1))),
        ("IS NOT", (("is open", None, 6), ("is not 11", 11, 7))),
        ("IS DISTINCT FROM", (("distinct from null", None, 6), ("distinct from 11", 11, 7))),
        ("IS NOT DISTINCT FROM", (("same as null", None, 2), ("same as 11", 11, 1))),
    )
    for name, value, rows in cases
]
ALBUM_WORK = "SELECT AlbumId FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId "
SPLIT_ALBUMS = (ALBUM_WORK + "HAVING count(*) FILTER (WHERE TrackId<=?)>0 "
                "AND count(*) FILTER (WHERE TrackId>?)>0 ORDER BY AlbumId")
HAS_WORK = ALBUM_WORK + "HAVING count(*) FILTER (WHERE TrackId>?)>0 "
WORK_ORDER = HAS_WORK + "ORDER BY count(*) FILTER (WHERE TrackId>?) {},AlbumId LIMIT ?"
NEXT_ORDER = HAS_WORK + "ORDER BY min(TrackId) FILTER (WHERE TrackId>?),AlbumId LIMIT ?"
HIDDEN_FILTERS = [
    ("only complete", ALBUM_WORK + "HAVING min(TrackId) FILTER (WHERE TrackId>?) IS NULL ORDER BY AlbumId",
     [1, 8, 10], (2, 2, 76)),
    ("only pending", ALBUM_WORK + "HAVING min(TrackId) FILTER (WHERE TrackId>?) IS NOT NULL ORDER BY AlbumId",
     [1, 8, 10], (6, 2, 76)),
    ("split at three", SPLIT_ALBUMS, [1, 8, 3, 3], (2, 2, 76)),
    ("split at ten", SPLIT_ALBUMS, [1, 8, 10, 10], (1, 2, 76)),
    ("split at end", SPLIT_ALBUMS, [1, 8, 76, 76], (0, 2, 76)),
    ("split unknown", SPLIT_ALBUMS, [1, 8, None, None], (0, 2, 76)),
    ("fewest left", WORK_ORDER.format("ASC"), [1, 8, 10, 10, 4], (4, 2, 76)),
    ("most left", WORK_ORDER.format("DESC"), [1, 8, 10, 10, 4], (4, 2, 76)),
    ("next in line", NEXT_ORDER, [1, 8, 10, 10, 4], (4, 2, 76)),
    ("fewest after 22", WORK_ORDER.format("ASC"), [1, 8, 22, 22, 4], (4, 2, 76)),
    ("next after 22", NEXT_ORDER, [1, 8, 22, 22, 4], (4, 2, 76)),
]
ALBUM_CREDITS = """SELECT AlbumId, count(*) AS tracks,
  count(Composer) AS credits
FROM Track
WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId
HAVING {}
ORDER BY AlbumId"""
CREDIT_COUNTS = [
    ("first gaps", ALBUM_CREDITS.format("count(*)>count(Composer)"), [1, 8], (1, 58, 3503)),
    ("credit gaps", ALBUM_CREDITS.format("tracks > credits"), [36, 43], (2, 58, 3503)),
    ("partial credits", ALBUM_CREDITS.format("tracks > credits AND credits > 0"), [36, 43], (1, 58, 3503)),
    ("full credits", ALBUM_CREDITS.format("tracks = credits"), [36, 43], (6, 58, 3503)),
    ("all or none", ALBUM_CREDITS.format("tracks = credits OR credits = 0"), [36, 43], (7, 58, 3503)),
]
CREDIT_LOGIC = [
    ("long complete", ALBUM_CREDITS.format("credits = 0 OR credits = tracks AND tracks >= ?"),
     [36, 43, 14], (5, 58, 3503)),
    ("long extremes", ALBUM_CREDITS.format("(credits = 0 OR credits = tracks) AND tracks >= ?"),
     [36, 43, 14], (4, 58, 3503)),
    ("not long complete", ALBUM_CREDITS.format("NOT (credits = 0 OR (credits = tracks AND tracks >= ?))"),
     [36, 43, 14], (3, 58, 3503)),
    ("not long extremes", ALBUM_CREDITS.format("NOT ((credits = 0 OR credits = tracks) AND tracks >= ?)"),
     [36, 43, 14], (4, 58, 3503)),
    ("not extremes", ALBUM_CREDITS.format("NOT (credits = 0 OR credits = tracks)"),
     [36, 43], (1, 58, 3503)),
]
MAJORITY = (ALBUM_WORK + "HAVING count(*) FILTER (WHERE TrackId<=?)>count(*) FILTER (WHERE TrackId>?) "
            "ORDER BY AlbumId")
ENDS = (ALBUM_WORK + "HAVING min(TrackId) FILTER (WHERE TrackId>?) {} "
        "max(TrackId) FILTER (WHERE TrackId<=?) ORDER BY AlbumId")
IMPORT_PAIRS = [
    ("majority at ten", MAJORITY, [1, 8, 10, 10], (3, 2, 76)),
    ("majority at 70", MAJORITY, [1, 8, 70, 70], (8, 2, 76)),
    ("majority unknown", MAJORITY, [1, 8, None, None], (0, 2, 76)),
    ("same endpoints", ENDS.format("IS"), [1, 8, 10, 11], (1, 2, 76)),
    ("different endpoints", ENDS.format("IS DISTINCT FROM"), [1, 8, 10, 11], (7, 2, 76)),
]
UNSPLIT = (ALBUM_WORK + "HAVING count(*) FILTER (WHERE TrackId<=?)=0 OR count(*) FILTER (WHERE TrackId>?)=0 "
           "ORDER BY AlbumId")
PRIORITY = (ALBUM_WORK + "HAVING max(TrackId) FILTER (WHERE TrackId<=?)>=? "
            "OR min(TrackId) FILTER (WHERE TrackId>?) BETWEEN ? AND ? AND count(*)>=? ORDER BY AlbumId")
IMPORT_CHOICES = [
    ("whole at three", UNSPLIT, [1, 8, 3, 3], (6, 2, 76)),
    ("whole at ten", UNSPLIT, [1, 8, 10, 10], (7, 2, 76)),
    ("whole at end", UNSPLIT, [1, 8, 76, 76], (8, 2, 76)),
    ("recent or large", PRIORITY, [1, 8, 10, 5, 10, 11, 40, 10], (4, 2, 76)),
    ("only large", PRIORITY, [1, 8, None, 5, 10, 11, 40, 10], (3, 2, 76)),
]
NESTED_PRIORITY = (ALBUM_WORK + "HAVING (max(TrackId) FILTER (WHERE TrackId<=?)>=? "
                   "OR min(TrackId) FILTER (WHERE TrackId>?) BETWEEN ? AND ?) AND count(*)>=? ORDER BY AlbumId")
LATER = (ALBUM_WORK + "HAVING NOT (min(TrackId) FILTER (WHERE TrackId>?)<=? OR count(*)<?) ORDER BY AlbumId")
IMPORT_LOGIC = [
    ("large and recent", NESTED_PRIORITY, [1, 8, 10, 5, 10, 11, 40, 10], (3, 2, 76)),
    ("large and pending", NESTED_PRIORITY, [1, 8, None, 5, 10, 11, 40, 10], (3, 2, 76)),
    ("later albums", LATER, [1, 8, 10, 40, 1], (2, 2, 76)),
    ("later unknown", LATER, [1, 8, 10, None, 1], (0, 2, 76)),
    ("no remaining albums", LATER, [1, 8, 76, 40, 1], (0, 2, 76)),
]
CREDIT_TRUTH = [
    ("any composer", ALBUM_CREDITS.format("credits"), [36, 43], (7, 58, 3503)),
    ("no composer", ALBUM_CREDITS.format("NOT credits"), [36, 43], (1, 58, 3503)),
    ("credits true", ALBUM_CREDITS.format("credits IS TRUE"), [36, 43], (7, 58, 3503)),
    ("exactly one credit", ALBUM_CREDITS.format("credits = TRUE"), [36, 43], (0, 58, 3503)),
    ("some credits", ALBUM_CREDITS.format("credits AND credits < tracks"), [36, 43], (1, 58, 3503)),
]
PENDING_TEST = ALBUM_WORK + "HAVING {} ORDER BY AlbumId"
IMPORT_TRUTH = [
    ("zero next id", PENDING_TEST.format("NOT min(TrackId) FILTER (WHERE TrackId>?)"), [1, 8, 10], (0, 2, 76)),
    ("not true next id", PENDING_TEST.format("min(TrackId) FILTER (WHERE TrackId>?) IS NOT TRUE"),
     [1, 8, 10], (2, 2, 76)),
    ("false next id", PENDING_TEST.format("min(TrackId) FILTER (WHERE TrackId>?) IS FALSE"), [1, 8, 10], (0, 2, 76)),
    ("no pending ids", PENDING_TEST.format("NOT count(TrackId) FILTER (WHERE TrackId>?)"), [1, 8, 10], (2, 2, 76)),
    ("one pending id", PENDING_TEST.format("count(TrackId) FILTER (WHERE TrackId>?) = TRUE"), [1, 8, 75], (1, 2, 76)),
]
KEY_COUNTS = ("SELECT AlbumId,count(*) AS tracks FROM Track WHERE AlbumId BETWEEN ? AND ? "
              "GROUP BY AlbumId HAVING {} ORDER BY AlbumId")
ALBUM_KEYS = [
    ("large albums by id", KEY_COUNTS.format("AlbumId>=? AND tracks>=?"), [1, 8, 5, 12], (4, 2, 76)),
    ("outside or short", KEY_COUNTS.format("AlbumId NOT BETWEEN ? AND ? OR tracks<?"), [1, 8, 2, 7, 10], (5, 2, 76)),
    ("fewer tracks than id", KEY_COUNTS.format("tracks<AlbumId"), [1, 8], (1, 2, 76)),
    ("hidden albums", "SELECT count(*) AS tracks FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId "
                      "HAVING AlbumId IN (?,NULL,?) ORDER BY AlbumId", [1, 8, 5, 8], (2, 2, 76)),
    ("album alias", "SELECT AlbumId AS album,count(*) AS tracks FROM Track WHERE AlbumId BETWEEN ? AND ? "
                    "GROUP BY album HAVING album=? OR tracks=? ORDER BY album", [1, 8, 8, 20], (1, 2, 76)),
]
COUNTRY_ORDERS = ("SELECT BillingCountry AS country,count(*) AS orders FROM Invoice "
                  "GROUP BY country HAVING country IN (?,?) AND orders>=? ORDER BY country")
STATE_ORDERS = ("SELECT BillingState AS state,count(*) AS orders FROM Invoice "
                "GROUP BY state HAVING {} ORDER BY state")
INVOICE_KEYS = [
    ("both countries", COUNTRY_ORDERS, ["Brazil", "USA", 35], (2, 10, 412)),
    ("large country", COUNTRY_ORDERS, ["Brazil", "USA", 50], (1, 10, 412)),
    ("no country", COUNTRY_ORDERS, ["Brazil", "USA", 92], (0, 10, 412)),
    ("hidden country", "SELECT count(*) AS orders FROM Invoice GROUP BY BillingCountry "
                       "HAVING BillingCountry IN (?,?,NULL) ORDER BY BillingCountry", ["Brazil", "USA"], (2, 10, 412)),
    ("country prefix", "SELECT BillingCountry,count(*) AS orders FROM Invoice GROUP BY BillingCountry "
                       "HAVING BillingCountry LIKE ? AND orders>=? ORDER BY BillingCountry", ["b%", 7], (2, 10, 412)),
    ("country glob", "SELECT BillingCountry,count(*) AS orders FROM Invoice GROUP BY BillingCountry "
                     "HAVING BillingCountry GLOB ? ORDER BY BillingCountry", ["B*"], (2, 10, 412)),
    ("missing state", STATE_ORDERS.format("state IS ?"), [None], (1, 10, 412)),
    ("unknown state", STATE_ORDERS.format("state=?"), [None], (0, 10, 412)),
    ("state list", STATE_ORDERS.format("state IN (?,NULL,?)"), ["CA", "SP"], (2, 10, 412)),
    ("other states", STATE_ORDERS.format("state<>?"), ["CA"], (24, 10, 412)),
    ("including missing", STATE_ORDERS.format("state IS NOT ?"), ["CA"], (25, 10, 412)),
    ("unknown exclusion", STATE_ORDERS.format("state NOT IN (?,?)"), ["CA", None], (0, 10, 412)),
    ("two state tests", STATE_ORDERS.format("state IS NULL OR (state<>? AND orders>=?)"), ["CA", 14], (3, 10, 412)),
    ("city is state", "SELECT BillingCity,BillingState,count(*) AS orders FROM Invoice "
                      "GROUP BY BillingCity,BillingState HAVING BillingCity=BillingState AND orders>=? "
                      "ORDER BY BillingCity,BillingState", [1], (1, 10, 412)),
]
COUNTRY_RANGE = ("SELECT BillingCountry AS country,count(*) AS orders FROM Invoice "
                 "GROUP BY country HAVING {} ORDER BY country")
COUNTRY_FILTER = ("SELECT BillingCountry AS country,count(*) AS orders FROM Invoice "
                  "WHERE {} GROUP BY country ORDER BY country")
BAND_TOTALS = ("SELECT count(*) FILTER (WHERE BillingCountry BETWEEN ? AND ?) AS inside,"
               "count(*) FILTER (WHERE BillingCountry NOT BETWEEN ? AND ?) AS outside FROM Invoice")
COUNTRY_BANDS = [
    ("country totals", BAND_TOTALS, ["Brazil", "France", "Brazil", "France"], (1, 10, 412)),
    ("one-sided totals", BAND_TOTALS, [None, "France", None, "France"], (1, 10, 412)),
    ("from Brazil", COUNTRY_RANGE.format("country BETWEEN ? AND ?"), ["Brazil", "France"], (7, 10, 412)),
    ("country bounds", COUNTRY_RANGE.format("country>=? AND country<=?"), ["Brazil", "France"], (7, 10, 412)),
    ("billing bounds", COUNTRY_FILTER.format("BillingCountry BETWEEN ? AND ?"), ["Brazil", "France"], (7, 10, 412)),
    ("large countries", COUNTRY_RANGE.format("country BETWEEN ? AND ? AND orders>=?"),
     ["Brazil", "France", 35], (3, 10, 412)),
    ("only Brazil", COUNTRY_RANGE.format("country BETWEEN ? AND ?"), ["Brazil", "Brazil"], (1, 10, 412)),
    ("reversed countries", COUNTRY_RANGE.format("country BETWEEN ? AND ?"), ["France", "Brazil"], (0, 10, 412)),
    ("before Brazil", COUNTRY_RANGE.format("country NOT BETWEEN ? AND ?"), ["Brazil", None], (4, 10, 412)),
    ("after France", COUNTRY_RANGE.format("NOT (country BETWEEN ? AND ?)"), [None, "France"], (13, 10, 412)),
    ("other countries", COUNTRY_RANGE.format("country NOT BETWEEN ? AND ?"), ["Brazil", "France"], (17, 10, 412)),
    ("country span", COUNTRY_RANGE.format("country>? AND country<?"), ["Brazil", "France"], (5, 10, 412)),
]
COUNTRY_FLAG = ("SELECT BillingCountry BETWEEN ? AND ? AS inside,count(*) AS orders FROM Invoice "
                "GROUP BY 1 ORDER BY 1")
STATE_FLAG = ("SELECT BillingState BETWEEN ? AND ? AS inside,count(*) AS orders FROM Invoice "
              "GROUP BY 1 ORDER BY 1")
BILLING_FLAGS = [
    ("country split", COUNTRY_FLAG, ["Brazil", "France"], (2, 10, 412)),
    ("missing lower", COUNTRY_FLAG, [None, "France"], (2, 10, 412)),
    ("missing upper", COUNTRY_FLAG, ["Brazil", None], (2, 10, 412)),
    ("missing bounds", COUNTRY_FLAG, [None, None], (1, 10, 412)),
    ("reversed split", COUNTRY_FLAG, ["France", "Brazil"], (1, 10, 412)),
    ("state split", STATE_FLAG, ["CA", "CA"], (3, 10, 412)),
    ("state outside", STATE_FLAG.replace(" BETWEEN", " NOT BETWEEN"), ["CA", "CA"], (3, 10, 412)),
    ("country lower", "SELECT BillingCountry>=? AS later,count(*) AS orders FROM Invoice GROUP BY 1 ORDER BY 1",
     ["Brazil"], (2, 10, 412)),
    ("country edges", "SELECT BillingCountry<? AS earlier,BillingCountry>? AS later,count(*) AS orders "
                      "FROM Invoice GROUP BY 1,2 ORDER BY 1,2", ["Brazil", "France"], (3, 10, 412)),
    ("country sums", "SELECT sum(BillingCountry BETWEEN ? AND ?) AS inside,"
                     "sum(BillingCountry NOT BETWEEN ? AND ?) AS outside FROM Invoice",
     ["Brazil", "France", "Brazil", "France"], (1, 10, 412)),
    ("state flag totals", "SELECT sum(BillingState BETWEEN ? AND ?) AS inside,count(BillingState>=?) AS known,"
                     "count(*) AS orders FROM Invoice", ["CA", "CA", "CA"], (1, 10, 412)),
    ("derived split", "SELECT state BETWEEN ? AND ? AS inside,count(*) AS orders FROM "
                      "(SELECT BillingState AS state FROM Invoice) q GROUP BY 1 ORDER BY 1",
     ["CA", "CA"], (3, 10, 412)),
]
ALBUM_AND_TRACK_COUNTS = """SELECT count(DISTINCT AlbumId) AS albums, count(DISTINCT TrackId) AS tracks
FROM Track{} WHERE AlbumId BETWEEN ? AND ?"""
UNIQUE_TRACKS = [
    ("album and track counts", ALBUM_AND_TRACK_COUNTS.format(""), [1, 8], (1, 2, 76)),
    ("empty track counts", ALBUM_AND_TRACK_COUNTS.format(""), [8, 1], (1, 0, 0)),
    ("picked tracks", "SELECT count(DISTINCT AlbumId) AS albums,count(DISTINCT TrackId) AS tracks "
     "FROM Track WHERE AlbumId IN (?,?,?,?,?)", [1, 3, 3, None, 8], (1, 6, 27)),
    ("track count", "SELECT count(DISTINCT TrackId) AS tracks FROM Track WHERE AlbumId BETWEEN ? AND ?",
     [1, 8], (1, 2, 76)),
    ("tracks by status", IMPORT_SPLIT, [10]*4 + [1, 8], (1, 2, 76)),
    ("largest track lists", "SELECT AlbumId,count(DISTINCT TrackId) AS tracks FROM Track WHERE AlbumId BETWEEN ? AND ? "
     "GROUP BY AlbumId HAVING count(DISTINCT TrackId)>? ORDER BY tracks DESC,AlbumId LIMIT ?",
     [1, 8, 8, 3], (3, 2, 76)),
]
TRACK_COUNT_BAND = """SELECT AlbumId, count(DISTINCT TrackId) AS tracks
FROM Track WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId HAVING tracks {}
ORDER BY tracks DESC, AlbumId"""
ALBUM_BANDS = [
    ("ten to fourteen", TRACK_COUNT_BAND.format("BETWEEN ? AND ?"), [1, 8, 10, 14], (4, 2, 76)),
    ("outside band", TRACK_COUNT_BAND.format("NOT BETWEEN ? AND ?"), [1, 8, 10, 14], (4, 2, 76)),
    ("below band", TRACK_COUNT_BAND.format("NOT BETWEEN ? AND ?"), [1, 8, 10, None], (3, 2, 76)),
    ("above band", TRACK_COUNT_BAND.format("NOT BETWEEN ? AND ?"), [1, 8, None, 14], (1, 2, 76)),
    ("unknown track minimum", TRACK_COUNT_BAND.format(">= ?"), [1, 8, None], (0, 2, 76)),
]
SIZE_TEST = """SELECT AlbumId, count(*) AS tracks
FROM Track
WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId
HAVING tracks {}
ORDER BY tracks DESC, AlbumId"""
SIZE_LISTS = [
    ("picked sizes", SIZE_TEST.format("IN (?, ?, ?)"), [1, 8, 10, 12, 14], (3, 2, 76)),
    ("other sizes", SIZE_TEST.format("NOT IN (?, ?, ?)"), [1, 8, 10, 12, 14], (5, 2, 76)),
    ("sizes with null", SIZE_TEST.format("IN (?, ?, ?, ?)"), [1, 8, 10, 12, 14, None], (3, 2, 76)),
    ("unknown sizes", SIZE_TEST.format("NOT IN (?, ?, ?, ?)"), [1, 8, 10, 12, 14, None], (0, 2, 76)),
    ("no sizes", SIZE_TEST.format("IN ()"), [1, 8], (0, 2, 76)),
    ("all sizes", SIZE_TEST.format("NOT IN ()"), [1, 8], (8, 2, 76)),
]
ALBUM_PICKS = SIZE_LISTS + [
    ("all next ids", NEXT_PER_ALBUM.format("") + " NOT IN () ORDER BY AlbumId", [10, 1, 8], (8, 2, 76)),
    ("chosen next ids", NEXT_PER_ALBUM.format("") + " IN (?,?,?,?) ORDER BY AlbumId", [10, 1, 8, 11, None, 11, 23], (2, 2, 76)),
    ("other next ids", NEXT_PER_ALBUM.format("") + " NOT IN (?,?) ORDER BY AlbumId", [10, 1, 8, 11, 23], (4, 2, 76)),
]
REMAINING_SHARE = """SELECT sum(TrackId > ?) AS remaining, avg(TrackId > ?) AS share
FROM Track{} WHERE AlbumId BETWEEN ? AND ?"""
TRACK_PROGRESS = [
    ("tracks left", REMAINING_SHARE.format(""), [10, 10, 1, 8], (1, 2, 76)),
    ("past the last album", REMAINING_SHARE.format(""), [10, 10, 348, 400], (1, 2, 0)),
    ("picked track share", "SELECT sum(TrackId>?) AS remaining,avg(TrackId>?) AS share,"
     "count(DISTINCT TrackId>?) AS answers FROM Track WHERE AlbumId IN (?,?,?,?,?)",
     [10, 10, 10, 1, 2, 2, None, 8], (1, 6, 25)),
    ("first four tracks", REMAINING_SHARE.format("") + " AND TrackId<=?", [1, 1, 1, 8, 4], (1, 2, 4)),
]
ALBUM_TOTALS = [
    ("remaining albums", UNIQUE_ALBUMS + " WHERE AlbumId BETWEEN ? AND ? AND TrackId>?", [1, 8, 10], (1, 2, 76)),
    ("empty album range", UNIQUE_ALBUMS + " WHERE AlbumId BETWEEN ? AND ?", [8, 1], (1, 0, 0)),
    ("picked albums", UNIQUE_ALBUMS + " WHERE AlbumId IN (?,?,?,?,?)", [1, 3, 3, None, 8], (1, 6, 27)),
    ("album filters", IMPORT_COUNTS, [10, 10], (1, 10, 3503)),
    ("album progress", IMPORT_RANGE, [10, 10, 1, 8], (1, 2, 76)),
]
GROUP_CASES = ALBUM_RANGES + TRACK_FILTERS + ALBUM_TOTALS + IMPORT_SUMMARIES + TRACK_PROGRESS + IMPORT_BOUNDS
GROUP_CASES += IMPORT_CHECKS + NEXT_ID_TESTS + HIDDEN_FILTERS + CREDIT_COUNTS + IMPORT_PAIRS + IMPORT_CHOICES
GROUP_CASES += CREDIT_LOGIC + IMPORT_LOGIC + CREDIT_TRUTH + IMPORT_TRUTH + ALBUM_KEYS
GROUP_CASES += INVOICE_KEYS + COUNTRY_BANDS + BILLING_FLAGS + UNIQUE_TRACKS + ALBUM_BANDS + ALBUM_PICKS + [
    ("album bounds table", "SELECT count(*),min(AlbumId),max(AlbumId) FROM Track NOT INDEXED "
     "WHERE AlbumId BETWEEN ? AND ?", [1, 8], (1, 58, 3503)),
    ("album bounds index", "SELECT count(*),min(AlbumId),max(AlbumId) FROM Track INDEXED BY IFK_TrackAlbumId "
     "WHERE AlbumId BETWEEN ? AND ?", [1, 8], (1, 2, 76)),
    ("last album endpoint", "SELECT TrackId,max(AlbumId) FROM Track INDEXED BY IFK_TrackAlbumId "
     "WHERE AlbumId BETWEEN ? AND ?", [1, 8], (1, 2, 1)),
    ("last album with count", "SELECT TrackId,max(AlbumId),count(*) FROM Track INDEXED BY IFK_TrackAlbumId "
     "WHERE AlbumId BETWEEN ? AND ?", [1, 8], (1, 2, 76)),
    ("filtered album winner", "SELECT TrackId,max(AlbumId) FILTER (WHERE TrackId>?),"
     "count(*) FILTER (WHERE AlbumId=?) FROM Track INDEXED BY IFK_TrackAlbumId "
     "WHERE AlbumId BETWEEN ? AND ?", [63, 8, 1, 8], (1, 2, 76)),
    ("no qualifying album", "SELECT TrackId,max(AlbumId) FILTER (WHERE TrackId>?),"
     "count(*) FILTER (WHERE AlbumId=?) FROM Track INDEXED BY IFK_TrackAlbumId "
     "WHERE AlbumId BETWEEN ? AND ?", [76, 8, 1, 8], (1, 2, 76)),
    ("both counts index", ALBUM_AND_TRACK_COUNTS.format(" INDEXED BY IFK_TrackAlbumId"), [1, 8], (1, 2, 76)),
    ("both counts scan", ALBUM_AND_TRACK_COUNTS.format(" NOT INDEXED"), [1, 8], (1, 58, 3503)),
    ("unfinished index", UNFINISHED.format(" INDEXED BY IFK_TrackAlbumId"), [10, 1, 8, 10], (6, 2, 76)),
    ("unfinished scan", UNFINISHED.format(" NOT INDEXED"), [10, 1, 8, 10], (6, 58, 3503)),
    ("resume scan", RESUME_TRACKS.format(" NOT INDEXED"), [14, 14, 1, 3, 8], (1, 58, 3503)),
    ("resume index", RESUME_TRACKS.format(" INDEXED BY IFK_TrackAlbumId"), [14, 14, 1, 3, 8], (1, 6, 27)),
    ("tracks left scan", REMAINING_SHARE.format(" NOT INDEXED"), [10, 10, 1, 8], (1, 58, 3503)),
    ("tracks left index", REMAINING_SHARE.format(" INDEXED BY IFK_TrackAlbumId"), [10, 10, 1, 8], (1, 2, 76)),
    ("first four index", REMAINING_SHARE.format(" INDEXED BY IFK_TrackAlbumId") + " AND TrackId<=?",
     [1, 1, 1, 8, 4], (1, 2, 76)),
    ("import share scan", IMPORT_SHARE.format(" NOT INDEXED"), [10, 10, 10, 1, 8], (1, 58, 3503)),
    ("import share index", IMPORT_SHARE.format(" INDEXED BY IFK_TrackAlbumId"), [10, 10, 10, 1, 8], (1, 2, 76)),
    ("unique albums", UNIQUE_ALBUMS, [], (1, 10, 3503)),
    ("unique albums index", UNIQUE_ALBUMS + " INDEXED BY IFK_TrackAlbumId", [], (1, 10, 3503)),
    ("unique albums scan", UNIQUE_ALBUMS + " NOT INDEXED", [], (1, 58, 3503)),
    ("answers scan", TRACK_ANSWERS.format(" NOT INDEXED"), [10, 10, 1, 8], (8, 58, 3503)),
    ("answers index", TRACK_ANSWERS.format(" INDEXED BY IFK_TrackAlbumId"), [10, 10, 1, 8], (8, 2, 76)),
    ("track shares scan", TRACK_SHARES.format(" NOT INDEXED"), [10, 10, 1, 8], (8, 58, 3503)),
    ("track shares index", TRACK_SHARES.format(" INDEXED BY IFK_TrackAlbumId"), [10, 10, 1, 8], (8, 2, 76)),
    ("comparison scan", COMPARED_TRACKS.format(" NOT INDEXED"), [10, 10, 1, 8], (8, 58, 3503)),
    ("comparison index", COMPARED_TRACKS.format(" INDEXED BY IFK_TrackAlbumId"), [10, 10, 1, 8], (8, 2, 76)),
    ("new tracks scan", NEW_TRACKS.format(" NOT INDEXED"), [10, 1, 8], (8, 58, 3503)),
    ("new tracks index", NEW_TRACKS.format(" INDEXED BY IFK_TrackAlbumId"), [10, 1, 8], (8, 2, 76)),
    ("remaining tracks scan", REMAINING_TRACKS.format(" NOT INDEXED"), [1, 8, 10], (6, 58, 3493)),
    ("remaining tracks index", REMAINING_TRACKS.format(" INDEXED BY IFK_TrackAlbumId"), [1, 8, 10], (6, 2, 76)),
    ("track bounds scan", TRACK_IDS.format(" NOT INDEXED"), [1, 8], (8, 58, 3503)),
    ("track bounds index", TRACK_IDS.format(" INDEXED BY IFK_TrackAlbumId"), [1, 8], (8, 2, 76)),
    ("first albums scan", FIRST_ALBUMS.format(" NOT INDEXED"), [4, "later", 1, 8], (8, 58, 3503)),
    ("first albums index", FIRST_ALBUMS.format(" INDEXED BY IFK_TrackAlbumId"), [4, "later", 1, 8], (8, 2, 76)),
    ("album length", "SELECT CASE WHEN count(*)>=? THEN sum(Milliseconds) END AS ms FROM Track WHERE AlbumId=?",
     [10, 1], (1, 4, 20)),
    ("short release", "SELECT CASE WHEN count(*)>=? THEN json_group_array(TrackId) END AS ids "
     "FROM Track WHERE AlbumId=?", [10, 2], (1, 2, 1)),
]

PICKS = """SELECT AlbumId, count(*) AS songs,
  CASE WHEN count(*) >= 10 THEN
    json_group_array(TrackId ORDER BY TrackId)
      FILTER (WHERE Milliseconds >= ?)
  END AS picks
FROM Track WHERE AlbumId BETWEEN 1 AND 8
GROUP BY AlbumId ORDER BY AlbumId"""

FILTERED_LISTS = [
    ("album picks", "SELECT count(*) AS tracks,group_concat(Name,' / ' ORDER BY Milliseconds DESC,TrackId) "
     "FILTER (WHERE Milliseconds>=?) AS long_tracks FROM Track WHERE AlbumId=?", [240000, 1], (1, 4, 20)),
    ("index picks", "SELECT json_group_array(TrackId ORDER BY TrackId DESC) FILTER (WHERE TrackId>=?) AS ids "
     "FROM Track WHERE AlbumId=?", [10, 1], (1, 2, 10)),
    ("album credits", "SELECT AlbumId,json_group_array(DISTINCT Composer ORDER BY TrackId) "
     "FILTER (WHERE Composer IS NOT NULL AND Milliseconds>=?) AS credits FROM Track "
     "WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId ORDER BY AlbumId", [240000, 1, 8], (8, 58, 3503)),
    ("empty album", "SELECT group_concat(Name ORDER BY TrackId) FILTER (WHERE Milliseconds>=?) AS titles,"
     "json_group_array(TrackId ORDER BY TrackId) FILTER (WHERE Milliseconds>=?) AS ids,"
     "json_group_object(TrackId,Name ORDER BY TrackId) FILTER (WHERE Milliseconds>=?) AS names "
     "FROM Track WHERE AlbumId=?", [3600000, 3600000, 3600000, 1], (1, 4, 20)),
    ("album joins", "SELECT a.AlbumId,json_group_array(t.TrackId ORDER BY t.TrackId) "
     "FILTER (WHERE t.Milliseconds>=?) AS choices FROM Album a LEFT JOIN Track t ON t.AlbumId=a.AlbumId "
     "WHERE a.AlbumId<=? GROUP BY a.AlbumId ORDER BY a.AlbumId", [360000, 8], (8, 60, 3511)),
    ("title length", "SELECT length(string_agg(Name,', ' ORDER BY TrackId) FILTER (WHERE Milliseconds>=?)) "
     "AS characters FROM Track WHERE AlbumId=?", [240000, 1], (1, 4, 20)),
]

TRACKLISTS = [
    ("album caption", "SELECT length(group_concat(Name,', ')) AS characters,concat(count(*),' tracks') AS tracks "
     "FROM Track WHERE AlbumId=?", [1]),
    ("album tracks", "SELECT AlbumId, group_concat(Name, ' • ' ORDER BY TrackId) AS tracks "
     "FROM Track WHERE AlbumId=? GROUP BY AlbumId", [1]),
    ("same album", "SELECT a.Name, group_concat(b.Name, ' • ' ORDER BY b.TrackId) AS tracks "
     "FROM Track a JOIN Track b USING(AlbumId) WHERE a.TrackId=? GROUP BY a.Name", [1]),
    ("artist albums", "SELECT r.Name, string_agg(a.Title, ' • ' ORDER BY a.Title, a.AlbumId) AS albums "
     "FROM Artist r LEFT JOIN Album a USING(ArtistId) WHERE r.ArtistId<=? "
     "GROUP BY r.ArtistId, r.Name ORDER BY r.ArtistId", [10]),
]


EXISTENCE = [
    ("artists without albums", "SELECT a.ArtistId, a.Name FROM Artist a WHERE NOT EXISTS "
     "(SELECT 1 FROM Album b WHERE b.ArtistId=a.ArtistId) ORDER BY a.ArtistId LIMIT ?", [10]),
    ("albums with long tracks", "SELECT a.AlbumId, a.Title FROM Album a WHERE EXISTS "
     "(SELECT 1 FROM Track t WHERE t.AlbumId=a.AlbumId AND t.Milliseconds>=?) ORDER BY a.AlbumId LIMIT ?", [600000, 10]),
    ("tracks never sold", """SELECT count(*) AS unsold
FROM Track t
WHERE NOT EXISTS (
  SELECT 1
  FROM InvoiceLine i
  WHERE i.TrackId=t.TrackId
)""", []),
    ("playlist tracks", "SELECT t.TrackId, t.Name FROM Track t WHERE EXISTS "
     "(SELECT * FROM PlaylistTrack p WHERE p.PlaylistId=? AND p.TrackId=t.TrackId) ORDER BY t.TrackId LIMIT ?", [1, 10]),
]


WRAPPED = [
    ("longest track lists", "SELECT AlbumId,length(group_concat(Name,', ')) AS characters FROM Track "
     "GROUP BY AlbumId ORDER BY characters DESC,AlbumId LIMIT ?", [3], (3, 58, 3503)),
    ("album summary", "SELECT length(group_concat(Name,', ')) AS characters,typeof(count(*)) AS storage "
     "FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
]


NULL_ORDER = [
    ("credits first", "SELECT TrackId,Composer FROM Track ORDER BY Composer NULLS LAST,TrackId LIMIT ?",
     [3], (3, 58, 3503)),
    ("missing first", "SELECT TrackId,Composer FROM Track ORDER BY Composer DESC NULLS FIRST,TrackId LIMIT ?",
     [3], (3, 58, 3503)),
    ("first album credit", "SELECT AlbumId,count(Composer) AS credits,min(Composer) AS first_credit FROM Track "
     "GROUP BY AlbumId ORDER BY first_credit NULLS LAST,AlbumId LIMIT ?", [3], (3, 58, 3503)),
]


BATCH = ("SELECT w.column1 AS position,w.column2 AS requested,t.Name "
         "FROM (VALUES (1,?),(2,?),(3,?),(4,?)) w LEFT JOIN Track t ON t.TrackId=w.column2")
JSON_BATCH = ("SELECT w.key AS position,w.value AS requested,t.Name "
              "FROM (SELECT key,value FROM json_each(?)) w LEFT JOIN Track t ON t.TrackId=w.value")
BATCHES = [
    ("nested track order", "SELECT w.fullkey,w.atom,t.Name FROM (SELECT id,atom,fullkey FROM json_tree(?)) w "
     "LEFT JOIN Track t ON t.TrackId=w.atom WHERE w.atom IS NOT NULL ORDER BY w.id",
     ['{"disc":[[54,2,54,2,54,2,54,2,54,2,54,9999],[54]]}'], (13, 3, 2)),
    ("normalize request", JSON_BATCH.replace("json_each(?)", "json_each(json(?),?)") + " ORDER BY w.key",
     ["{ids:[54,2,54,9999,],}", "$.ids"], (4, 3, 2)),
    ("annotated request", JSON_BATCH.replace("json_each(?)", "json_each(json(?),?)") + " ORDER BY w.key",
     ["{/*pick*/'ids':[0x36,+2,// repeat\n54,9999,],}", "$.ids"], (4, 3, 2)),
    ("normalize discs", "SELECT w.fullkey,w.atom,t.Name FROM (SELECT id,atom,fullkey FROM json_tree(json(?))) w "
     "LEFT JOIN Track t ON t.TrackId=w.atom WHERE w.atom IS NOT NULL ORDER BY w.id",
     ["{disc:[54,2,],encore:[54,9999,],}"], (4, 3, 2)),
    ("JSON lookup", JSON_BATCH + " ORDER BY w.key", ["[54,2,54,9999]"], (4, 3, 2)),
    ("JSON scan", JSON_BATCH + " OR 0 ORDER BY w.key", ["[54,2,54,9999]"], (4, 58, 3503)),
    ("JSON repeated", JSON_BATCH + " ORDER BY w.key", [json.dumps([54, 2, 54, 9999]*1024)], (4096, 3, 2)),
    ("JSON empty", JSON_BATCH + " ORDER BY w.key", ["[]"], (0, 0, 0)),
    ("JSON request body", JSON_BATCH.replace("json_each(?)", "json_each(?,?)") + " ORDER BY w.key",
     ['{"ids":[54,2,null,54,9999]}', "$.ids"], (5, 3, 2)),
    ("lookup", BATCH + " ORDER BY w.column1", [54, 2, 54, 9999], (4, 3, 2)),
    ("scan", BATCH + " OR 0 ORDER BY w.column1", [54, 2, 54, 9999], (4, 58, 3503)),
]


CASE_FILTERS = [
    ("five minutes with credit", "SELECT count(*) FROM Track WHERE CASE WHEN Composer IS NULL THEN 0 "
     "WHEN Milliseconds>=? THEN 1 ELSE 0 END", [300000], (1, 58, 3503)),
    ("rock or jazz", "SELECT count(*) FROM Track WHERE CASE GenreId WHEN ? THEN 1 WHEN ? THEN 1 ELSE 0 END",
     [1, 2], (1, 58, 3503)),
    ("no credit", "SELECT TrackId,Name FROM Track WHERE CASE WHEN Composer IS NULL THEN NULL "
     "WHEN Milliseconds>=? THEN 1 ELSE 0 END IS NULL ORDER BY TrackId LIMIT ?", [300000, 4], (4, 3, 66)),
]


JSON_TRACKS = [
    ("IDs", "SELECT json_group_array(TrackId ORDER BY TrackId) FROM Track WHERE AlbumId=?", [1], (1, 2, 10)),
    ("titles", "SELECT json_group_array(Name ORDER BY TrackId) AS titles FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
    ("by ID", "SELECT json_group_object(CAST(TrackId AS TEXT),Name ORDER BY TrackId) AS tracks "
     "FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
    ("empty album", "SELECT json_group_array(Name ORDER BY TrackId) FROM Track WHERE AlbumId=?", [0], (1, 2, 0)),
]


# Each run checks the prefix exposed by the interactive LIMIT control.
# Keep the full answers once per ordering, separately from the work at each stop.
LIMIT_SQL = """WITH sample AS (
  SELECT TrackId, Name FROM Track
  ORDER BY TrackId LIMIT 100
), titles AS (
  SELECT TrackId, upper(Name) AS title
  FROM sample WHERE Name LIKE 'B%'
)
SELECT TrackId, title FROM titles
{}LIMIT ?"""


def limits(run, db):
    ids = [i for i, in db.execute("SELECT TrackId FROM Track ORDER BY TrackId LIMIT 100")]
    if ids != list(range(1, 101)):
        raise ValueError("the track grid needs consecutive IDs")
    plans = []
    for order in ("", "ORDER BY title, TrackId\n"):
        sql = LIMIT_SQL.format(order)
        work = []
        full = list(map(list, db.execute(sql, [7])))
        if len(full) != 6:
            raise ValueError("expected six B titles in the first 100 tracks")
        for limit in range(1, 8):
            answer, cost = run(sql, [limit])
            if not answer or answer["rows"] != full[:limit] or cost["rows"] != min(limit, len(full)):
                raise ValueError(f"track list changed at LIMIT {limit}")
            work.append([cost["decoded"], cost["pages"]])
        plans.append({"sql": sql, "rows": full, "work": work})
    return plans


NESTED = [
    ("common sizes", "WITH albums AS (SELECT AlbumId,count(*) AS tracks FROM Track GROUP BY AlbumId), "
     "sizes AS (SELECT tracks,count(*) AS albums FROM albums GROUP BY tracks) "
     "SELECT tracks,albums FROM sizes WHERE albums>=? ORDER BY albums DESC,tracks", [25], (5, 10, 3503)),
]


CREDIT_SQL = """SELECT t.Name AS track, a.Title AS album, r.Name AS artist
FROM Track t
JOIN Album a USING(AlbumId)
JOIN Artist r USING(ArtistId)
WHERE t.TrackId IN (?, ?, ?)
ORDER BY t.TrackId"""


def credit_orders(run, db):
    # ORDER BY the flag first in these four plans. A different tie breaker
    # can change both the three tracks and when the scan can stop.
    runs = []
    for clause, ids, pages, decoded in [
        ("ORDER BY missing DESC, TrackId", [63, 64, 65], 3, 65),
        ("ORDER BY missing DESC, TrackId DESC", [3499, 3497, 3496], 2, 8),
        ("ORDER BY missing DESC, Name, TrackId", [2918, 3254, 3045], 58, 3503),
        ("WHERE TrackId <= 64\nORDER BY missing DESC, TrackId", [63, 64, 1], 3, 64),
    ]:
        sql = ("SELECT TrackId, Name,\n       Composer IS NULL AS missing\nFROM Track\n"
               + clause + "\nLIMIT ?")
        answer, work = run(sql, [3], [])
        if (not answer or [row[0] for row in answer["rows"]] != ids
                or work != {"rows": 3, "pages": pages, "decoded": decoded}):
            raise ValueError(f"unexpected composer lookup for {clause}: {answer}, {work}")
        print(f"missing credits · {ids} · {work}", flush=True)
        runs.append({"sql": sql, "params": [3], **answer, "work": work})
    # Hold the album and order fixed. Only the access path changes.
    table = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='Track'").fetchone()[0]
    index = db.execute("SELECT rootpage FROM sqlite_schema WHERE name='IFK_TrackAlbumId'").fetchone()[0]
    for hint in (" NOT INDEXED", " INDEXED BY IFK_TrackAlbumId", ""):
        sql = f"""SELECT TrackId, Name,
       Composer IS NULL AS missing
FROM Track{hint}
WHERE AlbumId = 85
ORDER BY Composer COLLATE NOCASE NULLS FIRST, TrackId
LIMIT ?"""
        roots = []
        answer, work = run(sql, [3], roots)
        expected = [(table, 58, 3503)] if hint == " NOT INDEXED" else [(index, 2, 14), (table, 2, 14)]
        if not answer or [row[0] for row in answer["rows"]] != [1073, 1074, 1077] or roots != expected:
            raise ValueError(f"unexpected album order for {hint}: {answer}, {roots}")
        if hint != " NOT INDEXED" and answer["rows"] != runs[-1]["rows"]:
            raise ValueError(f"album order changed with {hint}")
        if hint:
            runs.append({"sql": sql, "params": [3], **answer, "work": work})
        print(f"album credits{hint or ' automatic'} · {roots}", flush=True)
    return runs


def credits(run, db):
    tables = ["Track", "Album", "Artist"]
    expected = [db.execute("SELECT rootpage FROM sqlite_schema WHERE name=?", [table]).fetchone()[0]
                for table in tables]
    cases = []
    for ids, counts in [([1, 6, 7], [3, 1, 1]), ([1, 6, 15], [3, 2, 1]),
                        ([1, 2, 54], [3, 3, 3]), ([0, -1, 9999], [0, 0, 0])]:
        roots = []
        answer, cost = run(CREDIT_SQL, ids, roots)
        if not answer or [r[0] for r in roots] != expected or [r[2] for r in roots] != counts:
            raise ValueError(f"unexpected per-table work for {ids}: {roots}")
        if cost["rows"] != counts[0] or answer["columns"] != ["track", "album", "artist"]:
            raise ValueError(f"unexpected credits for {ids}: {answer}")
        cases.append({"ids": ids, "work": [[pages, n] for _, pages, n in roots], "rows": answer["rows"]})
    return {"sql": CREDIT_SQL, "tables": tables, "cases": cases, "orders": credit_orders(run, db),
            "exclusions": exclusions(db)}


MULTI_TABLE = [
    ("now playing", "SELECT t.Name AS track,a.Title AS album,r.Name AS artist FROM Track t "
     "JOIN Album a USING(AlbumId) JOIN Artist r USING(ArtistId) WHERE t.TrackId=?", [1], (1, 6, 3)),
    ("most tracks", "SELECT r.Name,count(t.TrackId) AS tracks FROM Artist r "
     "LEFT JOIN Album a USING(ArtistId) LEFT JOIN Track t USING(AlbumId) "
     "GROUP BY r.ArtistId,r.Name ORDER BY tracks DESC,r.ArtistId LIMIT ?", [5], (5, 65, 4125)),
    ("artists without tracks", "SELECT count(*) FROM Artist r LEFT JOIN Album a USING(ArtistId) "
     "LEFT JOIN Track t USING(AlbumId) WHERE t.TrackId IS NULL", [], (1, 65, 4125)),
    ("playlist credits", "SELECT t.Name AS track,a.Title AS album,r.Name AS artist FROM PlaylistTrack p "
     "JOIN Track t USING(TrackId) JOIN Album a USING(AlbumId) JOIN Artist r USING(ArtistId) "
     "WHERE p.PlaylistId=? ORDER BY t.TrackId LIMIT ?", [5, 5], (5, 89, 12835)),
    ("missing track credit", "SELECT t.Name AS track,a.Title AS album,r.Name AS artist FROM Track t "
     "JOIN Album a USING(AlbumId) JOIN Artist r USING(ArtistId) WHERE t.TrackId=?", [-1], (0, 2, 0)),
]


JOIN_RESULTS = [
    ("most tracks", "SELECT a.Title,q.tracks FROM Album a JOIN (SELECT AlbumId,count(*) AS tracks FROM Track "
     "GROUP BY AlbumId ORDER BY tracks DESC,AlbumId LIMIT ?) q USING(AlbumId) "
     "ORDER BY q.tracks DESC,a.AlbumId", [3], (3, 14, 3850)),
    ("other albums", "WITH leaders AS (SELECT AlbumId,count(*) AS tracks FROM Track "
     "GROUP BY AlbumId ORDER BY tracks DESC,AlbumId LIMIT ?) SELECT count(*) FROM Album a "
     "LEFT JOIN leaders q USING(AlbumId) WHERE q.tracks IS NULL", [3], (1, 14, 3850)),
    ("first ten IDs", "WITH sizes AS (SELECT AlbumId,count(*) AS tracks FROM Track GROUP BY AlbumId), "
     "early AS (SELECT AlbumId,Title FROM Album ORDER BY AlbumId LIMIT ?) SELECT early.Title,sizes.tracks "
     "FROM early JOIN sizes USING(AlbumId) ORDER BY sizes.tracks DESC,early.AlbumId LIMIT ?", [10, 3], (3, 12, 3513)),
]


PLAY_TIME = """SELECT AlbumId, count(*) AS songs,
  sum(Milliseconds) / 60000 AS minutes,
  mod(sum(Milliseconds), 60000) AS ms
FROM Track WHERE AlbumId <= ?
GROUP BY AlbumId
HAVING {cutoff}
ORDER BY AlbumId"""

REMAINDERS = [
    ("whole minutes", PLAY_TIME.format(cutoff="minutes <= ?"), [8, 40], (4, 58, 3503)),
    ("exact time", PLAY_TIME.format(cutoff="sum(Milliseconds) <= ?"), [8, 2400000], (2, 58, 3503)),
    ("album total", "SELECT sum(Milliseconds),mod(sum(Milliseconds),?) AS ms FROM Track WHERE AlbumId=?",
     [60000, 1], (1, 4, 20)),
    ("leftover", "SELECT mod(sum(Milliseconds),count(*)) AS extra FROM Track WHERE AlbumId=?",
     [1], (1, 4, 20)),
    ("filtered counts", "SELECT mod(count(*) FILTER (WHERE TrackId>=?),count(*) FILTER (WHERE TrackId<?)) "
     "AS extra FROM Track WHERE AlbumId=?", [9, 9, 1], (1, 2, 10)),
    ("duration", "SELECT TrackId,mod(Milliseconds,?) AS tail "
     "FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?", [60000, 1, 3], (3, 4, 6)),
    ("minute boundary", "SELECT TrackId,Name,mod(Milliseconds,?) AS tail "
     "FROM Track WHERE AlbumId=? ORDER BY tail,TrackId LIMIT ?", [60000, 1, 3], (3, 4, 20)),
    ("album buckets", "SELECT TrackId,mod(TrackId,AlbumId) AS bucket "
     "FROM Track WHERE AlbumId=? ORDER BY TrackId", [3], (3, 2, 3)),
    ("index tails", "SELECT TrackId,Name,mod(Milliseconds,?) AS tail FROM Track INDEXED BY IFK_TrackAlbumId "
     "WHERE AlbumId=? AND mod(Milliseconds,?)<? ORDER BY TrackId", [60000, 1, 60000, 25000], (4, 4, 20)),
    ("scan tails", "SELECT TrackId,Name,mod(Milliseconds,?) AS tail FROM Track NOT INDEXED "
     "WHERE AlbumId=? AND mod(Milliseconds,?)<? ORDER BY TrackId", [60000, 1, 60000, 25000], (4, 58, 3503)),
    ("index filter", "SELECT count(*) FILTER (WHERE mod(TrackId,AlbumId)=?) AS hits,count(*) AS tracks "
     "FROM Track WHERE AlbumId=?", [0, 3], (1, 2, 3)),
    ("track page", "WITH recent AS (SELECT TrackId,Name,Milliseconds FROM Track ORDER BY TrackId LIMIT ?) "
     "SELECT TrackId,Name FROM recent WHERE mod(Milliseconds,?)<? LIMIT ?", [100, 60000, 25000, 3], (3, 2, 9)),
    ("album endings", "SELECT a.AlbumId,count(t.TrackId) AS near FROM Album a LEFT JOIN Track t "
     "ON t.AlbumId=a.AlbumId AND mod(t.Milliseconds,?)<? WHERE a.AlbumId<=? "
     "GROUP BY a.AlbumId ORDER BY a.AlbumId", [60000, 25000, 3], (3, 60, 3506)),
    ("duration counts", "SELECT count(*) FILTER (WHERE mod(Milliseconds,?)<?) AS hits,count(*) AS tracks "
     "FROM Track WHERE AlbumId=?", [60000, 25000, 1], (1, 4, 20)),
    ("last digit", "SELECT mod(Milliseconds,?) AS digit,count(*) AS tracks "
     "FROM Track GROUP BY digit ORDER BY digit", [10], (10, 58, 3503)),
]

COMPARISONS = [
    ("stream credits", "SELECT TrackId,Name,Composer IS NULL AS missing FROM Track "
     "ORDER BY TrackId LIMIT ?", [3], (3, 2, 3)),
    ("album gaps", "SELECT TrackId,Name FROM Track WHERE AlbumId=? ORDER BY Composer IS NULL DESC,TrackId "
     "LIMIT ?", [8, 3], (3, 4, 6)),
    ("credit states", "SELECT DISTINCT Composer IS NULL AS missing,Composer IS NOT NULL AS credited "
     "FROM Track ORDER BY 1", [], (2, 58, 3503)),
    ("prioritize gaps", "SELECT w.value AS requested,t.Name,t.TrackId IS NULL AS absent,"
     "t.Composer IS NULL AS missing FROM (SELECT key,value FROM json_each(?)) w "
     "LEFT JOIN Track t ON t.TrackId=w.value ORDER BY absent,missing DESC,w.key", ["[54,63,9999]"], (3, 4, 2)),
    ("longest title", "SELECT TrackId,Name,length(Name) AS n FROM Track ORDER BY length(Name) DESC,TrackId "
     "LIMIT ?", [1], (1, 58, 3503)),
    ("credit coverage", "SELECT Composer IS NULL AS missing,count(*) AS tracks FROM Track "
     "GROUP BY missing ORDER BY missing", [], (2, 58, 3503)),
    ("first credits", "SELECT Composer IS NULL AS missing,count(*) AS tracks "
     "FROM (SELECT Composer FROM Track ORDER BY TrackId LIMIT ?) GROUP BY (Composer IS NULL) ORDER BY missing",
     [100], (2, 3, 100)),
    ("missing credit or track", "SELECT w.value AS requested,t.Name,t.TrackId IS NULL AS absent,"
     "t.Composer IS NULL AS missing FROM (SELECT key,value FROM json_each(?)) w "
     "LEFT JOIN Track t ON t.TrackId=w.value ORDER BY w.key", ["[54,63,9999]"], (3, 4, 2)),
    ("missing sales", "SELECT il.InvoiceLineId IS NULL AS unsold,count(DISTINCT t.TrackId) AS tracks "
     "FROM Track t LEFT JOIN InvoiceLine il ON il.TrackId=t.TrackId GROUP BY unsold ORDER BY unsold",
     [], (2, 72, 2240+3503)),
    ("composer credit", "SELECT Composer=? AS credited,count(*) AS tracks FROM Track "
     "GROUP BY credited ORDER BY credited", ["AC/DC"], (3, 58, 3503)),
    ("customers in Brazil", "WITH q AS (SELECT Country=? AS local,count(*) AS customers FROM Customer "
     "GROUP BY local) SELECT * FROM q ORDER BY customers", ["Brazil"], (2, 3, 59)),
    ("track flags", "SELECT TrackId,Name=? AS is_go FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?",
     ["Go", 1, 4], (4, 4, 8)),
]


LENGTHS = [
    ("title lengths", "SELECT length(Name) AS characters,count(*) AS tracks FROM Track "
     "GROUP BY characters ORDER BY tracks DESC,characters LIMIT ?", [4], (4, 58, 3503)),
    ("two characters", "SELECT TrackId,Name FROM Track WHERE length(Name)=? ORDER BY TrackId LIMIT ?",
     [2, 5], (4, 58, 3503)),
    ("composer present", "SELECT count(*) FROM Track WHERE length(Composer)", [], (1, 58, 3503)),
]


ALIASES = [
    ("tracks per genre", "SELECT GenreId AS genre,count(1) AS tracks FROM Track WHERE genre IN (1,2,3,4) "
     "GROUP BY genre HAVING tracks>=? ORDER BY tracks DESC,genre", [100], (4, 13, 2133)),
    ("no composer credits", "SELECT AlbumId AS album,count(Composer)>0 AS credited FROM Track WHERE album>=? "
     "GROUP BY album HAVING credited=0 ORDER BY album LIMIT ?", [1, 4], (4, 58, 3503)),
]


TITLE_PATTERNS = [
    ("which titles", "SELECT TrackId,Name,glob(?,Name) AS hit FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?", ["*Rock*", 1, 4], (4, 4, 8)),
    ("find titles", "SELECT TrackId,Name FROM Track WHERE glob(?,Name)=1 ORDER BY TrackId LIMIT ?", ["*Rock*", 5], (5, 8, 436)),
    ("by composer", "SELECT Composer LIKE ? AS credit,count(*) FROM Track GROUP BY credit ORDER BY credit", ["%young%"], (3, 58, 3503)),
    ("artist initials", "SELECT glob(?,Name) AS hit,count(*) FROM Artist GROUP BY 1 ORDER BY hit", ["[A-C]*"], (2, 3, 275)),
]


PRICE_FILTERS = [
    ("small invoices", "SELECT InvoiceId,Total FROM Invoice WHERE Total BETWEEN .99 AND 1.98 ORDER BY InvoiceId LIMIT ?", [5], (5, 2, 13)),
    ("high spend", "SELECT CustomerId,sum(Total) AS sales FROM Invoice GROUP BY CustomerId "
     "HAVING sales>=45.50 ORDER BY sales DESC,CustomerId", [], (5, 10, 412)),
    ("premium lines", "SELECT count(*) FROM InvoiceLine WHERE UnitPrice > 0.99", [], (1, 14, 2240)),
    ("fractional IDs", "SELECT InvoiceId,Total FROM Invoice WHERE InvoiceId BETWEEN 100.5 AND 104.9 ORDER BY InvoiceId", [], (4, 3, 4)),
]


STORED_PATTERNS = [
    ("self-titled", "SELECT a.Name,b.Title FROM Artist a JOIN Album b ON a.ArtistId=b.ArtistId "
     "WHERE b.Title LIKE a.Name ORDER BY b.AlbumId LIMIT ?", [5], (5, 7, 622)),
    ("artist prefix", "SELECT a.Name,b.Title FROM Artist a JOIN Album b ON a.ArtistId=b.ArtistId "
     "AND b.Title GLOB concat(a.Name,'*') ORDER BY b.AlbumId LIMIT ?", [5], (5, 7, 622)),
    ("artist in title", "SELECT count(*) FROM Artist a JOIN Album b ON a.ArtistId=b.ArtistId "
     "WHERE like(concat(?,a.Name,?),b.Title)=1", ["%", "%"], (1, 7, 622)),
    ("missing match", "SELECT count(*) FROM Track WHERE glob(Composer,Name) IS NULL", [], (1, 58, 3503)),
]


# A subquery returns SQL text. A direct JSON read can restore the
# container before the outer aggregate encodes the album summaries.
ALBUM_IDS = ("WITH q AS (SELECT AlbumId,json_group_array(TrackId ORDER BY TrackId) AS ids "
             "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId) ")
ALBUM_CODES = """WITH q AS (
  SELECT AlbumId,
    json_group_array(TrackId ORDER BY TrackId) AS ids
  FROM Track WHERE AlbumId BETWEEN ? AND ?
  GROUP BY AlbumId
)
SELECT {wrap}json_group_array(
  {item}
  ORDER BY AlbumId
){end} AS albums
FROM q"""


def album_codes(item, pretty=False):
    return ALBUM_CODES.format(item=item, wrap="json_pretty(" if pretty else "", end=",'  ')" if pretty else "")


PRETTY_LISTS = [
    ("format each", album_codes("json_pretty(ids,'  ')"), [1, 3], (1, 58, 3503)),
    ("format last", album_codes("ids -> '$'", pretty=True), [1, 3], (1, 58, 3503)),
    ("format converted IDs", "SELECT json_pretty(jsonb(json_group_array(TrackId ORDER BY TrackId)),?) AS ids "
     "FROM Track WHERE AlbumId=?", ["  ", 1], (1, 2, 10)),
    ("format IDs", "SELECT json_pretty(json_group_array(TrackId ORDER BY TrackId),?) AS ids "
     "FROM Track WHERE AlbumId=?", ["  ", 1], (1, 2, 10)),
    ("format titles", "SELECT json_pretty(json_group_object(TrackId,Name ORDER BY TrackId),?) AS titles "
     "FROM Track WHERE AlbumId=?", ["  ", 1], (1, 4, 20)),
]


TITLE_TOTALS = """SELECT count(Name) AS tracks,
       sum(Name) AS summed,
       avg(Name) AS mean,
       total(Name) AS total
FROM Track
WHERE AlbumId = ?"""
TITLE_RUNNING = """SELECT TrackId, Name,
       sum(Name) OVER (
         ORDER BY TrackId
         ROWS UNBOUNDED PRECEDING
       ) AS running,
       avg(Name) OVER (
         ORDER BY TrackId ROWS ? PRECEDING
       ) AS recent
FROM Track
WHERE AlbumId = ?
ORDER BY TrackId"""
TITLE_VALUES = "SELECT TrackId,Name,sum(Name) AS value FROM Track WHERE AlbumId=? GROUP BY TrackId,Name ORDER BY TrackId"


def title_totals(run):
    # Count the lookup for each statement separately. Show the engine's
    # contribution per title instead of parsing song names in JavaScript.
    albums = {}
    for album, tracks, pages in ((100, 9, 4), (112, 8, 5), (1, 10, 4), (0, 0, 2)):
        totals, cost = run(TITLE_TOTALS, [album])
        values, detail = run(TITLE_VALUES, [album])
        if not totals or not values or cost != {"rows": 1, "pages": pages, "decoded": 2 * tracks}:
            raise ValueError(f"unexpected title totals on album {album}: {cost}")
        if detail != {**cost, "rows": tracks} or totals["rows"][0][0] != tracks:
            raise ValueError(f"unexpected title list on album {album}: {detail}")
        if sum(v for _, _, v in values["rows"]) != totals["rows"][0][3]:
            raise ValueError(f"title contributions disagree on album {album}")
        windows, frame_cost = run(TITLE_RUNNING, [2, album])
        if not windows or frame_cost != detail:
            raise ValueError(f"window visits changed on album {album}")
        tracks = values["rows"]
        if [r[:2] for r in windows["rows"]] != [r[:2] for r in tracks]:
            raise ValueError(f"window track order changed on album {album}")
        running = [row[2:] for row in windows["rows"]]
        if running and running[-1][0] != totals["rows"][0][1]:
            raise ValueError(f"final running sum disagrees on album {album}")
        albums[str(album)] = {"totals": totals["rows"][0], "tracks": tracks, "windows": running, "work": cost}
        print(f"title totals · album {album} · {totals['rows'][0]} · {cost}", flush=True)
    return {"sql": TITLE_TOTALS, "detail": TITLE_VALUES, "running": TITLE_RUNNING, "albums": albums}


RECORD_SQL = """SELECT json_group_array(
  json_object(
    'id', TrackId, 'album', AlbumId{details}
  ) ORDER BY TrackId
) AS tracks
FROM Track{hint}
WHERE AlbumId=?"""

DETAILS = ",\n    'title', Name, 'ms', Milliseconds"
RECORD_QUERIES = [
    ("IDs", RECORD_SQL.format(details="", hint=""), (1, 2, 10)),
    ("details", RECORD_SQL.format(details=DETAILS, hint=""), (1, 4, 20)),
    ("scan", RECORD_SQL.format(details=DETAILS, hint=" NOT INDEXED"), (1, 58, 3503)),
    ("ends", """SELECT json_extract(
  json_group_array(
    json_object(
      'id', TrackId, 'album', AlbumId,
      'title', Name, 'ms', Milliseconds
    ) ORDER BY TrackId
  ),
  '$[0].title', '$[9].title'
) AS titles
FROM Track
WHERE AlbumId=?""", (1, 4, 20)),
]


# Removing a track changes the index of every song after it.
PLAYLIST = """SELECT json_remove(
  json_group_array(
    Name ORDER BY TrackId
  ),
  '$[{first}]', '$[{second}]'
) AS playlist
FROM Track
WHERE AlbumId=?"""


def playlists(run, titles):
    if len(titles) != 10 or len(set(titles)) != 10:
        raise ValueError("the replay identifies each track by its unique title")
    replay = []
    for first, second in [(1, 3), (3, 1), (1, 1)]:
        sql = PLAYLIST.format(first=first, second=second)
        params = [1]
        answer, cost = run(sql, params)
        if not answer or cost != {"rows": 1, "pages": 4, "decoded": 20}:
            raise ValueError(f"unexpected work removing {first} then {second}: {cost}")
        expected = titles.copy()
        removed = [expected.pop(first), expected.pop(second)]
        if json.loads(answer["rows"][0][0]) != expected:
            raise ValueError(f"unexpected songs after removing {removed}")
        print(f"playlist · {first} then {second} · removed {removed}", flush=True)
        replay.append({"sql": sql, "params": params, **answer, "work": cost, "removed": removed})
    return replay


DISC_QUERY = """SELECT w.fullkey AS path,
       w.atom AS id, t.Name AS title
FROM (
  SELECT fullkey, atom
  FROM json_tree(?, ?)
) w
LEFT JOIN Track t ON t.TrackId = w.atom
WHERE w.atom IS NOT NULL
ORDER BY w.fullkey"""


def discs(run):
    # Both discs contain 54. Disc 2 also asks for a missing ID.
    requests = '{"disc":[[54,2],[54,9999]]}'
    results = []
    for root, expected in [("$", (4, 3, 2)), ("$.disc[0]", (2, 2, 2)), ("$.disc[1]", (2, 3, 1)),
                           ("$.disc[1][1]", (1, 2, 0)), ("$.disc[2]", (0, 0, 0))]:
        params = [requests, root]
        answer, cost = run(DISC_QUERY, params)
        if not answer or (cost["rows"], cost["pages"], cost["decoded"]) != expected:
            raise ValueError(f"unexpected track lookup for {root}: {cost}")
        print(f"disc · {root} · {cost}", flush=True)
        results.append({"root": root, "rows": answer["rows"], "work": cost})
    all_rows, first, second, missing, empty = [result["rows"] for result in results]
    if (all_rows != first + second or first[0][1:] != second[0][1:]
            or missing != [["$.disc[1][1]", 9999, None]] or missing != second[1:] or empty):
        raise ValueError("lost a path, a repeated song or a missing track")
    return {"sql": DISC_QUERY, "request": requests, "runs": results}


def check_records(run):
    replay = {}
    for name, sql, expected in RECORD_QUERIES:
        params = [1]
        answer, cost = run(sql, params)
        if not answer or (cost["rows"], cost["pages"], cost["decoded"]) != expected:
            raise ValueError(f"unexpected work for {name}: {cost}")
        replay[name] = {"sql": sql, "params": params, **answer, "work": cost}
        print(f"track records · {name} · {cost}", flush=True)
    full = replay["details"]["rows"]
    if full != replay["scan"]["rows"]:
        raise ValueError("album lookup and table scan disagree")
    ids = [{"id": t["id"], "album": t["album"]} for t in json.loads(full[0][0])]
    if ids != json.loads(replay["IDs"]["rows"][0][0]):
        raise ValueError("covered and detailed track IDs disagree")
    tracks = json.loads(full[0][0])
    ends = replay["ends"]["rows"][0][0]
    if json.loads(ends) != [tracks[0]["title"], tracks[-1]["title"]]:
        raise ValueError("first and last titles disagree with the complete album")
    print(f"track records · {len(full[0][0].encode())} bytes, two titles · {len(ends.encode())} bytes", flush=True)
    published = json.loads((ROOT / "site/elements.json").read_text())
    if discs(run) != published["discs"]:
        raise ValueError("review the nested track requests in site/elements.json")
    if replay != published["records"]:
        raise ValueError("review track records in site/elements.json")
    if playlists(run, [t["title"] for t in tracks]) != published["playlist"]:
        raise ValueError("review playlist edits in site/elements.json")


JSON_ELEMENTS = [
    ("convert request", JSON_BATCH.replace("json_each(?)", "json_each(json(jsonb(?)),?)") + " ORDER BY w.key",
     ["{ids:[0x36,2,54,9999,]}", "$.ids"], (4, 3, 2)),
    ("convert albums", ALBUM_IDS + "SELECT json_group_array(json(jsonb(ids)) ORDER BY AlbumId) AS albums "
     "FROM q", [1, 3], (1, 58, 3503)),
    ("drop two durations", "SELECT json_patch(json_group_object(TrackId,Milliseconds ORDER BY TrackId),?) AS times "
     "FROM Track WHERE AlbumId=?", ['{"1":null,"14":null}', 1], (1, 4, 20)),
    ("amend titles", "SELECT json_patch(json_group_object(TrackId,Name ORDER BY TrackId),?) AS titles "
     "FROM Track WHERE AlbumId=?", ['{"14":"Encore","6":null}', 1], (1, 4, 20)),
    ("patch albums", ALBUM_IDS + "SELECT json_patch(json_group_object(AlbumId,json(ids) ORDER BY AlbumId),?) "
     "AS ids FROM q", [1, 3, '{"2":null,"3":[4,5]}'], (1, 58, 3503)),
    ("append ID", "SELECT json_insert(json_group_array(TrackId ORDER BY TrackId),?,?) AS ids "
     "FROM Track WHERE AlbumId=?", ["$[#]", 15, 1], (1, 2, 10)),
    ("empty list", "SELECT json_set(json_group_array(TrackId ORDER BY TrackId),?,json_object(?,?)) AS tracks "
     "FROM Track WHERE AlbumId=?", ["$[0]", "id", 1, -1], (1, 2, 0)),
    ("replace title", "SELECT json_replace(json_group_array(Name ORDER BY TrackId),?,?) AS playlist "
     "FROM Track WHERE AlbumId=?", ["$[#-1]", "Encore", 1], (1, 4, 20)),
    ("replay opener", "SELECT json_set(ids,?,json_array(?,?)) AS ids FROM "
     "(SELECT json_group_array(TrackId ORDER BY TrackId) AS ids FROM Track WHERE AlbumId=?)",
     ["$[#]", 1, 6, 1], (1, 2, 10)),
    ("edit albums", ALBUM_IDS + "SELECT AlbumId,json_insert(ids,?,?) AS ids FROM q ORDER BY AlbumId",
     [1, 3, "$[#]", 15], (3, 58, 3503)),
    ("middle IDs", "SELECT json_remove(json_group_array(TrackId ORDER BY TrackId),?,?) AS ids "
     "FROM Track WHERE AlbumId=?", ["$[0]", "$[#-1]", 1], (1, 2, 10)),
    ("last title", "SELECT json_extract(json_group_array(Name ORDER BY TrackId),?) AS last "
     "FROM Track WHERE AlbumId=?", ["$[#-1]", 1], (1, 4, 20)),
    ("trim titles", "SELECT json_remove(json_group_array(Name ORDER BY TrackId),?,?) AS playlist "
     "FROM Track WHERE AlbumId=?", ["$[1]", "$[3]", 1], (1, 4, 20)),
    ("hide duration", "SELECT json_remove(json_group_object(TrackId,Milliseconds ORDER BY TrackId),?) AS times "
     "FROM Track WHERE AlbumId=?", ['$."14"', 1], (1, 4, 20)),
    ("trim albums", ALBUM_IDS + "SELECT AlbumId,json_remove(ids,?,?) AS ids FROM q ORDER BY AlbumId",
     [1, 3, "$[0]", "$[#-1]"], (3, 58, 3503)),
    ("ten IDs", "SELECT json_array_length(json_group_array(TrackId ORDER BY TrackId)) AS n "
     "FROM Track WHERE AlbumId=?", [1], (1, 2, 10)),
    ("tenth ID", "SELECT json_extract(json_group_array(TrackId ORDER BY TrackId),?) AS id "
     "FROM Track WHERE AlbumId=?", ["$[9]", 1], (1, 2, 10)),
    ("missing title", "SELECT json_type(json_group_object(TrackId,Name),?) AS kind FROM Track WHERE AlbumId=?",
     ["$.14", 0], (1, 2, 0)),
    ("song title", "SELECT json_extract(json_group_object(TrackId,Name),?) AS title FROM Track WHERE AlbumId=?",
     ["$.14", 1], (1, 4, 20)),
    ("long track list", "SELECT json(jsonb_group_array(Name ORDER BY TrackId) FILTER (WHERE Milliseconds>=?)) "
     "AS tracks FROM Track WHERE AlbumId=?", [240000, 1], (1, 4, 20)),
    ("album durations", "SELECT json(jsonb_group_object(TrackId,Milliseconds ORDER BY TrackId)) AS durations "
     "FROM Track WHERE AlbumId=?", [100], (1, 4, 18)),
    ("missing playlist", "SELECT json(jsonb_group_array(Name)),json(jsonb_group_object(TrackId,Name)) "
     "FROM Track WHERE AlbumId=?", [0], (1, 2, 0)),
    ("first two", ALBUM_IDS + "SELECT json_group_array(json_extract(ids,?,?) ORDER BY AlbumId) AS picks FROM q",
     [1, 3, "$[0]", "$[1]"], (1, 58, 3503)),
    ("nested arrays", album_codes("ids -> '$'"), [1, 3], (1, 58, 3503)),
    ("quoted arrays", album_codes("ids ->> '$'"), [1, 3], (1, 58, 3503)),
    ("openers", ALBUM_IDS + "SELECT json_group_object(AlbumId,ids ->> ? ORDER BY AlbumId) "
     "FILTER (WHERE AlbumId>=?) AS openers FROM q", [1, 3, 0, 2], (1, 58, 3503)),
    ("distinct track counts", ALBUM_IDS + "SELECT json_group_array(DISTINCT json_array_length(ids) ORDER BY AlbumId) "
     "AS sizes FROM q", [1, 20], (1, 58, 3503)),
    ("index playlist", "SELECT json_group_array(json_extract(ids,?,?)) AS picks FROM "
     "(SELECT json_group_array(TrackId ORDER BY TrackId) AS ids FROM Track WHERE AlbumId=?)",
     ["$[0]", "$[9]", 1], (1, 2, 10)),
    ("song titles", "SELECT json_group_array(json_extract(songs,?,?)) AS titles FROM "
     "(SELECT json_group_array(json_object('title',Name) ORDER BY TrackId) AS songs FROM Track WHERE AlbumId=?)",
     ["$[0].title", "$[9].title", 1], (1, 4, 20)),
]


JSON_BATCHES = [
    ("first and last", "SELECT json_extract(j,?,?,?,?) FROM "
     "(SELECT json_group_array(TrackId ORDER BY TrackId) AS j FROM Track WHERE AlbumId=?)",
     ["$[9]", "$[0]", "$[9]", "$[10]", 1], (1, 2, 10)),
    ("requested titles", "WITH q AS (SELECT json_group_object(CAST(TrackId AS TEXT),Name) AS j FROM Track "
     "WHERE AlbumId=?) SELECT json_extract(j,?,?,?) FROM q", [1, "$.14", "$.2", "$.1"], (1, 4, 20)),
    ("title and record", "SELECT json_extract(j,?,?) FROM (SELECT json_group_array(json_object('title',Name) "
     "ORDER BY TrackId) AS j FROM Track WHERE AlbumId=?)", ["$[4].title", "$[4]", 1], (1, 4, 20)),
    ("empty request", "SELECT json_extract(j,?,?) FROM "
     "(SELECT json_group_array(TrackId ORDER BY TrackId) AS j FROM Track WHERE AlbumId=?)",
     ["$[0]", "$[1]", 0], (1, 2, 0)),
]


JSON_ARROWS = [
    ("album opener", "SELECT j -> 0 -> 'title',j -> 0 ->> 'title' FROM "
     "(SELECT json_group_array(json_object('title',Name) ORDER BY TrackId) AS j FROM Track WHERE AlbumId=?)",
     [1], (1, 4, 20)),
    ("by ID", "SELECT j ->> ?,j ->> ? FROM "
     "(SELECT json_group_object(CAST(TrackId AS TEXT),Name) AS j FROM Track WHERE AlbumId=?)",
     ["$.1", "$.14", 1], (1, 4, 20)),
    ("last and missing", "WITH q AS (SELECT json_group_array(TrackId ORDER BY TrackId) AS j FROM Track "
     "WHERE AlbumId=?) SELECT j ->> ?,j ->> ? FROM q", [1, 9, 10], (1, 2, 10)),
]


JSON_FIELDS = [
    ("title by key", "SELECT json_extract(j,?),json_extract(j,?) FROM "
     "(SELECT json_group_object(CAST(TrackId AS TEXT),Name) AS j FROM Track WHERE AlbumId=?)",
     ["$.1", "$.2", 1], (1, 4, 20)),
    ("track list", "SELECT json_extract(j,?),json_extract(j,?) FROM "
     "(SELECT json_group_array(TrackId ORDER BY TrackId) AS j FROM Track WHERE AlbumId=?)",
     ["$[0]", "$[9]", 1], (1, 2, 10)),
    ("title list", "WITH q AS (SELECT json_group_array(Name ORDER BY TrackId) AS j FROM Track WHERE AlbumId=?) "
     "SELECT json_extract(j,?),json_extract(j,?) FROM q", [1, "$[0]", "$[9]"], (1, 4, 20)),
    ("nested title", "SELECT json_extract(j,?) FROM "
     "(SELECT json_group_array(json_object('title',Name) ORDER BY TrackId) AS j FROM Track WHERE AlbumId=?)",
     ["$[4].title", 1], (1, 4, 20)),
]


CLOCKS = [
    ("midnight", "SELECT time(InvoiceDate) AS stamp,count(*) AS invoices FROM Invoice "
     "GROUP BY time(InvoiceDate) ORDER BY stamp", [], (1, 10, 412)),
    ("time zone", "SELECT InvoiceId,time(InvoiceDate) AS stamp FROM Invoice "
     "WHERE time(InvoiceDate)=time(?) ORDER BY InvoiceId LIMIT ?", ["02:00+02:00", 3], (3, 2, 3)),
    ("invoice joins", "SELECT count(*) FROM Employee a FULL JOIN Invoice b ON a.EmployeeId=b.InvoiceId "
     "RIGHT JOIN Customer c ON b.CustomerId=c.CustomerId WHERE time(?)", ["07:00"], (1, 14, 479)),
]


OUTER_JOINS = [
    ("artists without albums", "SELECT a.ArtistId,a.Name FROM Album b RIGHT JOIN Artist a "
     "ON a.ArtistId=b.ArtistId WHERE b.AlbumId IS NULL ORDER BY a.ArtistId LIMIT ?", [100], (71, 7, 622)),
    ("all albums", "SELECT count(*),count(a.ArtistId),count(b.AlbumId) FROM Artist a FULL OUTER JOIN Album b "
     "ON a.ArtistId=b.ArtistId", [], (1, 7, 622)),
    ("first hundred", "SELECT count(*),count(a.ArtistId),count(b.AlbumId) FROM Artist a FULL JOIN Album b "
     "ON a.ArtistId=b.ArtistId AND b.AlbumId<=?", [100], (1, 7, 622)),
    ("unmatched albums", "SELECT a.ArtistId,b.AlbumId FROM Artist a FULL JOIN Album b "
     "ON a.ArtistId=b.ArtistId AND b.AlbumId<=? WHERE a.ArtistId IS NULL ORDER BY b.AlbumId LIMIT ?",
     [100, 3], (3, 7, 622)),
]


GROUP_LABELS = [
    ("customers by country", "SELECT Country || ? || count(*) AS label FROM Customer "
     "GROUP BY Country ORDER BY count(*) DESC,Country LIMIT ?", [" · ", 3], (3, 3, 59)),
    ("country initials", "SELECT Country || ' / ' || count(*) AS label FROM Customer GROUP BY Country "
     "HAVING label GLOB ? ORDER BY label", ["B*"], (2, 3, 59)),
    ("prices", "SELECT UnitPrice || ? || count(*) AS sales FROM InvoiceLine "
     "GROUP BY UnitPrice ORDER BY UnitPrice", [" × "], (2, 14, 2240)),
    ("albums", "SELECT a.Title || ' / ' || count(*) AS label FROM Album a JOIN Track t ON a.AlbumId=t.AlbumId "
     "GROUP BY a.Title ORDER BY count(*) DESC,a.Title LIMIT ?", [3], (3, 62, 3850)),
    ("customer list", "SELECT Country FROM Customer GROUP BY Country "
     "HAVING (group_concat(FirstName,',') || Country) LIKE ? ORDER BY Country", ["Lu%"], (3, 3, 59)),
    ("first names", "SELECT Country FROM Customer GROUP BY Country "
     "ORDER BY (min(FirstName) || ' / ' || Country),Country LIMIT ?", [3], (3, 3, 59)),
    ("long tracks", "SELECT AlbumId || ' / ' || count(*) FILTER (WHERE Milliseconds>=?) AS label "
     "FROM Track WHERE AlbumId=? GROUP BY AlbumId HAVING label LIKE ?", [240000, 1, "1%"], (1, 4, 20)),
]


LABELS = [
    ("track labels", "SELECT printf(?,TrackId) AS label,Name FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?",
     ["Track %04d", 1, 3], (3, 4, 6)),
    ("track counts", "SELECT AlbumId,format('%02d tracks',count(*)) AS label FROM Track "
     "GROUP BY AlbumId ORDER BY count(*) DESC,AlbumId LIMIT ?", [3], (3, 10, 3503)),
    ("mean duration", "SELECT format('%d ms',avg(Milliseconds)) AS label FROM Track WHERE AlbumId=?",
     [100], (1, 4, 18)),
    ("artist codes", "SELECT format('A-%04X',ArtistId) AS code,Name FROM Artist "
     "WHERE ArtistId BETWEEN ? AND ? ORDER BY ArtistId", [254, 257], (4, 2, 4)),
]


WINNERS = [
    ("album maxima", "SELECT AlbumId,TrackId,Name,max(Milliseconds) AS ms FROM Track "
     "GROUP BY AlbumId ORDER BY AlbumId", [], (347, 58, 3503)),
    ("ranked maxima", "SELECT AlbumId,TrackId,Name,Milliseconds AS ms FROM "
     "(SELECT AlbumId,TrackId,Name,Milliseconds,row_number() OVER "
     "(PARTITION BY AlbumId ORDER BY Milliseconds DESC,TrackId) AS n FROM Track) "
     "WHERE n=? ORDER BY AlbumId", [1], (347, 58, 3503)),
    ("album minima", "SELECT AlbumId,TrackId,Name,min(Milliseconds) AS ms FROM Track "
     "WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId ORDER BY AlbumId", [100, 102], (3, 58, 3503)),
    ("album 100", "SELECT TrackId,Name,max(Milliseconds) AS ms FROM Track WHERE AlbumId=?", [100], (1, 4, 18)),
    ("missing album", "SELECT TrackId,Name,max(Milliseconds) AS ms FROM Track WHERE AlbumId=?", [0], (1, 2, 0)),
    ("under five minutes", "SELECT TrackId,Name,max(Milliseconds) FILTER (WHERE Milliseconds<?) AS ms "
     "FROM Track WHERE AlbumId=?", [300000, 100], (1, 4, 18)),
]


LEADERS = [
    ("longest per album", "SELECT AlbumId, TrackId, Name, Milliseconds, n FROM "
     "(SELECT AlbumId, TrackId, Name, Milliseconds, row_number() OVER "
     "(PARTITION BY AlbumId ORDER BY Milliseconds DESC, TrackId) AS n FROM Track) "
     "WHERE n <= ? ORDER BY AlbumId, n LIMIT ?", [2, 6], (6, 58, 3503)),
    ("album page", "SELECT TrackId, Name, row_number() OVER "
     "(PARTITION BY AlbumId ORDER BY Milliseconds DESC, TrackId) AS n "
     "FROM Track WHERE AlbumId = ? ORDER BY TrackId LIMIT ? OFFSET ?", [1, 5, 2], (5, 4, 20)),
    ("catalogue position", "SELECT TrackId, Name, row_number() OVER (ORDER BY Milliseconds DESC, TrackId) AS n "
     "FROM Track ORDER BY TrackId LIMIT ?", [3], (3, 58, 3503)),
    ("top track count", "SELECT count(*) AS albums FROM (SELECT row_number() OVER "
     "(PARTITION BY AlbumId ORDER BY Milliseconds DESC, TrackId) AS n FROM Track) WHERE n = ?",
     [1], (1, 58, 3503)),
]

RUNNING = [
    ("album duration", "SELECT TrackId, Milliseconds, sum(Milliseconds) OVER "
     "(PARTITION BY AlbumId ORDER BY TrackId) AS elapsed FROM Track WHERE AlbumId = ? "
     "ORDER BY TrackId DESC LIMIT ?", [1, 3], (3, 4, 20)),
    ("long tracks", "SELECT AlbumId, TrackId, longest FROM (SELECT AlbumId, TrackId, "
     "max(Milliseconds) OVER (PARTITION BY AlbumId) AS longest FROM Track) "
     "WHERE longest > ? ORDER BY AlbumId, TrackId LIMIT ?", [900000, 4], (4, 58, 3503)),
    ("album peers", "SELECT AlbumId, TrackId, count(*) OVER (ORDER BY AlbumId) AS tracks "
     "FROM Track WHERE AlbumId <= ? ORDER BY AlbumId, TrackId LIMIT ?", [4, 16], (16, 58, 3503)),
    ("smallest file", "SELECT TrackId, min(Bytes) OVER () AS smallest FROM Track "
     "WHERE AlbumId = ? ORDER BY TrackId LIMIT ?", [1, 2], (2, 4, 20)),
]

SHARED = [
    ("track timeline", "SELECT TrackId, row_number() OVER (PARTITION BY AlbumId ORDER BY TrackId) AS pos, "
     "sum(Milliseconds) OVER (PARTITION BY AlbumId ORDER BY TrackId) AS elapsed "
     "FROM Track WHERE AlbumId=? ORDER BY pos DESC LIMIT ?", [1, 3], (3, 4, 20)),
    ("ties", """SELECT Name, Milliseconds,
  rank() OVER (ORDER BY Milliseconds DESC) AS place,
  dense_rank() OVER (ORDER BY Milliseconds DESC) AS dense,
  count(*) OVER (ORDER BY Milliseconds DESC) AS tracks
FROM Track WHERE AlbumId = ?
ORDER BY place, TrackId
LIMIT 5 OFFSET 3""", [24], (5, 5, 46)),
    ("songwriters", "SELECT AlbumId, TrackId, min(Milliseconds) OVER (PARTITION BY AlbumId,Composer) AS shortest, "
     "max(Milliseconds) OVER (PARTITION BY AlbumId,Composer) AS longest FROM Track "
     "WHERE AlbumId<=? ORDER BY longest DESC, TrackId LIMIT ?", [25, 6], (6, 58, 3503)),
    ("rank filter", "SELECT Name, place, songs FROM (SELECT TrackId, Name, "
     "rank() OVER (PARTITION BY GenreId ORDER BY Milliseconds DESC) AS place, "
     "count(*) OVER (PARTITION BY GenreId ORDER BY Milliseconds DESC) AS songs FROM Track) "
     "WHERE place<=? ORDER BY place,TrackId LIMIT ?", [2, 6], (6, 58, 3503)),
]

NAMED = [
    ("named timeline", "SELECT TrackId, row_number() OVER play AS pos, sum(Milliseconds) OVER play AS elapsed "
     "FROM Track WHERE AlbumId=? WINDOW play AS (PARTITION BY AlbumId ORDER BY TrackId) "
     "ORDER BY pos DESC LIMIT ?", [1, 3], (3, 4, 20)),
    ("named ties", """SELECT Name, Milliseconds,
  rank() OVER w AS place,
  dense_rank() OVER w AS dense,
  count(*) OVER w AS tracks
FROM Track WHERE AlbumId = ?
WINDOW w AS (ORDER BY Milliseconds DESC)
ORDER BY place, TrackId
LIMIT 5 OFFSET 3""", [24], (5, 5, 46)),
    ("named credits", 'WITH q AS (SELECT TrackId, Name, max(Milliseconds) OVER "by writer" AS longest, '
     'min(Milliseconds) OVER "by writer" AS shortest FROM Track '
     'WINDOW "by writer" AS (PARTITION BY AlbumId,Composer)) '
     'SELECT Name, shortest, longest FROM q WHERE shortest<? ORDER BY TrackId LIMIT ?', [180000, 4], (4, 58, 3503)),
]

RESULT_WINDOWS = [
    ("first hundred", "WITH clip(id,title,ms) AS (SELECT TrackId,Name,Milliseconds FROM Track "
     "ORDER BY TrackId LIMIT ?) SELECT id,title,ms,row_number() OVER w AS place,"
     "sum(ms) OVER w AS elapsed FROM clip WHERE ms>=? WINDOW w AS (ORDER BY ms DESC,id) "
     "ORDER BY place LIMIT ?", [100, 300000, 4], (4, 3, 100)),
    ("largest albums", "WITH sizes(album,songs) AS (SELECT AlbumId,count(*) FROM Track GROUP BY AlbumId) "
     "SELECT album,songs,rank() OVER w AS place,dense_rank() OVER w AS tier FROM sizes "
     "WINDOW w AS (ORDER BY songs DESC) ORDER BY place,album LIMIT ?", [6], (6, 10, 3503)),
    ("album shortlist", "WITH tracks(id,title,ms) AS (SELECT TrackId,Name,Milliseconds FROM Track WHERE AlbumId=?), "
     "chosen(title,place) AS (SELECT title,row_number() OVER (ORDER BY ms DESC,id) FROM tracks) "
     "SELECT title,place FROM chosen WHERE place<=? ORDER BY place", [1,3], (3, 4, 20)),
    ("requested tracks", "WITH wanted(id,seq) AS (VALUES (?,1),(?,2),(?,3),(?,4)) "
     "SELECT seq,wanted.id,Track.Name FROM wanted LEFT JOIN Track ON Track.TrackId=wanted.id ORDER BY seq",
     [1,14,1,99999], (4, 3, 2)),
]

ORDER_WINDOWS = [
    ("by album duration", "SELECT TrackId,Name FROM Track "
     "ORDER BY sum(Milliseconds) OVER (PARTITION BY AlbumId) DESC,TrackId LIMIT ?", [4], (4, 58, 3503)),
    ("longest albums", "SELECT DISTINCT AlbumId,sum(Milliseconds) OVER (PARTITION BY AlbumId) AS ms "
     "FROM Track ORDER BY ms DESC,AlbumId LIMIT ?", [4], (4, 58, 3503)),
    ("shortest first", "WITH clips(id,title,ms) AS (SELECT TrackId,Name,Milliseconds FROM Track WHERE AlbumId=?) "
     "SELECT title FROM clips ORDER BY rank() OVER (ORDER BY ms),id LIMIT ? OFFSET ?", [24,3,1], (3, 5, 46)),
    ("album lengths", "SELECT DISTINCT Milliseconds,rank() OVER w AS place,dense_rank() OVER w AS tier "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY Milliseconds DESC) ORDER BY place LIMIT ? OFFSET ?",
     [24,3,4], (3, 5, 46)),
]

FRAME_WINDOWS = [
    ("tie frames", """SELECT Name, Milliseconds,
  rank() OVER w AS place,
  dense_rank() OVER w AS dense,
  count(*) OVER w AS tracks,
  count(*) OVER r AS seen
FROM Track WHERE AlbumId = ?
WINDOW
  w AS (ORDER BY Milliseconds DESC),
  r AS (ORDER BY Milliseconds DESC
        ROWS UNBOUNDED PRECEDING)
ORDER BY place, TrackId
LIMIT 5 OFFSET 3""", [24], (5, 5, 46)),
    ("play time", "SELECT TrackId,sum(Milliseconds) OVER w AS elapsed,"
     "sum(Milliseconds) OVER (ORDER BY TrackId ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS total "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS UNBOUNDED PRECEDING) ORDER BY TrackId LIMIT ?",
     [24, 4], (4, 5, 46)),
    ("all durations", "SELECT AlbumId,TrackId,count(*) OVER (PARTITION BY AlbumId ORDER BY Milliseconds "
     "GROUPS UNBOUNDED PRECEDING) AS shorter,avg(Milliseconds) OVER (PARTITION BY AlbumId ORDER BY Milliseconds "
     "RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS mean FROM Track "
     "ORDER BY mean DESC,AlbumId,TrackId LIMIT ?", [4], (4, 58, 3503)),
]

DISTRIBUTIONS = [
    ("duration peers", "SELECT Name,Milliseconds,rank() OVER w AS place,percent_rank() OVER w AS position,"
     "cume_dist() OVER w AS fraction FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY Milliseconds DESC) "
     "ORDER BY place,TrackId LIMIT ? OFFSET ?", [24, 3, 4], (3, 5, 46)),
    ("album quartiles", "WITH q(bucket) AS (SELECT ntile(4) OVER (ORDER BY Milliseconds DESC,TrackId) "
     "FROM Track WHERE AlbumId=?) SELECT bucket,count(*) AS tracks FROM q GROUP BY bucket ORDER BY bucket",
     [24], (4, 5, 46)),
    ("shortest tenth", "WITH q(album,id,duration,part) AS (SELECT AlbumId,TrackId,Milliseconds,"
     "cume_dist() OVER (PARTITION BY AlbumId ORDER BY Milliseconds) FROM Track) "
     "SELECT album,id,duration FROM q WHERE part<=0.1 ORDER BY album,id LIMIT ?", [5], (5, 58, 3503)),
    ("top durations", "SELECT AlbumId,Name,Milliseconds FROM Track "
     "ORDER BY percent_rank() OVER (PARTITION BY AlbumId ORDER BY Milliseconds) DESC,Milliseconds DESC,TrackId "
     "LIMIT ?", [4], (4, 58, 3503)),
]

MULTIPLE_WINDOWS = [
    ("album vs catalogue", "SELECT Name,Milliseconds,rank() OVER album AS local_rank,"
     "rank() OVER catalogue AS overall_rank FROM Track "
     "WINDOW album AS (PARTITION BY AlbumId ORDER BY Milliseconds DESC),catalogue AS (ORDER BY Milliseconds DESC) "
     "ORDER BY overall_rank,TrackId LIMIT ?", [5], (5, 58, 3503)),
    ("tied ranks", "WITH q(id,title,album,ms,place,overall) AS (SELECT TrackId,Name,AlbumId,Milliseconds,"
     "rank() OVER (PARTITION BY AlbumId ORDER BY Milliseconds DESC),rank() OVER (ORDER BY Milliseconds DESC) "
     "FROM Track) SELECT title,ms,place,overall FROM q WHERE album=? ORDER BY place,id LIMIT ? OFFSET ?",
     [24, 3, 4], (3, 58, 3503)),
    ("album order", "SELECT TrackId,Name,row_number() OVER play AS pos,rank() OVER duration AS place,"
     "sum(Milliseconds) OVER play AS elapsed FROM Track WHERE AlbumId=? "
     "WINDOW play AS (ORDER BY TrackId),duration AS (ORDER BY Milliseconds DESC) "
     "ORDER BY place,TrackId LIMIT ?", [24, 5], (5, 5, 46)),
    ("album by genre", "SELECT TrackId,Name,rank() OVER (PARTITION BY AlbumId ORDER BY Milliseconds DESC) AS place "
     "FROM Track ORDER BY sum(Milliseconds) OVER (PARTITION BY GenreId) DESC,place,TrackId LIMIT ?",
     [5], (5, 58, 3503)),
]

ALBUM_COUNTS = """SELECT AlbumId, count(*) AS songs,
  lag(AlbumId) OVER w AS previous,
  lag(count(*)) OVER w AS previous_songs
FROM Track WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId HAVING count(*) >= ?
WINDOW w AS (ORDER BY AlbumId)
ORDER BY AlbumId"""

ALBUM_FILTER = """SELECT AlbumId,
  count(*)
    FILTER (WHERE Milliseconds >= ?) AS long_songs,
  lag(AlbumId) OVER w AS previous,
  lag(count(*)) OVER w AS previous_songs
FROM Track WHERE AlbumId BETWEEN ? AND ?
GROUP BY AlbumId HAVING long_songs >= ?
WINDOW w AS (ORDER BY AlbumId)
ORDER BY AlbumId"""

ALBUM_WHERE = """SELECT AlbumId, count(*) AS long_songs,
  lag(AlbumId) OVER w AS previous,
  lag(count(*)) OVER w AS previous_songs
FROM Track WHERE Milliseconds >= ?
  AND AlbumId BETWEEN ? AND ?
GROUP BY AlbumId HAVING long_songs >= ?
WINDOW w AS (ORDER BY AlbumId)
ORDER BY AlbumId"""

ALBUM_SUMMARY = """SELECT max(Milliseconds) AS longest,
  count(*) AS tracks, count(*) OVER () AS summaries
FROM Track WHERE AlbumId=?"""

GROUP_WINDOWS = [
    ("short songs", "SELECT AlbumId,count(*)-count(*) FILTER (WHERE Milliseconds>=?) AS short_songs,"
     "lag(count(*)) OVER w AS previous_songs FROM Track WHERE AlbumId BETWEEN ? AND ? "
     "GROUP BY AlbumId WINDOW w AS (ORDER BY AlbumId) ORDER BY AlbumId", [240000, 1, 8], (8, 58, 3503)),
    ("song lengths", "SELECT count(*) FILTER (WHERE Milliseconds<?)-count(*) FILTER (WHERE Milliseconds>=?) AS balance,"
     "sum(Milliseconds),count(*) OVER () FROM Track WHERE AlbumId=?", [240000, 240000, 1], (1, 4, 20)),
    ("page totals", "WITH q AS (SELECT Milliseconds FROM Track ORDER BY TrackId LIMIT ? OFFSET ?) "
     "SELECT count(*)-count(*) FILTER (WHERE Milliseconds>=?),total(Milliseconds),count(*) OVER () FROM q",
     [100, 3, 240000], (1, 3, 103)),
    ("minutes remaining", "SELECT ?-sum(Milliseconds) FILTER (WHERE Milliseconds<?) AS room FROM Track WHERE AlbumId=?",
     [2400000, 240000, 1], (1, 4, 20)),
    ("no tracks", "SELECT count(*),sum(Milliseconds) FILTER (WHERE Milliseconds<?),avg(Milliseconds),"
     "total(Milliseconds),count(*) OVER () FROM Track WHERE AlbumId=?", [240000, 999], (1, 2, 0)),
    ("album summary", ALBUM_SUMMARY, [1], (1, 4, 20)),
    ("missing album", ALBUM_SUMMARY, [999], (1, 2, 0)),
    ("enough tracks", "SELECT row_number() OVER () AS place,count(*) AS tracks "
     "FROM Track WHERE AlbumId=? HAVING tracks>=?", [1, 10], (1, 2, 10)),
    ("too few tracks", "SELECT row_number() OVER () AS place,count(*) AS tracks "
     "FROM Track WHERE AlbumId=? HAVING tracks>=?", [1, 11], (0, 2, 10)),
    ("nested summary", "SELECT count(sum(Milliseconds)) OVER () AS durations,first_value(count(*)) OVER () AS tracks "
     "FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
    ("page summary", "SELECT max(length_ms),count(*) OVER () AS summaries FROM "
     "(SELECT Milliseconds AS length_ms FROM Track ORDER BY TrackId LIMIT ?) q", [5], (1, 2, 5)),
    ("filtered songs", ALBUM_FILTER, [240000, 1, 8, 3], (6, 58, 3503)),
    ("long songs only", ALBUM_WHERE, [240000, 1, 8, 3], (6, 58, 3503)),
    ("filtered CTE", "WITH q AS (SELECT AlbumId,count(*) AS songs,count(*) FILTER (WHERE Milliseconds>=?) AS long_songs "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId HAVING long_songs>=?) "
     "SELECT AlbumId,long_songs,lag(AlbumId) OVER w AS previous,lag(songs) OVER w AS previous_songs "
     "FROM q WINDOW w AS (ORDER BY AlbumId) ORDER BY AlbumId", [240000, 1, 8, 3], (6, 58, 3503)),
    ("minutes by album", "SELECT AlbumId,rank() OVER (ORDER BY sum(Milliseconds) DESC,AlbumId) AS place,"
     "sum(Milliseconds)/? AS minutes,lag(sum(Milliseconds)) OVER (ORDER BY AlbumId) AS prior_ms "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId HAVING minutes>=? ORDER BY place",
     [60000, 1, 8, 25], (6, 58, 3503)),
    ("longest songs", "SELECT count(*) OVER (),count(*) FILTER (WHERE Milliseconds>=?) AS long_songs,"
     "max(Milliseconds)/?,sum(count(*)) OVER () FROM Track WHERE AlbumId=?", [240000, 60000, 1], (1, 4, 20)),
    ("all albums", ALBUM_COUNTS, [1, 8, 1], (8, 2, 76)),
    ("long albums", ALBUM_COUNTS, [1, 8, 10], (5, 2, 76)),
    ("album lag scan", ALBUM_COUNTS.replace("FROM Track", "FROM Track NOT INDEXED"), [1, 8, 10], (5, 58, 3503)),
    ("album lag index", ALBUM_COUNTS.replace("FROM Track", "FROM Track INDEXED BY IFK_TrackAlbumId"),
     [1, 8, 10], (5, 2, 76)),
    ("album CTE", "WITH q AS (SELECT AlbumId,count(*) AS songs FROM Track WHERE AlbumId BETWEEN ? AND ? "
     "GROUP BY AlbumId HAVING count(*)>=?) SELECT AlbumId,songs,lag(AlbumId) OVER w AS previous,"
     "lag(songs) OVER w AS previous_songs FROM q WINDOW w AS (ORDER BY AlbumId) ORDER BY AlbumId",
     [1, 8, 10], (5, 2, 76)),
    ("rank albums", "SELECT AlbumId,count(*) AS songs,rank() OVER (ORDER BY count(*) DESC) AS place "
     "FROM Track GROUP BY AlbumId ORDER BY place,AlbumId LIMIT ?", [5], (5, 10, 3503)),
    ("running tracks", "SELECT AlbumId,count(*) AS songs,sum(count(*)) OVER (ORDER BY AlbumId) AS n "
     "FROM Track GROUP BY AlbumId ORDER BY AlbumId DESC LIMIT ?", [3], (3, 10, 3503)),
]

JOIN_FILTERS = [
    ("aggregate", "SELECT a.AlbumId,count(*) AS joined_rows,"
     "count(t.TrackId) FILTER (WHERE t.Milliseconds>=?) AS songs "
     "FROM Album a LEFT JOIN Track t ON t.AlbumId=a.AlbumId WHERE a.AlbumId<=? "
     "GROUP BY a.AlbumId ORDER BY a.AlbumId", [360000, 8], (8, 60, 3511)),
    ("join", "SELECT a.AlbumId,count(*) AS joined_rows,count(t.TrackId) AS songs "
     "FROM Album a LEFT JOIN Track t ON t.AlbumId=a.AlbumId AND t.Milliseconds>=? "
     "WHERE a.AlbumId<=? GROUP BY a.AlbumId ORDER BY a.AlbumId", [360000, 8], (8, 60, 3511)),
    ("source", "SELECT a.AlbumId,count(*) AS joined_rows,count(t.TrackId) AS songs "
     "FROM Album a LEFT JOIN Track t ON t.AlbumId=a.AlbumId WHERE t.Milliseconds>=? AND a.AlbumId<=? "
     "GROUP BY a.AlbumId ORDER BY a.AlbumId", [360000, 8], (6, 60, 3511)),
]

AGGREGATE_FILTERS = [
    ("index only", "SELECT count(*) FILTER (WHERE TrackId>=?) AS remaining FROM Track WHERE AlbumId=?",
     [10, 1], (1, 2, 10)),
    ("two cutoffs", "SELECT AlbumId,count(*) FILTER (WHERE Milliseconds>=?) AS songs,"
     "sum(Milliseconds) FILTER (WHERE Milliseconds<?) AS short_ms FROM Track "
     "WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId ORDER BY AlbumId", [240000, 180000, 1, 8], (8, 58, 3503)),
    ("long songs", "SELECT count(*) FILTER (WHERE Milliseconds>=?) AS songs,"
     "sum(Milliseconds) FILTER (WHERE Milliseconds>=?) AS long_ms FROM Track WHERE AlbumId=?",
     [240000, 240000, 1], (1, 4, 20)),
    ("empty selection", "SELECT AlbumId,count(*) FILTER (WHERE Milliseconds>?) AS songs,"
     "sum(Milliseconds) FILTER (WHERE Milliseconds>?) AS long_ms FROM Track WHERE AlbumId=? GROUP BY AlbumId",
     [3600000, 3600000, 1], (1, 4, 20)),
    ("credited artists", "SELECT count(DISTINCT Composer) FILTER (WHERE Milliseconds>=?) AS composers "
     "FROM Track WHERE AlbumId=?", [240000, 1], (1, 4, 20)),
]

FRAME_OFFSETS = [
    ("trailing three", "SELECT TrackId,sum(Milliseconds) OVER (ORDER BY TrackId ROWS (? - 1) PRECEDING) AS ms "
     "FROM Track WHERE AlbumId=? ORDER BY TrackId", [3, 1], (10, 4, 20)),
    ("center five", "SELECT TrackId,first_value(TrackId) OVER w,last_value(TrackId) OVER w FROM Track "
     "WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS BETWEEN (?/2) PRECEDING AND (?/2) FOLLOWING) "
     "ORDER BY TrackId", [1, 5, 5], (10, 4, 20)),
    ("look ahead", "SELECT TrackId,count(*) OVER (ORDER BY TrackId ROWS BETWEEN 1 FOLLOWING AND ? FOLLOWING) "
     "FROM Track WHERE AlbumId=? ORDER BY TrackId DESC LIMIT ?", ["2", 1, 4], (4, 4, 20)),
    ("previous albums", "SELECT AlbumId,sum(count(*)) OVER (ORDER BY AlbumId ROWS (?+1) PRECEDING) "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId ORDER BY AlbumId", [1, 1, 8], (8, 2, 76)),
]

WINDOW_MATH = [
    ("behind longest", "SELECT TrackId,Milliseconds,"
     "(max(Milliseconds) OVER (PARTITION BY AlbumId) - Milliseconds) AS gap_ms "
     "FROM Track WHERE AlbumId=? ORDER BY gap_ms,TrackId", [1], (10, 4, 20)),
    ("changes", "SELECT TrackId, Name, Milliseconds,\n  Milliseconds - lag(Milliseconds)\n  OVER play AS change_ms\n"
     "FROM Track WHERE AlbumId = ?\nWINDOW play AS (ORDER BY TrackId)\nORDER BY TrackId", [1], (10, 4, 20)),
    ("distance from target", "SELECT TrackId,?-sum(Milliseconds) OVER w AS remaining_ms FROM Track "
     "WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS ? PRECEDING) ORDER BY TrackId",
     [720000, 1, 2], (10, 4, 20)),
    ("percentile", "SELECT TrackId,?*percent_rank() OVER (ORDER BY Milliseconds) AS pct "
     "FROM Track WHERE AlbumId=? ORDER BY pct DESC,TrackId LIMIT ?", [100, 1, 3], (3, 4, 20)),
    ("long song target", "SELECT TrackId,sum(Milliseconds>=?) OVER w - ? AS balance FROM Track "
     "WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId) ORDER BY TrackId", [240000, 3, 1], (10, 4, 20)),
    ("invoice change", "SELECT InvoiceId,Total-lag(Total) OVER w AS change FROM Invoice "
     "WHERE CustomerId=? WINDOW w AS (ORDER BY InvoiceId) ORDER BY InvoiceId", [2], (7, 7, 14)),
    ("album target", "SELECT AlbumId,?-sum(count(*)) OVER (ORDER BY AlbumId) AS remaining FROM Track "
     "WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId HAVING count(*)>=? ORDER BY AlbumId", [50, 1, 8, 10],
     (5, 2, 76)),
    ("duration drop", "WITH q AS (SELECT TrackId,Milliseconds FROM Track ORDER BY TrackId LIMIT ?) "
     "SELECT TrackId FROM q ORDER BY Milliseconds-lag(Milliseconds) OVER (ORDER BY TrackId) "
     "NULLS LAST,TrackId LIMIT ?",
     [100, 5], (5, 3, 100)),
]

FILTERS = [
    ("sum", "SELECT TrackId, Milliseconds,\n  sum(Milliseconds >= ?) OVER w AS long_tracks\n"
     "FROM Track WHERE AlbumId = ?\nWINDOW w AS (ORDER BY TrackId\n  ROWS 2 PRECEDING)\nORDER BY TrackId",
     [240000, 1], (10, 4, 20)),
    ("count", "SELECT TrackId, Milliseconds,\n  count(Milliseconds >= ?) OVER w AS known_lengths\n"
     "FROM Track WHERE AlbumId = ?\nWINDOW w AS (ORDER BY TrackId\n  ROWS 2 PRECEDING)\nORDER BY TrackId",
     [240000, 1], (10, 4, 20)),
    ("four to five minutes", "SELECT TrackId,sum(Milliseconds BETWEEN ? AND ?) OVER w AS songs,"
     "avg(Milliseconds BETWEEN ? AND ?) OVER w AS fraction FROM Track WHERE AlbumId=? "
     "WINDOW w AS (ORDER BY TrackId ROWS ? PRECEDING) ORDER BY TrackId",
     [240000, 300000, 240000, 300000, 1, 2], (10, 4, 20)),
    ("credits", "SELECT TrackId,sum(Composer LIKE ?) OVER w,count(Composer LIKE ?) OVER w,"
     "sum(Composer IS NULL) OVER w FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId "
     "ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY TrackId", ["%Young%", "%Young%", 1, 1, 1], (10, 4, 20)),
    ("album subset", "SELECT AlbumId,sum(AlbumId BETWEEN ? AND ?) OVER (ORDER BY AlbumId) AS running,"
     "count(*) AS songs FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId HAVING songs>=? "
     "ORDER BY AlbumId", [3, 6, 1, 8, 10], (5, 2, 76)),
    ("preview", "WITH q AS (SELECT TrackId,Milliseconds FROM Track ORDER BY TrackId LIMIT ?) "
     "SELECT TrackId,sum(Milliseconds BETWEEN ? AND ?) FILTER (WHERE TrackId>=?) OVER (ORDER BY TrackId "
     "ROWS ? PRECEDING) FROM q ORDER BY TrackId DESC LIMIT ?", [100, 180000, 240000, 3, 3, 5], (5, 3, 100)),
    ("filter", "SELECT TrackId, Milliseconds,\n  count(*) FILTER (WHERE Milliseconds >= ?)\n  OVER w AS long_tracks\n"
     "FROM Track WHERE AlbumId = ?\nWINDOW w AS (ORDER BY TrackId\n  ROWS 2 PRECEDING)\nORDER BY TrackId",
     [240000, 1], (10, 4, 20)),
    ("where", "SELECT TrackId, Milliseconds,\n  count(*) OVER w AS long_tracks\n"
     "FROM Track WHERE AlbumId = ?\n  AND Milliseconds >= ?\nWINDOW w AS (ORDER BY TrackId\n"
     "  ROWS 2 PRECEDING)\nORDER BY TrackId", [1, 240000], (4, 4, 20)),
    ("recent duration", "SELECT TrackId,sum(Milliseconds) FILTER (WHERE Milliseconds>=?) OVER w AS long_ms,"
     "avg(Milliseconds) FILTER (WHERE Milliseconds<?) OVER w AS short_ms FROM Track WHERE AlbumId=? "
     "WINDOW w AS (ORDER BY TrackId ROWS ? PRECEDING) ORDER BY TrackId", [240000, 240000, 8, 2], (14, 4, 28)),
    ("credits by album", "SELECT AlbumId,TrackId,count(Composer) FILTER (WHERE Composer LIKE ?) OVER w AS songs "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? WINDOW w AS (PARTITION BY AlbumId ORDER BY TrackId "
     "ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY AlbumId,TrackId LIMIT ?", ["%Young%", 1, 8, 1, 2, 12],
     (12, 58, 3503)),
    ("group totals", "SELECT AlbumId,sum(count(*)) FILTER (WHERE AlbumId<>?) OVER w AS songs FROM Track "
     "WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId WINDOW w AS (ORDER BY AlbumId ROWS ? PRECEDING) "
     "ORDER BY AlbumId", [3, 1, 8, 2], (8, 2, 76)),
    ("qualifying invoices", "SELECT CustomerId,InvoiceId,total(Total) FILTER (WHERE Total>?) OVER w AS paid,"
     "min(Total) FILTER (WHERE Total>?) OVER w AS cheapest FROM Invoice "
     "WINDOW w AS (PARTITION BY CustomerId ORDER BY InvoiceId) ORDER BY CustomerId,InvoiceId LIMIT ?",
     [4, 4, 12], (12, 10, 412)),
]

EXTREMA = [
    ("shortest and longest", "SELECT TrackId,min(Milliseconds) OVER w AS shortest,max(Milliseconds) OVER w "
     "AS longest FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS ? PRECEDING) ORDER BY TrackId",
     [1, 2], (10, 4, 20)),
    ("next composers", "SELECT TrackId,min(Composer) OVER w AS first,max(Composer) OVER w AS last "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) "
     "ORDER BY TrackId DESC LIMIT ?", [8, 1, 3, 5], (5, 4, 28)),
    ("album range", "SELECT AlbumId,count(*) AS songs,min(count(*)) OVER w AS fewest,max(count(*)) OVER w "
     "AS most FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId "
     "WINDOW w AS (ORDER BY AlbumId ROWS ? PRECEDING) ORDER BY AlbumId", [1, 8, 2], (8, 2, 76)),
    ("invoice range", "SELECT CustomerId,InvoiceId,min(Total) OVER w AS low,max(Total) OVER w AS high "
     "FROM Invoice WINDOW w AS (PARTITION BY CustomerId ORDER BY InvoiceId ROWS BETWEEN ? PRECEDING "
     "AND ? FOLLOWING) ORDER BY CustomerId,InvoiceId LIMIT ?", [2, 1, 10], (10, 10, 412)),
]

DURATIONS = [
    ("last three", "SELECT TrackId,sum(Milliseconds) OVER w AS elapsed,avg(Milliseconds) OVER w AS mean "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS ? PRECEDING) ORDER BY TrackId",
     [1, 2], (10, 4, 20)),
    ("next two", "SELECT TrackId,total(Milliseconds) OVER w AS duration,sum(Milliseconds) OVER w AS sum_ms "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) "
     "ORDER BY TrackId DESC LIMIT ?", [8, 1, 2, 4], (4, 4, 28)),
    ("three albums", "SELECT AlbumId,count(*) AS songs,sum(count(*)) OVER w AS recent "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId HAVING count(*)>=? "
     "WINDOW w AS (ORDER BY AlbumId ROWS ? PRECEDING) ORDER BY AlbumId", [1, 8, 10, 2], (5, 2, 76)),
    ("previous invoice", "SELECT CustomerId,InvoiceId,Total,sum(Total) OVER w AS previous "
     "FROM Invoice WINDOW w AS (PARTITION BY CustomerId ORDER BY InvoiceId ROWS BETWEEN 1 PRECEDING "
     "AND 1 PRECEDING) ORDER BY CustomerId,InvoiceId LIMIT ?", [10], (10, 10, 412)),
]

MOVING = [
    ("around", """SELECT TrackId, Name,
  first_value(Name) OVER five AS opening,
  last_value(Name) OVER five AS closing,
  count(*) OVER five AS songs
FROM Track WHERE AlbumId = ?
WINDOW five AS (ORDER BY TrackId
  ROWS BETWEEN 2 PRECEDING AND 2 FOLLOWING)
ORDER BY TrackId""", [1], (10, 4, 20)),
    ("trailing credits", "SELECT TrackId,Name,count(Composer) OVER w AS credits,count(*) OVER w AS songs "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS ? PRECEDING) ORDER BY TrackId DESC LIMIT ?",
     [8, 2, 5], (5, 4, 28)),
    ("album previews", "SELECT AlbumId,TrackId,nth_value(Name,?) OVER w AS second,count(*) OVER w AS songs "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? WINDOW w AS (PARTITION BY AlbumId ORDER BY TrackId "
     "ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) ORDER BY TrackId", [2, 1, 2, 1, 3], (11, 58, 3503)),
    ("recent tracks", "WITH q(i,a,title) AS (SELECT TrackId,AlbumId,Name FROM Track ORDER BY TrackId LIMIT ?) "
     "SELECT i,first_value(title) OVER w AS start,count(*) OVER w AS songs FROM q "
     "WINDOW w AS (PARTITION BY a ORDER BY i ROWS BETWEEN ? PRECEDING AND 1 PRECEDING) ORDER BY i LIMIT ?",
     [100, 3, 6], (6, 3, 100)),
]

ALBUM_PAGE = """SELECT TrackId,Name FROM (SELECT TrackId,Name FROM Track WHERE AlbumId=? ORDER BY TrackId) a
UNION ALL
SELECT TrackId,Name FROM (SELECT TrackId,Name FROM Track WHERE AlbumId=? ORDER BY TrackId) b
LIMIT ? OFFSET ?"""

UNION_ALL = [
    ("two releases", ALBUM_PAGE, [1, 3, 4, 8], (4, 8, 24)),
    ("first album only", ALBUM_PAGE, [1, 3, 4, 0], (4, 4, 8)),
    ("overlap", "SELECT TrackId,Name FROM Track WHERE TrackId IN (?,?) UNION ALL "
     "SELECT TrackId,Name FROM Track WHERE TrackId IN (?,?)", [1, 2, 2, 3], (4, 4, 4)),
    ("restart numbering", "SELECT TrackId,row_number() OVER (ORDER BY TrackId) AS n FROM Track WHERE AlbumId=? "
     "UNION ALL SELECT TrackId,row_number() OVER (ORDER BY TrackId) FROM Track WHERE AlbumId=? "
     "LIMIT ? OFFSET ?", [1, 3, 4, 8], (4, 8, 26)),
    ("music search", "SELECT ArtistId AS id,Name FROM Artist WHERE ArtistId=? UNION ALL "
     "SELECT AlbumId,Title FROM Album WHERE AlbumId=? UNION ALL SELECT TrackId,Name FROM Track WHERE TrackId=?",
     [1, 1, 1], (3, 6, 3)),
]

TITLE_MATCH = "SELECT Title FROM Album WHERE AlbumId<=?"
TITLE_SONGS = f"SELECT TrackId,Name FROM Track WHERE Name IN ({TITLE_MATCH}) ORDER BY TrackId LIMIT ?"
TITLE_KINDS = (f"SELECT 'artist' AS kind,ArtistId AS id,Name FROM Artist WHERE Name IN ({TITLE_MATCH}) "
               f"UNION ALL SELECT 'track',TrackId,Name FROM Track WHERE Name IN ({TITLE_MATCH})")

def exclusions(db):
    # The membership suite checks these same queries through all three readers.
    return [{"sql": sql, "params": params, "count": db.execute(sql, params).fetchone()[0]}
            for name, sql, params, _ in MEMBERSHIP if name in ("credits including NULL", "known credits only")]


CREDIT_LIST = """SELECT count(*) FROM Artist
WHERE Name NOT IN (
  SELECT Composer FROM Track
  WHERE TrackId >= ?"""

MEMBERSHIP = [
    ("songs with album titles", TITLE_SONGS, [347, 5], (5, 7, 447)),
    ("title totals", f"SELECT count(*) FROM Track WHERE Name IN ({TITLE_MATCH})", [347], (1, 62, 3850)),
    ("other titles", f"SELECT count(*) FROM Track WHERE Name NOT IN ({TITLE_MATCH})", [347], (1, 62, 3850)),
    ("bands and songs", TITLE_KINDS, [20, 4], (6, 65, 3802)),
    ("composers on the artist list", "SELECT count(*) FROM Track WHERE Composer IN "
     "(SELECT Name FROM Artist WHERE ArtistId>=?)", [1], (1, 61, 3778)),
    ("credits including NULL", CREDIT_LIST + "\n)", [1], (1, 61, 3778)),
    ("known credits only", CREDIT_LIST + "\n    AND Composer IS NOT NULL\n)", [1], (1, 61, 3778)),
    ("empty artist list", "SELECT count(*) FROM Track WHERE Composer NOT IN "
     "(SELECT Name FROM Artist WHERE ArtistId<?)", [1], (1, 60, 3503)),
]

TAGGED_SEARCH = """SELECT ? AS kind,ArtistId AS id,Name AS title FROM Artist WHERE ArtistId=?
UNION ALL SELECT ?,AlbumId,Title FROM Album WHERE AlbumId=?
UNION ALL SELECT ?,TrackId,Name FROM Track WHERE TrackId=?"""

TAGGED = [
    ("same id", TAGGED_SEARCH, ["artist", 1, "album", 1, "track", 1], (3, 6, 3)),
    ("artist missing", TAGGED_SEARCH, ["artist", 0, "album", 3, "track", 3], (2, 6, 2)),
    ("no hits", TAGGED_SEARCH, ["artist", 0, "album", 0, "track", 0], (0, 6, 0)),
    ("album and track", TAGGED_SEARCH + "\nLIMIT ? OFFSET ?",
     ["artist", 1, "album", 1, "track", 1, 2, 1], (2, 6, 3)),
    ("album sizes", "SELECT 'album' AS kind,AlbumId,count(*) AS tracks FROM Track WHERE AlbumId<=? "
     "GROUP BY AlbumId ORDER BY AlbumId", [3], (3, 58, 3503)),
    ("empty album", "SELECT ? AS kind,count(*) AS tracks,min(TrackId) AS first FROM Track WHERE AlbumId=?",
     ["album", 0], (1, 2, 0)),
    ("artist albums", "SELECT DISTINCT ? AS kind,AlbumId FROM Album WHERE ArtistId=? ORDER BY AlbumId",
     ["album", 1], (2, 3, 4)),
    ("opening songs", "SELECT ? AS kind,TrackId,Name FROM (SELECT TrackId,Name FROM Track "
     "WHERE AlbumId=? ORDER BY TrackId LIMIT ?) a", ["track", 1, 3], (3, 4, 6)),
]

# A page can cross tables even when every input is larger than LIMIT.
LIBRARY = """SELECT 'artist' AS kind, ArtistId AS id,
       Name AS title
FROM Artist WHERE Name LIKE ?
UNION ALL
SELECT 'album', AlbumId, Title
FROM Album WHERE Title LIKE ?
UNION ALL
SELECT 'track', TrackId, Name
FROM Track WHERE Name LIKE ?
ORDER BY title COLLATE NOCASE, kind, id
LIMIT ? OFFSET ?"""

ORDERED_UNION = [
    ("Sabbath, all hits", LIBRARY, ["%sabbath%"]*3 + [6, 0], (6, 65, 4125)),
    ("Sabbath, first page", LIBRARY, ["%sabbath%"]*3 + [3, 0], (3, 65, 4125)),
    ("Sabbath, next page", LIBRARY, ["%sabbath%"]*3 + [3, 3], (3, 65, 4125)),
    ("back to black", LIBRARY, ["%black%"]*3 + [5, 0], (5, 65, 4125)),
    ("everything", LIBRARY, ["%"]*3 + [5, 0], (5, 65, 4125)),
    ("missing title", LIBRARY, ["chasing zzz"]*3 + [5, 0], (0, 65, 4125)),
    ("same id by name", TAGGED_SEARCH + "\nORDER BY title,kind,id", ["artist", 1, "album", 1, "track", 1], (3, 6, 3)),
    ("second title", TAGGED_SEARCH + "\nORDER BY 3 DESC,1 LIMIT ? OFFSET ?",
     ["artist", 1, "album", 1, "track", 1, 1, 1], (1, 6, 3)),
    ("shared titles", TITLE_KINDS + " ORDER BY 3,1,2 LIMIT ?", [20, 4, 4], (4, 65, 3802)),
    ("album queue", "SELECT TrackId,Name FROM Track WHERE AlbumId=? UNION ALL SELECT TrackId,Name FROM Track "
     "WHERE AlbumId=? ORDER BY Name,TrackId LIMIT ? OFFSET ?", [1, 3, 4, 8], (4, 8, 26)),
]

ALBUM_NAMES = "SELECT Title AS title FROM Album\nWHERE AlbumId>=?"
TRACK_NAMES = "SELECT Name AS title FROM Track\nWHERE TrackId>=?"
ARTIST_NAMES = "SELECT Name AS title FROM Artist\nWHERE ArtistId>=?"
BOTH = ALBUM_NAMES + "\nINTERSECT\n" + TRACK_NAMES
TITLE_SETS = [
    ("either title", ALBUM_NAMES + "\nUNION\n" + TRACK_NAMES + "\nORDER BY title", [1, 1], (3551, 62, 3850)),
    ("also a song", BOTH + "\nORDER BY title", [1, 1], (53, 62, 3850)),
    ("album only", ALBUM_NAMES + "\nEXCEPT\n" + TRACK_NAMES + "\nORDER BY title", [1, 1], (294, 62, 3850)),
    ("track only", TRACK_NAMES + "\nEXCEPT\n" + ALBUM_NAMES + "\nORDER BY title", [1, 1], (3204, 62, 3850)),
    ("also an artist", BOTH + "\nINTERSECT\n" + ARTIST_NAMES + "\nORDER BY title", [1, 1, 1], (3, 65, 4125)),
    ("first overlaps", BOTH + " ORDER BY title LIMIT ?", [1, 1, 5], (5, 62, 3850)),
    ("more overlaps", BOTH + " ORDER BY title LIMIT ? OFFSET ?", [1, 1, 5, 5], (5, 62, 3850)),
    ("late overlaps", BOTH + " ORDER BY 1 DESC LIMIT ?", [200, 2000, 5], (5, 29, 1652)),
    ("no overlaps", BOTH + " ORDER BY 1", [1, 5000], (0, 6, 347)),
    ("unshared albums", ALBUM_NAMES + " EXCEPT " + TRACK_NAMES + " EXCEPT " + ARTIST_NAMES +
     " ORDER BY title DESC LIMIT ?", [1, 1, 1, 5], (5, 65, 4125)),
    ("artist titles", ALBUM_NAMES + " UNION " + TRACK_NAMES + " INTERSECT " + ARTIST_NAMES +
     " ORDER BY 1", [1, 1, 1], (11, 65, 4125)),
    ("different record", BOTH + "\nEXCEPT\nSELECT a.Title FROM Album a\nJOIN Track t ON a.AlbumId=t.AlbumId\n"
     "WHERE a.Title=t.Name\nORDER BY 1", [1, 1], (3, 124, 7700)),
    ("album credit", "SELECT r.Name FROM Album a JOIN Artist r ON a.ArtistId=r.ArtistId WHERE a.Title=?",
     ["Greatest Hits"], (1, 6, 348)),
    ("track credit", "SELECT a.Title FROM Track t JOIN Album a ON t.AlbumId=a.AlbumId WHERE t.Name=?",
     ["Greatest Hits"], (1, 60, 3504)),
    ("same artist", "SELECT ArtistId,Title FROM Album WHERE ArtistId>=? INTERSECT "
     "SELECT a.ArtistId,t.Name FROM Track t JOIN Album a ON t.AlbumId=a.AlbumId WHERE a.ArtistId>=? "
     "ORDER BY 1,2", [1, 1], (52, 66, 4197)),
]

MIXED_TITLES = [
    ("both plus artists", BOTH + "\nUNION ALL\n" + ARTIST_NAMES + "\nORDER BY title", [1, 1, 1], (328, 65, 4125)),
    ("both plus first credit", BOTH + "\nUNION ALL\n" + ARTIST_NAMES + "\nLIMIT ? OFFSET ?", [1, 1, 1, 4, 51], (4, 64, 3852)),
    ("names besides artists", ALBUM_NAMES + " UNION ALL " + TRACK_NAMES + " EXCEPT " + ARTIST_NAMES +
     " ORDER BY title LIMIT ?", [1, 1, 1, 4], (4, 65, 4125)),
    ("self titled page", ALBUM_NAMES + " UNION ALL " + TRACK_NAMES + " INTERSECT " + ARTIST_NAMES +
     " ORDER BY title LIMIT ? OFFSET ?", [1, 1, 1, 4, 1], (4, 65, 4125)),
    ("double Sabbath", BOTH + " UNION ALL SELECT Name FROM Artist WHERE ArtistId=? ORDER BY title LIMIT ? OFFSET ?",
     [1, 1, 12, 4, 6], (4, 64, 3851)),
    ("distinct except final", ALBUM_NAMES + " UNION ALL " + TRACK_NAMES + " EXCEPT " + ARTIST_NAMES +
     " UNION ALL SELECT Name FROM Artist WHERE ArtistId=? ORDER BY title LIMIT ?", [1, 1, 12, 12, 4], (4, 67, 4115)),
]

SET_PAGES = [
    ("shared count", "SELECT count(*) AS titles FROM (" + BOTH + ") q", [1, 1], (1, 62, 3850)),
    ("count last page", "SELECT count(*) AS n FROM (" + BOTH + " ORDER BY title LIMIT ? OFFSET ?) q",
     [1, 1, 5, 51], (1, 62, 3850)),
    ("count empty page", "SELECT count(*) AS n FROM (" + BOTH + " ORDER BY title LIMIT ? OFFSET ?) q",
     [1, 1, 5, 53], (1, 62, 3850)),
    ("page of a page", "SELECT q.title AS name FROM (" + BOTH +
     " ORDER BY title DESC LIMIT ? OFFSET ?) q LIMIT ? OFFSET ?", [1, 1, 5, 8, 4, 3], (2, 62, 3850)),
    ("first credits", "SELECT * FROM (" + BOTH + " UNION ALL " + ARTIST_NAMES +
     " LIMIT ? OFFSET ?) LIMIT ? OFFSET ?", [1, 1, 1, 6, 50, 3, 2], (3, 64, 3852)),
    ("artists and albums", "SELECT count(*) AS names FROM (" + ALBUM_NAMES + " UNION " + ARTIST_NAMES + ") q",
     [1, 1], (1, 7, 622)),
]

AIRTIME = """SELECT t.TrackId, t.Name, a.Title,
       t.Milliseconds,
       ? - t.Milliseconds AS spare_ms
FROM Track t JOIN Album a
  ON t.AlbumId = a.AlbumId
WHERE t.Milliseconds <= ?
ORDER BY spare_ms, t.TrackId LIMIT ?"""
MINUTES = """SELECT Milliseconds / ? AS minutes, count(*) AS n
FROM Track GROUP BY minutes ORDER BY n DESC, minutes LIMIT ?"""
RADIO = [
    (f"slot {ms}", AIRTIME, [ms, ms, 3], (3, 62, 3843 if ms <= 195000 else 3850))
    for ms in range(180000, 300001, 15000)
] + [("popular lengths", MINUTES, [60000, 5], (5, 58, 3503))]

RATES = """SELECT a.Title, t.Bytes, t.Milliseconds,
       t.Bytes / t.Milliseconds AS kBps
FROM Track t JOIN Album a
  ON a.AlbumId = t.AlbumId
WHERE t.Name = ?
ORDER BY kBps, t.TrackId"""
RATE_ARM = "SELECT TrackId,Name,Bytes/Milliseconds AS rate FROM Track WHERE Name=?"
RATE_LIST = RATE_ARM + " UNION ALL " + RATE_ARM + " ORDER BY Bytes/Milliseconds DESC,TrackId LIMIT ? OFFSET ?"
PAIR = """SELECT other.Bytes - t.Bytes AS extra_bytes,
       other.Milliseconds - t.Milliseconds AS extra_ms
FROM Track t JOIN Track other ON t.Name=other.Name
WHERE t.TrackId=? AND other.TrackId=?"""
RECORDINGS = [
    ("fear", RATES, ["Fear Of The Dark"], (4, 60, 3507)),
    ("beast", RATES, ["The Number Of The Beast"], (5, 60, 3508)),
    ("wasting", RATES, ["Wasting Love"], (3, 60, 3506)),
    ("top rates", RATE_LIST, ["Fear Of The Dark", "The Number Of The Beast", 4, 0], (4, 116, 7006)),
    ("next rates", RATE_LIST, ["Fear Of The Dark", "The Number Of The Beast", 5, 4], (5, 116, 7006)),
    ("size difference", PAIR, [1234, 1267], (1, 4, 2)),
]

# A missing credit, a named composer and an empty string use the same SQL.
BY_COMPOSER = """SELECT TrackId, Name, Composer
FROM Track
WHERE Composer IS NOT DISTINCT FROM ?
ORDER BY TrackId LIMIT ?"""
CREDITS = """SELECT count(*) FILTER (WHERE Composer IS ?) AS same,
       count(*) FILTER (WHERE Composer IS NOT ?) AS different,
       count(*) FILTER (WHERE Composer = ?) AS ordinary
FROM Track"""
COMPOSERS = [
    ("missing credit", BY_COMPOSER, [None, 4], (4, 3, 66)),
    ("named composers", BY_COMPOSER, ["Angus Young, Malcolm Young, Brian Johnson", 4], (4, 2, 8)),
    ("empty credit", BY_COMPOSER, ["", 4], (0, 58, 3503)),
    ("count missing", CREDITS, [None] * 3, (1, 58, 3503)),
    ("count empty", CREDITS, [""] * 3, (1, 58, 3503)),
]

# Sorting the requested flag may stop early when the bound value is
# NULL. The other flag has its own operand even on the same column.
CREDIT_FLAGS = """SELECT TrackId, Name, Composer IS ? AS wanted,
       Composer IS DISTINCT FROM ? AS different
FROM Track WHERE TrackId BETWEEN ? AND ?
ORDER BY wanted DESC, TrackId LIMIT ?"""
WRITERS = "Angus Young, Malcolm Young, Brian Johnson"
FLAGS = [
    ("prefer missing", CREDIT_FLAGS, [None, None, 60, 70, 4], (4, 2, 7)),
    ("prefer empty", CREDIT_FLAGS, ["", "", 60, 70, 4], (4, 2, 11)),
    ("prefer named", CREDIT_FLAGS, [WRITERS, WRITERS, 1, 12, 4], (4, 2, 12)),
    ("separate flags", CREDIT_FLAGS, [None, "", 60, 70, 4], (4, 2, 7)),
]

# Invoices with a missing state on both sides disappear under ordinary
# equality. The change at track 63 has just one missing credit.
STATE_TOTALS = """SELECT count(*) FILTER (WHERE c.State = i.BillingState) AS same,
       count(*) FILTER (WHERE c.State IS i.BillingState) AS agreed,
       count(*) FILTER (WHERE c.State IS DISTINCT FROM i.BillingState) AS changed
FROM Invoice i JOIN Customer c ON i.CustomerId = c.CustomerId
WHERE i.InvoiceId >= ?"""
BILLING = """SELECT i.InvoiceId, c.LastName, c.State, i.BillingState
FROM Invoice i JOIN Customer c ON i.CustomerId = c.CustomerId
WHERE c.State {} i.BillingState ORDER BY i.InvoiceId LIMIT ? OFFSET ?"""
STATES = [
    ("state totals", STATE_TOTALS, [1], (1, 13, 471)),
    ("matching states", BILLING.format("IS"), [6, 0], (6, 13, 471)),
    ("known states", BILLING.format("="), [6, 0], (6, 13, 471)),
    ("changed states", BILLING.format("IS DISTINCT FROM"), [6, 0], (0, 13, 471)),
]
ADJACENT = """SELECT t.TrackId, p.Composer, t.Composer
FROM Track t JOIN Track p ON p.TrackId = t.TrackId - ?
WHERE t.Composer {} p.Composer AND t.TrackId BETWEEN ? AND ? ORDER BY t.TrackId"""
CREDIT_PAIRS = [
    ("same credits", ADJACENT.format("IS"), [1, 60, 70], (7, 4, 22)),
    ("same known credits", ADJACENT.format("="), [1, 60, 70], (0, 4, 22)),
    ("changed credits", ADJACENT.format("IS DISTINCT FROM"), [1, 60, 70], (4, 4, 22)),
    ("changed known credits", ADJACENT.format("<>"), [1, 60, 70], (3, 4, 22)),
]

STATE_FLAGS = """SELECT i.InvoiceId, c.State, i.BillingState,
       c.State = i.BillingState AS known, c.State IS i.BillingState AS agreed
FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId
ORDER BY known {}, i.InvoiceId LIMIT ? OFFSET ?"""
STATE_GROUPS = """SELECT c.State = i.BillingState AS known, c.State IS i.BillingState AS agreed, count(*) AS invoices
FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId
WHERE i.InvoiceId >= ? GROUP BY 1, 2 ORDER BY 1, 2"""
TRACK_FLAGS = """SELECT t.TrackId, t.Name, t.Composer IS NULL AS missing,
       t.Composer <> p.Composer AS different,
       t.Composer IS DISTINCT FROM p.Composer AS changed,
       t.Composer = p.Composer AS equal,
       t.Composer IS p.Composer AS same
FROM Track t JOIN Track p ON p.TrackId = t.TrackId - ?
WHERE t.TrackId BETWEEN ? AND ? ORDER BY t.TrackId"""
COMPARISON_FLAGS = [
    ("known state first", STATE_FLAGS.format("DESC"), [5, 0], (5, 13, 471)),
    ("no state first", STATE_FLAGS.format("ASC"), [5, 0], (5, 13, 471)),
    ("group states", STATE_GROUPS, [1], (2, 13, 471)),
    ("compare credits", TRACK_FLAGS, [1, 60, 70], (11, 4, 22)),
]

# Check two durations on the same eleven tracks. The second
# comparison still returns an answer when the first limit is NULL.
TRACK_LENGTHS = """SELECT TrackId, Milliseconds, Milliseconds <= ? AS fits,
       Milliseconds > ? AS long_track
FROM Track WHERE TrackId BETWEEN ? AND ? ORDER BY fits DESC, TrackId"""
LENGTH_TOTALS = """SELECT Milliseconds <= ? AS fits, count(*) AS tracks
FROM Track WHERE TrackId BETWEEN ? AND ? GROUP BY 1 ORDER BY 1"""
LENGTH_FLAGS = [
    ("four minutes", TRACK_LENGTHS, [240000, 300000, 60, 70], (11, 2, 11)),
    ("unknown limit", TRACK_LENGTHS, [None, 300000, 60, 70], (11, 2, 11)),
    ("by length", LENGTH_TOTALS, [240000, 60, 70], (2, 2, 11)),
    ("prefer over five minutes", "SELECT TrackId, Name FROM Track WHERE TrackId BETWEEN ? AND ? "
                                 "ORDER BY Milliseconds>? DESC, TrackId LIMIT ?", [60, 70, 300000, 4], (4, 2, 11)),
]

TRACK_RANGE = """SELECT TrackId, Milliseconds BETWEEN ? AND ? AS fits,
       Milliseconds NOT BETWEEN ? AND ? AS outside
FROM Track WHERE TrackId BETWEEN ? AND ? ORDER BY TrackId"""
RANGE_COUNTS = """SELECT ms BETWEEN ? AND ? AS fits, count(*) AS tracks
FROM (SELECT Milliseconds AS ms FROM Track WHERE TrackId BETWEEN ? AND ?) q
GROUP BY 1 ORDER BY 1"""
RANGE_FLAGS = [
    ("duration interval", TRACK_RANGE, [240000, 300000, 240000, 300000, 60, 70], (11, 2, 11)),
    ("unknown minimum", TRACK_RANGE, [None, 300000, None, 300000, 60, 70], (11, 2, 11)),
    ("reversed durations", RANGE_COUNTS, [300000, 240000, 60, 70], (1, 2, 11)),
    ("unknown maximum", RANGE_COUNTS, [240000, None, 60, 70], (2, 2, 11)),
    ("duration groups", RANGE_COUNTS, [240000, 300000, 60, 70], (2, 2, 11)),
    ("unknown endpoints", RANGE_COUNTS, [None, None, 60, 70], (1, 2, 11)),
]

# Keep the full table scan as a control when the automatic plan starts
# reading the ordered AlbumId index. Compare each page with the full groups.
ALBUM_SIZES = "SELECT AlbumId,count(*) AS n FROM Track GROUP BY AlbumId "
ALBUM_PAGES = [
    ("all album sizes", ALBUM_SIZES + "ORDER BY AlbumId", [], (347, 10, 3503)),
    ("album size scan", "SELECT AlbumId,count(*) AS n FROM Track NOT INDEXED "
                        "GROUP BY AlbumId ORDER BY AlbumId", [], (347, 58, 3503)),
    ("album size cutoff", ALBUM_SIZES + "HAVING count(*)>=? ORDER BY AlbumId LIMIT ? OFFSET ?",
     [12, 5, 30], (5, 10, 3503)),
    ("last albums", ALBUM_SIZES + "ORDER BY AlbumId DESC LIMIT ?", [5], (5, 10, 3503)),
    ("album tail", ALBUM_SIZES + "ORDER BY AlbumId LIMIT ? OFFSET ?", [20, 340], (7, 10, 3503)),
]

TRACK_PICKS = """SELECT TrackId, TrackId IN (?,?,?) AS picked,
       TrackId NOT IN (?,?,?) AS skipped
FROM Track WHERE TrackId BETWEEN ? AND ? ORDER BY TrackId"""
PICK_COUNTS = """SELECT id IN (?,?,?) AS picked, count(*) AS tracks
FROM (SELECT TrackId AS id FROM Track WHERE TrackId BETWEEN ? AND ?) q
GROUP BY 1 ORDER BY 1"""
LIST_FLAGS = [
    ("playlist picks", TRACK_PICKS, [60, 65, 70, 60, 65, 70, 60, 70], (11, 2, 11)),
    ("missing pick", TRACK_PICKS, [None, 65, 70, None, 65, 70, 60, 70], (11, 2, 11)),
    ("duplicate picks", PICK_COUNTS, [60, 60, 70, 60, 70], (2, 2, 11)),
    ("unknown picks", PICK_COUNTS, [None, None, None, 60, 70], (1, 2, 11)),
    ("no picks", "SELECT TrackId IN () AS picked, TrackId NOT IN () AS skipped FROM Track "
                 "WHERE TrackId=?", [60], (1, 2, 1)),
    ("play picks first", "SELECT TrackId, Name FROM Track WHERE TrackId BETWEEN ? AND ? "
                         "ORDER BY TrackId IN (?,?,?) DESC, TrackId LIMIT ?", [60, 70, 70, 65, 62, 4], (4, 2, 11)),
]

PLAYLIST_LENGTHS = """SELECT TrackId IN (?,?,?) AS picked,
       Milliseconds > ? AS long_song,
       count(*) AS tracks,
       count(*) FILTER (
         WHERE Composer IS NULL
       ) AS missing
FROM Track
WHERE TrackId BETWEEN ? AND ?
GROUP BY 2,1
ORDER BY 1 DESC,2"""
PAIR_FLAGS = [
    ("picks by duration", PLAYLIST_LENGTHS, [60, 65, 70, 240000, 60, 70], (4, 2, 11)),
    ("unknown selection", PLAYLIST_LENGTHS, [60, None, 70, 240000, 60, 70], (4, 2, 11)),
    ("unknown cutoff", PLAYLIST_LENGTHS, [60, 65, 70, None, 60, 70], (2, 2, 11)),
]

PLAYLIST_COMBINATIONS = """SELECT DISTINCT TrackId IN (?,?,?) AS picked, Milliseconds > ? AS long_song
FROM Track WHERE TrackId BETWEEN ? AND ?
ORDER BY 2 DESC,1 LIMIT ? OFFSET ?"""
DISTINCT_FLAGS = [
    ("playlist combinations", PLAYLIST_COMBINATIONS, [60, 65, 70, 240000, 60, 70, 9, 0], (4, 2, 11)),
    ("missing choice", PLAYLIST_COMBINATIONS, [60, None, 70, 240000, 60, 70, 2, 1], (2, 2, 11)),
    ("missing duration", PLAYLIST_COMBINATIONS, [60, 65, 70, None, 60, 70, 9, 0], (2, 2, 11)),
    ("past the choices", PLAYLIST_COMBINATIONS, [60, 65, 70, 240000, 60, 70, 3, 4], (0, 2, 11)),
]


def credit_checks(rows, matches):
    # Every projected 1 must pass the corresponding WHERE, in the same
    # order. Keep NULLs intact so the page can show unknown versus false.
    operators = ["<>", "IS DISTINCT FROM", "=", "IS"]
    for pos, op in enumerate(operators, 3):
        ids = [row[0] for row in rows if row[pos] == 1]
        if ids != matches[ADJACENT.format(op)]:
            raise ValueError(f"credit filter differs from projection for {op}")
    return {"operators": operators, "rows": rows}


# AND binds more tightly than OR. Compare the complete ordered lists
# before recording just a few rows for the page.
TRACK_SEARCH = """SELECT t.TrackId, t.Name, a.Title
FROM Track t JOIN Album a
  ON a.AlbumId = t.AlbumId
WHERE t.TrackId = ?
  AND {}
ORDER BY t.TrackId"""
TRACK_MATCH = TRACK_SEARCH.format("(t.Name LIKE ?\n       OR a.Title LIKE ?)")
LOOSE_MATCH = TRACK_SEARCH.format("t.Name LIKE ?\n  OR a.Title LIKE ?")
MATCH_IDS = [86, 1234, 1089, 1267]  # song only, album only, both, neither
PARENTHESES = [
    (f"one track {key}", TRACK_MATCH, [key, "%live%", "%live%"], (int(key != 1267), 4, 2))
    for key in MATCH_IDS
] + [
    (f"any album {key}", LOOSE_MATCH, [key, "%live%", "%live%"], (207 if key == 86 else 206, 62, 3850))
    for key in MATCH_IDS
]


def track_search(db, results):
    examples = []
    for key in MATCH_IDS:
        track, album = db.execute("SELECT t.Name,a.Title FROM Track t JOIN Album a "
                                  "ON a.AlbumId=t.AlbumId WHERE t.TrackId=?", (key,)).fetchone()
        cases = []
        for name in (f"one track {key}", f"any album {key}"):
            rows, work = results[name]
            cases.append({"work": work, "first": rows[:3]})
        examples.append({"id": key, "track": track, "album": album, "cases": cases})
    return {"sql": [TRACK_MATCH, LOOSE_MATCH], "examples": examples}


# Check a download against either limit. On album 85 the last two
# matches exceed opposite limits, so dropping either OR arm loses a row.
DOWNLOAD = """SELECT TrackId,Name,Milliseconds,Bytes
FROM Track{}
WHERE AlbumId=? AND (Milliseconds>? OR Bytes>?)
ORDER BY Milliseconds DESC,TrackId LIMIT ? OFFSET ?"""
DOWNLOADS = [
    ("oversized files", DOWNLOAD.format(""), [1, 240000, 7000000, 5, 0], (5, 4, 20)),
    ("under both limits", DOWNLOAD.format(""), [1, 500000, 15000000, 5, 0], (0, 4, 20)),
    ("first downloads", DOWNLOAD.format(""), [85, 220000, 7400000, 3, 0], (3, 4, 28)),
    ("last downloads", DOWNLOAD.format(""), [85, 220000, 7400000, 3, 3], (3, 4, 28)),
]


# Reuse the recording chart's duration, units and secondary ordering.
COMPACT = RATES.replace("WHERE t.Name = ?", "WHERE t.Name = ?\n  AND t.Bytes / t.Milliseconds < ?")
RATE_COUNTS = """SELECT count(*) FILTER (WHERE Bytes/Milliseconds<?),
       count(*) FILTER (WHERE Bytes/Milliseconds BETWEEN ? AND ?),
       count(*) FILTER (WHERE Bytes/Milliseconds>=?) FROM Track"""
RATE_PICKS = """SELECT TrackId,Name,Bytes/Milliseconds AS rate
FROM Track WHERE Bytes/Milliseconds>=? ORDER BY rate DESC,TrackId LIMIT ?"""
LARGER = """SELECT other.TrackId,other.Milliseconds-t.Milliseconds AS extra_ms
FROM Track t JOIN Track other ON t.Name=other.Name AND other.Bytes-t.Bytes>?
WHERE t.TrackId=? ORDER BY extra_ms,other.TrackId"""
SHORT_SLOTS = """SELECT TrackId,Name,? - Milliseconds AS spare_ms FROM Track
WHERE ? - Milliseconds BETWEEN 0 AND ? ORDER BY spare_ms,TrackId"""
LONG_TRACKS = """SELECT TrackId, Name, Milliseconds / ? AS minutes FROM Track{}
WHERE AlbumId=? AND Milliseconds / ?>=? ORDER BY minutes DESC, TrackId"""
NUMERIC_FILTERS = [
    ("rate groups", RATE_COUNTS, [20, 20, 39, 40], (1, 58, 3503)),
    ("top files", RATE_PICKS, [40, 3], (3, 58, 3503)),
    ("larger files", LARGER, [10000000, 1234], (2, 60, 3504)),
    ("within 150 ms", SHORT_SLOTS, [180000, 180000, 150], (3, 58, 3503)),
    ("album length auto", LONG_TRACKS.format(""), [60000, 1, 60000, 5], (1, 4, 20)),
    ("album length scan", LONG_TRACKS.format(" NOT INDEXED"), [60000, 1, 60000, 5], (1, 58, 3503)),
    ("album length index", LONG_TRACKS.format(" INDEXED BY IFK_TrackAlbumId"), [60000, 1, 60000, 5], (1, 4, 20)),
    ("compact fear", COMPACT, ["Fear Of The Dark", 25], (2, 60, 3507)),
    ("compact beast", COMPACT, ["The Number Of The Beast", 25], (3, 60, 3508)),
    ("compact wasting", COMPACT, ["Wasting Love", 25], (2, 60, 3506)),
]

# Each named column is populated in every row on this snapshot. Check
# the same ranking, page visits and difference in record decoding.
TABLES = ("Album", "Artist", "Customer", "Employee", "Genre", "Invoice", "InvoiceLine",
          "MediaType", "Playlist", "PlaylistTrack", "Track")
INVENTORY = " UNION ALL ".join(f"SELECT '{name}' AS entity,count(*) AS n FROM {name}" for name in TABLES)
POPULATED = ("Title", "Name", "FirstName", "FirstName", "Name", "Total", "Quantity",
             "Name", "Name", "TrackId", "Name")
COLUMN_COUNTS = " UNION ALL ".join(f"SELECT '{name}' AS entity,count({key}) AS n FROM {name}"
                                 for name, key in zip(TABLES, POPULATED, strict=True))
LABEL_COUNTS = " UNION ALL ".join(f"SELECT '{name}' AS entity,n FROM (SELECT count(*) AS n FROM {name})"
                                for name in TABLES)
BY_SIZE = " ORDER BY n DESC,entity LIMIT ?"
INVENTORIES = [
    ("column counts", COLUMN_COUNTS + BY_SIZE, [11], (11, 120, 15607)),
    ("all table counts", INVENTORY + BY_SIZE, [11], (11, 120, 0)),
    ("label counts", LABEL_COUNTS + BY_SIZE, [11], (11, 120, 0)),
    ("largest tables", LABEL_COUNTS + BY_SIZE, [3], (3, 120, 0)),
    ("smallest tables", LABEL_COUNTS + BY_SIZE + " OFFSET ?", [3, 8], (3, 120, 0)),
]

def table_inventory(rows, scans):
    # Both plans visit the same pages in TABLES order. Display counts
    # in result order and the Track branch from each actual query.
    columns, direct = scans
    work = {}
    for table, (root, pages, before), (other, visits, after) in zip(TABLES, columns, direct, strict=True):
        if (root, pages) != (other, visits):
            raise ValueError("counting a column changed the input tree")
        work[table] = {"pages": pages, "decoded": [before, after]}
    return {"rows": [{"name": name, "count": n, **work[name]} for name, n in rows],
            "examples": [sql.split(" UNION ALL ")[-1] for sql in (COLUMN_COUNTS, INVENTORY)]}


COUNTS = """SELECT count(*) AS items FROM Track WHERE AlbumId=?
UNION ALL SELECT count(*) FROM Album WHERE ArtistId=?
UNION ALL SELECT count(*) FROM Track WHERE GenreId=?"""

COUNT_PAGES = [
    ("all counts", COUNTS, [1, 1, 1], (3, 7, 0)),
    ("first two counts", COUNTS + "\nLIMIT ?", [1, 1, 1, 2], (2, 3, 0)),
    ("last two counts", COUNTS + "\nLIMIT ? OFFSET ?", [1, 1, 1, 2, 1], (2, 7, 0)),
]

CASE_WINDOWS = [
    ("previous long song", "SELECT TrackId,lag(CASE WHEN Milliseconds>=? THEN Name END,1,'opening') OVER play "
     "AS previous FROM Track WHERE AlbumId=? WINDOW play AS (ORDER BY TrackId) ORDER BY TrackId LIMIT ?",
     [240000, 1, 4], (4, 4, 20)),
    ("next credit", "SELECT TrackId,lead(CASE WHEN Composer IS NULL THEN ? ELSE Composer END,1,?) "
     "OVER (ORDER BY TrackId) AS credit FROM Track WHERE AlbumId=? ORDER BY TrackId DESC LIMIT ?",
     ["unknown", "end", 85, 4], (4, 4, 28)),
    ("duration flags", "SELECT TrackId,first_value(CASE WHEN Milliseconds>=? THEN Milliseconds ELSE -Milliseconds "
     "END) OVER play AS opening,last_value(CASE WHEN Milliseconds>=? THEN Name ELSE NULL END) OVER play AS closing "
     "FROM Track WHERE AlbumId=? WINDOW play AS (ORDER BY TrackId ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) "
     "ORDER BY TrackId LIMIT ?", [240000, 240000, 1, 4], (4, 4, 20)),
    ("second recording", "SELECT TrackId,nth_value(CASE WHEN Composer IS NULL THEN Name ELSE Composer END,?) "
     "OVER play AS credit FROM Track WHERE AlbumId=? WINDOW play AS (ORDER BY TrackId) ORDER BY TrackId LIMIT ?",
     [2, 1, 4], (4, 4, 20)),
]

JOIN_WINDOWS = [
    ("album sequence", "SELECT t.TrackId,b.Title,lag(t.Name) OVER play AS previous FROM Track t "
     "JOIN Album b ON b.AlbumId=t.AlbumId WHERE t.AlbumId=? WINDOW play AS (ORDER BY t.TrackId) "
     "ORDER BY t.TrackId LIMIT ?", [1, 4], (4, 60, 3504)),
    ("indexed sequence", "SELECT t.TrackId,b.Title,lag(t.Name) OVER play AS previous "
     "FROM (SELECT TrackId,AlbumId,Name FROM Track WHERE AlbumId=?) t "
     "JOIN Album b ON b.AlbumId=t.AlbumId WINDOW play AS (ORDER BY t.TrackId) "
     "ORDER BY t.TrackId LIMIT ?", [1, 4], (4, 6, 21)),
    ("playlist lengths", "SELECT t.TrackId,t.Name,t.Milliseconds,sum(t.Milliseconds) OVER play AS elapsed "
     "FROM PlaylistTrack p JOIN Track t ON t.TrackId=p.TrackId WHERE p.PlaylistId=? "
     "WINDOW play AS (ORDER BY t.TrackId) ORDER BY t.TrackId DESC LIMIT ?", [16, 3], (3, 31, 8730)),
    ("playlist boundaries", "SELECT DISTINCT p.PlaylistId,p.Name,count(t.TrackId) OVER list AS tracks,"
     "first_value(t.Name) OVER list AS opening,last_value(t.Name) OVER list AS closing FROM Playlist p "
     "LEFT JOIN PlaylistTrack r ON r.PlaylistId=p.PlaylistId LEFT JOIN Track t ON t.TrackId=r.TrackId "
     "WHERE p.PlaylistId BETWEEN ? AND ? WINDOW list AS (PARTITION BY p.PlaylistId ORDER BY t.TrackId "
     "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) ORDER BY p.PlaylistId LIMIT ?",
     [16, 18, 3], (3, 41, 8760)),
    ("artists by albums", "SELECT a.ArtistId,a.Name,count(b.AlbumId) AS albums,"
     "rank() OVER (ORDER BY count(b.AlbumId) DESC) AS pos FROM Artist a LEFT JOIN Album b "
     "ON a.ArtistId=b.ArtistId GROUP BY a.ArtistId,a.Name ORDER BY pos,a.ArtistId LIMIT ?", [5], (5, 7, 622)),
    ("empty playlists", "SELECT p.PlaylistId,p.Name,count(*) OVER w AS pairs,count(t.TrackId) OVER w AS tracks "
     "FROM Playlist p LEFT JOIN PlaylistTrack t ON p.PlaylistId=t.PlaylistId WHERE p.PlaylistId BETWEEN ? AND ? "
     "WINDOW w AS (PARTITION BY p.PlaylistId) ORDER BY p.PlaylistId,t.TrackId", [6, 7], (2, 25, 8717)),
    ("previous invoice", "SELECT i.InvoiceId,c.LastName,i.Total-lag(i.Total) OVER w AS delta "
     "FROM Invoice i JOIN Customer c ON c.CustomerId=i.CustomerId WHERE i.CustomerId=? "
     "WINDOW w AS (ORDER BY i.InvoiceId) ORDER BY i.InvoiceId LIMIT ?", [1, 4], (4, 12, 413)),
]

WINDOW_LITERALS = [
    ("previous title", "SELECT TrackId,quote(lag(Name,?) OVER play) AS previous FROM Track "
     "WHERE AlbumId=? WINDOW play AS (ORDER BY TrackId) ORDER BY TrackId LIMIT ?", [1, 1, 4], (4, 4, 20)),
    ("next artist bytes", "SELECT ArtistId,hex(lead(Name) OVER (ORDER BY ArtistId)) AS next_name "
     "FROM Artist WHERE ArtistId BETWEEN ? AND ? ORDER BY ArtistId", [5, 7], (3, 2, 3)),
    ("missing second song", "SELECT DISTINCT AlbumId,nth_value(Name,?) OVER w IS NULL missing "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? WINDOW w AS (PARTITION BY AlbumId ORDER BY TrackId "
     "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) ORDER BY AlbumId", [2, 1, 4], (4, 58, 3503)),
    ("reverse album", "SELECT i,first_value(pos) OVER w AS opening,last_value(pos) OVER w AS current_pos "
     "FROM (SELECT TrackId AS i,row_number() OVER (ORDER BY TrackId) pos FROM Track WHERE AlbumId=?) "
     "WINDOW w AS (ORDER BY pos DESC) ORDER BY current_pos DESC LIMIT ?", [1, 3], (3, 4, 20)),
]

WINDOW_FUNCTIONS = [
    ("previous title length", "SELECT TrackId,Name,length(lag(Name) OVER play) AS previous "
     "FROM Track WHERE AlbumId=? WINDOW play AS (ORDER BY TrackId) ORDER BY previous DESC,TrackId LIMIT ?",
     [1, 3], (3, 4, 20)),
    ("second title type", "SELECT DISTINCT AlbumId,typeof(nth_value(Name,?) OVER w) AS kind,"
     "length(nth_value(Name,?) OVER w) AS chars FROM Track WHERE AlbumId BETWEEN ? AND ? "
     "WINDOW w AS (PARTITION BY AlbumId ORDER BY TrackId ROWS BETWEEN UNBOUNDED PRECEDING "
     "AND UNBOUNDED FOLLOWING) ORDER BY AlbumId", [2, 2, 1, 2], (2, 58, 3503)),
    ("next artist", "SELECT ArtistId,upper(lead(Name,?,?) OVER w) AS next_name "
     "FROM Artist WINDOW w AS (ORDER BY ArtistId) ORDER BY ArtistId DESC LIMIT ?", [1, "end", 4], (4, 3, 275)),
    ("running invoice average", "SELECT InvoiceId,round(avg(Total) OVER (ORDER BY InvoiceId ROWS ? PRECEDING)) "
     "AS average FROM Invoice WHERE InvoiceId<=? ORDER BY InvoiceId", [2, 5], (5, 2, 5)),
]

FRAME_EXPRESSIONS = [
    ("second song", "SELECT DISTINCT AlbumId,first_value(Milliseconds/?) OVER w AS opener,"
     "nth_value(Milliseconds/?,?) OVER w AS second,last_value(Milliseconds/?) OVER w AS closer "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS BETWEEN UNBOUNDED PRECEDING "
     "AND UNBOUNDED FOLLOWING)", [1000, 1000, 2, 1000, 1], (1, 4, 20)),
    ("short set", "SELECT TrackId,nth_value(Milliseconds/?,?) OVER (ORDER BY TrackId) AS duration "
     "FROM Track WHERE AlbumId=?", [1000, 2, 2], (1, 4, 2)),
    ("seconds", "SELECT TrackId,first_value(Milliseconds/1000.0) OVER w AS opening,"
     "last_value(Milliseconds/1000.0) OVER w AS closing FROM Track WHERE AlbumId=? "
     "WINDOW w AS (ORDER BY TrackId ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) ORDER BY TrackId LIMIT ?",
     [1, 3], (3, 4, 20)),
    ("album minutes", "SELECT AlbumId,nth_value(sum(Milliseconds)/?,?) OVER (ORDER BY AlbumId) AS mins "
     "FROM Track GROUP BY AlbumId ORDER BY AlbumId LIMIT ?", [60000, 2, 4], (4, 58, 3503)),
]

FRAME_VALUES = [
    ("album bookends", """SELECT DISTINCT AlbumId,
  first_value(Name) OVER play AS opening,
  nth_value(Name, ?) OVER play AS second,
  last_value(Name) OVER play AS closing
FROM Track WHERE AlbumId = ?
WINDOW play AS (ORDER BY TrackId
  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)""", [2, 1], (1, 4, 20)),
    ("so far", "SELECT TrackId,Name,last_value(Name) OVER w,nth_value(Name,?) OVER w FROM Track "
     "WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId) ORDER BY TrackId LIMIT ?", [3, 1, 4], (4, 4, 20)),
    ("second longest", "WITH q(a,i,title,ms) AS (SELECT AlbumId,TrackId,Name,Milliseconds FROM Track) "
     "SELECT DISTINCT a,nth_value(title,?) OVER (PARTITION BY a ORDER BY ms DESC,i ROWS BETWEEN "
     "UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS pick FROM q ORDER BY a LIMIT ?", [2, 4], (4, 58, 3503)),
    ("short album", "SELECT Name,nth_value(Name,?) OVER w AS encore FROM Track WHERE AlbumId=? "
     "WINDOW w AS (ORDER BY TrackId RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) "
     "ORDER BY TrackId", [2, 2], (1, 4, 2)),
]

ORDER_COLLATIONS = [
    ("artist page", "SELECT ArtistId,Name FROM Artist ORDER BY Name COLLATE NOCASE,ArtistId LIMIT ? OFFSET ?",
     [5, 115], (5, 3, 275)),
    ("byte order", "SELECT ArtistId,Name FROM Artist ORDER BY Name COLLATE BINARY,ArtistId LIMIT ? OFFSET ?",
     [5, 115], (5, 3, 275)),
    ("title page", "SELECT TrackId,Name AS song FROM Track ORDER BY song COLLATE NOCASE,TrackId LIMIT ? OFFSET ?",
     [4, 717], (4, 58, 3503)),
    ("album credits", "SELECT TrackId,Composer FROM Track WHERE AlbumId=? "
     "ORDER BY Composer COLLATE RTRIM NULLS LAST,TrackId LIMIT ?", [1, 3], (3, 4, 20)),
    ("artist sample", "WITH q(i,s) AS (SELECT ArtistId,Name FROM Artist ORDER BY ArtistId LIMIT ?) "
     "SELECT i,s FROM q ORDER BY 2 COLLATE NOCASE DESC,i LIMIT ?", [100, 3], (3, 2, 100)),
    ("album pairs", "SELECT a.Name,b.Title FROM Artist a JOIN Album b ON a.ArtistId=b.ArtistId "
     "ORDER BY a.Name COLLATE NOCASE,b.Title COLLATE NOCASE,b.AlbumId LIMIT ?", [3], (3, 7, 622)),
    ("song counts", "SELECT Name,count(*) AS n FROM Track GROUP BY Name "
     "ORDER BY n DESC,Name COLLATE NOCASE,Name LIMIT ?", [5], (5, 58, 3503)),
]

WINDOW_COLLATIONS = [
    ("artists by name", "SELECT ArtistId,Name,lead(Name) OVER w AS following,row_number() OVER w AS n FROM Artist "
     "WHERE ArtistId>=? WINDOW w AS (ORDER BY Name COLLATE NOCASE,ArtistId) ORDER BY n LIMIT ?", [1, 5], (5, 3, 275)),
    ("case shifts", "SELECT ArtistId,Name,rank() OVER (ORDER BY Name COLLATE NOCASE) - "
     "rank() OVER (ORDER BY Name COLLATE BINARY) AS shift FROM Artist WHERE ArtistId>=? "
     "ORDER BY shift DESC,ArtistId LIMIT ?", [1, 4], (4, 3, 275)),
    ("album titles", "SELECT TrackId,Name,row_number() OVER (ORDER BY Name COLLATE NOCASE,TrackId) AS n "
     "FROM Track WHERE AlbumId=? ORDER BY n", [1], (10, 4, 20)),
    ("song versions", "SELECT TrackId,Name,count(*) OVER (PARTITION BY Name COLLATE NOCASE) AS versions "
     "FROM Track WHERE TrackId>=? ORDER BY versions DESC,TrackId LIMIT ?", [1, 5], (5, 58, 3503)),
    ("composer titles", "SELECT TrackId,Name,lag(Name) OVER w AS prior FROM Track WHERE AlbumId=? "
     "WINDOW w AS (PARTITION BY Composer COLLATE RTRIM ORDER BY Name COLLATE NOCASE,TrackId) ORDER BY TrackId",
     [8], (14, 4, 28)),
    ("artist order", "WITH q AS (SELECT ArtistId,Name FROM Artist ORDER BY ArtistId LIMIT ?) "
     "SELECT ArtistId,Name FROM q ORDER BY row_number() OVER (ORDER BY Name COLLATE NOCASE DESC,ArtistId) LIMIT ?",
     [100, 3], (3, 2, 100)),
]

PAIRED_WINDOWS = [
    ("either side", "SELECT TrackId,lag(Milliseconds,1,?) OVER play + lead(Milliseconds,1,?) OVER play AS around_ms "
     "FROM Track WHERE AlbumId=? WINDOW play AS (ORDER BY TrackId) ORDER BY around_ms DESC,TrackId",
     [0, 0, 1], (10, 4, 20)),
    ("duration spread", "SELECT DISTINCT max(Milliseconds) OVER () - min(Milliseconds) OVER () AS span "
     "FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
    ("local spread", "SELECT TrackId,max(Milliseconds) OVER w - min(Milliseconds) OVER w AS spread "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) "
     "ORDER BY spread DESC,TrackId LIMIT ?", [8, 1, 1, 3], (3, 4, 28)),
    ("price change", "SELECT InvoiceId,lead(Total) OVER w - lag(Total) OVER w AS change FROM Invoice "
     "WHERE CustomerId=? WINDOW w AS (ORDER BY InvoiceId) ORDER BY InvoiceId", [2], (7, 7, 14)),
    ("missing credits", "SELECT TrackId,count(*) OVER w - count(Composer) OVER w AS missing "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId ROWS ? PRECEDING) ORDER BY TrackId",
     [8, 2], (14, 4, 28)),
    ("rank shift", "WITH q AS (SELECT TrackId,Milliseconds,Bytes FROM Track ORDER BY TrackId LIMIT ?) "
     "SELECT TrackId,rank() OVER (ORDER BY Bytes DESC) - rank() OVER (ORDER BY Milliseconds DESC) AS shift "
     "FROM q ORDER BY shift DESC,TrackId LIMIT ?", [100, 5], (5, 3, 100)),
    ("album gaps", "SELECT AlbumId,lead(count(*)) OVER w - lag(count(*)) OVER w AS difference "
     "FROM Track GROUP BY AlbumId HAVING count(*)>=? WINDOW w AS (ORDER BY AlbumId) ORDER BY AlbumId LIMIT ?",
     [10, 6], (6, 10, 3503)),
    ("play order", "SELECT TrackId FROM Track WHERE AlbumId=? "
     "WINDOW play AS (ORDER BY TrackId) ORDER BY lead(Milliseconds) OVER play - lag(Milliseconds) OVER play DESC,TrackId LIMIT ?",
     [1, 3], (3, 4, 20)),
]

NEIGHBOR_INPUTS = [
    ("prior seconds", "SELECT TrackId,lag(Milliseconds / ?,1,Milliseconds / ?) OVER play AS prior_seconds "
     "FROM Track WHERE AlbumId=? WINDOW play AS (ORDER BY TrackId) ORDER BY TrackId", [1000, 1000, 1], (10, 4, 20)),
    ("jumps", """SELECT TrackId, Name, Milliseconds,
  lead(TrackId, Milliseconds / ?)
  OVER play AS destination
FROM Track WHERE AlbumId = ?
WINDOW play AS (ORDER BY TrackId)
ORDER BY TrackId""", [60000, 1], (10, 4, 20)),
    ("double speed", "SELECT TrackId,lead(Milliseconds / ?,1,?) OVER (ORDER BY TrackId) AS next_ms "
     "FROM Track WHERE AlbumId=? ORDER BY TrackId DESC LIMIT ?", [2, 0, 8, 5], (5, 4, 28)),
    ("next cue", "SELECT TrackId,lead(Milliseconds - ?,1,NULL) OVER (ORDER BY TrackId) AS cue_ms "
     "FROM Track WHERE AlbumId=? ORDER BY cue_ms DESC,TrackId LIMIT ?", [15000, 1, 4], (4, 4, 20)),
    ("invoice delta", "SELECT InvoiceId,Total-lag(Total,1,Total*?) OVER w AS change FROM Invoice "
     "WHERE CustomerId=? WINDOW w AS (ORDER BY InvoiceId) ORDER BY InvoiceId", [1, 2], (7, 7, 14)),
    ("previous minutes", "SELECT AlbumId,lag(sum(Milliseconds)/?,1,?) OVER (ORDER BY AlbumId) AS minutes "
     "FROM Track WHERE AlbumId BETWEEN ? AND ? GROUP BY AlbumId HAVING count(*)>=? ORDER BY AlbumId",
     [60000, 0, 1, 8, 10], (5, 58, 3503)),
    ("next album", "SELECT AlbumId,lead(count(*)*?,1,?) OVER (ORDER BY AlbumId) AS next_preview_ms "
     "FROM Track GROUP BY AlbumId ORDER BY AlbumId LIMIT ?", [30000, 0, 5], (5, 10, 3503)),
    ("playlist slots", "WITH q AS (SELECT TrackId,Milliseconds FROM Track ORDER BY TrackId LIMIT ?) "
     "SELECT TrackId,lead(Milliseconds / ?,TrackId%?,?) OVER (ORDER BY TrackId) AS pair_seconds "
     "FROM q ORDER BY TrackId LIMIT ?", [100, 1000, 2, 0, 6], (6, 3, 100)),
]

NEIGHBORS = [
    ("neighbors", """SELECT TrackId, Name,
  lag(Name) OVER play AS previous,
  lead(Name) OVER play AS next
FROM Track WHERE AlbumId = ?
WINDOW play AS (ORDER BY TrackId)
ORDER BY TrackId""", [1], (10, 4, 20)),
    ("track preview", "SELECT TrackId,Name,lag(Name,?,?) OVER w AS before,lead(Name,?,?) OVER w AS after "
     "FROM Track WHERE AlbumId=? WINDOW w AS (ORDER BY TrackId) ORDER BY TrackId LIMIT ? OFFSET ?",
     [2, "Start", 2, "End", 24, 4, 18], (4, 5, 46)),
    ("opening tracks", "WITH q(a,i,title,prev) AS (SELECT AlbumId,TrackId,Name,lag(TrackId) OVER "
     "(PARTITION BY AlbumId ORDER BY TrackId) FROM Track) SELECT a,i,title FROM q WHERE prev IS NULL "
     "ORDER BY a LIMIT ?", [4], (4, 58, 3503)),
    ("missing composer", "SELECT Name,lead(Composer,1,?) OVER w AS following FROM Track WHERE AlbumId=? "
     "WINDOW w AS (ORDER BY TrackId) ORDER BY TrackId DESC LIMIT ?", ["End", 8, 3], (3, 4, 28)),
]

JSON_READS = [
    ("album titles", "SELECT json_valid(j),json_type(j),json_array_length(j),json_type(j,?) "
     "FROM (SELECT json_group_array(Name) AS j FROM Track WHERE AlbumId=?)", ["$[0]", 1], (1, 4, 20)),
    ("no titles", "SELECT json_array_length(j),json_type(j,?) FROM "
     "(SELECT json_group_array(Name) AS j FROM Track WHERE AlbumId=?)", ["$[0]", 0], (1, 2, 0)),
    ("track IDs", "WITH q AS (SELECT json_group_array(TrackId) AS ids FROM Track WHERE AlbumId=?) "
     "SELECT json_array_length(ids),json_type(ids,?),json_type(ids,?) FROM q", [1, "$[9]", "$[10]"], (1, 2, 10)),
    ("track object", "SELECT json_type(j,?),json_type(j,?) FROM "
     "(SELECT json_group_object(CAST(TrackId AS TEXT),Name) AS j FROM Track WHERE AlbumId=?)", ["$.1", "$.2", 1], (1, 4, 20)),
]


CREDIT_DEFAULTS = [
    ("composer", "SELECT TrackId, coalesce(Composer, ?) AS credit FROM Track WHERE TrackId IN (?, ?, ?) "
     "ORDER BY TrackId", ["Uncredited", 1, 63, 64], (3, 3, 3)),
    ("customer companies", "SELECT CustomerId, ifnull(Company, ?) AS company FROM Customer ORDER BY CustomerId "
     "LIMIT ?", ["Individual", 5], (5, 2, 5)),
    ("no album", "SELECT a.ArtistId, ifnull(b.Title,'No album') AS title FROM Artist a LEFT JOIN Album b "
     "ON b.ArtistId=a.ArtistId WHERE b.AlbumId IS NULL ORDER BY a.ArtistId LIMIT ?", [3], (3, 7, 622)),
]


OUTER_TOTALS = [
    ("five largest customers", "WITH leaders AS (SELECT CustomerId,sum(Total) AS sales FROM Invoice "
     "GROUP BY CustomerId ORDER BY sales DESC,CustomerId LIMIT ?) SELECT sum(sales),avg(sales) FROM leaders", [5], (1, 10, 412)),
    ("next ten invoices", "SELECT sum(Total),count(*) FROM (SELECT Total FROM Invoice ORDER BY InvoiceId "
     "DESC LIMIT ? OFFSET ?) WHERE Total IS NOT NULL", [10, 10], (1, 3, 20)),
    ("empty page", "SELECT count(*),sum(Total),total(Total) FROM (SELECT Total FROM Invoice "
     "ORDER BY InvoiceId LIMIT ? OFFSET ?)", [10, 412], (1, 10, 412)),
    ("short sample", "SELECT concat(count(*),' tracks') AS caption FROM (SELECT Name FROM Track "
     "ORDER BY TrackId LIMIT ?)", [5], (1, 2, 5)),
]


MONEY = [
    ("invoices", "SELECT count(*),sum(Total) AS sales,avg(Total) AS mean FROM Invoice WHERE InvoiceId>=?", [1], (1, 10, 412)),
    ("top customers", "SELECT CustomerId,sum(Total) AS sales FROM Invoice GROUP BY CustomerId "
     "HAVING sales>? ORDER BY sales DESC,CustomerId LIMIT ?", [40, 5], (5, 10, 412)),
    ("line prices", "SELECT sum(UnitPrice),avg(UnitPrice),total(DISTINCT UnitPrice) FROM InvoiceLine WHERE InvoiceId<=?", [412], (1, 14, 2240)),
    ("no sales", "SELECT sum(Total),avg(Total),total(Total) FROM Invoice WHERE InvoiceId>?", [412], (1, 2, 0)),
]


LEFT_MATH = [
    ("room on the playlist", "SELECT ? - count(*) AS places FROM PlaylistTrack WHERE PlaylistId=?", [3500, 1], (1, 9, 0)),
    ("short albums", "SELECT AlbumId, ? - count(*) AS places FROM Track GROUP BY AlbumId "
     "HAVING places>? ORDER BY places DESC,AlbumId LIMIT ?", [12, 9, 5], (5, 10, 3503)),
    ("plays per hour", "SELECT AlbumId, ? / sum(Milliseconds) AS plays FROM Track GROUP BY AlbumId "
     "ORDER BY plays DESC,AlbumId LIMIT ?", [3600000, 5], (5, 58, 3503)),
]


AGGREGATES = [
    ("composer gaps", "SELECT count(*) AS tracks,count(Composer)=count(*) AS complete,"
     "count(*)-count(Composer) AS missing FROM (SELECT Composer FROM Track ORDER BY TrackId LIMIT ?)",
     [100], (1, 3, 100)),
    ("nested request totals", "SELECT count(*) AS requests,count(DISTINCT w.id)=count(*) AS unique_positions,"
     "count(t.Name)=count(*) AS complete,count(*)-count(t.Name) AS missing "
     "FROM (SELECT id,atom FROM json_tree(?)) w LEFT JOIN Track t ON t.TrackId=w.atom "
     "WHERE w.atom IS NOT NULL", ['{"disc":[[54,2],[54,9999]]}'], (1, 3, 2)),
    ("track lists by size", "SELECT AlbumId,count(*) AS tracks FROM Track GROUP BY AlbumId "
     "ORDER BY ? * length(group_concat(Name,', ')),AlbumId LIMIT ?", [-1, 3], (3, 58, 3503)),
    ("genres by duration", "SELECT GenreId FROM Track GROUP BY GenreId "
     "ORDER BY ? * sum(Milliseconds),GenreId LIMIT ?", [-1, 3], (3, 58, 3503)),
    ("long averages", "SELECT AlbumId,count(*) AS tracks,round(avg(Milliseconds)) AS mean_ms FROM Track "
     "GROUP BY AlbumId HAVING tracks>=? AND avg(Milliseconds)>? ORDER BY avg(Milliseconds) DESC,AlbumId LIMIT ?",
     [10, 300000, 3], (3, 58, 3503)),
    ("half a millisecond", "SELECT total(Milliseconds) AS ms,round(avg(Milliseconds)) AS mean_ms "
     "FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
    ("empty total", "SELECT total(Milliseconds) AS ms,round(avg(Milliseconds)) AS mean_ms "
     "FROM Track WHERE AlbumId=?", [999], (1, 2, 0)),
    ("widest span", "SELECT AlbumId,max(Milliseconds)-min(Milliseconds) AS spread FROM Track "
     "GROUP BY AlbumId ORDER BY spread DESC,AlbumId LIMIT ?", [3], (3, 58, 3503)),
    ("signed difference", "SELECT min(Milliseconds) + -max(Milliseconds) AS difference "
     "FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
    ("long albums", "SELECT AlbumId,sum(Milliseconds)/60000 AS minutes FROM Track GROUP BY AlbumId "
     "HAVING sum(Milliseconds)/60000>=? ORDER BY minutes DESC,AlbumId LIMIT ?", [90, 3], (3, 58, 3503)),
    ("missing composers", "SELECT GenreId,count(*)-count(Composer) AS missing FROM Track "
     "GROUP BY GenreId ORDER BY missing DESC,GenreId LIMIT ?", [4], (4, 58, 3503)),
    ("mean length", "SELECT sum(Milliseconds)/count(*) AS mean_ms FROM Track WHERE AlbumId=?", [1], (1, 4, 20)),
]


# Both sides of a filter can be absent from the result. In the customer
# self join the strict inequality must keep each unordered pair just once.
COLUMN_FILTERS = [
    ("self-titled albums", "SELECT a.Name,b.AlbumId FROM Artist a JOIN Album b ON a.ArtistId=b.ArtistId "
     "WHERE a.Name=b.Title ORDER BY b.AlbumId LIMIT ?", [5], (5, 7, 622)),
    ("customer pairs", "SELECT count(*) AS pairs FROM Customer a JOIN Customer b ON a.Country=b.Country "
     "WHERE a.CustomerId<b.CustomerId", [], (1, 6, 118)),
    ("remote managers", "SELECT e.FirstName,m.FirstName FROM Employee e JOIN Employee m ON e.ReportsTo=m.EmployeeId "
     "WHERE e.City<>m.City ORDER BY e.EmployeeId", [], (4, 2, 11)),
]


# Keep outer windows after inner ordering, grouping and filtering.
DERIVED = [
    ("outer credits", "SELECT credited,count(*) AS tracks FROM (SELECT Composer=? AS credited FROM Track) q "
     "GROUP BY credited ORDER BY credited", ["AC/DC"], (3, 58, 3503)),
    ("album sizes", "WITH albums AS (SELECT AlbumId,count(*) AS tracks FROM Track GROUP BY AlbumId) "
     "SELECT tracks,count(*) AS albums FROM albums GROUP BY tracks ORDER BY albums DESC,tracks LIMIT ?",
     [3], (3, 10, 3503)),
    ("genre window", "SELECT GenreId,count(*) AS tracks FROM (SELECT GenreId FROM Track "
     "ORDER BY TrackId LIMIT ? OFFSET ?) q GROUP BY GenreId HAVING count(*)>? ORDER BY tracks DESC,GenreId",
     [100, 10, 1], (4, 3, 110)),
    ("large albums", "WITH sizes AS (SELECT AlbumId,count(*) AS tracks FROM Track "
     "GROUP BY AlbumId ORDER BY AlbumId) SELECT AlbumId,tracks FROM sizes WHERE tracks>=? LIMIT ? OFFSET ?",
     [20, 5, 1], (5, 10, 3503)),
    ("early titles", "SELECT TrackId,Name FROM (SELECT TrackId,Name FROM Track ORDER BY TrackId LIMIT ?) q "
     "WHERE q.Name LIKE ? LIMIT ?", [100, "B%", 4], (4, 2, 31)),
    ("longest early tracks", "SELECT TrackId,Name FROM (SELECT TrackId,Name,Milliseconds FROM Track "
     "ORDER BY TrackId LIMIT ?) q WHERE q.Name LIKE ? ORDER BY q.Milliseconds DESC,TrackId LIMIT ?",
     [100, "B%", 4], (4, 3, 100)),
    ("album leaders", "WITH leaders AS (SELECT AlbumId,count(*) AS tracks FROM Track GROUP BY AlbumId "
     "ORDER BY tracks DESC,AlbumId LIMIT ?) SELECT AlbumId,tracks FROM leaders ORDER BY AlbumId",
     [5], (5, 10, 3503)),
    ("early genres", "SELECT DISTINCT GenreId FROM (SELECT GenreId FROM Track ORDER BY TrackId LIMIT ?) "
     "ORDER BY GenreId", [100], (4, 3, 100)),
    ("nested page", "SELECT * FROM (SELECT TrackId,Name FROM Track ORDER BY TrackId LIMIT ? OFFSET ?) q "
     "LIMIT ? OFFSET ?", [100, 10, 4, 3], (4, 2, 17)),
]


def artists(read):
    # Verify every dot, including the missing side of each unmatched row.
    # Check the counts independently of the listing and keep only matches.
    plans = []
    hits = None
    for mode in ("LEFT", "RIGHT", "FULL"):
        for clause in ("AND", "WHERE"):
            source = (f"FROM Artist a {mode} JOIN Album b\n  ON a.ArtistId = b.ArtistId\n"
                      f"{clause} a.Name = b.Title")
            totals = ("SELECT count(DISTINCT a.ArtistId) AS artists,count(b.AlbumId) AS albums,"
                      "count(*) AS result_rows " + source)
            listing = ("SELECT a.ArtistId, a.Name,\n       b.AlbumId, b.Title\n" + source +
                       "\nORDER BY a.ArtistId, b.AlbumId")
            left = 275 if mode != "RIGHT" and clause == "AND" else 11
            right = 347 if mode != "LEFT" and clause == "AND" else 11
            count = left + right - 11
            if read(totals, 1) != [[left, right, count]]:
                raise ValueError(f"wrong artist or album count for {source}")
            rows = read(listing, count)
            matches = [[i, j, name] for i, name, j, _ in rows if i is not None and j is not None]
            if hits is None:
                hits = matches
            if len(matches) != 11 or matches != hits:
                raise ValueError(f"unexpected self-titled albums for {source}")
            for i, name, j, title in rows:
                if (i is None) != (name is None) or (j is None) != (title is None):
                    raise ValueError(f"missing name or title for {source}")
                if i is not None and j is not None and name != title:
                    raise ValueError(f"unmatched album in {source}")
            for slot, hit_slot, size in ((0, 0, left), (2, 1, right)):
                ids = sorted(row[slot] for row in rows if row[slot] is not None)
                expected = sorted(row[hit_slot] for row in hits) if size == 11 else list(range(1, size + 1))
                if ids != expected:
                    raise ValueError(f"unexpected IDs for {source}")
            plans.append({"join": mode, "filter": clause, "sql": listing,
                          "artists": left, "albums": right, "rows": count})
            print(f"outer join · {mode} · {clause} · {left} artists · {right} albums · {count} rows", flush=True)
    return {"plans": plans, "hits": hits}


SPELLING = """SELECT TrackId, Name,
  count(*) OVER folded, min(TrackId) OVER folded,
  count(*) OVER exact, min(TrackId) OVER exact
FROM Titles WHERE TrackId >= ?
WINDOW folded AS (PARTITION BY Name),
       exact AS (PARTITION BY Name COLLATE BINARY)
ORDER BY TrackId"""


def title_snapshot(db, folder, *, indexed=False):
    # Keep the original BINARY order for range seeks. Only the separate
    # spelling comparison changes the declaration to NOCASE.
    path = folder / ("indexed.db" if indexed else "titles.db")
    order = "BINARY" if indexed else "NOCASE"
    with closing(sqlite3.connect(path)) as copy:
        copy.executescript(f"""PRAGMA page_size=4096;
            CREATE TABLE Titles(TrackId INTEGER PRIMARY KEY, Name TEXT COLLATE {order});""")
        copy.executemany("INSERT INTO Titles VALUES(?,?)", db.execute("SELECT TrackId,Name FROM Track ORDER BY TrackId"))
        if indexed:
            copy.execute("CREATE INDEX by_title ON Titles(Name)")
        copy.commit()
    return path


# Five different tracks share each endpoint. Reverse order must reverse
# the TrackId tie breaker too, including when OFFSET splits that run.
TITLE_LOW, TITLE_HIGH = "The Number Of The Beast", "The Trooper"
TITLE_PAGE = ("SELECT Name,TrackId FROM Titles WHERE Name BETWEEN ? AND ? "
              "ORDER BY Name{0},TrackId{0} LIMIT ? OFFSET ?")
TITLE_RANGES = [
    ("first titles", TITLE_PAGE.format(""), [TITLE_LOW, TITLE_HIGH, 7, 0], (7, 2, 7)),
    ("reverse titles", TITLE_PAGE.format(" DESC"), [TITLE_LOW, TITLE_HIGH, 7, 2], (7, 2, 9)),
    ("one title", TITLE_PAGE.format(""), [TITLE_HIGH, TITLE_HIGH, 5, 0], (5, 2, 5)),
    ("reversed bounds", TITLE_PAGE.format(""), [TITLE_HIGH, TITLE_LOW, 5, 0], (0, 2, 0)),
    ("repeated titles", "SELECT Name,count(*) AS tracks FROM Titles WHERE Name BETWEEN ? AND ? "
                        "GROUP BY Name HAVING tracks>=? ORDER BY Name", [TITLE_LOW, TITLE_HIGH, 2], (3, 2, 57)),
    ("title count", "SELECT count(*) AS tracks FROM Titles WHERE Name BETWEEN ? AND ?", [TITLE_LOW, TITLE_HIGH], (1, 2, 0)),
]


# A space and '!' are consecutive bytes. This includes exactly titles
# beginning with 'The ' under BINARY. Exclude the first hit by ID below.
TITLE_PREFIX = ["The ", "The!"]
TITLE_COUNTS = {
    f"titles {left} {right}": (left, right)
    for left in (">=", ">") for right in ("<=", "<")
}
TITLE_INTERVALS = [
    (name, f"SELECT count(*) AS tracks FROM Titles WHERE Name{left}? AND Name{right}?",
     [TITLE_LOW, TITLE_HIGH], (1, 2, 0)) for name, (left, right) in TITLE_COUNTS.items()
] + [
    ("prefix count", "SELECT count(*) AS tracks FROM Titles WHERE Name>=? AND Name<?", TITLE_PREFIX, (1, 3, 0)),
    ("prefix page", "SELECT Name,TrackId FROM Titles WHERE Name>=? AND Name<? ORDER BY Name,TrackId LIMIT 5",
                    TITLE_PREFIX, (5, 2, 5)),
    ("prefix groups", "SELECT Name,count(*) AS tracks FROM Titles WHERE Name<? AND Name>=? "
                      "GROUP BY Name ORDER BY Name DESC LIMIT 5", TITLE_PREFIX[::-1], (5, 3, 210)),
    ("prefix exclusion", "SELECT Name,count(*) AS tracks FROM Titles WHERE Name>=? AND Name<? AND TrackId!=? "
                         "GROUP BY Name ORDER BY Name LIMIT 5", [*TITLE_PREFIX, 2887], (5, 3, 210)),
    ("skip first track", "SELECT Name,TrackId FROM Titles WHERE Name>=? AND Name<? AND TrackId!=? "
                         "ORDER BY Name,TrackId LIMIT 5", [*TITLE_PREFIX, 2887], (5, 2, 6)),
    ("remaining tracks", "SELECT count(*) AS tracks FROM Titles WHERE Name>=? AND Name<? AND TrackId!=?",
                         [*TITLE_PREFIX, 2887], (1, 3, 210)),
    ("skip IDs", "SELECT Name,TrackId FROM Titles WHERE Name>=? AND Name<? AND (TrackId<? OR TrackId>?) "
                 "ORDER BY Name,TrackId LIMIT 5", [*TITLE_PREFIX, 1260, 1440], (5, 2, 9)),
    ("skip one copy", "SELECT Name,TrackId FROM Titles WHERE TrackId!=? AND Name<=? AND Name>? "
                      "ORDER BY Name DESC,TrackId DESC LIMIT 5 OFFSET 2", [1322, TITLE_HIGH, TITLE_LOW], (5, 2, 8)),
]


# An independent check of the pages. Subtract cumulative counts at
# the two endpoints, including and excluding the five equal recordings.
TITLE_CUTS = [(f"{op} {end}", f"SELECT count(*) AS tracks FROM Titles WHERE Name{op}?", [end])
              for end in (TITLE_LOW, TITLE_HIGH) for op in ("<", "<=")]


def check_title_ranges(app, env, node, source):
    with TemporaryDirectory() as tmp:
        path = title_snapshot(source, Path(tmp), indexed=True)
        before = corpus.fingerprint(path)
        image = path.read_bytes()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
            cuts = []
            for name, sql, params in TITLE_CUTS:
                seen = []
                answer, _ = measure(app, env, node, db, path, image, sql, params, seen)
                if not answer or seen != [(roots["by_title"], 19, 0)]:
                    raise ValueError(f"unexpected title cutoff {name}: {seen}")
                cuts.append(answer["rows"][0][0])
            if cuts != [3000, 3005, 3052, 3057]:
                raise ValueError(f"review duplicate title endpoints: {cuts}")
            # The upper title occurs five times. Adding COUNT changes the tie winner.
            for cols, decoded in (("TrackId,max(Name) AS title", 1),
                                  ("TrackId,max(Name) AS title,count(*) AS tracks", 57)):
                sql = f"SELECT {cols} FROM Titles INDEXED BY by_title WHERE Name BETWEEN ? AND ?"
                seen = []
                answer, _ = measure(app, env, node, db, path, image, sql, [TITLE_LOW, TITLE_HIGH], seen)
                if not answer or seen != [(roots["by_title"], 2, decoded)]:
                    raise ValueError(f"unexpected title winner: {answer}, {seen}")
                print(f"Title winner · {decoded} entries · {answer['rows']}")
            runs = []
            for name, sql, params, (rows, pages, decoded) in TITLE_RANGES + TITLE_INTERVALS:
                reference = None
                for hint in (" NOT INDEXED", " INDEXED BY by_title", ""):
                    query = sql.replace("FROM Titles", "FROM Titles" + hint)
                    seen = []
                    answer, cost = measure(app, env, node, db, path, image, query, params, seen)
                    if hint == " NOT INDEXED":
                        reference = answer
                        plan = (roots["Titles"], 22, 3503)
                    else:
                        plan = (roots["by_title"], pages, decoded)
                    if answer != reference or seen != [plan] or cost["rows"] != rows:
                        raise ValueError(f"review {name}{hint}: {answer}, {seen}")
                if name == "title count" and answer["rows"] != [[cuts[3] - cuts[0]]]:
                    raise ValueError("cumulative title counts disagree with BETWEEN")
                if name in TITLE_COUNTS:
                    left, right = TITLE_COUNTS[name]
                    expected = cuts[3 if right == "<=" else 2] - cuts[0 if left == ">=" else 1]
                    if answer["rows"] != [[expected]]:
                        raise ValueError(f"cumulative title counts disagree with {name}")
                    runs.append({"left": left, "right": right, "tracks": answer["rows"][0][0]})
                if name == "prefix count" and answer["rows"] != [[210]]:
                    raise ValueError("review the number of titles starting with 'The '")
                print(f"title range · {name} · {cost} · scan and forced index agree", flush=True)
            replay = {"low": TITLE_LOW, "high": TITLE_HIGH, "runs": runs}
            if replay != json.loads((ROOT / "site/intervals.json").read_text()):
                raise ValueError("review the four title counts in site/intervals.json")
        if corpus.fingerprint(path) != before or any(path.parent.glob(path.name + "-*")):
            raise ValueError("indexed titles snapshot changed")


def spelling_rows(rows):
    # SQLite supplies the first track ID of each partition. Keep it in
    # the demo so the browser never has to emulate either comparator.
    changed = [row for row in rows if row[2] != row[4]]
    if len(rows) != 3503 or len(changed) != 20 or len({row[3] for row in changed}) != 8:
        raise ValueError("changed title partitions")
    return {"sql": SPELLING, "params": [1], "rows": changed}


def check_spellings(app, env, node, source):
    with TemporaryDirectory() as tmp:
        path = title_snapshot(source, Path(tmp))
        before = corpus.fingerprint(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            answer, cost = measure(app, env, node, db, path, path.read_bytes(), SPELLING, [1])
            if not answer or spelling_rows(answer["rows"]) != json.loads((ROOT / "site/spelling.json").read_text()):
                raise ValueError("review the title groups in site/spelling.json")
        if cost != {"rows": 3503, "pages": 22, "decoded": 3503}:
            raise ValueError(f"changed title scan: {cost}")
        if before != corpus.fingerprint(path):
            raise ValueError("changed titles snapshot")
        print(f"title spellings · {cost} · 20 recordings in eight groups", flush=True)


def run(app, env):
    path = corpus.chinook()
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    node = consumer(app, env)
    requests = json.loads((ROOT / "site/catalogue.json").read_text())
    if len(requests) != 16 or len({r["name"] for r in requests}) != 16:
        raise ValueError("catalogue case list changed")
    supported = {r["name"] for r in requests if r["matched"]}
    published = json.loads((ROOT / "site/rows.json").read_text())
    if set(published) != supported:
        raise ValueError("expected published results for every supported request")
    passed = set()
    changes = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for request in requests:
            name, sql, params = request["name"], request["sql"], request["params"]
            # Even the pending requests must remain valid and return useful rows.
            if (db.execute(sql, params).fetchone() is None) != (name == "missing track"):
                raise ValueError(f"unexpected example data for {name}")
            answer, actual = measure(app, env, node, db, path, image, sql, params)
            ok = answer is not None
            detail = ""
            if ok:
                passed.add(name)
                if name in published and json.dumps(answer, sort_keys=True) != json.dumps(published[name], sort_keys=True):
                    raise ValueError(f"published rows changed for {name}")
                detail = f" · {actual['pages']} pages · {actual['decoded']} decoded"
                if request.get("work") != actual:
                    changes[name] = actual
                if name == "long songs":
                    for hint, pages, decoded in (("NOT INDEXED", 58, 3503), ("INDEXED BY IFK_TrackAlbumId", 4, 20)):
                        query = sql.replace("FROM Track WHERE", f"FROM Track {hint} WHERE")
                        check, cost = measure(app, env, node, db, path, image, query, params)
                        if check != answer or cost != {"rows": 4, "pages": pages, "decoded": decoded}:
                            raise ValueError(f"long songs changed for {hint}: {check}, {cost}")
            print(f"{'match' if ok else 'refused':8} {name}{detail}", flush=True)
        for name, sql, params in EXISTENCE:
            answer, actual = measure(app, env, node, db, path, image, sql, params)
            if not answer or not answer["rows"]:
                raise ValueError(f"missing EXISTS results for {name}")
            print(f"exists · {name} · {actual} · first {answer['rows'][0]}", flush=True)
            if name == "tracks never sold":
                if answer["rows"] != [[1519]] or actual != {"rows": 1, "pages": 17, "decoded": 5743}:
                    raise ValueError(f"automatic anti-join changed: {answer}, {actual}")
                plans = []
                for outer, inner, visits in (
                    ("NOT INDEXED", "NOT INDEXED", 72),
                    ("NOT INDEXED", "INDEXED BY IFK_InvoiceLineTrackId", 65),
                    ("INDEXED BY IFK_TrackAlbumId", "INDEXED BY IFK_InvoiceLineTrackId", 17),
                ):
                    query = sql.replace("FROM Track t", f"FROM Track t {outer}")
                    query = query.replace("FROM InvoiceLine i", f"FROM InvoiceLine i {inner}")
                    alternate, cost = measure(app, env, node, db, path, image, query, params)
                    if alternate != answer or cost != dict(actual, pages=visits):
                        raise ValueError(f"unsold count changed under {outer}, {inner}: {cost}")
                    plans.append({"sql": query, "pages": visits})
                    print(f"  {outer} · {inner} · {cost}")
                plans.append({"sql": sql, "pages": actual["pages"]})
                example = {"unsold": answer["rows"][0][0], "decoded": actual["decoded"], "plans": plans}
                if example != json.loads((ROOT / "site/unsold.json").read_text()):
                    raise ValueError(f"review changed plans in site/unsold.json: {example}")
        # The group key (album) is different from the member key (genre).
        # A long recording in another album must never help this track.
        for op, count in (("IN", 520), ("NOT IN", 2983)):
            sql = (f"SELECT count(*) AS tracks FROM Track t WHERE t.GenreId {op} "
                   "(SELECT s.GenreId FROM Track s WHERE s.AlbumId=t.AlbumId AND s.Milliseconds>=?)")
            answer, cost = measure(app, env, node, db, path, image, sql, [600000])
            if not answer or answer["rows"] != [[count]] or cost != {"rows": 1, "pages": 116, "decoded": 7006}:
                raise ValueError(f"correlated {op} changed: {answer}, {cost}")
            print(f"album and genre · {op} · {count} tracks · {cost}", flush=True)

        check_spellings(app, env, node, db)
        check_title_ranges(app, env, node, db)

        def artist_rows(sql, count):
            answer, cost = measure(app, env, node, db, path, image, sql, [])
            if not answer or cost != {"rows": count, "pages": 7, "decoded": 622}:
                raise ValueError(f"self-titled album join changed for {sql}: {cost}")
            return answer["rows"]

        if artists(artist_rows) != json.loads((ROOT / "site/artists.json").read_text()):
            raise ValueError("review the self-titled albums in site/artists.json")
        results = credits(lambda sql, ids, roots: measure(app, env, node, db, path, image, sql, ids, roots), db)
        if results != json.loads((ROOT / "site/credits.json").read_text()):
            raise ValueError("review track credits and work per table in site/credits.json")
        print("11 credit queries · each table and every track matched the demo", flush=True)
        titles = title_totals(lambda sql, params: measure(app, env, node, db, path, image, sql, params))
        if titles != json.loads((ROOT / "site/totals.json").read_text()):
            raise ValueError("review title sums in site/totals.json")
        plans = limits(lambda sql, params: measure(app, env, node, db, path, image, sql, params), db)
        if plans != json.loads((ROOT / "site/limits.json").read_text()):
            raise ValueError("review the track IDs and work per LIMIT in site/limits.json")
        print("14 LIMIT runs · scan and title order · rows and page visits match the demo", flush=True)
        root = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        sequences = {}
        track_matches = {}
        credit_matches = {}
        count_scans = []
        search = []
        lengths = []
        titles_seen = {}
        recordings = {}
        slots = []
        counts = [(root[name], pages, db.execute(f"SELECT count(*) FROM {name}").fetchone()[0])
                  for name, pages in zip(TABLES, (4, 3, 3, 1, 1, 10, 14, 1, 1, 24, 58))]
        only_pages = [(r, p, 0) for r, p, _ in counts]
        album_lookup = [(root["IFK_TrackAlbumId"], 2, 10), (root["Track"], 2, 10)]
        sequence_reads = {
            **{name: [(root["IFK_TrackAlbumId"], 2, n // 2), (root["Track"], 2, n // 2)]
               for name, _, _, (_, _, n) in DOWNLOADS},
            **{f"one track {k}": [(root["Track"], 2, 1), (root["Album"], 2, 1)] for k in MATCH_IDS},
            **{f"any album {k}": [(root["Track"], 58, 3503), (root["Album"], 4, 347)] for k in MATCH_IDS},
            "size difference": [(root["Track"], 2, 1), (root["Track"], 2, 1)],
            **{name: [(root["Track"], 2, 11)] * 2 for name, _, _, _ in CREDIT_PAIRS},
            "compare credits": [(root["Track"], 2, 11)] * 2,
            **{"compact " + title: [(root["Track"], 58, 3503), (root["Album"], 2, rows)]
               for title, _, _, (rows, _, _) in RECORDINGS[:3]},
            **{name: [(root["IFK_TrackAlbumId"], 10, 3503)]
               for name, *_ in ALBUM_PAGES if name != "album size scan"},
            "album size scan": [(root["Track"], 58, 3503)],
            **{name: [(root["IFK_TrackAlbumId"], pages, decoded)]
               for name, _, _, (_, pages, decoded) in
               ALBUM_RANGES + TRACK_FILTERS + ALBUM_TOTALS + IMPORT_SUMMARIES + IMPORT_BOUNDS
               + NEXT_ID_TESTS + HIDDEN_FILTERS + IMPORT_PAIRS + IMPORT_CHOICES + IMPORT_LOGIC
               + IMPORT_TRUTH + ALBUM_KEYS + UNIQUE_TRACKS + ALBUM_BANDS + ALBUM_PICKS},
            **{name: [(root["Invoice"], 10, 412)] for name, *_ in INVOICE_KEYS + COUNTRY_BANDS + BILLING_FLAGS},
            **{name: [(root["Track"], 58, 3503)] for name, *_ in CREDIT_COUNTS + CREDIT_LOGIC + CREDIT_TRUTH},
            "both counts index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "both counts scan": [(root["Track"], 58, 3503)],
            "resume scan": [(root["Track"], 58, 3503)],
            "resume index": [(root["IFK_TrackAlbumId"], 6, 27)],
            **{name: [(root["Track" if sql == ID_GROUPS else "IFK_TrackAlbumId"], pages, decoded)]
               for name, sql, _, (_, pages, decoded) in IMPORT_CHECKS},
            "unfinished index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "unfinished scan": [(root["Track"], 58, 3503)],
            "import share scan": [(root["Track"], 58, 3503)],
            "import share index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "tracks left": [(root["IFK_TrackAlbumId"], 2, 76)],
            "tracks left index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "tracks left scan": [(root["Track"], 58, 3503)],
            "past the last album": [(root["IFK_TrackAlbumId"], 2, 0)],
            "picked track share": [(root["IFK_TrackAlbumId"], 6, 25)],
            "first four tracks": [(root["Track"], 2, 4)],
            "first four index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "unique albums": [(root["IFK_TrackAlbumId"], 10, 3503)],
            "unique albums index": [(root["IFK_TrackAlbumId"], 10, 3503)],
            "unique albums scan": [(root["Track"], 58, 3503)],
            "new tracks scan": [(root["Track"], 58, 3503)],
            "comparison scan": [(root["Track"], 58, 3503)],
            "comparison index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "track shares scan": [(root["Track"], 58, 3503)],
            "track shares index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "answers scan": [(root["Track"], 58, 3503)],
            "answers index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "new tracks index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "remaining tracks scan": [(root["Track"], 58, 3493)],
            "remaining tracks index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "first albums scan": [(root["Track"], 58, 3503)],
            "first albums index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "track bounds scan": [(root["Track"], 58, 3503)],
            "track bounds index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "album CTE": [(root["IFK_TrackAlbumId"], 2, 76)],
            "album lag scan": [(root["Track"], 58, 3503)],
            "album lag index": [(root["IFK_TrackAlbumId"], 2, 76)],
            "rank albums": [(root["IFK_TrackAlbumId"], 10, 3503)],
            "running tracks": [(root["IFK_TrackAlbumId"], 10, 3503)],
            "tracks per genre": [(root["IFK_TrackGenreId"], 13, 2133)],
            "album length auto": album_lookup, "album length index": album_lookup,
            "album length scan": [(root["Track"], 58, 3503)],
            "column counts": counts, "all table counts": only_pages, "label counts": only_pages,
            "largest tables": only_pages, "smallest tables": only_pages,
            "first album only": [(root["IFK_TrackAlbumId"], 2, 4), (root["Track"], 2, 4)],
            "two releases": album_lookup + [(root["IFK_TrackAlbumId"], 2, 2), (root["Track"], 2, 2)],
            "album sequence": [(root["Track"], 58, 3503), (root["Album"], 2, 1)],
            "indexed sequence": album_lookup + [(root["Album"], 2, 1)],
        }
        winners = {}
        album_results = {}
        filter_results = {}
        supplemental_groups = (("columns", COLUMN_FILTERS), ("derived", DERIVED),
                               ("arithmetic", AGGREGATES), ("aliases", ALIASES), ("length", LENGTHS),
                               ("wrapped", WRAPPED), ("comparisons", COMPARISONS), ("remainders", REMAINDERS),
                               ("join results", JOIN_RESULTS), ("nested", NESTED), ("CASE", CASE_FILTERS),
                               ("batch", BATCHES), ("NULL order", NULL_ORDER), ("tables", MULTI_TABLE),
                               ("left operand", LEFT_MATH), ("prices", MONEY), ("outer totals", OUTER_TOTALS),
                               ("fallbacks", CREDIT_DEFAULTS), ("patterns", TITLE_PATTERNS),
                               ("prices", PRICE_FILTERS), ("stored patterns", STORED_PATTERNS),
                               ("JSON reads", JSON_READS), ("window", LEADERS + RUNNING + SHARED + NAMED),
                               ("result windows", RESULT_WINDOWS), ("ordered windows", ORDER_WINDOWS),
                               ("frames", FRAME_WINDOWS), ("distributions", DISTRIBUTIONS),
                               ("multiple windows", MULTIPLE_WINDOWS), ("neighbors", NEIGHBORS),
                               ("neighbor inputs", NEIGHBOR_INPUTS), ("window functions", WINDOW_FUNCTIONS),
                               ("paired windows", PAIRED_WINDOWS), ("window literals", WINDOW_LITERALS),
                               ("joined windows", JOIN_WINDOWS), ("conditional windows", CASE_WINDOWS),
                               ("union all", UNION_ALL + COUNT_PAGES),
                               ("tagged", TAGGED),
                               ("ordered union", ORDERED_UNION), ("title sets", TITLE_SETS),
                               ("mixed sets", MIXED_TITLES), ("compound pages", SET_PAGES),
                               ("table counts", INVENTORIES), ("recordings", RECORDINGS), ("radio", RADIO),
                               ("numeric filters", NUMERIC_FILTERS), ("parentheses", PARENTHESES),
                               ("downloads", DOWNLOADS), ("composers", COMPOSERS), ("credit flags", FLAGS),
                               ("billing states", STATES), ("credit pairs", CREDIT_PAIRS),
                               ("comparison flags", COMPARISON_FLAGS), ("length flags", LENGTH_FLAGS),
                               ("range flags", RANGE_FLAGS),
                               ("playlist picks", LIST_FLAGS), ("playlist lengths", PAIR_FLAGS),
                               ("playlist combinations", DISTINCT_FLAGS), ("album sizes", ALBUM_PAGES),
                               ("membership", MEMBERSHIP),
                               ("window collations", WINDOW_COLLATIONS), ("result collations", ORDER_COLLATIONS),
                               ("frame values", FRAME_VALUES + FRAME_EXPRESSIONS), ("moving", MOVING),
                               ("grouped windows", GROUP_WINDOWS), ("rolling", DURATIONS),
                               ("moving extrema", EXTREMA), ("window filters", FILTERS),
                               ("window arithmetic", WINDOW_MATH), ("frame offsets", FRAME_OFFSETS),
                               ("labels", LABELS), ("group labels", GROUP_LABELS), ("winners", WINNERS), ("prefixes", PREFIXES),
                               ("group cases", GROUP_CASES), ("outer joins", OUTER_JOINS), ("clocks", CLOCKS),
                               ("aggregate filters", AGGREGATE_FILTERS), ("join filters", JOIN_FILTERS))
        # Root checks use a single namespace across all groups. Validate
        # those names before starting hundreds of CLI and SDK comparisons.
        seen_groups = set()
        owners = {}
        for group, queries in supplemental_groups:
            if id(queries) in seen_groups:
                raise ValueError(f"repeated catalogue group {group}")
            seen_groups.add(id(queries))
            for name, *_ in queries:
                if name not in sequence_reads:
                    continue
                if name in owners:
                    raise ValueError(f"duplicate scan check for {name} in {owners[name]} and {group}")
                owners[name] = group
        if owners.keys() != sequence_reads.keys():
            raise ValueError(f"missing scan checks: {sequence_reads.keys() - owners.keys()}")
        for group, queries in supplemental_groups:
            for name, sql, params, expected in queries:
                roots = [] if name in sequence_reads else None
                answer, cost = measure(app, env, node, db, path, image, sql, params, roots)
                if roots is not None:
                    if roots != sequence_reads[name]:
                        raise ValueError(f"unexpected roots for {group}/{name}: {roots}")
                    sequences[name] = answer
                    if name in ("column counts", "all table counts"):
                        count_scans.append(roots)
                if not answer or (cost["rows"], cost["pages"], cost["decoded"]) != expected:
                    raise ValueError(f"{group} request changed for {name}: {answer}, {cost}")
                replay_file = name if name in ("neighbors", "around", "changes", "jumps") else None
                if sql == PLAYLIST_LENGTHS:
                    lengths.append({"params": params, "rows": answer["rows"]})
                if sql == AIRTIME:
                    if any(row[3] + row[4] != params[0] or row[4] < 0 for row in answer["rows"]):
                        raise ValueError(f"invalid remaining airtime for {name}")
                    slots.append({"ms": params[0], "rows": answer["rows"]})
                if sql == STATE_TOTALS and answer["rows"] != [[210, 412, 0]]:
                    raise ValueError(f"unexpected state counts: {answer}")
                if group == "credit pairs":
                    credit_matches[sql] = [row[0] for row in answer["rows"]]
                if sql == TRACK_FLAGS:
                    snapshot = credit_checks(answer["rows"], credit_matches)
                    if snapshot != json.loads((ROOT / "site/comparisons.json").read_text()):
                        raise ValueError("review credit flags in site/comparisons.json")
                if sql == CREDIT_FLAGS:
                    ids = [row[0] for row in answer["rows"]]
                    expected_ids = {None: [63, 64, 65, 66], "": [60, 61, 62, 63], WRITERS: [1, 6, 7, 8]}
                    if ids != expected_ids[params[0]]:
                        raise ValueError(f"unexpected credit order: {answer}")
                if sql == CREDITS:
                    counts = [977, 2526, 0] if params[0] is None else [0, 3503, 0]
                    if answer["rows"] != [counts]:
                        raise ValueError(f"unexpected composer counts for {name}: {answer}")
                if group == "downloads":
                    for hint, required in ((" NOT INDEXED", [(root["Track"], 58, 3503)]),
                                           (" INDEXED BY IFK_TrackAlbumId", roots)):
                        actual = []
                        other, _ = measure(app, env, node, db, path, image, DOWNLOAD.format(hint), params, actual)
                        if other != answer or actual != required:
                            raise ValueError(f"download results or scans changed for {name}{hint}: {actual}")
                if group == "parentheses":
                    track_matches[name] = (answer["rows"], cost)
                if group in ("recordings", "numeric filters"):
                    recordings[name] = answer["rows"]
                if group == "title sets":
                    titles_seen[name] = {"sql": sql, "params": params, **answer}
                if sql == LIBRARY and params[0] == "%sabbath%":
                    search.append({"params": params, **answer, "work": cost})
                if name == "tie frames":
                    replay_file = "ties"
                if name in ("album maxima", "ranked maxima"):
                    winners[name] = answer
                if group == "window filters" and name in ("filter", "where", "sum", "count"):
                    filter_results[name] = {"sql": sql, "params": params, **answer, "work": cost}
                if sql in (ALBUM_COUNTS, ALBUM_FILTER, ALBUM_WHERE) or (
                        group == "remainders" and name in ("whole minutes", "exact time")):
                    album_results[name] = {"sql": sql, "params": params, **answer, "work": cost}
                if name in ("album CTE", "album lag scan", "album lag index", "filtered CTE"):
                    original = album_results["filtered songs" if name == "filtered CTE" else "long albums"]
                    if any(answer[key] != original[key] for key in ("columns", "rows")):
                        raise ValueError(f"album comparison changed in {name}")
                if replay_file:
                    replay = {"sql": sql, "params": params, **answer, "work": cost}
                    path_on_site = ROOT / f"site/{replay_file}.json"
                    if replay != json.loads(path_on_site.read_text()):
                        raise ValueError(f"review {path_on_site}")
                first = f"first {answer['rows'][0]}" if answer["rows"] else "empty result"
                print(f"{group} · {name} · {cost} · {first}", flush=True)
        last = sequences["last downloads"]["rows"]
        if [(ms > 220000, size > 7400000) for _, _, ms, size in last] != [(True, True), (True, False), (False, True)]:
            raise ValueError("the last download page must exercise both branches")
        if track_search(db, track_matches) != json.loads((ROOT / "site/parentheses.json").read_text()):
            raise ValueError("review track search in site/parentheses.json")
        # The two credits behind the example are separate lookups.
        if (titles_seen["album credit"]["rows"] != [["Lenny Kravitz"]] or
                titles_seen["track credit"]["rows"] != [["Lost, Season 3"]]):
            raise ValueError("review the two records called Greatest Hits")
        sets = [titles_seen[name] for name in ("also a song", "different record", "also an artist")]
        if {"sql": AIRTIME, "slots": slots} != json.loads((ROOT / "site/radio.json").read_text()):
            raise ValueError("review airtime in site/radio.json")
        # Compare the difference query with the values shown in the demo.
        songs = [{"title": args[0], "rows": recordings[name]} for name, _, args, _ in RECORDINGS[:3]]
        first, studio = songs[0]["rows"][0], songs[0]["rows"][2]
        delta = [[studio[1] - first[1], studio[2] - first[2]]]
        if recordings["size difference"] != delta:
            raise ValueError("track sizes disagree with the two recording IDs")
        rates = recordings["top rates"] + recordings["next rates"]
        if sorted((title, rate) for _, title, rate in rates) != sorted(
                (song["title"], row[3]) for song in songs[:2] for row in song["rows"]):
            raise ValueError("combined pages changed the recording rates")
        for (name, _, _, _), song in zip(RECORDINGS[:3], songs, strict=True):
            if recordings["compact " + name] != [row for row in song["rows"] if row[3] < 25]:
                raise ValueError(f"review the rate cutoff for {name}")
        if recordings["rate groups"] != [[309, 2871, 323]]:
            raise ValueError("review the distribution of track sizes")
        if recordings["within 150 ms"] != [[r[0], r[1], r[4]] for r in slots[0]["rows"]]:
            raise ValueError("150 ms window no longer finds the three closest tracks")
        if not recordings["album length auto"] == recordings["album length scan"] == recordings["album length index"]:
            raise ValueError("track lengths changed with the access path")
        if {"sql": RATES, "compact": COMPACT, "songs": songs} != json.loads((ROOT / "site/rates.json").read_text()):
            raise ValueError("review recording rates in site/rates.json")
        sizes = sequences["album size scan"]["rows"]
        added = sequences["new tracks"]
        if (added != sequences["new tracks scan"] or added != sequences["new tracks index"]
                or added["rows"][:3] != [[1, 10, 4], [2, 1, 0], [3, 3, 0]]
                or [[album, n] for album, _, n in added["rows"] if n == 0] != sequences["caught up"]["rows"]):
            raise ValueError("a filtered count lost an album or changed with the access path")
        remaining = sequences["remaining tracks"]
        if (remaining != sequences["remaining tracks scan"] or remaining != sequences["remaining tracks index"]
                or remaining["rows"] != [[album, n] for album, _, n in added["rows"] if n]):
            raise ValueError("WHERE lost a track or counted an empty group")
        compared = sequences["comparison counts"]
        unknown = sequences["unknown track ID"]["rows"]
        if (compared != sequences["comparison scan"] or compared != sequences["comparison index"]
                or compared["rows"] != added["rows"] or unknown != [[i, 0, None] for i in range(1, 9)]
                or sequences["new only"]["rows"] != [[album, n, n or None] for album, _, n in added["rows"]]):
            raise ValueError("comparison aggregates lost a false, unknown or filtered input")
        shares = sequences["track shares"]
        missing_shares = sequences["unknown track shares"]["rows"]
        if (shares != sequences["track shares scan"] or shares != sequences["track shares index"]
                or shares["rows"][0] != [1, 0.4, 4.0] or missing_shares != [[i, None, 0.0] for i in range(1, 9)]
                or sequences["early track shares"]["rows"][3:] != missing_shares[3:]):
            raise ValueError("track shares changed with the access path or lost an empty group")
        unique = sequences["unique albums"]
        if (unique != sequences["unique albums index"] or unique != sequences["unique albums scan"]
                or unique["rows"] != [[347, 3503]] or sequences["album progress"]["rows"] != [[3, 6, 76]]
                or sequences["remaining albums"]["rows"] != [[6, 66]]
                or sequences["empty album range"]["rows"] != [[0, 0]]):
            raise ValueError("distinct album counts changed across scans or lost the empty summary")
        progress = sequences["import share"]
        if (progress != sequences["import share scan"] or progress != sequences["import share index"]
                or progress["rows"] != [[8, 66, 66/76, 0.5]]
                or sequences["one track left"]["rows"] != [[8, 1, 1/76, 0.5]]
                or sequences["unknown progress"]["rows"] != [[8, None, None, None]]
                or sequences["no albums"]["rows"] != [[0, None, None, None]]
                or sequences["import split"]["rows"] != [[3, 0.0, 1.0, 2]]):
            raise ValueError("import share lost an album or counted a distinct answer twice")
        resume = sequences["resume import"]
        if (resume != sequences["resume scan"] or resume != sequences["resume index"]
                or resume["rows"] != [[3, 14, 63]] or sequences["resume early"]["rows"] != [[3, 1, 3]]
                or sequences["unknown bounds"]["rows"] != [[3, None, None]]
                or sequences["import bounds"]["rows"] != [[8, 1, 76]]
                or sequences["interleaved albums"]["rows"] != [[3, 1, 14]]
                or sequences["empty bounds"]["rows"] != [[0, None, None]]
                or sequences["track interval"]["rows"] != [[76, 1, 76]]):
            raise ValueError("import endpoints lost a signed id or crossed a filter")
        if (sequences["first gaps"]["rows"] != [[8, 14, 0]]
                or sequences["credit gaps"]["rows"] != [[38, 12, 0], [41, 14, 6]]
                or sequences["partial credits"]["rows"] != [[41, 14, 6]]
                or [i for i, n, k in sequences["full credits"]["rows"] if n == k] != [36, 37, 39, 40, 42, 43]):
            raise ValueError("composer counts lost an empty, partial or complete album")
        together = sequences["full credits"]["rows"] + [[38, 12, 0]]
        if sequences["all or none"]["rows"] != sorted(together):
            raise ValueError("album 41 is the only album with partial credits")
        albums = sorted(together + sequences["partial credits"]["rows"])
        if sequences["not extremes"]["rows"] != sequences["partial credits"]["rows"]:
            raise ValueError("NOT must keep the partially credited album")
        if (sequences["both countries"]["rows"] != [["Brazil", 35], ["USA", 91]]
                or sequences["hidden country"]["rows"] != [[35], [91]]
                or sequences["large country"]["rows"] != [["USA", 91]]):
            raise ValueError("country aliases and hidden names must keep the same counts")
        band = sequences["from Brazil"]["rows"]
        if (band != sequences["country bounds"]["rows"] or band != sequences["billing bounds"]["rows"]
                or band[1:-1] != sequences["country span"]["rows"]
                or [row for row in band if row[1] >= 35] != sequences["large countries"]["rows"]
                or band[:1] != sequences["only Brazil"]["rows"]):
            raise ValueError("country endpoints disagree across WHERE and HAVING")
        outside = sequences["before Brazil"]["rows"] + sequences["after France"]["rows"]
        if (outside != sequences["other countries"]["rows"]
                or sum(n for country, n in band + outside) != 412):
            raise ValueError("one-sided NULL exclusions must partition the remaining invoices")
        if (sequences["country totals"]["rows"] != [[sum(n for _, n in band), sum(n for _, n in outside)]]
                or sequences["one-sided totals"]["rows"] != [[0, sum(n for _, n in sequences["after France"]["rows"])]]):
            raise ValueError("FILTER and HAVING disagree on the country totals")
        inside, outside_count = sequences["country totals"]["rows"][0]
        below = sum(n for _, n in sequences["before Brazil"]["rows"])
        above = sum(n for _, n in sequences["after France"]["rows"])
        if (sequences["country split"]["rows"] != [[0, outside_count], [1, inside]]
                or sequences["country sums"]["rows"] != [[inside, outside_count]]
                or sequences["country edges"]["rows"] != [[0, 0, inside], [0, 1, above], [1, 0, below]]
                or sequences["missing lower"]["rows"] != [[None, 412 - above], [0, above]]
                or sequences["missing upper"]["rows"] != [[None, 412 - below], [0, below]]
                or sequences["missing bounds"]["rows"] != [[None, 412]]
                or sequences["reversed split"]["rows"] != [[0, 412]]):
            raise ValueError("projected ranges disagree with the grouped country counts")
        if (sequences["state split"]["rows"] != [[None, 202], [0, 189], [1, 21]]
                or sequences["state outside"]["rows"] != [[None, 202], [0, 21], [1, 189]]
                or sequences["state flag totals"]["rows"] != [[21, 210, 412]]
                or sequences["derived split"]["rows"] != sequences["state split"]["rows"]):
            raise ValueError("unknown comparisons must stay separate from false")
        runs = [{"params": params, "rows": sequences[name]["rows"]}
                for name, sql, params, _ in BILLING_FLAGS if sql == COUNTRY_FLAG]
        if {"sql": COUNTRY_FLAG, "runs": runs} != json.loads((ROOT / "site/bands.json").read_text()):
            raise ValueError("review the projected country groups in site/bands.json")
        state_totals = {"missing state": 202, "other states": 189, "including missing": 391, "unknown exclusion": 0}
        states = {name: {"sql": sql, "params": params, "rows": sequences[name]["rows"]}
                  for name, sql, params, _ in INVOICE_KEYS if name in state_totals}
        if ({name: sum(n for state, n in run["rows"]) for name, run in states.items()} != state_totals
                or states["including missing"]["rows"] != states["missing state"]["rows"] + states["other states"]["rows"]
                or states != json.loads((ROOT / "site/states.json").read_text())):
            raise ValueError("review the missing billing state and invoice counts in site/states.json")
        later = sequences["large albums by id"]["rows"]
        if (later != [[5, 15], [6, 13], [7, 12], [8, 14]]
                or sequences["hidden albums"]["rows"] != [[later[0][1]], [later[-1][1]]]
                or sequences["album alias"]["rows"] != later[-1:]):
            raise ValueError("grouped album IDs must agree across aliases and hidden keys")
        credited = [row for row in albums if row[2]]
        if (sequences["any composer"]["rows"] != credited or sequences["credits true"]["rows"] != credited
                or sequences["exactly one credit"]["rows"] or sequences["no composer"]["rows"] != [[38, 12, 0]]
                or sequences["some credits"]["rows"] != sequences["partial credits"]["rows"]):
            raise ValueError("IS TRUE tests for a nonzero count, equality to TRUE tests for exactly one")
        if (sequences["zero next id"]["rows"] or sequences["false next id"]["rows"]
                or sequences["not true next id"]["rows"] != [[2], [3]]
                or sequences["no pending ids"]["rows"] != [[2], [3]]
                or sequences["one pending id"]["rows"] != [[8]]):
            raise ValueError("a missing next ID is neither zero nor false")
        for name, ids in (("long complete", [36, 37, 38, 39, 42]), ("long extremes", [36, 37, 39, 42])):
            if (sequences[name]["rows"] != [row for row in albums if row[0] in ids]
                    or sequences["not " + name]["rows"] != [row for row in albums if row[0] not in ids]):
                raise ValueError("only album 38 should change sides when the minimum applies to both choices")
        if (sequences["large and recent"]["rows"] != [[1], [5], [6]]
                or sequences["large and pending"]["rows"] != [[1], [5], [6]]
                or sequences["later albums"]["rows"] != [[7], [8]]
                or sequences["later unknown"]["rows"] or sequences["no remaining albums"]["rows"]):
            raise ValueError("a missing track ID must stay unknown under NOT")
        for cutoff in ("three", "ten", "end"):
            split = sequences["split at " + cutoff]["rows"]
            if sequences["whole at " + cutoff]["rows"] != [[i] for i in range(1, 9) if [i] not in split]:
                raise ValueError("albums with tracks on both sides must be excluded")
        if (sequences["recent or large"]["rows"] != [[1], [3], [5], [6]]
                or sequences["only large"]["rows"] != [[1], [5], [6]]):
            raise ValueError("AND must only constrain the second OR alternative")
        if (sequences["majority at ten"]["rows"] != [[1], [2], [3]]
                or sequences["majority at 70"]["rows"] != [[i] for i in range(1, 9)]
                or sequences["majority unknown"]["rows"]
                or sequences["same endpoints"]["rows"] != [[1]]
                or sequences["different endpoints"]["rows"] != [[i] for i in range(2, 9)]):
            raise ValueError("independent import filters changed majority or NULL endpoints")
        complete = sequences["complete albums"]["rows"]
        pending = sequences["open albums"]["rows"]
        if (sequences["only complete"]["rows"] != [[i] for i, _ in complete]
                or sequences["only pending"]["rows"] != [[i] for i, _ in pending]
                or sequences["next in line"]["rows"] != [[i] for i, _ in sorted(pending, key=lambda row: row[1])[:4]]
                or sequences["fewest after 22"]["rows"] != [[7], [6], [8], [5]]
                or sequences["next after 22"]["rows"] != [[5], [6], [7], [8]]
                or sequences["split at three"]["rows"] != [[1], [3]]
                or sequences["split at ten"]["rows"] != [[1]]
                or sequences["split at end"]["rows"] or sequences["split unknown"]["rows"]
                or sequences["fewest left"]["rows"] != [[1], [4], [7], [6]]
                or sequences["most left"]["rows"] != [[5], [8], [6], [7]]):
            raise ValueError("hidden filters changed album membership or priority")
        later = [row for row in pending if row[1] != 11]
        for expected, names in (
            ([], ("equals null", "differs from null")),
            (complete, ("is complete", "same as null")),
            (pending, ("is open", "distinct from null")),
            ([[1, 11]], ("equals 11", "is 11", "same as 11")),
            (later, ("differs from 11",)),
            (sorted(complete + later), ("is not 11", "distinct from 11")),
        ):
            for name in names:
                if sequences[name]["rows"] != expected:
                    raise ValueError(f"next track test {name} changed the set of completed albums")
        picked = sequences["picked sizes"]["rows"]
        other = sequences["other sizes"]["rows"]
        if (picked != [[8, 14], [7, 12], [1, 10]] or picked != sequences["sizes with null"]["rows"]
                or other != [[5, 15], [6, 13], [4, 8], [3, 3], [2, 1]]
                or sequences["unknown sizes"]["rows"] or sequences["no sizes"]["rows"]
                or sequences["all sizes"]["rows"] != sorted(picked + other, key=lambda r: (-r[1], r[0]))):
            raise ValueError("album sizes disagree on NULL or empty lists")
        if (sequences["chosen next ids"]["rows"] != [[1, 11], [5, 23]]
                or sequences["other next ids"]["rows"] != [[4, 15], [6, 38], [7, 51], [8, 63]]
                or sequences["all next ids"]["rows"] != sorted(
                    sequences["open albums"]["rows"] + sequences["complete albums"]["rows"])):
            raise ValueError("next track lists lost a NULL endpoint or a completed album")
        counts = sequences["album and track counts"]
        inside = sequences["ten to fourteen"]["rows"]
        outside = sequences["outside band"]["rows"]
        if (inside != [[8, 14], [6, 13], [7, 12], [1, 10]] or outside != [[5, 15], [4, 8], [3, 3], [2, 1]]
                or outside != sequences["above band"]["rows"] + sequences["below band"]["rows"]
                or sequences["unknown track minimum"]["rows"]):
            raise ValueError("album sizes disagree on the inclusive bounds or a NULL endpoint")
        if (counts != sequences["both counts index"] or counts != sequences["both counts scan"]
                or counts["rows"] != [[8, 76]] or sequences["empty track counts"]["rows"] != [[0, 0]]
                or sequences["picked tracks"]["rows"] != [[3, 27]]
                or sequences["tracks by status"]["rows"] != [[3, 6, 10, 66]]):
            raise ValueError("album or track counts changed")
        unfinished = sequences["unfinished"]
        if (unfinished != sequences["unfinished index"] or unfinished != sequences["unfinished scan"]
                or unfinished != sequences["open albums"] or sequences["complete albums"]["rows"] != [[2, None], [3, None]]
                or sequences["all albums done"]["rows"] != [[i, None] for i in range(1, 9)]
                or sequences["last to finish"]["rows"] != [[8, 76]]
                or unfinished["rows"] != [[1, 11], [4, 15], [5, 23], [6, 38], [7, 51], [8, 63]]
                or sequences["finished"]["rows"] or sequences["nothing left"]["rows"]
                or sequences["last album"] != sequences["import bounds"]
                or sequences["both groups"]["rows"] != [[0, 62, 15, 76], [1, 14, 1, 14]]
                or sequences["remaining group"]["rows"] != [[0, 62, 15, 76]]
                or sequences["null group"]["rows"] != [[None, 76, 1, 76]]):
            raise ValueError("HAVING lost a rowid bound or kept a finished album")
        left = sequences["tracks left"]
        if (left != sequences["tracks left scan"] or left != sequences["tracks left index"]
                or left["rows"] != [progress["rows"][0][1:3]]
                or sequences["past the last album"]["rows"] != [[None, None]]
                or sequences["picked track share"]["rows"] != [[18, 18/25, 2]]
                or sequences["first four tracks"] != sequences["first four index"]
                or sequences["first four tracks"]["rows"] != [[3, 0.75]]):
            raise ValueError("track comparison changed across range, point or rowid scans")
        answers = sequences["distinct answers"]
        if (answers != sequences["answers scan"] or answers != sequences["answers index"]
                or answers["rows"][:2] != [[1, 2, 0.5], [2, 1, 0.0]]
                or sequences["no answers"]["rows"] != [[i, 0, None] for i in range(1, 9)]
                or sequences["distinct split"]["rows"][3:] != [[i, None, 1.0] for i in range(4, 9)]):
            raise ValueError("DISTINCT comparisons lost a group or shared a FILTER")
        check_imports(app, env, node, db, path, image, root["IFK_TrackAlbumId"], unknown, missing_shares,
                      sequences["unknown progress"]["rows"])
        if (sum(n for _, n in sizes[:8]) != 76
                or sequences["track bounds"] != sequences["track bounds scan"]
                or sequences["track bounds"] != sequences["track bounds index"]
                or sequences["first albums"] != sequences["first albums scan"]
                or sequences["first albums"] != sequences["first albums index"]
                or [r for r in reversed(sizes) if 60 <= r[0] <= 80 and r[1] >= 14][1:5]
                != sequences["previous releases"]["rows"]):
            raise ValueError("album ranges differ from the table scan")
        if (sum(n for _, n in sizes) != 3503 or sizes != sequences["all album sizes"]["rows"]
                or [row for row in sizes if row[1] >= 12][30:35] != sequences["album size cutoff"]["rows"]
                or sizes[-5:][::-1] != sequences["last albums"]["rows"]
                or sizes[340:] != sequences["album tail"]["rows"]):
            raise ValueError("album pages differ from the complete track counts")
        inventory = table_inventory(sequences["all table counts"]["rows"], count_scans)
        recorded = {"sql": LIBRARY, "pages": search, "sets": sets, "inventory": inventory,
                    "lengths": {"sql": PLAYLIST_LENGTHS, "cases": lengths}}
        if recorded != json.loads((ROOT / "site/search.json").read_text()):
            raise ValueError("review library search in site/search.json")
        if len(search) != 3 or search[0]["rows"] != search[1]["rows"] + search[2]["rows"]:
            raise ValueError("combined search pages must reproduce every hit in order")
        ranking = sequences["all table counts"]
        if (ranking != sequences["column counts"] or ranking != sequences["label counts"]
                or ranking["rows"][:3] != sequences["largest tables"]["rows"]
                or ranking["rows"][-3:] != sequences["smallest tables"]["rows"]):
            raise ValueError("table counts changed with labels or pagination")
        if sequences["album sequence"] != sequences["indexed sequence"]:
            raise ValueError("filtering before the join changed the album sequence")
        if winners["album maxima"] != winners["ranked maxima"]:
            raise ValueError("MAX and ROW_NUMBER chose different tracks on Chinook")
        filters = json.loads((ROOT / "site/filter.json").read_text())
        picks = filters.pop("picks")
        if filter_results != filters:
            raise ValueError("review the four frames in site/filter.json")
        album_results["sizes"] = {name: {"sql": sql, "params": params, "rows": sequences[name]["rows"]}
                                  for name, sql, params, _ in SIZE_LISTS}
        album_results["credits"] = {name: {"sql": sql, "params": params, "rows": sequences[name]["rows"]}
                                    for name, sql, params, _ in CREDIT_COUNTS[1:] + CREDIT_LOGIC + CREDIT_TRUTH[2:4]}
        if album_results != json.loads((ROOT / "site/albums.json").read_text()):
            raise ValueError("review the album counts and previous albums in site/albums.json")
        if sqlite3.sqlite_version_info >= (3, 44):
            for cutoff in (240000, 360000):
                params = [cutoff]
                answer, cost = measure(app, env, node, db, path, image, PICKS, params)
                if not answer or cost != {"rows": 8, "pages": 58, "decoded": 3503}:
                    raise ValueError(f"album picks changed at {cutoff}: {answer}, {cost}")
                replay = {"sql": PICKS, "params": params, **answer, "work": cost}
                if replay != picks[str(cutoff)]:
                    raise ValueError(f"review album picks at {cutoff} in site/filter.json")
            lists = JSON_TRACKS + JSON_FIELDS + JSON_ARROWS + JSON_BATCHES + FILTERED_LISTS
            # SQLite 3.44 can lose the JSON subtype while sorting aggregate inputs.
            if sqlite3.sqlite_version_info >= (3, 45):
                lists += JSON_ELEMENTS
                if sqlite3.sqlite_version_info >= (3, 46):
                    lists += PRETTY_LISTS
                check_records(lambda sql, params: measure(app, env, node, db, path, image, sql, params))
            for name, sql, params, expected in lists:
                answer, cost = measure(app, env, node, db, path, image, sql, params)
                if not answer or (cost["rows"], cost["pages"], cost["decoded"]) != expected:
                    raise ValueError(f"track list changed for {name}: {answer}, {cost}")
                if name in ("nested arrays", "quoted arrays", "format each", "format last"):
                    replay = {"sql": sql, "params": params, **answer, "work": cost}
                    if replay != json.loads((ROOT / "site/elements.json").read_text())[name]:
                        raise ValueError(f"review {name} in site/elements.json")
                print(f"track list · {name} · {cost}", flush=True)
            for name, sql, params in TRACKLISTS:
                answer, actual = measure(app, env, node, db, path, image, sql, params)
                if not answer or not answer["rows"]:
                    raise ValueError(f"missing track list for {name}")
                print(f"track lists · {name} · {actual}", flush=True)
                if name == "album tracks":
                    # Only the access path changes. Keep the forced scan as a baseline.
                    for hint, expected in (("NOT INDEXED", (58, 3503)), ("INDEXED BY IFK_TrackAlbumId", (4, 20))):
                        query = sql.replace("FROM Track WHERE", f"FROM Track {hint} WHERE")
                        alternate, cost = measure(app, env, node, db, path, image, query, params)
                        if alternate != answer or (cost["pages"], cost["decoded"]) != expected:
                            raise ValueError(f"track list changed under {hint}: {cost}")
                        if hint.startswith("INDEXED") and cost != actual:
                            raise ValueError(f"automatic album lookup changed: {actual}")
                        print(f"  {hint} · {cost}")
        else:
            print("Skipping additional track lists. Ordered aggregates require SQLite 3.44 or newer.")
    if corpus.fingerprint(path) != before:
        raise ValueError("Chinook file changed")
    print(f"SQLite {sqlite3.sqlite_version} · {len(passed)}/{len(requests)} catalogue queries matched")
    if changes:
        print(f"Measured changes: {changes}")
    if passed != supported:
        raise ValueError(f"regressions {supported - passed}, new matches {passed - supported}")
    if changes:
        raise ValueError("review changed page counts in site/catalogue.json")
