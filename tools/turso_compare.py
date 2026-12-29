"""Compare the checked reader, both SDKs and a pinned Turso wheel with SQLite."""
from contextlib import closing
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import corpus
import dialect
from node_corpus import consumer
from release_compare import requests

VERSION = "0.8.4"
WHEEL = ("79/af/b083137b8b07d307abe8a8f79595f6e6559d8cbbbc0c3a573a50508562c2/"
         f"pyturso-{VERSION}-cp310-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl")
DIGEST = "a4aca3cca9b83696ba850db2be4e081809d58f59bf2ac99e7926a684455869a6"

# -I -S excludes site packages, PYTHONPATH and the repository's own
# tools/turso.py. This process receives no path to the source database.
WORKER = """
from contextlib import closing
import json
import os
import sys
sys.path.insert(0, os.getcwd())
import turso

def field(value):
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    if isinstance(value, float):
        return {"real": repr(value)}
    return value

answers = []
with closing(turso.connect("copy.db")) as db:
    for name, sql, params in json.load(sys.stdin):
        rows = []
        try:
            cursor = db.execute(sql, params)
            for row in cursor:
                rows.append([field(x) for x in row])
        except turso.DatabaseError as exc:
            if rows:
                raise ValueError(f"partial result for {name}") from exc
            answers.append([name, str(exc)])
            continue
        answers.append([name, [col[0] for col in cursor.description], rows])
json.dump(answers, sys.stdout, allow_nan=False)
"""


def replay(wheel, image, cases):
    # Even a SELECT can change the journal mode on open. Always start
    # from fresh bytes and discard the main file and all sidecars together.
    with TemporaryDirectory(prefix="rattlesql-turso-") as tmp:
        with ZipFile(wheel) as package:
            package.extractall(tmp)
        (Path(tmp) / "copy.db").write_bytes(image)
        result = subprocess.run([sys.executable, "-I", "-S", "-c", WORKER], cwd=tmp,
                                input=json.dumps(cases), text=True, stdout=subprocess.PIPE,
                                timeout=90, check=True)
        answers = json.loads(result.stdout)
        if len(answers) != len(cases):
            raise ValueError("incomplete Turso replay")
        return answers


def verify(name, expected, actual):
    if expected is None:
        raise ValueError(f"RattleSQL refused {name}")
    if len(actual) == 2:
        raise ValueError(f"Turso error on {name}: {actual[1]}")
    if actual[:2] != [name, expected["columns"]] or len(actual) != 3:
        raise ValueError(f"Turso returned different columns or case order for {name}")
    rows = expected["rows"]
    if len(rows) != len(actual[2]):
        raise ValueError(f"Turso returned a different row count for {name}")
    for i, (left, right) in enumerate(zip(rows, actual[2]), 1):
        if list(map(dialect.field, left)) != list(map(dialect.field, right)):
            raise ValueError(f"Turso differs on {name} row {i}: {right!r} versus SQLite {left!r}")


def check_request_table(queries, rows):
    # The fixed requests are split across several fixtures. Keep the
    # published breakdown in sync without counting the slider sweep.
    doc = (dialect.ROOT / "docs/dialect.md").read_text()
    table = doc.partition("| Requests | Queries | Rows |")[2].split("\n\n", 1)[0]
    listed_queries = listed_rows = 0
    for line in table.splitlines()[2:]:
        _, count, size, _ = line.rsplit("|", 3)
        listed_queries += int(count.strip().replace(",", ""))
        listed_rows += int(size.strip().replace(",", ""))
    if (listed_queries, listed_rows) != (queries, rows):
        raise ValueError(f"docs/dialect.md lists {listed_queries} requests and {listed_rows} rows, "
                         f"measured {queries} and {rows}")


def count_pages(app, env, node, wheel, path):
    """Probe the same counts on three fresh copies. Only the unpaged control matches."""
    import catalogue
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    pages = []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for i, (name, sql, params, _) in enumerate(catalogue.COUNT_PAGES):
            actual, = replay(wheel, image, [(name, sql, params)])
            expected, work = catalogue.measure(app, env, node, db, path, image, sql, params)
            if not expected or expected["columns"] != ["items"]:
                raise ValueError(f"expected a single count column for {name}")
            if i == 0:
                verify(name, expected, actual)
            elif actual != [name, ["items"], [[10], [2], [1297]] if i == 1 else []]:
                raise ValueError(f"review the pinned Turso result for {name}: {actual}")
            if (expected["rows"] == actual[2]) != (i == 0):
                raise ValueError(f"unexpected agreement for {name}")
            print(f"{name} · SQLite and RattleSQL {expected['rows']} · pyturso {VERSION} {actual[2]}")
            pages.append({"sql": sql, "params": params, "sqlite": expected["rows"],
                          "turso": actual[2], "visits": work["pages"]})
    if corpus.fingerprint(path) != before or any(path.parent.glob(path.name + "-*")):
        raise ValueError("count page snapshot changed")
    if pages != json.loads((dialect.ROOT / "site/counts.json").read_text()) or len(pages) != 3:
        raise ValueError(f"review published count pages: {pages}")
    return pages


def chinook_metadata(app, env, node, wheel, path):
    import catalogue
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name")]
        cases = [(f"{kind}/{table}", f"PRAGMA {kind}({table})", [])
                 for table in tables + ["missing"] for kind in ("table_info", "table_xinfo")]
        answers = replay(wheel, image, cases)
        if len(cases) != 24 or len(answers) != len(cases):
            raise ValueError("changed Chinook schema query count")
        total = different = fields = 0
        for (name, sql, params), answer in zip(cases, answers):
            # No data root is visited. Compare both drivers and CLI without
            # the table page counters required by catalogue.measure.
            if not catalogue.check_drivers(app, env, node, db, path, image, sql, params):
                raise ValueError(f"RattleSQL refused {name}")
            catalogue.check_cli(path, sql, params, db, True)
            cursor = db.execute(sql)
            rows = list(map(list, cursor))
            total += len(rows)
            # Pin the exact 0.8.4 differences separately. Never score a
            # truncated type as a match, even if the affinity is unchanged.
            expected_turso = []
            for row in rows:
                declared = row[2]
                if declared.startswith(("NVARCHAR(", "NUMERIC(")):
                    fields += 1
                    row = [*row[:2], declared.split("(")[0], *row[3:]]
                expected_turso.append(row)
            different += rows != expected_turso
            verify(name, {"columns": [col[0] for col in cursor.description], "rows": expected_turso}, answer)
    if (total, different, fields) != (128, 20, 74):
        raise ValueError(f"review Chinook metadata: {total} rows, {different} queries, {fields} type differences")
    if corpus.fingerprint(path) != before or any(path.parent.glob(path.name + "-*")):
        raise ValueError("Chinook metadata snapshot changed")
    print("Chinook metadata · CLI, Python and Node 24/24 (128 rows) · pyturso 4/24 (74 type differences)")


def check(app, env, node, wheel, suite, path, cases):
    import catalogue
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    answers = replay(wheel, image, cases)
    count = 0
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for (name, sql, params), actual in zip(cases, answers):
            expected, _ = catalogue.measure(app, env, node, db, path, image, sql, params)
            verify(name, expected, actual)
            count += len(expected["rows"])
    if corpus.fingerprint(path) != before or any(path.parent.glob(path.name + "-*")):
        raise ValueError(f"{suite} snapshot changed")
    unit = "query" if len(cases) == 1 else "queries"
    print(f"{suite:16} {len(cases):2} {unit:7}  {count:5,} rows  matched", flush=True)
    return count


# Only this exact prepare error counts as a refusal. A failed fetch
# after returning a prefix exits the worker and fails the comparison.
REFUSAL = ["where/where-date-function-with-right-join",
           "Parse error: RIGHT JOIN following another join is not yet supported. "
           "Try rewriting as LEFT JOIN or using a subquery."]


# The entire pinned file, including the untagged constant SELECTs.
# Keep this independent of the original 358 queries and the bound workloads.
def compounds(app, env, node, wheel, path):
    import catalogue
    suite = "compound-select-orderby"
    url = f"tursodatabase/turso/{dialect.PIN}/sqlite/conformance/sqlite-sqltests/{suite}.sqltest"
    digest = "264dd8178468cffadba5bd3b661be15bfb7dc255f2ff65c8f5deb75f34844696"
    text = corpus.source(url, digest).read_text(encoding="utf-8")
    reads = list(dialect.queries(text))
    errors = list(dialect.queries(text, errors=True))
    cases = [(name, sql, []) for name, _, sql in reads + errors]
    if (len(reads), len(errors), len({case[0] for case in cases})) != (63, 4, 67):
        raise ValueError("changed compound query selection")
    # The verified file has one setup. Every read sees the same closed snapshot.
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.executescript(text.split("setup schema {", 1)[1].split("}", 1)[0])
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    answers = replay(wheel, image, cases)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for (name, _, sql), actual in zip(reads, answers):
            cur = db.execute(sql)
            verify(name, {"columns": [col[0] for col in cur.description], "rows": cur.fetchall()}, actual)
            status, _ = dialect.run_query(db, path, suite, name, sql)
            if status != "match" or not catalogue.check_drivers(app, env, node, db, path, image, sql, []):
                raise ValueError(f"unexpected compound order for {name}")
        for (name, _, sql), actual in zip(errors, answers[len(reads):]):
            dialect.check_invalid(db, path, suite, name, sql)
            if catalogue.check_drivers(app, env, node, db, path, image, sql, []):
                raise ValueError(f"SDK accepted invalid query {name}")
            if actual != [name, "Parse error: " + dialect.INVALID[suite][1]]:
                raise ValueError(f"unexpected Turso diagnostic for {name}: {actual}")
    if before != corpus.fingerprint(path) or any(path.parent.glob(path.name + "-*")):
        raise ValueError("compound snapshot changed")
    print("Compound ORDER BY · RattleSQL CLI, Python and Node 63/63 · pyturso 63/63 · 4 invalid checked separately")


def clock_reports(app, env, node, wheel, music, path):
    # Chinook invoices all have the same time. Exercise distinct clocks on a closed copy too.
    invoices = [
        ("hours", "SELECT strftime(?,InvoiceDate) AS hour,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["%H"]),
        ("midnight", "SELECT InvoiceId,strftime(?,InvoiceDate) AS clock FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId LIMIT ?", ["%H:%M:%S", "%H:%M", "00:00", 3]),
    ]
    if check(app, env, node, wheel, "Invoice clocks", music, invoices) != 4:
        raise ValueError("changed invoice clocks")
    minute, second, iso = "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"
    issued = [
        ("minutes", "SELECT strftime(?,InvoiceDate) AS issued,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         [minute]),
        ("March close", "SELECT InvoiceId,strftime(?,InvoiceDate) AS issued FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId", [iso, minute, "2025-03-31 00:00"]),
    ]
    if check(app, env, node, wheel, "Invoice stamps", music, issued) != 356:
        raise ValueError("changed invoice timestamps")
    by_date = [
        ("issued", "SELECT datetime(InvoiceDate) AS issued,count(*) AS n FROM Invoice "
         "GROUP BY datetime(InvoiceDate) ORDER BY 1", []),
        ("offset", "SELECT InvoiceId,datetime(InvoiceDate) AS issued FROM Invoice "
         "WHERE datetime(InvoiceDate)=datetime(?) ORDER BY InvoiceId", ["2025-03-30 20:00-04:00"]),
    ]
    if check(app, env, node, wheel, "Invoice datetime", music, by_date) != 356:
        raise ValueError("changed invoice datetime groups")
    due = [
        ("totals", "SELECT datetime(InvoiceDate,?) AS due,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["+14 days"]),
        ("April payments", "SELECT InvoiceId,datetime(InvoiceDate,?) AS due FROM Invoice "
         "WHERE datetime(InvoiceDate,?)=? ORDER BY InvoiceId", ["+14 days", "+14 days", "2025-04-14 00:00:00"]),
    ]
    if check(app, env, node, wheel, "Invoice deadlines", music, due) != 356:
        raise ValueError("changed invoice deadlines")
    cutoffs = [
        ("totals", "SELECT datetime(InvoiceDate,?) AS due,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["+90 minutes"]),
        ("reminders", "SELECT InvoiceId,datetime(InvoiceDate,?) AS reminder FROM Invoice "
         "WHERE datetime(InvoiceDate,?)=? ORDER BY InvoiceId", ["-1 hour", "+90 minutes", "2025-03-31 01:30:00"]),
    ]
    if check(app, env, node, wheel, "Invoice reminders", music, cutoffs) != 356:
        raise ValueError("changed invoice reminders")
    schedule = [
        ("daily", "SELECT time(InvoiceDate,?) AS reminder,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["-1 hour"]),
        ("queue", "SELECT InvoiceId,time(InvoiceDate,?) AS reminder FROM Invoice "
         "WHERE time(InvoiceDate,?)=? ORDER BY InvoiceId LIMIT ?", ["-1 hour", "+90 minutes", "01:30:00", 3]),
    ]
    if check(app, env, node, wheel, "Reminder clocks", music, schedule) != 4:
        raise ValueError("changed reminder clocks")
    unix_cutoffs = [
        ("date", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(?,?) ORDER BY InvoiceId",
         [1743379200, "unixepoch"]),
        ("clock", "SELECT InvoiceId,time(InvoiceDate) AS issued FROM Invoice "
         "WHERE time(InvoiceDate)=time(?,?) ORDER BY InvoiceId LIMIT ?", [0, "unixepoch", 3]),
    ]
    if check(app, env, node, wheel, "Unix cutoffs", music, unix_cutoffs) != 5:
        raise ValueError("changed Unix invoice cutoffs")
    delayed = [
        (fn, f"SELECT InvoiceId,InvoiceDate FROM Invoice WHERE {fn}(InvoiceDate)={fn}(?,?,?) ORDER BY InvoiceId",
         [1743384600, "unixepoch", "-90 minutes"]) for fn in ("unixepoch", "datetime")
    ]
    if check(app, env, node, wheel, "Delayed log", music, delayed) != 4:
        raise ValueError("changed delayed invoice matches")
    corrected = [
        ("previous day", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE date(InvoiceDate)=date(?,?,?) ORDER BY InvoiceId",
         [1743465600, "unixepoch", "-1 second"]),
        ("previous month", "SELECT InvoiceId,InvoiceDate FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=strftime(?,?,?,?) ORDER BY InvoiceId",
         ["%Y-%m-%d", "%Y-%m-%d", 1743465600, "unixepoch", "-1 minute"]),
    ]
    if check(app, env, node, wheel, "Corrected date", music, corrected) != 4:
        raise ValueError("changed corrected invoice matches")
    invoice_days = [
        ("daily", "SELECT date(InvoiceDate) AS issued,count(*) AS n FROM Invoice "
         "WHERE date(InvoiceDate)>=date(?,?) GROUP BY 1 ORDER BY 1", [0, "unixepoch"]),
        ("same day", "SELECT InvoiceId,date(InvoiceDate) AS issued FROM Invoice "
         "WHERE date(InvoiceDate)=date(?,?) ORDER BY InvoiceId", [1743422400, "unixepoch"]),
    ]
    if check(app, env, node, wheel, "Unix invoice days", music, invoice_days) != 356:
        raise ValueError("changed daily invoice results")
    invoice_hours = [
        ("hourly", "SELECT strftime(?,InvoiceDate) AS hour,count(*) AS n FROM Invoice "
         "WHERE strftime(?,InvoiceDate)>=strftime(?,?,?) GROUP BY 1 ORDER BY 1",
         ["%H", minute, minute, 1743379200, "unixepoch"]),
        ("same minute", "SELECT InvoiceId,strftime(?,InvoiceDate) AS issued FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=strftime(?,?,?) ORDER BY InvoiceId",
         [iso, minute, minute, 1743379259, "unixepoch"]),
    ]
    if check(app, env, node, wheel, "Unix invoice hours", music, invoice_hours) != 3:
        raise ValueError("changed hourly invoice results")
    calendar = [(fmt, "SELECT strftime(?,InvoiceDate) AS label,count(*) AS n FROM Invoice "
                 "WHERE strftime(?,InvoiceDate)>=strftime(?,?,?) GROUP BY 1 ORDER BY 1",
                 [fmt, "%Y-%m", "%Y-%m", 1609459200, "unixepoch"]) for fmt in ("%Y-%m", "%w")]
    calendar.append(("new year", "SELECT InvoiceId,strftime(?,InvoiceDate) AS issued FROM Invoice "
                     "WHERE strftime(?,InvoiceDate)=strftime(?,?,?) ORDER BY InvoiceId",
                     ["%Y-%m-%d", "%G-W%V", "%G-W%V", 1609459200, "unixepoch"]))
    if check(app, env, node, wheel, "Unix invoices", music, calendar) != 70:
        raise ValueError("changed Unix calendar invoice results")
    exported = [
        ("totals", "SELECT strftime(?,InvoiceDate) AS seconds,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["%s"]),
        ("match", "SELECT InvoiceId,strftime(?,InvoiceDate) AS seconds FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId", ["%s", "%s", "1743379200"]),
    ]
    if check(app, env, node, wheel, "Invoice seconds", music, exported) != 356:
        raise ValueError("changed invoice seconds")
    numeric = [
        ("totals", "SELECT unixepoch(InvoiceDate) AS seconds,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1", []),
        ("range", "SELECT InvoiceId,unixepoch(InvoiceDate) AS seconds FROM Invoice "
         "WHERE unixepoch(InvoiceDate) BETWEEN ? AND ? ORDER BY unixepoch(InvoiceDate),InvoiceId",
         [1743379200, 1743465599]),
    ]
    if check(app, env, node, wheel, "Numeric invoices", music, numeric) != 356:
        raise ValueError("changed numeric invoices")

    precise_invoices = [
        ("range", "SELECT InvoiceId,unixepoch(InvoiceDate,?) AS seconds,strftime(?,InvoiceDate,?) AS label "
         "FROM Invoice WHERE unixepoch(InvoiceDate,?) BETWEEN ? AND ? ORDER BY InvoiceId",
         ["subsec", "%s", "subsecond", "subsecond", 1743379200, 1743465599]),
        ("totals", "SELECT unixepoch(InvoiceDate,?,?) AS cutoff,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["-1 second", "subsec"]),
    ]
    if check(app, env, node, wheel, "Precise invoices", music, precise_invoices) != 356:
        raise ValueError("changed fractional invoice seconds")

    due = [
        ("totals", "SELECT unixepoch(InvoiceDate,?) AS due,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["+30 days"]),
        ("due", "SELECT InvoiceId,unixepoch(InvoiceDate,?) AS due FROM Invoice "
         "WHERE unixepoch(InvoiceDate,?) BETWEEN ? AND ? ORDER BY due,InvoiceId",
         ["+30 days", "+30 days", 1745971200, 1746057599]),
    ]
    if check(app, env, node, wheel, "Due seconds", music, due) != 356:
        raise ValueError("changed invoice due seconds")

    reminders = [
        ("totals", "SELECT strftime(?,InvoiceDate,?) AS reminder,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         [minute, "+90 minutes"]),
        ("detail", "SELECT InvoiceId,strftime(?,InvoiceDate,?) AS reminder FROM Invoice "
         "WHERE strftime(?,InvoiceDate,?)=? ORDER BY InvoiceId",
         [iso, "+90 minutes", minute, "+90 minutes", "2025-03-31 01:30"]),
    ]
    if check(app, env, node, wheel, "Reminder labels", music, reminders) != 356:
        raise ValueError("changed invoice reminder labels")

    settlements = [
        ("daily", "SELECT strftime(?,InvoiceDate,?) AS settled,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["%Y-%m-%d", "+1 day"]),
        ("april", "SELECT InvoiceId,strftime(?,InvoiceDate,?) AS period FROM Invoice "
         "WHERE strftime(?,InvoiceDate,?)=? ORDER BY InvoiceId",
         ["%Y-%m", "+1 day", "%Y-%m-%d", "+1 day", "2025-04-01"]),
    ]
    if check(app, env, node, wheel, "Settlements", music, settlements) != 356:
        raise ValueError("changed settlement dates")

    billing_days = [
        ("daily", "SELECT date(InvoiceDate,?) AS day,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1", ["-4 hours"]),
        ("monday", "SELECT InvoiceId,date(InvoiceDate,?) AS day,date(InvoiceDate,?,?) AS monday FROM Invoice "
         "WHERE date(InvoiceDate,?)=? ORDER BY InvoiceId",
         ["-4 hours", "-4 hours", "weekday 1", "-4 hours", "2025-03-30"]),
    ]
    if check(app, env, node, wheel, "Billing days", music, billing_days) != 356:
        raise ValueError("changed billing day results")

    real_invoices = [
        ("midnight", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(2460765.5,?) "
         "ORDER BY InvoiceId", ["auto"]),
        ("shift", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(2460765.75,?,?) "
         "ORDER BY InvoiceId", ["auto", "-6 hours"]),
        ("month", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE strftime(?,InvoiceDate)=strftime(?,2460765.5,?) "
         "ORDER BY InvoiceId", ["%Y-%m", "%Y-%m", "auto"]),
    ]
    if check(app, env, node, wheel, "REAL invoices", music, real_invoices) != 11:
        raise ValueError("changed REAL Julian invoice matches")

    text_invoices = [
        ("epoch", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(?,?) "
         "ORDER BY InvoiceId", ["1743379200", "auto"]),
        ("noon", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(?,?,?) "
         "ORDER BY InvoiceId", ["2460766", "auto", "-12 hours"]),
        ("month", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE strftime(?,InvoiceDate)=strftime(?,?,?) "
         "ORDER BY InvoiceId", ["%Y-%m", "%Y-%m", "+01743379200", "unixepoch"]),
    ]
    if check(app, env, node, wheel, "Text invoices", music, text_invoices) != 11:
        raise ValueError("changed integer text invoice matches")

    auto_receipts = [
        ("match", "SELECT InvoiceId,datetime(InvoiceDate,?) AS issued FROM Invoice "
         "WHERE datetime(InvoiceDate,?)=datetime(?,?) ORDER BY InvoiceId",
         ["auto", "auto", 1743379200, "auto"]),
        ("month", "SELECT InvoiceId,datetime(InvoiceDate,?,?) AS prior FROM Invoice "
         "WHERE strftime(?,InvoiceDate,?)=? ORDER BY InvoiceId", ["auto", "-1 second", "%Y-%m", "auto", "2025-03"]),
        ("daily", "SELECT date(InvoiceDate,?) AS day,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1", ["auto"]),
    ]
    if check(app, env, node, wheel, "Auto receipts", music, auto_receipts) != 363:
        raise ValueError("changed automatic receipt dates")

    auto_invoices = [
        ("seconds", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(?,?) "
         "ORDER BY InvoiceId", [1743379200, "auto"]),
        ("noon", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(?,?,?) "
         "ORDER BY InvoiceId", [2460766, "auto", "-12 hours"]),
        ("month", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE strftime(?,InvoiceDate)=strftime(?,?,?) "
         "ORDER BY InvoiceId", ["%Y-%m", "%Y-%m", 2460766, "auto"]),
    ]
    if check(app, env, node, wheel, "Auto invoices", music, auto_invoices) != 11:
        raise ValueError("changed automatic invoice timestamps")

    imports = [
        ("midnight", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE datetime(InvoiceDate)=datetime(?,?) "
         "ORDER BY InvoiceId", ["2460765.5", "julianday"]),
        ("noon", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE date(InvoiceDate)=date(?,?,?) "
         "ORDER BY InvoiceId", [2460766, "julianday", "-12 hours"]),
        ("month", "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE strftime(?,InvoiceDate)=strftime(?,?,?) "
         "ORDER BY InvoiceId", ["%Y-%m", "%Y-%m", 2460766, "julianday"]),
    ]
    if check(app, env, node, wheel, "Julian imports", music, imports) != 11:
        raise ValueError("changed Julian invoice imports")

    invoice_instants = [
        ("noon", "SELECT InvoiceId,julianday(InvoiceDate) AS issued,julianday(InvoiceDate,?) AS noon "
         "FROM Invoice WHERE julianday(InvoiceDate)=julianday(?,?) ORDER BY InvoiceId",
         ["+12 hours", 1743379200, "unixepoch"]),
        ("daily", "SELECT julianday(InvoiceDate) AS jd,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1", []),
        ("march", "SELECT InvoiceId,julianday(InvoiceDate,?) AS cutoff FROM Invoice "
         "WHERE julianday(InvoiceDate)>=julianday(?) AND julianday(InvoiceDate)<julianday(?) "
         "ORDER BY cutoff,InvoiceId", ["-1 second", "2025-03-01", "2025-04-01"]),
    ]
    if check(app, env, node, wheel, "Invoice instants", music, invoice_instants) != 363:
        raise ValueError("changed invoice Julian days")

    invoice_day = "SELECT InvoiceId,InvoiceDate FROM Invoice WHERE date(InvoiceDate)=date(?,?) ORDER BY InvoiceId"
    runs = [(mod, invoice_day, [2460765, mod]) for mod in ("+1 day", "weekday 1")]
    if check(app, env, node, wheel, "Julian invoices", music, runs) != 4:
        raise ValueError("changed Julian invoice results")

    matching = ("SELECT InvoiceId,InvoiceDate FROM Invoice "
                "WHERE date(InvoiceDate,?)=date(?,?) ORDER BY InvoiceId")
    periods = [(mod, matching, [mod, 2460766, mod])
               for mod in ("start of day", "start of month", "start of year")]
    if check(app, env, node, wheel, "Julian periods", music, periods) != 2 + 7 + 80:
        raise ValueError("changed invoice periods around Julian day 2460766")

    by_label = ("SELECT InvoiceId,InvoiceDate FROM Invoice "
                "WHERE strftime(?,InvoiceDate)=strftime(?,?) ORDER BY InvoiceId")
    labels = [(fmt, by_label, [fmt, fmt, 2460766])
              for fmt in ("%Y-%m-%d", "%Y-%m", "%Y-%j", "%G-W%V", "%G-W%V-%u")]
    if check(app, env, node, wheel, "Julian labels", music, labels) != 2 + 7 + 2 + 5 + 2:
        raise ValueError("changed invoice labels around Julian day 2460766")

    notices = [
        ("morning", "SELECT InvoiceId,strftime(?,InvoiceDate) AS issued,strftime(?,InvoiceDate,?) AS hour,"
         "strftime(?,InvoiceDate,?) AS period FROM Invoice WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId",
         ["%F", "%I", "+9 hours", "%p", "+9 hours", "%F", "2025-03-31"]),
        ("afternoon", "SELECT InvoiceId,strftime(?,InvoiceDate) AS day,strftime(?,InvoiceDate,?) AS hour,"
         "strftime(?,InvoiceDate,?) AS period FROM Invoice WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId",
         ["%e", "%l", "+13 hours", "%P", "+13 hours", "%Y-%m", "2025-03"]),
        ("evening", "SELECT InvoiceId,strftime(?,InvoiceDate,?) AS day,strftime(?,InvoiceDate,?) AS hour "
         "FROM Invoice WHERE strftime(?,InvoiceDate,?)=? ORDER BY InvoiceId",
         ["%F", "-4 hours", "%k", "-4 hours", "%F", "-4 hours", "2025-03-30"]),
    ]
    if check(app, env, node, wheel, "Invoice notices", music, notices) != 11:
        raise ValueError("changed invoice notice labels")

    exports = [
        ("issued", "SELECT InvoiceId,strftime(?,InvoiceDate) AS issued FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId",
         ["%Y-%m-%dT%H:%M:%fZ", "%Y-%m-%d %H:%M:%f", "2025-03-31 00:00:00.000"]),
        ("cutoff", "SELECT InvoiceId,strftime(?,InvoiceDate,?) AS prior FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId",
         ["%Y-%m-%dT%H:%M:%f", "-1 second", "%Y-%m", "2025-03"]),
        ("precision", "SELECT strftime(?,InvoiceDate) AS seconds,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["%f"]),
    ]
    if check(app, env, node, wheel, "Invoice exports", music, exports) != 10:
        raise ValueError("changed millisecond invoice exports")

    receipts = [
        ("issued", "SELECT InvoiceId,datetime(InvoiceDate,?) AS issued,time(InvoiceDate,?) AS clock "
         "FROM Invoice WHERE datetime(InvoiceDate,?)=? ORDER BY InvoiceId",
         ["subsec", "subsecond", "subsecond", "2025-03-31 00:00:00.000"]),
        ("prior", "SELECT InvoiceId,datetime(InvoiceDate,?,?) AS prior FROM Invoice "
         "WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId", ["subsec", "-1 second", "%Y-%m", "2025-03"]),
        ("daily", "SELECT time(InvoiceDate,?) AS clock,count(*) FROM Invoice GROUP BY 1 ORDER BY 1",
         ["subsecond"]),
    ]
    if check(app, env, node, wheel, "Invoice subsec", music, receipts) != 10:
        raise ValueError("changed subsecond receipts")

    stamps = ["2025-01-23T13:14:30.567", "2024-03-01 00:30:45+01:00", "23:30-01:00",
              "24:00", "24:59:59Z", "00:30:15", "2024-02-29", None, "bad"]
    with closing(sqlite3.connect(path)) as db:
        ticks = ["2025-01-02T13:10:30.567", "23:59:59.999", "1969-12-31 23:59:59.001",
                 "00:00:00.1+01:00", "24:00:00.02", "2024-02-28 24:59:59.999", "12:34",
                 0, 2459717.08070103, "2459717.08070103", 1721059, "bad", None]
        db.execute("CREATE TABLE ticks(id INTEGER PRIMARY KEY,stamp)")
        db.executemany("INSERT INTO ticks(stamp) VALUES(?)", [(s,) for s in ticks])
        db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY,stamp TEXT)")
        db.executemany("INSERT INTO events(stamp) VALUES(?)", [(s,) for s in stamps])
        boundaries = ["2025-01-23T13:14:30.567", "2024-03-01 00:30:45+01:00", "2020-12-31 23:59:59",
                      "2021-01-03 24:00", "2024-12-30 00:30+01:00", "2024-01-28 24:30",
                      "2024-02-29 23:59:59", "2024-02-29", None, "bad"]
        days = [0, 0.5, 2440587, 2440587.5, "2440587.5", "23:30-01:00", "24:00", "00:30+01:00",
                5373484.49, 5373484.5, None, "bad"]
        db.execute("CREATE TABLE february(id INTEGER PRIMARY KEY,stamp TEXT)")
        db.executemany("INSERT INTO february(stamp) VALUES(?)", [("2023-02-28 24:00",), ("2023-02-28 24:00-00:01",)])
        db.execute("CREATE TABLE readings(id INTEGER PRIMARY KEY,stamp)")
        db.executemany("INSERT INTO readings(stamp) VALUES(?)", [(s,) for s in days])
        db.execute("CREATE TABLE rollovers(id INTEGER PRIMARY KEY,stamp TEXT)")
        db.executemany("INSERT INTO rollovers(stamp) VALUES(?)", [(s,) for s in boundaries])
        db.execute("CREATE TABLE day_values(id INTEGER PRIMARY KEY,stamp REAL)")
        days = [0.0, 0.25, 2440587.49999999, 2440587.499999999, 2440587.5, 2460765.75, 5373484.49999999, None]
        db.executemany("INSERT INTO day_values(stamp) VALUES(?)", [(n,) for n in days])
        db.execute("CREATE TABLE imported(id INTEGER PRIMARY KEY,stamp TEXT)")
        imported = ["-1", "0", "+02440588", "5373484", "5373485", " 1743379200 ", "253402300800", None]
        db.executemany("INSERT INTO imported(stamp) VALUES(?)", [(s,) for s in imported])
        db.execute("CREATE TABLE mixed_units(id INTEGER PRIMARY KEY,stamp INTEGER)")
        units = [-210866760001, -210866760000, -1, 0, 1, 2440588, 2460766,
                 5373484, 5373485, 1711065600, 1743379200, 253402300799, 253402300800, None]
        db.executemany("INSERT INTO mixed_units(stamp) VALUES(?)", [(n,) for n in units])
        db.execute("CREATE TABLE epochs(id INTEGER PRIMARY KEY,stamp INTEGER)")
        seconds = [-210866760001, -210866760000, -62167219200, -1, 0, 1, 2460083,
                   1709164800, 253402300799, 253402300800, None]
        db.executemany("INSERT INTO epochs(stamp) VALUES(?)", [(s,) for s in seconds])
        db.execute("CREATE TABLE boundary(id INTEGER PRIMARY KEY,prior TEXT,midnight TEXT)")
        db.execute("INSERT INTO boundary VALUES(1,'1969-12-31T23:59:59.999','1969-12-31 24:00')")
        db.execute("CREATE TABLE written(id INTEGER PRIMARY KEY,stamp TEXT)")
        db.executemany("INSERT INTO written(stamp) VALUES(?)",
                       [("2024-02-29 24:00",), ("2024-02-30",), ("-0001-06-15 12:30:45",)])
        db.execute("CREATE TABLE historical(id INTEGER PRIMARY KEY,stamp TEXT)")
        db.execute("INSERT INTO historical VALUES(1,'-0001-06-15 12:30:45')")
        db.commit()
    real_days = [
        ("midnight", "SELECT id,datetime(stamp,?,?) AS instant FROM day_values ORDER BY id", ["auto", "subsec"]),
        ("shift", "SELECT id,date(stamp,?,?) AS prior,time(stamp,?) AS clock FROM day_values ORDER BY id",
         ["auto", "-1 second", "auto"]),
        ("values", "SELECT id,julianday(stamp,?) AS jd,unixepoch(stamp,?) AS seconds FROM day_values ORDER BY id",
         ["auto", "auto"]),
    ]
    if check(app, env, node, wheel, "REAL days", path, real_days) != 24:
        raise ValueError("changed REAL Julian conversions")

    integer_text = [
        ("choose", "SELECT id,datetime(stamp,?) AS instant FROM imported ORDER BY id", ["auto"]),
        ("seconds", "SELECT id,datetime(stamp,?,?) AS prior FROM imported ORDER BY id", ["unixepoch", "-1 second"]),
        ("days", "SELECT id,julianday(stamp,?) AS jd,unixepoch(stamp,?) AS seconds FROM imported ORDER BY id",
         ["auto", "auto"]),
    ]
    if check(app, env, node, wheel, "Integer text", path, integer_text) != 24:
        raise ValueError("changed integer timestamp conversions")

    text_clocks = [
        ("dates", "SELECT id,date(stamp,?) AS day,datetime(stamp,?,?) AS issued FROM events ORDER BY id",
         ["auto", "auto", "subsec"]),
        ("seconds", "SELECT id,julianday(stamp,?) AS jd,unixepoch(stamp,?,?) AS seconds FROM events ORDER BY id",
         ["auto", "auto", "subsecond"]),
        ("written", "SELECT id,datetime(stamp,?) AS original,datetime(stamp,?,?) AS shifted "
         "FROM written ORDER BY id", ["auto", "auto", "+0 days"]),
        ("cutoff", "SELECT id,strftime(?,stamp,?) AS day,time(stamp,?,?) AS prior FROM rollovers ORDER BY id",
         ["%Y-%m-%d", "auto", "auto", "-1 hour"]),
    ]
    if check(app, env, node, wheel, "Auto text", path, text_clocks) != 31:
        raise ValueError("changed automatic text timestamps")
    auto_clocks = [
        ("labels", "SELECT id,date(stamp,?) AS day,datetime(stamp,?) AS instant FROM mixed_units ORDER BY id",
         ["auto", "auto"]),
        ("numeric", "SELECT id,julianday(stamp,?) AS jd,unixepoch(stamp,?,?) AS seconds FROM mixed_units ORDER BY id",
         ["auto", "auto", "subsec"]),
        ("shift", "SELECT id,strftime(?,stamp,?,?) AS midnight,time(stamp,?) AS clock FROM mixed_units "
         "WHERE id BETWEEN ? AND ? ORDER BY id", ["%Y-%m-%d", "auto", "-12 hours", "auto", 6, 11]),
    ]
    if check(app, env, node, wheel, "Auto clocks", path, auto_clocks) != 34:
        raise ValueError("changed automatic timestamp conversion")
    explicit = [
        ("numeric", "SELECT id,julianday(stamp,?) AS jd,unixepoch(stamp,?,?) AS seconds FROM readings ORDER BY id",
         ["julianday", "julianday", "subsec"]),
        ("clock", "SELECT id,time(stamp,?) AS clock,datetime(stamp,?,?) AS issued FROM ticks ORDER BY id",
         ["julianday", "julianday", "subsecond"]),
    ]
    if check(app, env, node, wheel, "Explicit Julian", path, explicit) != 25:
        raise ValueError("changed explicit Julian dates")
    julian_cases = [
        ("ticks", "SELECT id,julianday(stamp) AS jd,julianday(stamp,?) AS prior FROM ticks ORDER BY id",
         ["-1 second"]),
        ("seconds", "SELECT id,julianday(stamp,?) AS jd,julianday(stamp,?,?) AS noon FROM epochs ORDER BY id",
         ["unixepoch", "unixepoch", "+12 hours"]),
        ("rollover", "SELECT julianday(prior) AS prior_day,julianday(midnight) AS day FROM boundary", []),
        ("readings", "SELECT id,julianday(stamp) AS jd FROM readings ORDER BY id", []),
    ]
    if check(app, env, node, wheel, "Julian instants", path, julian_cases) != 37:
        raise ValueError("changed Julian day conversion")
    epoch_cases = [
        ("ticks", "SELECT id,unixepoch(stamp,?) AS seconds,strftime(?,stamp,?) AS label FROM ticks ORDER BY id",
         ["subsec", "%s", "subsecond"]),
        ("shift", "SELECT id,unixepoch(stamp,?,?) AS seconds,strftime(?,stamp,?,?) AS label FROM ticks ORDER BY id",
         ["+1 second", "subsecond", "%s", "subsec", "+1 second"]),
        ("zero", "SELECT unixepoch(prior,?) AS before_epoch,unixepoch(midnight,?) AS at_epoch,"
         "strftime(?,prior,?) AS label FROM boundary", ["subsec", "subsecond", "%s", "subsec"]),
        ("seconds", "SELECT id,unixepoch(stamp,?,?) AS seconds FROM epochs ORDER BY id", ["unixepoch", "subsec"]),
    ]
    if check(app, env, node, wheel, "Fractional epoch", path, epoch_cases) != 38:
        raise ValueError("changed fractional epoch results")
    precise = [(fn, f"SELECT id,{fn}(stamp,?) AS label,{fn}(stamp,?,?) AS shifted "
                "FROM ticks ORDER BY id", ["subsec", "+1 second", "subsecond"]) for fn in ("time", "datetime")]
    precise.append(("epoch", "SELECT id,datetime(stamp,?,?) AS issued FROM epochs ORDER BY id",
                    ["unixepoch", "subsec"]))
    precise.append(("written", "SELECT id,datetime(stamp,?) AS issued FROM written ORDER BY id", ["subsec"]))
    if check(app, env, node, wheel, "Subsecond clocks", path, precise) != 40:
        raise ValueError("changed subsecond clocks")
    fractional = ("%f", "%H:%M:%f", "%Y-%m-%d %H:%M:%f", "%Y-%m-%dT%H:%M:%f",
                  "%Y-%m-%d %H:%M:%fZ", "%Y-%m-%dT%H:%M:%fZ")
    tick_labels = [(fmt, "SELECT id,strftime(?,stamp) AS label,strftime(?,stamp,?) AS shifted "
                    "FROM ticks ORDER BY id", [fmt, fmt, "+1 second"]) for fmt in fractional]
    if check(app, env, node, wheel, "Millisecond ticks", path, tick_labels) != 78:
        raise ValueError("changed fractional seconds")
    unix_ticks = [(fmt, "SELECT id,strftime(?,stamp,?) AS label FROM epochs ORDER BY id",
                   [fmt, "unixepoch"]) for fmt in fractional]
    if check(app, env, node, wheel, "Unix ticks", path, unix_ticks) != 66:
        raise ValueError("changed fractional Unix labels")
    display = ("%F", "%e", "%I", "%k", "%l", "%p", "%P")
    formats = [(fmt, "SELECT id,strftime(?,stamp) AS label,strftime(?,stamp,?) AS normalized "
                "FROM events ORDER BY id", [fmt, fmt, "0 days"]) for fmt in display]
    if check(app, env, node, wheel, "Display fields", path, formats) != 63:
        raise ValueError("changed event display fields")
    unix_formats = [(fmt, "SELECT id,strftime(?,stamp,?) AS label FROM epochs ORDER BY id",
                     [fmt, "unixepoch"]) for fmt in display]
    if check(app, env, node, wheel, "Unix display", path, unix_formats) != 77:
        raise ValueError("changed Unix display fields")
    labels = [(fmt, "SELECT id,strftime(?,stamp) AS label FROM events ORDER BY id", [fmt])
              for fmt in ("%H", "%M", "%S", "%H:%M", "%H:%M:%S", "%R", "%T")]
    labels.extend([
        ("minutes", "SELECT strftime(?,stamp) AS clock,count(*) AS n FROM events GROUP BY 1 ORDER BY 1", ["%H:%M"]),
        ("half past", "SELECT id,strftime(?,stamp) AS clock FROM events WHERE strftime(?,stamp)=? ORDER BY id",
         ["%T", "%M", "30"]),
    ])
    if check(app, env, node, wheel, "Event clocks", path, labels) != 73:
        raise ValueError("changed event clocks")
    adjusted = [(f"{fmt} {delta}", "SELECT id,strftime(?,stamp,?) AS label FROM events ORDER BY id", [fmt, delta])
                for fmt in ("%H", "%M", "%S", "%s", "%R", "%T", "%H:%M", "%H:%M:%S", minute, second, iso)
                for delta in ("+90 minutes", "-1 second", "+0 days")]
    if check(app, env, node, wheel, "Adjusted clocks", path, adjusted) != 297:
        raise ValueError("changed adjusted clock labels")
    combined = [(fmt, "SELECT id,strftime(?,stamp) AS issued FROM events ORDER BY id", [fmt])
                for fmt in (minute, second, iso)]
    combined.extend([
        ("minutes", "SELECT strftime(?,stamp) AS issued,count(*) AS n FROM events GROUP BY 1 ORDER BY 1", [minute]),
        ("leap day", "SELECT id,strftime(?,stamp) AS issued FROM events WHERE strftime(?,stamp)=? ORDER BY id",
         [second, minute, "2024-02-29 23:30"]),
    ])
    if check(app, env, node, wheel, "Event stamps", path, combined) != 36:
        raise ValueError("changed event timestamps")
    events = [
        ("readings", "SELECT id,datetime(stamp) AS issued FROM events ORDER BY id LIMIT ?", [9]),
        ("leap day", "SELECT id FROM events WHERE datetime(stamp)=datetime(?) ORDER BY id",
         ["2024-02-29 23:30:45"]),
        ("negative year", "SELECT datetime(stamp) AS issued FROM historical WHERE id=?", [1]),
    ]
    if check(app, env, node, wheel, "Event datetime", path, events) != 11:
        raise ValueError("changed event datetime readings")
    shifted = [(mod, "SELECT id,datetime(stamp,?) AS due FROM events ORDER BY id", [mod])
               for mod in ("+1 day", "0 days", "-7 days")]
    shifted.append(("leap day", "SELECT id,datetime(stamp,?) AS due FROM events "
                    "WHERE datetime(stamp,?)=? ORDER BY id", ["1 day", "-1 day", "2024-02-28 23:30:45"]))
    if check(app, env, node, wheel, "Event deadlines", path, shifted) != 28:
        raise ValueError("changed event deadlines")
    reminders = [(mod, "SELECT id,datetime(stamp,?) AS due FROM events ORDER BY id", [mod])
                 for mod in ("+2 hours", "-45 minutes", "+62 seconds")]
    reminders.append(("midnight", "SELECT id,datetime(stamp,?) AS reminder FROM events "
                      "WHERE datetime(stamp,?)=? ORDER BY id", ["-1 hour", "+30 minutes", "2024-03-01 00:00:45"]))
    if check(app, env, node, wheel, "Event reminders", path, reminders) != 28:
        raise ValueError("changed event reminders")
    clocks = [(mod, "SELECT id,time(stamp,?) AS shifted FROM events ORDER BY id", [mod])
              for mod in ("+2 hours", "-45 minutes", "+62 seconds", "1 day")]
    clocks.append(("midnight", "SELECT id,time(stamp,?) AS reminder FROM events "
                   "WHERE time(stamp,?)=? ORDER BY id", ["-1 hour", "+30 minutes", "00:00:45"]))
    if check(app, env, node, wheel, "Shifted clocks", path, clocks) != 37:
        raise ValueError("changed shifted clocks")
    epochs = [
        ("labels", "SELECT id,time(stamp,?) AS clock,datetime(stamp,?) AS issued FROM epochs ORDER BY id",
         ["unixepoch", "unixepoch"]),
        ("before", "SELECT id FROM epochs WHERE datetime(stamp,?)<datetime(?,?) ORDER BY id",
         ["unixepoch", 0, "unixepoch"]),
        ("missing", "SELECT id FROM epochs WHERE time(stamp,?) IS NULL ORDER BY id", ["unixepoch"]),
    ]
    if check(app, env, node, wheel, "Unix seconds", path, epochs) != 17:
        raise ValueError("changed Unix timestamp results")
    days = [
        ("labels", "SELECT id,date(stamp,?) AS issued FROM epochs ORDER BY id", ["unixepoch"]),
        ("daily", "SELECT date(stamp,?) AS issued,count(*) AS n FROM epochs GROUP BY 1 ORDER BY 1", ["unixepoch"]),
        ("first day", "SELECT id FROM epochs WHERE date(stamp,?)=date(?,?) ORDER BY id", ["unixepoch", 0, "unixepoch"]),
    ]
    if check(app, env, node, wheel, "Unix event days", path, days) != 21:
        raise ValueError("changed Unix event days")
    labels = [(fmt, "SELECT id,strftime(?,stamp,?) AS label FROM epochs ORDER BY id", [fmt, "unixepoch"])
              for fmt in ("%H", "%M", "%S", "%H:%M", "%H:%M:%S", "%R", "%T", minute, second, iso)]
    labels.append(("hourly", "SELECT strftime(?,stamp,?) AS hour,count(*) AS n FROM epochs GROUP BY 1 ORDER BY 1",
                   ["%H", "unixepoch"]))
    if check(app, env, node, wheel, "Unix event hours", path, labels) != 115:
        raise ValueError("changed Unix clock labels")
    fields = ("%Y", "%m", "%Y-%m", "%d", "%Y-%m-%d", "%w", "%u", "%j", "%Y-%j", "%W", "%U",
              "%G", "%g", "%V", "%G-W%V", "%G-W%V-%u")
    february = [("month", "SELECT id,strftime(?,stamp) AS month,strftime(?,stamp) AS period "
                 "FROM february ORDER BY id", ["%m", "%Y-%m"])]
    if check(app, env, node, wheel, "February labels", path, february) != 2:
        raise ValueError("changed February rollover")
    # Both ordinal labels differ at hour 24. Keep those complete queries in shifted_limits.
    labels = [(fmt, "SELECT id,strftime(?,stamp) AS label FROM readings ORDER BY id", [fmt])
              for fmt in fields if fmt not in ("%j", "%Y-%j")]
    if check(app, env, node, wheel, "Reading labels", path, labels) != 168:
        raise ValueError("changed Julian or bare clock calendar labels")
    readings = [("day", "SELECT id,date(stamp) AS day FROM readings ORDER BY id", [])]
    if check(app, env, node, wheel, "Date inputs", path, readings) != 12:
        raise ValueError("changed date inputs")
    calendar_days = [(mod, "SELECT id,date(stamp,?) AS day FROM readings ORDER BY id", [mod])
                     for mod in ("+1 day", "-1 day", "0 days", "weekday 1")]
    if check(app, env, node, wheel, "Reading days", path, calendar_days) != 48:
        raise ValueError("changed reading days")
    starts = [(mod, "SELECT id,date(stamp,?) AS day FROM readings ORDER BY id", [mod])
              for mod in ("start of day", "start of month", "start of year")]
    if check(app, env, node, wheel, "Reading starts", path, starts) != 36:
        raise ValueError("changed Julian or bare clock period starts")
    day_shifts = [(delta, "SELECT id,date(stamp,?) AS day FROM rollovers ORDER BY id", [delta])
                  for delta in ("+1 hour", "-90 minutes", "+1 second", "0 hours")]
    day_shifts.append(("monday", "SELECT id,date(stamp,?,?) AS monday FROM rollovers ORDER BY id",
                       ["+1 hour", "weekday 1"]))
    if check(app, env, node, wheel, "Date shifts", path, day_shifts) != 50:
        raise ValueError("changed date shift results")

    rollovers = [(f"{fmt} {delta}", "SELECT id,strftime(?,stamp,?) AS label FROM rollovers ORDER BY id", [fmt, delta])
                 for fmt in fields for delta in ("+90 minutes", "-1 second", "+0 days")]
    if check(app, env, node, wheel, "Calendar shifts", path, rollovers) != 480:
        raise ValueError("changed calendar rollovers")
    dates = [(fmt, "SELECT id,strftime(?,stamp,?) AS label FROM epochs ORDER BY id", [fmt, "unixepoch"])
             for fmt in fields]
    dates.extend((f"group {fmt}", "SELECT strftime(?,stamp,?) AS label,count(*) AS n FROM epochs "
                  "GROUP BY 1 ORDER BY 1", [fmt, "unixepoch"]) for fmt in ("%Y-%m", "%w"))
    if check(app, env, node, wheel, "Unix calendar", path, dates) != 189:
        raise ValueError("changed Unix calendar results")
    exported = [
        ("events", "SELECT id,strftime(?,stamp) AS seconds FROM events ORDER BY id", ["%s"]),
        ("round trip", "SELECT id,strftime(?,stamp,?) AS seconds FROM epochs ORDER BY id", ["%s", "unixepoch"]),
        ("midnight", "SELECT strftime(?,prior) AS before_epoch,strftime(?,midnight) AS at_epoch FROM boundary",
         ["%s", "%s"]),
    ]
    if check(app, env, node, wheel, "Event seconds", path, exported) != 21:
        raise ValueError("changed event seconds")

    numeric = [
        ("events", "SELECT id,unixepoch(stamp) AS seconds FROM events ORDER BY unixepoch(stamp),id", []),
        ("midnight", "SELECT unixepoch(prior) AS before_epoch,unixepoch(midnight) AS at_epoch FROM boundary", []),
        ("before", "SELECT id FROM boundary WHERE unixepoch(prior)<? ORDER BY id", [0]),
    ]
    if check(app, env, node, wheel, "Numeric events", path, numeric) != 11:
        raise ValueError("changed numeric events")

    offsets = [
        ("events", "SELECT id,unixepoch(stamp,?) AS seconds FROM events ORDER BY id", ["-1 hour"]),
        ("rollover", "SELECT unixepoch(prior,?) AS after,unixepoch(midnight,?) AS prior FROM boundary",
         ["+1 second", "-1 second"]),
        ("seconds", "SELECT id,unixepoch(stamp,?) AS seconds FROM epochs WHERE id BETWEEN ? AND ? ORDER BY id",
         ["unixepoch", 4, 8]),
    ]
    if check(app, env, node, wheel, "Epoch offsets", path, offsets) != 15:
        raise ValueError("changed epoch offsets")

    shifted = [
        (f"{fn} {delta}", f"SELECT id,{fn}(stamp,?,?) AS shifted FROM epochs ORDER BY id", ["unixepoch", delta])
        for fn in ("unixepoch", "datetime", "time") for delta in ("-1 second", "+1 hour")
    ]
    if check(app, env, node, wheel, "Shifted epochs", path, shifted) != 66:
        raise ValueError("changed Unix shift boundaries")

    days = [(delta, "SELECT id,date(stamp,?,?) AS day FROM epochs ORDER BY id", ["unixepoch", delta])
            for delta in ("-1 second", "+1 hour")]
    days.append(("daily", "SELECT date(stamp,?,?) AS day,count(*) AS n FROM epochs GROUP BY 1 ORDER BY 1",
                 ["unixepoch", "+1 hour"]))
    if check(app, env, node, wheel, "Shifted days", path, days) != 28:
        raise ValueError("changed shifted day results")
    shifted_limits(app, env, node, wheel, path)


def shifted_limits(app, env, node, wheel, path):
    """Keep Unix limits and bare clock differences outside matching reports."""
    import catalogue
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    sql = ("SELECT strftime('%Y-%m',stamp,'unixepoch',?) AS month,"
           "strftime('%H:%M',stamp,'unixepoch',?) AS clock,"
           "strftime('%s',stamp,'unixepoch',?) AS seconds FROM epochs WHERE id=?")
    cases = [(delta, sql, [delta, delta, delta, row]) for delta, row in (("-1 second", 2), ("+1 hour", 9))]
    answers = replay(wheel, image, cases)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for (name, query, params), actual in zip(cases, answers):
            expected, _ = catalogue.measure(app, env, node, db, path, image, query, params)
            columns = ["month", "clock", "seconds"]
            if not expected or expected["columns"] != columns or expected["rows"] != [[None, None, None]]:
                raise ValueError(f"review SQLite shift boundary {name}: {expected}")
            if actual != [name, columns, [["2000-01", "00:00", "946684800"]]]:
                raise ValueError(f"review pinned Turso shift boundary {name}: {actual}")
            print(f"Shift {name} · SQLite and RattleSQL {expected['rows']} · pyturso {VERSION} {actual[2]}")

        # Keep the entire report out of the matching totals. One hour takes
        # day 5373484.49 past the last instant in year 9999.
        query = ("SELECT id,date(stamp,?) AS day,strftime(?,stamp,?,?) AS shifted "
                 "FROM readings ORDER BY id")
        params = ["julianday", "%Y-%m-%d", "julianday", "+1 hour"]
        expected, _ = catalogue.measure(app, env, node, db, path, image, query, params)
        actual, = replay(wheel, image, [("julian", query, params)])
        if not expected or len(expected["rows"]) != 12 or expected["rows"][8] != [9, "9999-12-31", None]:
            raise ValueError(f"review SQLite Julian limit: {expected}")
        pinned = list(expected["rows"])
        pinned[8] = [9, "9999-12-31", "2000-01-01"]
        verify("julian", {**expected, "rows": pinned}, actual)
        print(f"Julian limit · SQLite and RattleSQL NULL · pyturso {VERSION} 2000-01-01")

        # A leading weekday on a bare time uses the written hour in SQLite.
        query = "SELECT date(stamp,?) AS friday FROM readings WHERE id=?"
        params = ["weekday 5", 8]
        expected, _ = catalogue.measure(app, env, node, db, path, image, query, params)
        actual, = replay(wheel, image, [("friday", query, params)])
        if not expected or expected["columns"] != ["friday"] or expected["rows"] != [["2000-01-07"]]:
            raise ValueError(f"review SQLite weekday boundary: {expected}")
        if actual != ["friday", ["friday"], [["1999-12-31"]]]:
            raise ValueError(f"review pinned Turso weekday boundary: {actual}")
        print(f"Friday · SQLite and RattleSQL {expected['rows']} · pyturso {VERSION} {actual[2]}")

        query = "SELECT id,strftime(?,stamp) AS label FROM readings ORDER BY id"
        cases = [(fmt, query, [fmt]) for fmt in ("%j", "%Y-%j")]
        for (name, sql, params), actual in zip(cases, replay(wheel, image, cases), strict=True):
            expected, _ = catalogue.measure(app, env, node, db, path, image, sql, params)
            prefix = "2000-" if name == "%Y-%j" else ""
            if not expected or len(expected["rows"]) != 12 or expected["rows"][6] != [7, prefix + "001"]:
                raise ValueError(f"review SQLite ordinal boundary {name}: {expected}")
            pinned = list(expected["rows"])
            pinned[6] = [7, prefix + "002"]
            verify(name, {**expected, "rows": pinned}, actual)
            print(f"Ordinal {name} at 24:00 · SQLite and RattleSQL {prefix}001 · pyturso {VERSION} {prefix}002")
    if corpus.fingerprint(path) != before or any(path.parent.glob(path.name + "-*")):
        raise ValueError("shift boundary snapshot changed")


def recursive_series(app, env, node, wheel, path, graph):
    """Keep a finite guard even if a consumer ignores the inner LIMIT."""
    import catalogue
    sql = ("WITH RECURSIVE seq(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM seq "
           "WHERE x<10 LIMIT ? OFFSET ?) SELECT x FROM seq")
    cases = [(name, sql, params) for name, params in (
        ("first", [5, 0]), ("second", [5, 5]), ("zero", [0, 3]),
        ("short", [2, 9]), ("past end", [1, 10]))]
    url = f"tursodatabase/turso/{dialect.PIN}/sqlite/conformance/sqlite-sqltests/recursive-cte.sqltest"
    digest = "4b48a63581af3c80e3bb87f4cfa783c0bf5a5808d785e7b84cffe90a5ae04e21"
    text = corpus.source(url, digest).read_text(encoding="utf-8")
    durations = [(f"{hint}track seconds", f"WITH tracks AS {hint}(SELECT TrackId,Name,Milliseconds "
                  "FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?) SELECT Name,Milliseconds / ? AS seconds "
                  "FROM tracks ORDER BY seconds DESC,TrackId LIMIT ?", [1, 10, 1000, 3])
                 for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Track seconds", path, durations) != 9:
        raise ValueError("changed track durations")
    hidden = [(f"{hint}hidden seconds", f"WITH tracks AS {hint}(SELECT TrackId,Name,Milliseconds "
               "FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?) SELECT Name "
               "FROM tracks ORDER BY Milliseconds / ? DESC,TrackId LIMIT ?", [1, 10, 1000, 3])
              for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Hidden seconds", path, hidden) != 9:
        raise ValueError("changed track order")
    filtered = [(f"{hint}long tracks", f"WITH tracks AS {hint}(SELECT TrackId,Name,Milliseconds "
                 "FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?) SELECT Name "
                 "FROM tracks WHERE Milliseconds / ? >= ? ORDER BY Milliseconds / ? DESC,TrackId LIMIT ?",
                 [1, 10, 1000, 270, 1000, 3]) for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Long tracks", path, filtered) != 6:
        raise ValueError("changed duration cutoff")
    picks = [(f"{hint}track picks", f"WITH tracks AS {hint}(SELECT TrackId,Name,Milliseconds "
              "FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?) SELECT Name FROM tracks "
              "WHERE TrackId=? OR Milliseconds / ? >= ? AND TrackId BETWEEN ? AND ? "
              "ORDER BY Milliseconds / ? DESC,TrackId LIMIT ?", [1, 10, 1, 1000, 240, 2, 10, 1000, 3])
             for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Track picks", path, picks) != 6:
        raise ValueError("changed track selection")
    grouped = [(f"{hint}grouped picks", f"WITH tracks AS {hint}(SELECT TrackId,Name,Milliseconds "
                "FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?) SELECT Name FROM tracks "
                "WHERE (TrackId=? OR Milliseconds / ? >= ?) AND TrackId BETWEEN ? AND ? "
                "ORDER BY Milliseconds / ? DESC,TrackId LIMIT ?", [1, 10, 1, 1000, 240, 2, 10, 1000, 3])
               for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Grouped picks", path, grouped) != 3:
        raise ValueError("changed grouped track selection")
    excluded = [(f"{hint}short tracks", f"WITH tracks AS {hint}(SELECT TrackId,Name,Milliseconds "
                 "FROM Track WHERE AlbumId=? ORDER BY TrackId LIMIT ?) SELECT Name FROM tracks "
                 "WHERE NOT (TrackId=? OR Milliseconds / ? >= ?) AND TrackId BETWEEN ? AND ? "
                 "ORDER BY Milliseconds / ? DESC,TrackId LIMIT ?", [1, 10, 1, 1000, 240, 2, 10, 1000, 3])
                for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Short tracks", path, excluded) != 9:
        raise ValueError("changed negated track selection")
    source = f"tursodatabase/turso/{dialect.PIN}/sqlite/conformance/sqlite-sqltests/cte_expressions.sqltest"
    sha = "dccffb87e6ffaca72306a6cdffad278f6b77133cb5d12375de7ace029c0f657d"
    chain = [(name, query, []) for name, _, query in dialect.queries(corpus.source(source, sha).read_text())
             if name in ("cte-multi-cte-filter-chain", "cte-comparison-chain")]
    if [case[0] for case in chain] != ["cte-multi-cte-filter-chain", "cte-comparison-chain"]:
        raise ValueError("changed filtered CTE chain")
    staff = [(f"{hint}manager IDs", f"WITH staff AS {hint}(SELECT EmployeeId,ReportsTo,LastName "
              "FROM Employee ORDER BY EmployeeId LIMIT ?) SELECT EmployeeId,LastName FROM staff "
              "WHERE ReportsTo<EmployeeId AND EmployeeId>=? ORDER BY EmployeeId LIMIT ?", [8, 1, 8])
             for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Manager IDs", path, staff) != 21:
        raise ValueError("changed manager ordering")
    ranges = [(f"{hint}staff range", f"WITH staff AS {hint}(SELECT EmployeeId,ReportsTo,LastName "
               "FROM Employee ORDER BY EmployeeId LIMIT ?) SELECT EmployeeId,LastName FROM staff "
               "WHERE EmployeeId BETWEEN ReportsTo AND ? ORDER BY EmployeeId LIMIT ?", [8, 6, 8])
              for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Staff range", path, ranges) != 15:
        raise ValueError("changed employee range")
    surnames = [(f"{hint}surnames", f"WITH staff AS {hint}(SELECT EmployeeId,FirstName,LastName "
                 "FROM Employee ORDER BY EmployeeId LIMIT ?) SELECT EmployeeId,LastName FROM staff "
                 "WHERE LastName BETWEEN FirstName AND ? ORDER BY EmployeeId LIMIT ?", [8, "T", 8])
                for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Surname range", path, surnames) != 9:
        raise ValueError("changed surname range")
    exclusions = [(f"{hint}staff exclusions", f"WITH staff AS {hint}(SELECT EmployeeId,ReportsTo,LastName "
                   "FROM Employee ORDER BY EmployeeId LIMIT ?) SELECT EmployeeId,LastName FROM staff "
                   "WHERE EmployeeId NOT IN (ReportsTo, ?) ORDER BY EmployeeId LIMIT ?", [8, 6, 8])
                  for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Staff exclusions", path, exclusions) != 18:
        raise ValueError("changed staff exclusions")
    albums = [(f"{hint}self-titled {op}", f"WITH q AS {hint}(SELECT AlbumId,Title,Name FROM Album "
               "JOIN Artist ON Album.ArtistId=Artist.ArtistId ORDER BY AlbumId LIMIT ?) "
               f"SELECT AlbumId,Title FROM q WHERE Title {op} q.Name ORDER BY AlbumId", [347])
              for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ") for op in ("LIKE", "GLOB")]
    if check(app, env, node, wheel, "Self-titled", path, albums) != 69:
        raise ValueError("changed self-titled album matches")
    for op, wild, count in (("LIKE", "%", 62), ("GLOB", "*", 60)):
        contains = [(f"{hint}artist in title {op}", f"WITH q AS {hint}(SELECT AlbumId,Title,Name FROM Album "
                     "JOIN Artist ON Album.ArtistId=Artist.ArtistId ORDER BY AlbumId LIMIT ?) "
                     f"SELECT AlbumId,Title FROM q WHERE Title {op} concat(?,q.Name,?) ORDER BY AlbumId",
                     [347, wild, wild]) for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
        if check(app, env, node, wheel, f"Artist {op}", path, contains) != 3 * count:
            raise ValueError("changed artist matches in album titles")
    case_only = [(f"{hint}artist case", f"WITH q AS {hint}(SELECT AlbumId,Title,Name FROM Album "
                  "JOIN Artist ON Album.ArtistId=Artist.ArtistId ORDER BY AlbumId LIMIT ?) "
                  "SELECT AlbumId,Title FROM q WHERE like(concat(?,Name,?),Title)=1 "
                  "AND glob(concat(?,Name,?),Title)=0 ORDER BY AlbumId", [347, "%", "%", "*", "*"])
                 for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Artist case", path, case_only) != 6:
        raise ValueError("changed case-sensitive artist matches")
    short = [(f"{hint}short titles", f"WITH q AS {hint}(SELECT TrackId,Name FROM Track ORDER BY TrackId LIMIT ?) "
              "SELECT TrackId,Name FROM q WHERE length(q.Name)<=? AND octet_length(Name)>? ORDER BY TrackId",
              [3503, 5, 5]) for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Title bytes", path, short) != 18:
        raise ValueError("changed short multibyte titles")
    missing = [(f"{hint}missing albums", f"WITH q AS {hint}(SELECT Artist.ArtistId,Artist.Name,Album.AlbumId "
                "FROM Artist LEFT JOIN Album ON Artist.ArtistId=Album.ArtistId "
                "ORDER BY Artist.ArtistId,Album.AlbumId LIMIT ?) "
                "SELECT ArtistId,Name FROM q WHERE typeof(q.AlbumId)=? ORDER BY ArtistId LIMIT ?",
                [500, "null", 5]) for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "No albums", path, missing) != 15:
        raise ValueError("changed artists without albums")
    midnight = []
    for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED "):
        page = f"WITH q AS {hint}(SELECT InvoiceId,InvoiceDate FROM Invoice ORDER BY InvoiceId LIMIT ?) "
        midnight.append((f"{hint}midnight page", page + "SELECT InvoiceId,InvoiceDate FROM q "
                         "WHERE time(q.InvoiceDate) BETWEEN ? AND ? ORDER BY InvoiceId LIMIT ? OFFSET ?",
                         [412, "00:00:00", "00:59:59", 5, 407]))
        midnight.append((f"{hint}bare time", page + "SELECT count(*) AS n FROM q WHERE time(q.InvoiceDate)", [412]))
    if check(app, env, node, wheel, "Midnight", path, midnight) != 18:
        raise ValueError("changed midnight invoice page")
    december = [(f"{hint}December invoices", f"WITH q AS {hint}(SELECT InvoiceId,InvoiceDate FROM Invoice "
                 "ORDER BY InvoiceId LIMIT ?) SELECT InvoiceId,date(InvoiceDate) AS day FROM q "
                 "WHERE date(q.InvoiceDate) BETWEEN ? AND ? ORDER BY InvoiceId",
                 [412, "2025-12-01", "2025-12-31"]) for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "December", path, december) != 21:
        raise ValueError("changed December invoice dates")
    due = [(f"{hint}January due dates", f"WITH q AS {hint}(SELECT InvoiceId,InvoiceDate FROM Invoice "
            "ORDER BY InvoiceId LIMIT ?) SELECT InvoiceId,date(InvoiceDate,?) AS due FROM q "
            "WHERE date(q.InvoiceDate,?) BETWEEN ? AND ? ORDER BY InvoiceId",
            [412, "+14 days", "+14 days", "2026-01-01", "2026-01-31"])
           for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
    if check(app, env, node, wheel, "Due dates", path, due) != 3:
        raise ValueError("changed January due dates")
    periods = [(f"invoices by {unit}", "SELECT date(InvoiceDate,?) AS period,count(*) AS n "
                "FROM Invoice GROUP BY 1 ORDER BY 1", [f"start of {unit}"])
               for unit in ("day", "month", "year")]
    periods.append(("quiet months", "SELECT date(InvoiceDate,?) AS period,count(*) AS n FROM Invoice "
                    "GROUP BY 1 HAVING count(*)<? ORDER BY 1", ["start of month", 7]))
    if check(app, env, node, wheel, "Invoice periods", path, periods) != 354 + 60 + 5 + 6:
        raise ValueError("changed Chinook invoice periods")
    mondays = [
        ("Monday batches", "SELECT date(InvoiceDate,?) AS monday,count(*) AS n FROM Invoice "
         "GROUP BY 1 ORDER BY 1", ["weekday 1"]),
        ("December batch", "SELECT InvoiceId,InvoiceDate,date(InvoiceDate,?) AS monday FROM Invoice "
         "WHERE date(InvoiceDate,?)=? ORDER BY InvoiceId", ["weekday 1", "weekday 1", "2025-12-08"]),
    ]
    if check(app, env, node, wheel, "Monday batches", path, mondays) != 202 + 4:
        raise ValueError("changed Monday invoice batches")
    terms = [
        ("14-day terms", "SELECT date(InvoiceDate,?,?) AS monday,count(*) AS n FROM Invoice "
         "GROUP BY 1 ORDER BY 1", ["+14 days", "weekday 1"]),
        ("December payments", "SELECT InvoiceId,InvoiceDate,date(InvoiceDate,?,?) AS monday FROM Invoice "
         "WHERE date(InvoiceDate,?,?)=? ORDER BY InvoiceId",
         ["+14 days", "weekday 1", "+14 days", "weekday 1", "2025-12-22"]),
    ]
    if check(app, env, node, wheel, "Payment terms", path, terms) != 202 + 4:
        raise ValueError("changed 14-day Monday payments")
    closes = [
        ("prior month ends", "SELECT date(InvoiceDate,?,?) AS prior,count(*) AS n FROM Invoice "
         "GROUP BY 1 ORDER BY 1", ["start of month", "-1 day"]),
        ("leap day close", "SELECT InvoiceId,InvoiceDate,date(InvoiceDate,?,?) AS prior FROM Invoice "
         "WHERE date(InvoiceDate,?,?)=? ORDER BY InvoiceId",
         ["start of month", "-1 day", "start of month", "-1 day", "2024-02-29"]),
    ]
    if check(app, env, node, wheel, "Month ends", path, closes) != 60 + 7:
        raise ValueError("changed prior month ends")
    end = ["start of month", "+1 month", "-1 day"]
    current = [
        ("monthly close", "SELECT date(InvoiceDate,?,?,?) AS closing,count(*) AS n FROM Invoice "
         "GROUP BY 1 ORDER BY 1", end),
        ("leap month", "SELECT InvoiceId,InvoiceDate,date(InvoiceDate,?,?,?) AS closing FROM Invoice "
         "WHERE date(InvoiceDate,?,?,?)=? ORDER BY InvoiceId", [*end, *end, "2024-02-29"]),
    ]
    if check(app, env, node, wheel, "Current month", path, current) != 60 + 7:
        raise ValueError("changed current month ends")
    adjacent = [(offset, "SELECT date(InvoiceDate,?,?) AS period,count(*) AS n FROM Invoice "
                 "GROUP BY 1 ORDER BY 1", ["start of month", offset]) for offset in ("-1 month", "+1 month")]
    adjacent.append(("January rollover", "SELECT InvoiceId,date(InvoiceDate,?,?) AS following FROM Invoice "
                     "WHERE date(InvoiceDate,?,?)=? ORDER BY InvoiceId",
                     ["start of month", "+1 month", "start of month", "-1 month", "2025-11-01"]))
    if check(app, env, node, wheel, "Adjacent months", path, adjacent) != 120 + 7:
        raise ValueError("changed adjacent month reports")
    annual = [
        ("prior year", "SELECT date(InvoiceDate,?,?) AS prior,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["start of year", "-1 year"]),
        ("year end", "SELECT date(InvoiceDate,?,?,?) AS closing,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1",
         ["start of year", "+1 year", "-1 day"]),
        ("annual page", "SELECT InvoiceId,date(InvoiceDate,?,?,?) AS closing FROM Invoice "
         "WHERE date(InvoiceDate,?,?)=? ORDER BY InvoiceId LIMIT ? OFFSET ?",
         ["start of year", "+1 year", "-1 day", "start of year", "-1 year", "2024-01-01", 5, 75]),
    ]
    if check(app, env, node, wheel, "Annual reports", path, annual) != 15:
        raise ValueError("changed annual invoices")
    # Keep these supplemental reports separate from the fixed benchmark.
    def invoice_labels(suite, formats, display, key, value, expected_rows):
        groups = "SELECT strftime(?,InvoiceDate) AS period,count(*) AS n FROM Invoice GROUP BY 1 ORDER BY 1"
        detail = ("SELECT InvoiceId,strftime(?,InvoiceDate) AS period FROM Invoice "
                  "WHERE strftime(?,InvoiceDate)=? ORDER BY InvoiceId")
        reports = [(fmt, groups, [fmt]) for fmt in formats]
        reports.append((value, detail, [display, key, value]))
        if check(app, env, node, wheel, suite, path, reports) != expected_rows:
            raise ValueError(f"changed row count for {suite}")

    invoice_labels("Invoice labels", ("%Y", "%m", "%Y-%m"), "%Y-%m", "%Y-%m", "2024-02", 84)
    invoice_labels("Daily invoices", ("%d", "%Y-%m-%d", "%w", "%u"), "%Y-%m-%d", "%d", "31", 406)
    invoice_labels("Days and weeks", ("%j", "%Y-%j", "%W", "%U"), "%Y-%m-%d", "%j", "060", 756)
    invoice_labels("ISO weeks", ("%G", "%V", "%G-W%V", "%g", "%G-W%V-%u"), "%Y-%m-%d", "%G-W%V", "2020-W53", 624)
    # Chinook stores EmployeeId in the rowid and leaves the top manager's ReportsTo NULL.
    hierarchy = [
        ("team", "WITH team(n) AS (VALUES(?) UNION SELECT e.EmployeeId FROM Employee e JOIN team "
         "ON e.ReportsTo=team.n) SELECT n FROM team ORDER BY n", [2]),
        ("managers", "WITH chain(n) AS (VALUES(?) UNION SELECT e.ReportsTo FROM Employee e JOIN chain "
         "ON e.EmployeeId=chain.n WHERE e.ReportsTo IS NOT NULL) SELECT n FROM chain ORDER BY n", [8]),
        ("team reversed", "WITH team(n) AS (VALUES(?) UNION SELECT e.EmployeeId FROM team AS t INNER JOIN "
         "Employee e ON t.n=e.ReportsTo) SELECT n FROM team ORDER BY n", [2]),
        ("managers reversed", "WITH chain(n) AS (VALUES(?) UNION SELECT e.ReportsTo FROM chain c JOIN "
         "Employee AS e ON c.n=e.EmployeeId WHERE e.ReportsTo IS NOT NULL) SELECT n FROM chain ORDER BY n", [8]),
        ("team levels", "WITH team(n,d) AS (VALUES(?,0) UNION ALL SELECT e.EmployeeId,t.d+1 "
         "FROM team t JOIN Employee e ON t.n=e.ReportsTo WHERE t.d<? ORDER BY 2,1) SELECT n,d FROM team", [1, 2]),
    ]
    # Start with manager 6 before 2 so replacing FIFO ties by EmployeeId is observable.
    for label, order in (("fifo", ""), ("by level", "ORDER BY 2"), ("deepest", "ORDER BY 2 DESC")):
        hierarchy.append((label, "WITH team(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT e.EmployeeId,t.d+1 "
                          f"FROM team t JOIN Employee e ON t.n=e.ReportsTo {order}) SELECT n,d FROM team", [6, 2]))
    # Employee 2 is both a seed and a report of employee 1.
    for order in ("1", "1,2", "1,2 DESC"):
        hierarchy.append((f"employee priority {order}",
                          "WITH team(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT e.EmployeeId,t.d+1 "
                          f"FROM team t JOIN Employee e ON t.n=e.ReportsTo ORDER BY {order} LIMIT ? OFFSET ?) "
                          "SELECT n,d FROM team", [1, 2, 1, 1]))
    hierarchy.append(("overlapping teams", "WITH team(n,d) AS (VALUES(?,0),(?,0),(?,0) UNION "
                      "SELECT e.EmployeeId,t.d+1 FROM team t JOIN Employee e ON t.n=e.ReportsTo "
                      "ORDER BY 2,1) SELECT n,d FROM team", [1, 2, 2]))
    # A zero cutoff always keeps the seed. Inclusive guards also expand it.
    for guard in ("t.d<=?", "?>=t.d", "?>d", "d<?"):
        hierarchy.append((f"manager cutoff {guard}",
                          "WITH team(n,d) AS (VALUES(?,0) UNION ALL SELECT e.ReportsTo,t.d+1 "
                          "FROM team t JOIN Employee e ON t.n=e.EmployeeId "
                          f"WHERE e.ReportsTo IS NOT NULL AND {guard} ORDER BY 2,1) SELECT n,d FROM team", [8, 0]))
    for source in ("team t JOIN Employee e", "Employee e JOIN team t"):
        hierarchy.append((f"names from {source}", "WITH RECURSIVE team(n,d) AS (VALUES(?,0) UNION ALL "
                          "SELECT e.EmployeeId,t.d+1 FROM team t JOIN Employee e ON t.n=e.ReportsTo "
                          f"WHERE t.d<=?) SELECT e.LastName,t.d FROM {source} ON t.n=e.EmployeeId "
                          "ORDER BY t.d,e.EmployeeId", [1, 0]))
    for mode in ("UNION", "UNION ALL"):
        hierarchy.append((f"team pairs {mode}", f"WITH RECURSIVE team(n,d) AS (VALUES(?,0),(?,0),(?,0) {mode} "
                          "SELECT e.EmployeeId,t.d+1 FROM team t JOIN Employee e ON t.n=e.ReportsTo "
                          "WHERE t.d<=?) SELECT a.n,a.d,b.d FROM team a JOIN team b ON a.n=b.n "
                          "ORDER BY a.n,a.d,b.d", [1, 2, 2, 0]))
    for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED "):
        hierarchy.append((f"{hint}team levels", f"WITH RECURSIVE team(n,d) AS {hint}(VALUES(?,0) UNION ALL "
                          "SELECT e.EmployeeId,t.d+1 FROM team t JOIN Employee e ON t.n=e.ReportsTo "
                          f"WHERE t.d<?), levels(depth,people) AS {hint}(SELECT d,count(*) FROM team GROUP BY d) "
                          "SELECT depth,people FROM levels ORDER BY depth LIMIT ? OFFSET ?", [1, 4, 3, 1]))
        hierarchy.append((f"{hint}largest levels", f"WITH RECURSIVE team(n,d) AS {hint}(VALUES(?,0) UNION ALL "
                          "SELECT e.EmployeeId,t.d+1 FROM team t JOIN Employee e ON t.n=e.ReportsTo "
                          f"WHERE t.d<?), levels(depth,people) AS {hint}(SELECT d,count(*) FROM team GROUP BY d), "
                          f"large(level,size) AS {hint}(SELECT depth,people FROM levels WHERE people>=? "
                          "ORDER BY people DESC,depth LIMIT ?) SELECT level,size FROM large ORDER BY level "
                          "LIMIT ? OFFSET ?", [1, 4, 2, 2, 3, 0]))
    if check(app, env, node, wheel, "Chinook hierarchy", path, hierarchy) != 114:
        raise ValueError("changed employee hierarchy")
    for mode in ("breadth-first", "depth-first"):
        traversal = "recursive-cte-graph-" + mode
        body, = [body for name, body, _ in dialect.CASE.findall(text) if name.strip() == traversal]
        setup, query = body.split("WITH ", 1)
        snapshot = graph.with_name(mode + ".db")
        with closing(sqlite3.connect(snapshot)) as db:
            db.executescript(setup)
        if check(app, env, node, wheel, mode, snapshot, [(traversal, "WITH " + query.strip(), [])]) != 7:
            raise ValueError(f"changed {mode} traversal")
    indexed = "recursive-cte-recursive-step-joins-indexed-table"
    body, = [body for name, body, _ in dialect.CASE.findall(text) if name.strip() == indexed]
    setup, query = body.split("WITH RECURSIVE ", 1)
    tree = graph.with_name("indexed.db")
    with closing(sqlite3.connect(tree)) as db:
        db.executescript(setup)
    if check(app, env, node, wheel, "Indexed tree", tree, [(indexed, "WITH RECURSIVE " + query.strip(), [])]) != 5:
        raise ValueError("changed recursive indexed join")
    # This pinned case owns its schema. Only run its setup on a fresh fixture.
    diamond = "recursive-cte-graph-union-deduplicates-diamonds"
    body, = [body for name, body, _ in dialect.CASE.findall(text) if name.strip() == diamond]
    setup, query = body.split("WITH ", 1)
    with closing(sqlite3.connect(graph)) as db:
        db.executescript(setup)
    if check(app, env, node, wheel, "Graph traversal", graph, [(diamond, "WITH " + query.strip(), [])]) != 5:
        raise ValueError("changed diamond traversal")
    # Reuse the pinned diamond for two bounded queries over distinct pairs.
    pairs = []
    for order in ("2,1", "2 DESC,1 LIMIT 6 OFFSET 1"):
        pairs.append((f"distinct pairs {order}", "WITH path(n,d) AS (VALUES(1,0),(1,0),(4,0) UNION "
                      "SELECT child,d+1 FROM edge JOIN path ON edge.parent=path.n "
                      f"WHERE path.d<4 ORDER BY {order}) SELECT n,d FROM path", []))
    pairs.append(("nearest root", "WITH path(n,d) AS (VALUES(1,0),(1,0),(4,0) UNION "
                  "SELECT child,d+1 FROM edge JOIN path ON edge.parent=path.n WHERE path.d<4) "
                  "SELECT n,min(d) FROM path GROUP BY n ORDER BY n", []))
    if check(app, env, node, wheel, "Graph pairs", graph, pairs) != 23:
        raise ValueError("changed diamond depth pairs")
    # Replay the unchanged query with the same endpoints in different physical slots.
    wide = graph.with_name("routes.db")
    with closing(sqlite3.connect(wide)) as db:
        db.executescript(setup)
        db.executescript("""ALTER TABLE edge RENAME TO seed;
            CREATE TABLE edge(id INTEGER PRIMARY KEY, child INTEGER, info BLOB, parent INTEGER);
            INSERT INTO edge(child,info,parent) SELECT child,zeroblob(8192),parent FROM seed;
            DROP TABLE seed;""")
    if check(app, env, node, wheel, "Graph payload", wide, [(diamond, "WITH " + query.strip(), [])]) != 5:
        raise ValueError("changed traversal with edge payloads")
    names = ["recursive-cte-multiple-anchor-rows", "recursive-cte-multiple-anchor-arms",
             "recursive-cte-multiple-recursive-arms",
             "recursive-cte-union-stops-cycle", "recursive-cte-large-union-cycle-uses-global-distinct-index",
             "recursive-cte-order-alias-from-anchor", "recursive-cte-order-alias-from-recursive-term",
             "recursive-cte-order-qualified-expression", "recursive-cte-dependency-chain", "recursive-cte-aliased-self-reference",
             "recursive-cte-order-is-priority-queue-not-final-sort"]
    pinned = [(name, query, []) for name, _, query in dialect.queries(text) if name in names]
    if [case[0] for case in pinned] != names:
        raise ValueError("changed recursive query selection")
    cases.extend(pinned)
    cases.extend(chain)  # VALUES has no table page statistics.
    invalid = "recursive-cte-order-qualified-non-result-column-errors"
    bad_sql, = [query for name, _, query in dialect.queries(text, errors=True) if name == invalid]
    before = corpus.fingerprint(path)
    image = path.read_bytes()
    answers = replay(wheel, image, cases + [(invalid, bad_sql, [])])
    diagnostic = "1st ORDER BY term does not match any column in the result set"
    if answers.pop() != [invalid, "Parse error: " + diagnostic]:
        raise ValueError("unexpected Turso recursive order diagnostic")
    # A generated series has no table traversal to measure.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for (name, query, params), actual in zip(cases, answers):
            cur = db.execute(query, params)
            verify(name, {"columns": [col[0] for col in cur.description], "rows": cur.fetchall()}, actual)
            catalogue.check_cli(path, query, params, db, True)
            if not catalogue.check_drivers(app, env, node, db, path, image, query, params):
                raise ValueError(f"SDK refused recursive query {name}")
        dialect.check_invalid(db, path, "recursive-cte", invalid, bad_sql, expected=diagnostic)
        if catalogue.check_drivers(app, env, node, db, path, image, bad_sql, []):
            raise ValueError("SDK accepted a non-result recursive order key")
    if before != corpus.fingerprint(path) or any(path.parent.glob(path.name + "-*")):
        raise ValueError("recursive page snapshot changed")
    print("Recursive series · CLI, Python, Node and pyturso matched SQLite on 5 pages and 13 queries · 1 invalid checked")


def sample(wheel, path):
    dialect.snapshot(path)
    before = corpus.fingerprint(path)
    cases = [(f"{suite}/{name}", sql, []) for suite, pin in dialect.SUITES.items()
             for name, _, sql in dialect.selected(suite, *pin)]
    answers = replay(wheel, path.read_bytes(), cases)
    reordered = []
    refused = []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for (name, sql, _), actual in zip(cases, answers):
            suite, case = name.split("/", 1)
            status, _ = dialect.run_query(db, path, suite, case, sql)
            if status is None:
                raise ValueError(f"RattleSQL refused {name}")
            if status == "different order":
                reordered.append(name)
            if name == REFUSAL[0] and actual == REFUSAL:
                refused.append(name)
                continue
            cursor = db.execute(sql)
            verify(name, {"columns": [c[0] for c in cursor.description], "rows": cursor.fetchall()}, actual)
    if corpus.fingerprint(path) != before:
        raise ValueError("sample snapshot changed")
    report = json.loads((dialect.ROOT / "site/queries.json").read_text())
    known = {f"{suite}/{case}" for suite, results in report["suites"].items()
             for case in results.get("differentOrder", [])}
    if report["pin"] != dialect.PIN or set(reordered) != known:
        raise ValueError("review the sample pin or changed RattleSQL order with make dialect")
    if len(cases) != 358 or refused != [REFUSAL[0]]:
        raise ValueError("review changed Turso selection or refusal")
    print(f"First sample · RattleSQL {len(cases)}/{len(cases)} · {len(reordered)} in a different order")
    for name in reordered:
        print(f"  reordered  {name}")
    print(f"First sample · pyturso {len(cases) - len(refused)}/{len(cases)} · all matches in order")
    print(f"  refused    {REFUSAL[0]} · {REFUSAL[1]}")


def pinned_wheel():
    if (sys.platform != "linux" or platform.machine() != "x86_64"
            or sys.implementation.name != "cpython" or sys.version_info < (3, 10)):
        raise RuntimeError("the pinned wheel requires Linux x86-64 and CPython 3.10+")
    return corpus.source(WHEEL, DIGEST, origin="https://files.pythonhosted.org/packages/")


def run(app, env):
    import catalogue
    import workloads
    wheel = pinned_wheel()
    node = consumer(app, env)
    print(f"SQLite {sqlite3.sqlite_version} · RattleSQL CLI, Python and Node · pyturso {VERSION}", flush=True)
    # Keep the original window sample and its row count independently reproducible.
    suites = (
        ("Chinook windows", catalogue.NEIGHBOR_INPUTS + catalogue.PAIRED_WINDOWS, 16, 101),
        ("Window keys", catalogue.WINDOW_COLLATIONS, 6, 41),
        ("Result order", catalogue.ORDER_COLLATIONS, 7, 28),
        ("Frame values", catalogue.FRAME_EXPRESSIONS, 4, 9),
        ("Window functions", catalogue.WINDOW_FUNCTIONS, 4, 14),
        ("Window literals", catalogue.WINDOW_LITERALS, 4, 14),
        ("Joined windows", catalogue.JOIN_WINDOWS, 7, 25),
        ("Window choices", catalogue.CASE_WINDOWS, 4, 16),
        ("UNION ALL", catalogue.UNION_ALL, 5, 19),
        ("Track and album labels", catalogue.TAGGED, 8, 16),
        ("Title and credit matches", catalogue.MEMBERSHIP, 8, 17),
        ("Ordered UNION ALL", catalogue.ORDERED_UNION, 10, 34),
        ("Title sets", catalogue.TITLE_SETS, 15, 7193),
        ("Mixed sets", catalogue.MIXED_TITLES, 6, 348),
        ("Compound pages", catalogue.SET_PAGES, 6, 9),
        ("Table counts", catalogue.INVENTORIES, 5, 39),
        ("Recordings", catalogue.RECORDINGS, 6, 22),
        ("Radio slots", catalogue.RADIO, 10, 32),
        ("Numeric filters", catalogue.NUMERIC_FILTERS, 10, 19),
        ("Parentheses", catalogue.PARENTHESES, 8, 828),
        ("Download limits", catalogue.DOWNLOADS, 4, 11),
        ("Composer credits", catalogue.COMPOSERS, 5, 10),
        ("Credit flags", catalogue.FLAGS, 4, 16),
        ("Billing states", catalogue.STATES, 4, 13),
        ("Credit pairs", catalogue.CREDIT_PAIRS, 4, 14),
        ("Comparison flags", catalogue.COMPARISON_FLAGS, 4, 23),
        ("Length flags", catalogue.LENGTH_FLAGS, 4, 28),
        ("Range flags", catalogue.RANGE_FLAGS, 6, 28),
        ("Playlist picks", catalogue.LIST_FLAGS, 6, 30),
        ("Playlist lengths", catalogue.PAIR_FLAGS, 3, 10),
        ("Distinct flags", catalogue.DISTINCT_FLAGS, 4, 8),
        ("Album sizes", catalogue.ALBUM_PAGES[2:], 3, 17),
        ("Album ranges", catalogue.ALBUM_RANGES, 6, 23),
        ("Track filters", catalogue.TRACK_FILTERS, 14, 99),
        ("Album totals", catalogue.ALBUM_TOTALS, 5, 5),
        ("Import summaries", catalogue.IMPORT_SUMMARIES, 5, 5),
        ("Track progress", catalogue.TRACK_PROGRESS, 4, 4),
        ("Import bounds", catalogue.IMPORT_BOUNDS, 7, 7),
        ("Import checks", catalogue.IMPORT_CHECKS, 11, 28),
        ("Next track tests", catalogue.NEXT_ID_TESTS, 12, 38),
        ("Hidden filters", catalogue.HIDDEN_FILTERS, 11, 31),
        ("Album credits", catalogue.CREDIT_COUNTS, 5, 17),
        ("Credit rules", catalogue.CREDIT_LOGIC, 5, 17),
        ("Import rules", catalogue.IMPORT_LOGIC, 5, 8),
        ("Credit truth", catalogue.CREDIT_TRUTH, 5, 16),
        ("Import truth", catalogue.IMPORT_TRUTH, 5, 5),
        ("Grouped IDs", catalogue.ALBUM_KEYS, 5, 13),
        ("Billing groups", catalogue.INVOICE_KEYS, 14, 65),
        ("Country ranges", catalogue.COUNTRY_BANDS, 12, 66),
        ("Billing flags", catalogue.BILLING_FLAGS, 12, 24),
        ("Import pairs", catalogue.IMPORT_PAIRS, 5, 19),
        ("Import choices", catalogue.IMPORT_CHOICES, 5, 28),
        ("Unique tracks", catalogue.UNIQUE_TRACKS, 6, 8),
        ("Album sizes by range", catalogue.ALBUM_BANDS, 5, 12),
        ("Album sizes and IDs", catalogue.ALBUM_PICKS, 9, 33),
    )
    names = {}
    for suite, cases, _, _ in suites:
        for name, *_ in cases:
            if name in names:
                raise ValueError(f"duplicate Chinook query {name!r} in {names[name]} and {suite}")
            names[name] = suite
    music = corpus.chinook()
    with TemporaryDirectory() as tmp:
        total = 0
        queries_run = 0
        folder = Path(tmp)
        for suite, path in (("Chinook", music), ("issues", workloads.tracker(folder)),
                            ("airports", corpus.airports(folder))):
            cases = [(r["name"], r["sql"], r["params"]) for r in requests(suite)]
            total += check(app, env, node, wheel, suite, path, cases)
            queries_run += len(cases)
        if (queries_run, total) != (36, 168):
            raise ValueError("review changed application row count")
        for suite, cases, size, rows in (("Issue owners", workloads.OWNERS, 5, 19),
                                         ("Issue queues", workloads.QUEUES, 5, 13),
                                         ("Owner flags", workloads.MARKED, 2, 8),
                                         ("Assignments", workloads.ASSIGNMENTS, 5, 27),
                                         ("Owner audits", workloads.AUDITS, 2, 8)):
            count = check(app, env, node, wheel, suite, folder / "issues.db", cases)
            if (len(cases), count) != (size, rows):
                raise ValueError(f"review changed pages for {suite}")
            total += count
            queries_run += len(cases)
        for suite, queries, size, rows in suites:
            cases = [(name, sql, params) for name, sql, params, _ in queries]
            if len(cases) != size or not all(params for _, _, params in cases):
                raise ValueError(f"expected {size} bound queries for {suite}")
            count = check(app, env, node, wheel, suite, music, cases)
            if count != rows:
                raise ValueError(f"review changed row count for {suite}")
            total += count
            queries_run += len(cases)
        # This is one query at every slider position. Keep parameter
        # sweeps separate from the fixed application totals.
        splits = [(f"split at {n}", catalogue.ALBUM_SPLIT, [n]*4 + [1, 8]) for n in range(77)]
        if check(app, env, node, wheel, "Import sweep", music, splits) != 77 * 8:
            raise ValueError("expected eight albums at every import cutoff")
        # Run the entire title projection. Only the 20 changed counts
        # are displayed on the site. All 3,503 rows must agree here.
        with closing(sqlite3.connect(music.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            titles = catalogue.title_snapshot(db, folder)
            indexed = catalogue.title_snapshot(db, folder, indexed=True)
        # These four controls cross-check the endpoints of one existing
        # request. As with the import sweep, keep them out of the totals.
        if check(app, env, node, wheel, "Title cutoffs", indexed, catalogue.TITLE_CUTS) != 4:
            raise ValueError("expected four cumulative title counts")
        ranges = [(name, sql, params) for name, sql, params, _ in catalogue.TITLE_RANGES + catalogue.TITLE_INTERVALS]
        count = check(app, env, node, wheel, "Title ranges", indexed, ranges)
        if (len(ranges), count) != (18, 59):
            raise ValueError("review indexed title pages")
        total += count
        queries_run += len(ranges)
        count = check(app, env, node, wheel, "Title spellings", titles, [("spellings", catalogue.SPELLING, [1])])
        if count != 3503:
            raise ValueError("review changed title count")
        total += count
        queries_run += 1
        pages = count_pages(app, env, node, wheel, music)
        # A different page contributes no matching rows, even if it has
        # a common prefix. The control passed the full typed check above.
        size = queries_run + len(pages)
        print("Matches with SQLite · column names, values, types and order")
        agreed = [page for page in pages if page["sqlite"] == page["turso"]]
        for engine, matches in (("RattleSQL", pages), (f"pyturso {VERSION}", agreed)):
            count = queries_run + len(matches)
            rows = total + sum(len(page["sqlite"]) for page in matches)
            print(f"{engine:16} {count}/{size} queries · {rows:,} rows · {size-count} different results", flush=True)
        check_request_table(size, total + sum(len(page["sqlite"]) for page in pages))
        pairs = [(f"{hint}match by {key}", f"WITH page AS {hint}(SELECT AlbumId,ArtistId,Title FROM Album "
                  "ORDER BY AlbumId LIMIT ? OFFSET ?) SELECT a.AlbumId,b.Title FROM page a "
                  f"JOIN page b ON a.{key}=b.{key} WHERE a.AlbumId=? ORDER BY b.AlbumId", [10, 0, 1])
                 for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ") for key in ("ArtistId", "Title")]
        if check(app, env, node, wheel, "Album self-joins", music, pairs) != 9:
            raise ValueError("changed album pairs")
        pages = [(f"{hint}album page", f"WITH page AS {hint}(SELECT AlbumId,ArtistId,Title FROM Album "
                  "ORDER BY AlbumId LIMIT ? OFFSET ?) SELECT AlbumId,Title FROM page WHERE ArtistId=? "
                  "ORDER BY AlbumId DESC", [10, 0, 1]) for hint in ("", "MATERIALIZED ", "NOT MATERIALIZED ")]
        if check(app, env, node, wheel, "Album pages", music, pages) != 6:
            raise ValueError("changed album pages")
        # SQLAlchemy 2.0.41 SQLite dialect, Album ordered by artist and primary key, offset(2).
        offset_sql = ('SELECT "Album"."AlbumId", "Album"."ArtistId", "Album"."Title" \nFROM "Album" \n'
                      'WHERE "Album"."ArtistId" <= ? ORDER BY "Album"."ArtistId", "Album"."AlbumId"\n'
                      ' LIMIT ? OFFSET ?')
        offsets = [
            ("albums", offset_sql, [4, -1, 2]),
            ("past end", offset_sql, [4, -1, 50]),
            ("comma", "SELECT AlbumId FROM Album WHERE ArtistId<=? ORDER BY AlbumId DESC LIMIT ?,?", [4, 2, -1]),
        ]
        if check(app, env, node, wheel, "Album offsets", music, offsets) != 8:
            raise ValueError("changed offset-only album pages")
        chinook_metadata(app, env, node, wheel, music)
        slots = [
            ("mixed", "SELECT AlbumId,Title FROM Album WHERE ArtistId=?2 OR ArtistId=?1 "
                      "ORDER BY AlbumId LIMIT ?", [1, 2, 3]),
            ("reuse", "SELECT AlbumId,Title FROM Album WHERE ArtistId=?1 AND AlbumId>=?1 "
                      "ORDER BY AlbumId LIMIT ?2", [1, 2]),
            ("labels", "SELECT ?2,?1,?2 FROM Album WHERE AlbumId=?1", [3, "hello"]),
        ]
        if check(app, env, node, wheel, "Numbered slots", music, slots) != 6:
            raise ValueError("changed numbered album queries")
        clock_reports(app, env, node, wheel, music, folder / "clocks.db")
        recursive_series(app, env, node, wheel, music, folder / "graph.db")
        sample(wheel, folder / "sample.db")
        compounds(app, env, node, wheel, folder / "compound.db")
