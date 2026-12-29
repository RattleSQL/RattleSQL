"""Scalar functions on stored columns and on subquery outputs."""
from contextlib import closing
import itertools
import json
import random
import sqlite3

from support import DatabaseCase


class Functions(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT,n INTEGER,r REAL,b BLOB);
                       CREATE INDEX words ON t(s);""", size=512, rows=[
            (1, None, None, None, None), (2, "", 0, 1.25, b""),
            (3, "a\0Bc", -7, 2.0, b"\0\xff"), (4, "Straße 雪 Éé🪐", -(1 << 63), -1.5, bytes(700)),
            (5, "A" * 6000, 7, 0.25, b"x")])

    def compare(self, *queries):
        with closing(sqlite3.connect(self.file.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            for sql in queries:
                with self.subTest(sql=sql):
                    expected = [tuple({"hex": v.hex()} if isinstance(v, bytes) else v for v in row)
                                for row in db.execute(sql)]
                    actual = [tuple(json.loads(line)) for line in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    for row, ref in zip(actual, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, ref)))

    def test_quote_and_hex(self):
        self.compare(
            "SELECT quote(NULL),quote('O''Brien'),quote(x'00ff'),hex(NULL),hex('雪'),hex(123),hex(7.5)",
            "SELECT quote(json('[1]')),json_array(quote(json('[1]')),hex(x'ff')),hex(quote(1.25))",
            "SELECT coalesce(quote(NULL),quote(1e100)),CASE WHEN 0 THEN hex(1e100) ELSE quote(-1) END",
            "SELECT id,quote(s),quote(n),quote(b),quote(r),hex(s),hex(n),hex(b),hex(r) FROM t ORDER BY id",
            "SELECT quote(r) AS val,hex(r) AS digits FROM t ORDER BY val,digits,id",
            "SELECT DISTINCT quote(r),hex(r) FROM t ORDER BY 1,2",
            "SELECT hex(n),count(*) FROM t GROUP BY hex(n) ORDER BY 1",
            "SELECT quote(min(s)),hex(max(b)),quote(max(r)),hex(count(*)) FROM t",
            "SELECT quote(min(n)) AS q FROM t GROUP BY id ORDER BY quote(min(n)),id",
            "WITH q AS (SELECT id,r FROM t) SELECT quote(r),hex(r) FROM q ORDER BY id",
            "WITH q(quote,hex) AS (VALUES('a',3)) SELECT quote,hex,quote(hex),hex(quote) FROM q",
        )

    def test_literal_types(self):
        # BLOBs include bytes after NUL. quote(text) stops there. hex(text) uses all UTF-8 bytes.
        values = [None, "", b"", "'", "a'\0z", "🌿\0🌿", b"\0\xff", bytes(range(256)), 2**63-1, -2**63,
                  2.0, 0.0, -0.0, 0.015625, -1.125, 999_999_999_999.0, "7", b"7", 7, 7.0]
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,v)", rows=list(enumerate(values)))
        self.compare("SELECT i,quote(v),hex(v) FROM t ORDER BY i",
                     "SELECT DISTINCT hex(v) AS h FROM t ORDER BY h",
                     "SELECT quote(v) AS q,count(*) FROM t GROUP BY 1 ORDER BY q",
                     "SELECT i FROM t ORDER BY quote(v),hex(v),i")

    def test_grouped_literal(self):
        # Equal INTEGER and REAL keys can have different representations.
        # Use the group's chosen row, including when MAX changes the winner.
        self.create("CREATE TABLE t(k,i INTEGER PRIMARY KEY,v) WITHOUT ROWID", rows=[
            (1, 1, 1), (1.0, 2, 2), (None, 3, 4), (None, 4, 5), (b"X", 5, 2), ("X", 6, 3)])
        self.compare(
            "SELECT quote(k),hex(k),max(v) FROM t GROUP BY k ORDER BY k",
            "SELECT quote(i),count(*) FROM t GROUP BY i ORDER BY i",
            "WITH q AS (SELECT k,i,v FROM t) "
            "SELECT quote(k),count(*),count(v),count(DISTINCT v) FROM q GROUP BY k ORDER BY k",
        )
        self.cli("SELECT quote(v),count(*) FROM t GROUP BY k", error=True)

    def test_literal_numbers(self):
        # Check every 1/64 step near zero and across the accepted magnitude range.
        values = [n/64 for n in range(-4096, 4097)] + [-(10.0**i) for i in range(1, 12)]
        self.create("CREATE TABLE t(v REAL)", rows=[(v,) for v in values])
        self.compare("SELECT quote(v),hex(v) FROM t ORDER BY rowid")
        # SQLite 3.46 quotes 0.324475587486 in scientific notation, unlike 3.53.
        for number in (0.324475587486, 0.99, 1e12, -1e17, 1e-9, 99999999999.125, float("inf")):
            self.create("CREATE TABLE t(v REAL)", rows=[(number,)])
            for op in ("hex", "quote"):
                self.assertIn("REAL", self.cli(f"SELECT {op}(v) FROM t", error=True))

    def test_literal_limits(self):
        for sql in ("SELECT hex()", "SELECT quote(1,2)", "SELECT quote(b,b) FROM t",
                    "SELECT quote(*) FROM t", "SELECT hex(1e12)", "SELECT quote(0.99)",
                    "SELECT hex(missing) FROM t LIMIT 0", "SELECT quote(count(*)) AS q FROM t HAVING q>0"):
            self.cli(sql, error=True)
        # One 4 KiB argument, 1,365 captures and twice as many hex bytes fit, one more row fails.
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY)", rows=[(i,) for i in range(1366)])
        expr = "SELECT DISTINCT hex(first_value(?) OVER (ORDER BY i)) FROM t"
        self.assertEqual(self.cli(expr+" WHERE i<1365", "text:"+"x"*4096), '["'+"78"*4096+'"]\n')
        self.assertIn("payload limit", self.cli(expr, "text:"+"x"*4096, error=True))
        self.assertIn("payload limit", self.cli(expr.replace("hex(", "quote("), "text:"+"'"*4096, error=True))

    def test_mod(self):
        # Turso math.sqltest 279 and 297. The result is REAL even for
        # integer operands. SQLite's % operator truncates both inputs.
        self.compare(
            "SELECT mod(5,3),5%3,mod(-5.5,2.25),-5.5%2.25,mod(4,0),mod(NULL,2),mod(3,NULL)",
            "SELECT mod(9007199254740993,2),mod(9223372036854775807,3),mod(-9223372036854775808,-1)",
            "SELECT mod(3+4,mod(11,4)),typeof(mod(5,2)),mod(-6,3),mod(2,0.25)",
            "SELECT id,mod(t.id,3),mod(t.r,t.id),mod(n, r),mod(1.25,n) FROM t ORDER BY id",
            "SELECT mod(r,n),mod(n,r),mod(r,r),mod(id,rowid) FROM t ORDER BY id DESC LIMIT 3",
            "SELECT mod(r,n) AS v,id FROM t ORDER BY v DESC NULLS LAST,id",
            "SELECT id FROM t ORDER BY mod(r,n),id",
            "SELECT DISTINCT mod(n,id) FROM t ORDER BY 1",
            "SELECT mod(n,id) AS residue,count(*) FROM t GROUP BY residue ORDER BY 1",
            "SELECT mod(id,3),count(*) FROM t GROUP BY mod(id,3) ORDER BY 1",
            "SELECT mod(x.r,x.n) AS v FROM (SELECT r,n FROM t ORDER BY id LIMIT 4) x ORDER BY v",
            "SELECT mod(a.n,b.r) FROM t a LEFT JOIN t b ON b.id=a.n ORDER BY a.id",
        )

    def test_mod_matrix(self):
        # Exact signs matter even when x is a negative multiple of y.
        rng = random.Random(1729)
        values = [None, 0, 1, -1, 2**53+1, -(2**63), 2**63-1, 0.25, -2.5,
                  5e-324, -1e-300, 1e308, -1.7976931348623157e308]
        pairs = list(itertools.product(values, repeat=2))
        for _ in range(4096 - len(pairs)):
            pairs.append(tuple(rng.uniform(-1, 1) * 2.0**rng.randrange(-1074, 1024) for _ in range(2)))
        self.create("CREATE TABLE t(a NUMERIC,b NUMERIC)", 512, pairs)
        sql = "SELECT mod(a,b),mod(b,a),mod(a,0.75),mod(1.25,b) FROM t ORDER BY rowid"
        with closing(sqlite3.connect(self.file.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
            expected = db.execute(sql).fetchall()
        actual = [json.loads(line) for line in self.cli(sql).splitlines()]
        self.assertEqual(len(actual), len(expected))
        for i, (row, ref) in enumerate(zip(actual, expected)):
            self.assertEqual([None if x is None else x.hex() for x in row],
                             [None if x is None else x.hex() for x in ref], i)

    def test_mod_inputs(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,v REAL);
                       CREATE INDEX ix ON t(k);
                       INSERT INTO t VALUES(-3,4,3.75),(2,4,-1.25),(8,4,1.5),(9,5,NULL);""", 512)
        self.compare(
            "SELECT mod(k,id),mod(id,k) FROM t INDEXED BY ix WHERE k=4 ORDER BY id",
            "SELECT mod(id,v),mod(v,k) FROM t INDEXED BY ix WHERE k=4 ORDER BY id",
            "SELECT mod(id,k),mod(id,v) FROM t WHERE k=4 ORDER BY mod(id,k),id",
            "SELECT id,mod(id,k) AS a,mod(id,v) AS b FROM t ORDER BY b,a,id",
            "SELECT mod(id,k) AS v,mod(k,id) AS w FROM t ORDER BY 2,1",
            "SELECT mod(k,id),count(*) FROM t GROUP BY mod(k,id) ORDER BY 1",
            "SELECT mod(id,v),count(*) FROM (SELECT id,v FROM t ORDER BY id) GROUP BY 1 ORDER BY 1",
            "SELECT mod(id,k) FROM t WHERE id>=-3 ORDER BY mod(k,id) DESC,id")
        self.create("""CREATE TABLE t(x INTEGER,y REAL,k INTEGER PRIMARY KEY DESC) WITHOUT ROWID;
                       INSERT INTO t VALUES(4,3.75,-3),(5,-1.25,2),(6,NULL,5);""")
        self.compare(
            "SELECT k,mod(k,x),mod(y,k),mod(x,y) FROM t ORDER BY k",
            "SELECT k,mod(x,y) AS r FROM t ORDER BY r,k",
            "SELECT mod(x,k),count(*) FROM t GROUP BY mod(x,k) ORDER BY 1")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,mod INTEGER, v REAL)",
                    rows=[(1, 2, "not numeric")])
        self.compare("SELECT mod,mod(mod,id) FROM t")
        self.cli("SELECT mod(id,v) FROM t", error=True)

    def test_mod_filters(self):
        self.compare(
            "SELECT id FROM t WHERE mod(n,r) ORDER BY id",
            "SELECT id FROM t WHERE NOT mod(r,n) ORDER BY id",
            "SELECT id FROM t WHERE mod(n,3) IN (-1,1,NULL) ORDER BY id",
            "SELECT count(*) FROM t WHERE mod(n,id) BETWEEN -1.5 AND 0",
            "SELECT id FROM t WHERE NOT (mod(1.25,n)<>0 OR mod(id,0)) ORDER BY id",
            "SELECT id FROM t WHERE mod(r,0) IS NULL AND mod(id,n) IS NOT NULL ORDER BY id",
            "SELECT count(*) FILTER (WHERE mod(n,r)),count(*) FILTER (WHERE NOT mod(n,r)),"
            "count(*) FILTER (WHERE mod(n,r) IS NULL) FROM t",
            "SELECT id,count(*) FILTER (WHERE mod(n,id)<0) OVER (ORDER BY id) FROM t ORDER BY id",
            "SELECT a.id,b.id FROM t a LEFT JOIN t b ON b.id=a.id AND mod(a.r,b.n)=0 ORDER BY a.id",
            "SELECT a.id,b.id FROM t a LEFT JOIN t b ON b.id=a.id WHERE mod(a.r,b.n)=0 ORDER BY a.id",
            "SELECT a.id FROM t a LEFT JOIN t b ON b.id=a.n WHERE mod(b.id,a.id) IS NULL ORDER BY a.id",
            "SELECT count(*) FILTER (WHERE mod(b.n,a.r)) FROM t a JOIN t b ON b.id=a.id",
            "SELECT x.id FROM (SELECT n,id,r FROM t ORDER BY id LIMIT 4) x WHERE mod(x.r,x.n)<1 ORDER BY x.id",
            "WITH q(i,m) AS (SELECT id,n FROM t) SELECT count(*) FROM q WHERE mod(q.m,q.i)",
            "SELECT count(*) FROM (SELECT n FROM t) WHERE mod(6,n) IS NULL",
            "SELECT count(*) FROM (SELECT n FROM t) WHERE mod(n,3)=1",
            "SELECT n,count(*) FROM (SELECT n,id FROM t) x WHERE mod(n,id) GROUP BY n ORDER BY n",
        )

    def test_mod_filter_fields(self):
        self.create("""CREATE TABLE t(v REAL, k INTEGER);
                       CREATE INDEX ix ON t(k);
                       INSERT INTO t(rowid,v,k) VALUES(-3,3.75,4),(0,8,4),(2,-1.25,4),(8,1.5,4),(9,NULL,5);""")
        for access in ("NOT INDEXED", "INDEXED BY ix"):
            self.compare(
                f"SELECT rowid FROM t {access} WHERE k=4 AND mod(k,rowid) IS NULL ORDER BY rowid",
                f"SELECT rowid FROM t {access} WHERE k=4 AND mod(rowid,k)<0 ORDER BY rowid",
                f"SELECT count(*) FROM t {access} WHERE k=4 AND mod(v,k)>0",
                f"SELECT count(*) FILTER (WHERE mod(rowid,k)),count(*) FILTER (WHERE mod(k,rowid)=0),"
                f"count(*) FILTER (WHERE mod(rowid,2)) FROM t {access} WHERE k=4",
                f"SELECT count(*) FILTER (WHERE mod(rowid,v)<0) FROM t {access} WHERE k=4",
            )
        self.compare("SELECT count(*) FROM t WHERE mod(rowid,rowid) IS NULL",
                     "SELECT count(*) FROM t WHERE mod(8,rowid)<>0")
        self.create("""CREATE TABLE t(v REAL, k INTEGER, i INTEGER PRIMARY KEY) WITHOUT ROWID;
                       INSERT INTO t VALUES(3.75,4,2),(0,4,-3),(8,0,8),(NULL,5,9);""")
        self.compare("SELECT i FROM t WHERE mod(v,k)>0 ORDER BY i",
                     "SELECT count(*) FILTER (WHERE mod(k,v) IS NULL) FROM t")
        self.cli("SELECT i FROM t WHERE mod(v,rowid)", error=True)
        for op in ("mod(k,rowid)", "mod(v,bad.k)", "mod(v,i)", "mod(k,0,1)"):
            self.cli(f"SELECT v FROM (SELECT k,v FROM t) x WHERE {op}", error=True)
        self.create('CREATE TABLE t("null" INTEGER, v REAL)', rows=[(3, 4)])
        self.cli("SELECT mod(5,NULL) FROM t", error=True)
        self.compare('SELECT mod(5,"null") FROM t', 'SELECT v FROM t WHERE mod(5,NULL) IS NULL')

    def test_mod_limits(self):
        for expr in ("mod()", "mod(1)", "mod(1,2,3)", "mod('2x',3)", "mod(x'32',2)"):
            self.cli("SELECT " + expr, error=True)
        for expr in ("mod(n)", "mod(s,2)", "mod(b,n)", "mod(1,b)", "mod(n,r,3)",
                     "mod(r,other.n)", "mod(other.r,id)", "mod(r,missing)", "mod(*,1)"):
            self.cli("SELECT " + expr + " FROM t LIMIT 0", error=True)
            self.cli("SELECT id FROM t WHERE " + expr + " LIMIT 0", error=True)
        self.cli("SELECT id FROM t WHERE mod(r,n)='1'", error=True)
        self.cli("SELECT id FROM t WHERE " + " OR ".join(["mod(r,n)"] * 65), error=True)

    def test_time(self):
        # Pinned scalar-functions-datetime.sqltest, plus range and NULL boundaries.
        self.compare(
            "SELECT time('04:02:00'),time('2023-05-18 15:30:45'),time('2023-05-18T15:30:45')",
            "SELECT time('2023-05-18 15:30:45.123'),time(2460082),time(2460082.2),time('2460082.2')",
            "SELECT time('not a time'),time(NULL),time('25:05:01'),time('2024-02-02')",
            "SELECT time('2023-05-18 15:30:45Z'),time('2023-05-18 23:30:45+07:00')",
            "SELECT time('2023-05-19 01:30:45-05:00'),time('2023-05-18 23:30:45-03:00')",
            "SELECT time('2023-05-19 01:30:45+03:00'),time('24:59'),time('24:59+00:00')",
            "SELECT time('-4713-11-24 12:00'),time('9999-12-31 24:00'),time(-1),time(5373484.5)",
            "SELECT time('00:00') IS NULL,time('12:00')=time(0),typeof(time(NULL)),time(time('23:45'))",
            "SELECT CASE WHEN 1 THEN time('02:00') ELSE time('now') END,coalesce(time('invalid'),time(0))",
            "SELECT json_array(time('2020-03-10 15:32:10Z'),time('broken')), time('12:00') LIKE '12%'")

    def test_time_matrix(self):
        dates = ["", "0000-01-01", "-0001-12-31 ", "1970-01-01T", "1970-01-01TT ",
                 "2020-02-31 ", "2020-04-31 ", "-4713-11-23 ", "-4713-11-24 ", "9999-12-30 ",
                 "9999-12-31 ", " 1970-01-01 ", "2000-01-01t", "2013-01-01\t"]
        clocks = ["", "00:00", "00:01", "12:00", "00:00:00.000", "23:59:59", "23:59:59.999",
                  "12:34:56.9", "24:00", "24:59:59", "25:00", "12:00:00.00", "12:34:00.", "1:23"]
        zones = ["", "+00:00", "-00:00", "+00:01", "-14:00", " +14:59", "-14:59",
                 " -13:13\t", "Z", "z ", "+15:00", "  ", "\nZ", "-09:30"]
        values = [None, "", "not a time", "00:11", "12:13", "01:10:59.222+02:33", "08:39\0hi", "123\0:12",
                  "00:00\0abc", "03:40:01.001+04:59", "24:00+00:00", "00:00+14:59", "2012", "2012.0",
                  "0.99999999", "0000-00-00", "2012-01-01T", "-0000-01-01", "1.5", "23:30:45z",
                  "12:12:12.", "-4713-11-24 11:59:59", "-4713-11-24 12:00", "23:53 +15:00", "雪"]
        values.extend("".join(parts) for parts in itertools.product(dates, clocks, zones))
        rng = random.Random(42)
        values.extend(rng.uniform(0, 5373485) for _ in range(3000))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(values)))
        self.compare("SELECT id,strftime('%H',s),strftime('%M',s),strftime('%S',s),"
                     "strftime('%H:%M',s),strftime('%H:%M:%S',s) FROM t ORDER BY id")
        if sqlite3.sqlite_version_info >= (3, 46):
            self.compare("SELECT id,strftime('%R',s),strftime('%T',s) FROM t ORDER BY id")
        self.compare("SELECT id,strftime('%Y-%m-%d %H:%M',s),strftime('%Y-%m-%d %H:%M:%S',s),"
                     "strftime('%Y-%m-%dT%H:%M:%S',s) FROM t ORDER BY id")
        self.compare("SELECT id,datetime(s) FROM t ORDER BY id",
                     "SELECT id,time(s) FROM t ORDER BY id",
                     "SELECT id FROM t WHERE time(s) ORDER BY id",
                     "SELECT id FROM t WHERE NOT time(s) ORDER BY id",
                     "SELECT id FROM t WHERE time(s) IS NULL ORDER BY id",
                     "SELECT id FROM t WHERE time(s)=time('12:00') ORDER BY id",
                     "SELECT id FROM t WHERE time(s) LIKE '23%' OR time(s) IN ('12:00:00',NULL) ORDER BY id",
                     "SELECT time(s),count(*) FROM t GROUP BY time(s) ORDER BY 1",
                     "SELECT time(s) AS stamp,count(*) FROM t GROUP BY stamp ORDER BY time(s) DESC")

    def test_time_offsets(self):
        stamps = ["2024-03-01 00:30:45+01:00", "24:59:59Z", "23:59:59.999", "00:15+01:00",
                  "-4713-11-24 11:59:59", "9999-12-31 24:00", 0, 2460082.2, "bad", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT time('12:00','+1 hour'),time('24:00','0 minutes'),time(2460083,'+1 hour')",
                     "SELECT id,time(s,'1 second'),time(s,'-1 day'),time(s,'+90 MINUTES'),time(s,NULL) FROM t ORDER BY id",
                     "SELECT time(s,'-45 minutes'),count(*) FROM t GROUP BY time(s,'-45 minutes') ORDER BY 1",
                     "SELECT id FROM t WHERE time(s,'+1 hour')>=time('23:00','-1 hour') ORDER BY time(s,'1 day'),id",
                     "SELECT time(max(s),'-2 hours') FROM t WHERE id<3",
                     "SELECT id,time(lag(s) OVER (ORDER BY id),'+30 seconds') FROM t ORDER BY id")
        for args in ("'1.5 hours'", "'-5373485 days'", "'128970000000 hours'", "'1 hour','1 minute'", "1"):
            self.cli(f"SELECT time(s,{args}) FROM t WHERE id<0", error=True)
        for group in ("time(s)", "time(s,'1 minute')", "datetime(s,'1 hour')"):
            self.cli(f"SELECT time(s,'1 hour'),count(*) FROM t GROUP BY {group}", error=True)

    def test_strftime_clock(self):
        stamps = ["2025-01-23T13:14:30.567", "2024-03-01 00:30:45+01:00", "23:30-01:00",
                  "24:00", "24:59:59Z", "00:30:15", "2024-02-29", None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.compare("SELECT strftime('%H:%M:%S','2023-10-25 14:30:45')",
                     "SELECT strftime('%H:%M',s),count(*) FROM t GROUP BY strftime('%H:%M',s) ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%M',s)='30' ORDER BY strftime('%S',s),id")
        self.cli("SELECT strftime('%M',s),count(*) FROM t GROUP BY strftime('%m',s)", error=True)
        for args in ("'%H','now'", "'%S','23:59:59.9995+02:00'", "'%M',x'00'", "'%H','12:00','utc'"):
            self.cli(f"SELECT strftime({args})", error=True)

    def test_strftime_timestamp(self):
        stamps = ["2024-01-28 24:30", "2024-01-29 24:30", "2024-02-31 24:00", "24:00",
                  "2024-03-01T00:30:45+01:00", "2024-02-29 23:30:15Z", "2024-12-31 23:45-01:00",
                  "0000-01-01 00:00+01:00", "9999-12-31 24:00", None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.compare("SELECT strftime('%Y-%m-%d %H:%M:%S','2460512.5')",
                     "SELECT id,strftime('%Y-%m-%d %H:%M:%S',s) FROM t ORDER BY id",
                     "SELECT strftime('%Y-%m-%d %H:%M',s),count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%Y-%m-%d %H:%M',s)='2024-02-29 23:30' "
                     "ORDER BY strftime('%Y-%m-%dT%H:%M:%S',s)")
        self.cli("SELECT strftime('%Y-%m-%d %H:%M',s),count(*) FROM t GROUP BY strftime('%H:%M',s)", error=True)
        for arg in ("'now'", "'23:59:59.9995+02:00'", "x'00'", "s,'localtime'"):
            self.cli(f"SELECT strftime('%Y-%m-%d %H:%M:%S',{arg}) FROM t", error=True)

    def test_unixepoch_modifier(self):
        stamps = [-(2**63), -210866760001, -210866760000, -62167219200, -1, 0, 1, 2460083,
                  1709164800, 253402300799, 253402300800, 2**63-1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s INTEGER)", rows=list(enumerate(stamps)))
        self.compare("SELECT datetime(0,'unixepoch'),time(1,'UNIXEPOCH'),datetime(0),time(1)",
                     "SELECT id,datetime(s,'unixepoch'),time(s,'unixepoch') FROM t ORDER BY id",
                     "SELECT time(s,'unixepoch'),count(*) FROM t GROUP BY time(s,'unixepoch') ORDER BY 1",
                     "SELECT id FROM t WHERE datetime(s,'unixepoch')<datetime(0,'unixepoch') ORDER BY id",
                     "SELECT datetime(max(s),'unixepoch') FROM t WHERE s<0",
                     "SELECT id,time(lag(s) OVER (ORDER BY id),'unixepoch') FROM t ORDER BY id")
        for arg in ("'1.5'", "1.5", "x'31'", "'now'"):
            self.cli(f"SELECT time({arg},'unixepoch')", error=True)
        for args in ("'unixepoch','1 month'", "'start of day','unixepoch'"):
            self.cli(f"SELECT datetime(s,{args}) FROM t WHERE id<0", error=True)
        for group in ("time(s)", "time(s,'0 seconds')", "datetime(s,'unixepoch')"):
            self.cli(f"SELECT time(s,'unixepoch'),count(*) FROM t GROUP BY {group}", error=True)

    def test_unixepoch_then_shift(self):
        # Turso test_unixepoch_numeric_modifiers_unixepoch plus both SQLite range edges.
        stamps = [-(2**63), -210866760001, -210866760000, -1, 0, 1672531200,
                  253402300799, 253402300800, 2**63-1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s INTEGER)", rows=list(enumerate(stamps)))
        for shift in ("+1 second", "-1 second", "+24 hours", "-30 days", "+59 minutes"):
            self.compare(f"SELECT id,unixepoch(s,'unixepoch','{shift}'),datetime(s,'unixepoch','{shift}'),"
                         f"time(s,'unixepoch','{shift}') FROM t ORDER BY id")
        self.compare("SELECT unixepoch(0,'UNIXEPOCH','+1 day'),datetime(-1,'unixepoch','+1 second'),"
                     "time(0,'unixepoch',NULL)",
                     "SELECT id FROM t WHERE unixepoch(s,'unixepoch','-1 second')<0 "
                     "ORDER BY unixepoch(s,'unixepoch','+1 hour'),id",
                     "SELECT time(s,'unixepoch','+1 day'),count(*) FROM t GROUP BY time(s,'unixepoch','24 hours') ORDER BY 1",
                     "SELECT id,unixepoch(lag(s) OVER (ORDER BY id),'unixepoch','+1 minute') FROM t ORDER BY id",
                     "WITH q AS (SELECT id,s FROM t) SELECT id FROM q WHERE unixepoch(s,'unixepoch','+1 day')>0 ORDER BY id")
        for modifiers in ("'unixepoch','unixepoch'", "'+1 day','unixepoch'", "'unixepoch','+0.5 hours'",
                          "'unixepoch','+5373485 days'", "'unixepoch','+1 day','+1 minute'"):
            self.cli(f"SELECT id FROM t WHERE id<0 AND unixepoch(s,{modifiers})>0", error=True)
        self.cli("SELECT unixepoch(s,'unixepoch','+1 hour'),count(*) FROM t "
                 "GROUP BY unixepoch(s,'unixepoch','-1 hour')", error=True)
        self.compare("SELECT unixepoch('0','unixepoch','+1 hour')")

    def test_unixepoch_offsets(self):
        stamps = ["1969-12-31 23:59:59.999", "1970-01-01 00:01+01:00", "24:00",
                  "9999-12-31 24:00", "bad", None, 0, 2440587.5]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        # Turso test_unixepoch_complex_calculations, with the default Julian input.
        self.compare("SELECT unixepoch(2440587.5,'+1 day'),unixepoch(0,'unixepoch'),unixepoch(0,NULL)",
                     "SELECT id,unixepoch(s,'-1 second') FROM t ORDER BY id",
                     "SELECT id FROM t WHERE unixepoch(s,'+1 hour')>=0 ORDER BY unixepoch(s,'-1 minute'),id",
                     "SELECT unixepoch(s,'+1 DAY'),count(*) FROM t GROUP BY unixepoch(s,'+1 day') ORDER BY 1",
                     "SELECT id,unixepoch(lag(s) OVER (ORDER BY id),'+1 second') FROM t ORDER BY id",
                     "WITH q AS (SELECT id,s FROM t) SELECT id FROM q WHERE unixepoch(s,'-1 hour')<0 ORDER BY id",
                     "SELECT unixepoch(-210866760001,'unixepoch'),unixepoch(253402300800,'unixepoch')")
        for modifier in ("+1.5 days", "+5373485 days", "-9223372036854775808 hours", "localtime", "automatic"):
            self.cli(f"SELECT id FROM t WHERE id<0 AND unixepoch(s,'{modifier}')>0", error=True)
        self.cli("SELECT unixepoch(s,'+1 day'),count(*) FROM t GROUP BY unixepoch(s,'-1 day')", error=True)
        self.cli("SELECT unixepoch(1.5,'unixepoch')", error=True)
        self.cli("SELECT unixepoch(0,'unixepoch','+1 day','-1 hour')", error=True)

    def test_unixepoch_integer(self):
        stamps = ["1970-01-01 00:00:10", "1970-01-01 00:00:02", "1969-12-31 23:59:59.999",
                  "1970-01-01 00:59:59.999+01:00", "1969-12-31 24:00", "2024-01-29 24:00",
                  "0000-01-01", "9999-12-31 23:59:59", 0, 2440587.5, 5373484.5, None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT typeof(unixepoch('1970-01-01')),unixepoch(0),unixepoch(NULL),unixepoch('24:00')",
                     "SELECT id,unixepoch(s),strftime('%s',s) FROM t ORDER BY id",
                     "SELECT id,unixepoch(s) AS stamp FROM t ORDER BY stamp,id",
                     "SELECT id FROM t WHERE unixepoch(s) BETWEEN -1 AND 10 ORDER BY unixepoch(s),id",
                     "SELECT id FROM t WHERE unixepoch(s)>=unixepoch('1970-01-01') ORDER BY id",
                     "SELECT id FROM t WHERE unixepoch(s) IS NULL ORDER BY id",
                     "SELECT id FROM t WHERE unixepoch(s) ORDER BY id",
                     "SELECT unixepoch(s),count(*) FROM t GROUP BY unixepoch(s) ORDER BY 1",
                     "SELECT unixepoch(max(s)) FROM t WHERE id<3",
                     "SELECT id,unixepoch(lag(s) OVER (ORDER BY id)) FROM t ORDER BY id",
                     "WITH q AS (SELECT id,s FROM t) SELECT id FROM q WHERE unixepoch(s)<0 ORDER BY id")
        for arg in ("", "'now'", "'subsec'", "'-0200-03-01'", "'23:59:59.9995'", "x'31'", "0,'automatic'"):
            self.cli(f"SELECT unixepoch({arg})", error=True)
        self.cli("SELECT unixepoch(s),count(*) FROM t GROUP BY strftime('%s',s)", error=True)
        self.cli("SELECT unixepoch(s,'subsecs') FROM t WHERE id<0", error=True)

    def test_strftime_epoch_seconds(self):
        # Turso's strftime-seconds-since-epoch and strftime-at-1-millisecond-before-epochtime.
        stamps = ["2025-01-23T13:14:30.567", "1969-12-31T23:59:59.999", "1970-01-01 00:00:00.001",
                  "1970-01-01 00:59:59.999+01:00", "1969-12-31 23:00-01:00", "24:00", "24:59:59Z",
                  "2024-01-28 24:00", "2024-01-29 24:00", "2024-02-29 24:00", "0000-01-01",
                  "-4713-11-24 12:00", "9999-12-31 23:59:59", "9999-12-31 24:00",
                  0, 2440587.5, 2460083, 5373484.5, "bad", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT strftime('%s','1969-12-31T23:59:59.999'),typeof(strftime('%s',0))",
                     "SELECT id,strftime('%s',s),strftime('%S',s) FROM t ORDER BY id",
                     "SELECT strftime('%s',s),count(*) FROM t GROUP BY strftime('%s',s) ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%s',s)='-1' ORDER BY id",
                     "SELECT strftime('%s',max(s)) FROM t WHERE id<3",
                     "SELECT id,strftime('%s',lag(s) OVER (ORDER BY id)) FROM t ORDER BY id",
                     "SELECT strftime('%s',-1,'unixepoch'),strftime('%s',253402300800,'unixepoch')")
        for arg in ("'now'", "'-0200-03-01'", "'23:59:59.9995'", "x'31'", "0,'subsecs'"):
            self.cli(f"SELECT strftime('%s',{arg})", error=True)
        self.cli("SELECT strftime('%s',s),count(*) FROM t GROUP BY strftime('%S',s)", error=True)

    def test_integer_text_timestamps(self):
        values = ["-9223372036854775809", "-210866760001", " -210866760000 ", "-1", "-0", "+0", "1",
                  "\t+02440588\n", "\v5373484\f", "5373485", "  +1743379200\r", "253402300799",
                  "253402300800", "+9223372036854775808", "9" * 500, "0" * 500 + "1", "1\0x", 1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(values)))
        for base in ("auto", "unixepoch"):
            for fn in ("date(", "time(", "datetime(", "unixepoch(", "julianday(", "strftime('%Y-%m-%d',",
                       "strftime('%H:%M:%f',", "strftime('%s',"):
                self.compare(f"SELECT id,{fn}s,'{base}'),{fn}s,'{base}','+1 hour'),"
                             f"{fn}s,'{base}','-1 second') FROM t ORDER BY id")
            self.compare(f"SELECT unixepoch(s,'{base}','subsec') FROM t ORDER BY id",
                         f"SELECT date(s,'{base}') AS day,count(*) FROM t GROUP BY 1 ORDER BY 1",
                         f"SELECT id,datetime(lag(s) OVER (ORDER BY id),'{base}') FROM t ORDER BY id")
            for stamp in (".5", "0.", "+1E3", " 1e-2 "):
                self.cli(f"SELECT datetime('{stamp}','{base}')", error=True)
        self.compare("SELECT datetime('2025-03-31','auto')=datetime('+1743379200','auto'),"
                     "datetime('123x','auto'),datetime('+','auto'),datetime(' ','auto')")
        for stamp in ("2025-03-31", "1x", "+", ""):
            self.cli(f"SELECT datetime('{stamp}','unixepoch')", error=True)

    def test_auto_text(self):
        # Pinned Turso time-with-auto, mixed with Unix seconds and Julian days.
        stamps = ["2025-12-12 16:30:00", "2023-12-31 24:00", "2024-02-30", "2024-02-29 24:00Z",
                  "2024-01-28 24:00", "2024-02-29 24:00+01:00", "24:00", "00:30+01:00",
                  "1969-12-31T23:59:59.999Z", "2025-03-31", "9999-12-31 24:00", "12:00:00.1",
                  1743379200, 2460766, "bad", "", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        formats = ["%Y-%m-%d", "%H:%M:%f", "%Y-%m-%dT%H:%M:%fZ", "%Y-%j", "%W", "%w", "%s"]
        if sqlite3.sqlite_version_info >= (3, 46):
            formats.extend(["%G-W%V-%u", "%U"])
        for fn in ["date(", "time(", "datetime(", "unixepoch(", "julianday("] + [
                f"strftime('{fmt}'," for fmt in formats]:
            self.compare(f"SELECT id,{fn}s,'AuTo'),{fn}s,'auto','+0 days'),"
                         f"{fn}s,'auto','-1 hour') FROM t ORDER BY id")
        self.compare("SELECT datetime(s,'auto','subsec'),unixepoch(s,'auto','subsecond') FROM t ORDER BY id",
                     "SELECT date(s,'auto') AS day,count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE datetime(s,'auto')=datetime(1743379200,'auto') ORDER BY id",
                     "SELECT id,time(lag(s) OVER (ORDER BY id),'auto') FROM t ORDER BY id",
                     "SELECT date('2024-02-30','auto'),time('2025-12-12 16:30:00','auto')")
        self.cli("SELECT date(s,'auto'),count(*) FROM t GROUP BY date(s,'auto','+0 days')", error=True)
        for stamp in (" 123.0 ", "2440587.5", "+1e3", "00:00:00.1234", "-0200-03-01 01:00+01:00"):
            self.cli(f"SELECT datetime('{stamp}','auto')", error=True)

    def test_auto_real_julian(self):
        # Pinned Turso date-with-auto-unixepoch-top switches units at 5373484.5.
        # Bracket midnight with values that round to the last and first millisecond.
        values = [0.0, 0.25, 0.5, 2440587.49999999, 2440587.499999999, 2440587.5,
                  2440587.50000001, 2460765.5, 2460765.75, 5373484.0, 5373484.49999999,
                  5373484.499999999, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s REAL)", rows=list(enumerate(values)))
        for fn in ("date(", "time(", "datetime(", "unixepoch(", "julianday(", "strftime('%Y-%m-%d',",
                   "strftime('%H:%M:%f',", "strftime('%s',"):
            self.compare(f"SELECT id,{fn}s,'AUTO'),{fn}s,'auto','+12 hours'),"
                         f"{fn}s,'auto','-1 second') FROM t ORDER BY id")
        self.compare("SELECT id,datetime(s,'auto','subsec'),unixepoch(s,'auto','subsec') FROM t ORDER BY id",
                     "SELECT date(s,'auto') AS day,count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE unixepoch(s,'auto')>=0 ORDER BY unixepoch(s,'auto'),id",
                     "SELECT id,time(lag(s) OVER (ORDER BY id),'auto') FROM t ORDER BY id",
                     "SELECT datetime(0.0,'auto'),datetime(2460765.5,'auto'),datetime(5373485,'auto')")
        for arg in ("-0.001", "5373484.5", "1743379200.25", "2440587.499999994"):
            self.cli(f"SELECT datetime({arg},'auto','-1 day')", error=True)
        self.cli("SELECT julianday(2440587.500000006,'auto')", error=True)

    def test_auto_real_milliseconds(self):
        # Draw exact millisecond instants so decimal half-ties never enter the sample.
        rng = random.Random(42)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s REAL)",
                    rows=[(i, rng.randrange(464269060800000) / 86400000) for i in range(10000)])
        self.compare("SELECT id,julianday(s,'auto'),datetime(s,'auto','+1 second'),unixepoch(s,'auto','subsec'),"
                     "strftime('%Y',s,'auto'),time(s,'auto','-90 minutes') FROM t ORDER BY id")

    def test_auto_integer(self):
        # Pinned Turso date-with-auto-julianday-top/bottom and the adjacent Unix seconds.
        values = [-(1 << 63), -210866760001, -210866760000, -1, 0, 1, 2440588, 2460766,
                  5373484, 5373485, 1711065600, 1743379200, 253402300799, 253402300800, (1 << 63) - 1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(values)))
        for fn in ("date(", "time(", "datetime(", "unixepoch(", "julianday(", "strftime('%Y-%m-%d',",
                   "strftime('%H:%M:%f',", "strftime('%s',", "strftime('%m',"):
            self.compare(f"SELECT id,{fn}s,'AUTO'),{fn}s,'auto','+12 hours'),"
                         f"{fn}s,'auto','-1 second') FROM t ORDER BY id")
            for mods in ("'+1 day','auto'", "'auto','unixepoch'", "'auto','julianday'", "'auto','auto'"):
                self.cli(f"SELECT {fn}s,{mods}) FROM t WHERE id<0", error=True)
        self.compare("SELECT datetime(0,'auto'),datetime(0,'unixepoch'),datetime(5373484,'auto'),"
                     "datetime(5373485,'auto'),typeof(julianday(0,'auto'))",
                     "SELECT unixepoch(s,'auto','subsec'),time(s,'auto','subsecond') FROM t ORDER BY id",
                     "SELECT date(s,'auto') AS day,count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE unixepoch(s,'auto')>=0 ORDER BY unixepoch(s,'auto'),id",
                     "SELECT id,datetime(lag(s) OVER (ORDER BY id),'auto') FROM t ORDER BY id",
                     "WITH q AS (SELECT id,s FROM t) SELECT id FROM q WHERE date(s,'auto') IS NULL ORDER BY id")
        self.cli("SELECT date(s,'auto'),count(*) FROM t GROUP BY date(s,'unixepoch')", error=True)
        for arg in ("'now'", "'subsec'", "'1711065600.0'", "5373484.5", "-0.5", "x'31'"):
            self.cli(f"SELECT datetime({arg},'auto')", error=True)

    def test_julian_modifier(self):
        # Pinned Turso date/time Julian modifiers and Unix epoch conversion.
        stamps = [2460292.5, 2460400.5, 2440587.5, " 2440587.5 ", "+24405875e-1", "1.", ".5", 0,
                  "2459717.08070103", "1969-12-31", "12:00", "12.0x", "1e", "", None, -1, 5373484.5,
                  5373484.49, 2440588, "2024-02-30", 9223372036854775807]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        for fn in ("date(", "time(", "datetime(", "unixepoch(", "julianday(", "strftime('%Y-%m-%d',",
                   "strftime('%H:%M:%f',", "strftime('%s',", "strftime('%j',"):
            self.compare(f"SELECT id,{fn}s,'JULIANDAY'),{fn}s,'julianday','+1 hour'),"
                         f"{fn}s,'julianday','-1 day') FROM t ORDER BY id")
            for mods in ("'+1 day','julianday'", "'julianday','unixepoch'", "'julianday','julianday'"):
                self.cli(f"SELECT {fn}s,{mods}) FROM t WHERE id<0", error=True)
        self.compare("SELECT datetime(s,'julianday','subsec'),unixepoch(s,'julianday','subsecond') FROM t ORDER BY id",
                     "SELECT date(s,'julianday') AS day,count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE julianday(s,'julianday')=2440587.5 ORDER BY id",
                     "SELECT id,time(lag(s) OVER (ORDER BY id),'julianday') FROM t ORDER BY id",
                     "SELECT date(2460400.5,'julianday'),unixepoch('2440587.5','julianday'),"
                     "strftime('%Y',0,'julianday',NULL)")
        self.cli("SELECT date(s),count(*) FROM t GROUP BY date(s,'julianday')", error=True)
        for arg in ("'now'", "'subsec'", "x'31'", "2440587.500000006"):
            self.cli(f"SELECT julianday({arg},'julianday')", error=True)

    def test_julianday(self):
        # Pinned Turso julianday-negative-timezone, -z-suffix and -string-with-modifier.
        stamps = ["2023-05-18 15:30:45-05:00", "2023-05-18 15:30:45Z", "2023-05-18 12:00:00",
                  "-4713-11-24 12:00", "-4713-11-24 11:59:59.999", "9999-12-31 23:59:59.999",
                  "1969-12-31 24:00", "1970-01-01", "1970-01-01 11:59:59.999", "1970-01-01 12:00",
                  "1970-01-01 12:00:00.001", "24:59:59", "00:30+01:00", "2024-02-30", 0, 2440587.5,
                  "2459717.08070103", 5373484.5, -1, "bad", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT id,julianday(s),julianday(s,'+1 day'),julianday(s,'-1 second') FROM t ORDER BY id",
                     "SELECT id FROM t WHERE julianday(s)>=julianday('1970-01-01') ORDER BY julianday(s),id",
                     "SELECT julianday(s) AS jd,count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id,julianday(lag(s) OVER (ORDER BY id),'+1 hour') FROM t ORDER BY id",
                     "SELECT julianday(max(s)) FROM t WHERE id<3",
                     "WITH q AS (SELECT id,s FROM t) SELECT id FROM q WHERE julianday(s)<2440588 ORDER BY id",
                     "SELECT julianday(-1,'unixepoch','+1 second'),julianday(0,'unixepoch'),julianday(0,NULL)",
                     "SELECT julianday('2023-05-18 12:00:00','+1 day'),typeof(julianday(0))")
        noon = json.loads(self.cli("SELECT julianday(s) FROM t WHERE id=9"))[0]
        self.assertIs(type(noon), float)
        self.assertEqual(noon, 2440588.0)
        for arg in ("", "'now'", "'subsec'", "'-0200-03-01'", "'12:00:00.1234'", "2440587.500000006",
                    "1.5,'unixepoch'", "x'31'", "1,'automatic'", "1,'+1 day','+1 hour'"):
            self.cli(f"SELECT julianday({arg})", error=True)
        self.cli("SELECT julianday(s),count(*) FROM t GROUP BY unixepoch(s)", error=True)
        self.cli("SELECT julianday(s,'localtime') FROM t WHERE id<0", error=True)

    def test_fractional_epoch(self):
        # Turso unixepoch-with-subsec and strftime-with-subsec, plus both sides of zero.
        stamps = ["2023-05-18 15:30:45.123", "2000-01-01 12:00:00.123", "1969-12-31 23:59:59.999",
                  "1970-01-01 00:59:59.999+01:00", "1969-12-31 24:00", "1970-01-01 00:00:00.001",
                  "9999-12-31 23:59:59.999", "24:59:59.001", 0, 2440587.5, 2459717.08070103, None, "bad"]
        stamps.extend(f"1969-12-31 23:59:59.{n:03}" for n in range(1000))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT id,unixepoch(s,'SubSec'),strftime('%s',s,'subsecond') FROM t ORDER BY id",
                     "SELECT id,unixepoch(s,'-1 second','subsec'),strftime('%s',s,'subsec','+1 second') "
                     "FROM t ORDER BY id",
                     "SELECT unixepoch(s,'subsec') AS ts,count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE unixepoch(s,'subsecond')<0 ORDER BY unixepoch(s,'subsec'),id",
                     "SELECT id,unixepoch(lag(s) OVER (ORDER BY id),'subsec') FROM t ORDER BY id",
                     "SELECT unixepoch(-1,'unixepoch','subsec'),strftime('%s',0,'unixepoch','subsec')",
                     "SELECT typeof(unixepoch(0,'subsec')),typeof(strftime('%s',0,'subsecond'))")
        row = json.loads(self.cli("SELECT unixepoch(s),unixepoch(s,'subsec'),strftime('%s',s,'subsec') "
                                  "FROM t WHERE id=4"))
        self.assertEqual(row, [0, 0.0, "0.000"])
        self.assertEqual(list(map(type, row)), [int, float, str])
        for arg in ("'now'", "'subsecond'", "'12:00:00.1234'", "2440587.500000006", "x'31'"):
            self.cli(f"SELECT unixepoch({arg},'subsec')", error=True)
            self.cli(f"SELECT strftime('%s',{arg},'subsec')", error=True)
        self.cli("SELECT unixepoch(s,'subsec'),count(*) FROM t GROUP BY unixepoch(s)", error=True)
        self.cli("SELECT unixepoch(1.25,'unixepoch','subsec')", error=True)

    def test_subsec(self):
        stamps = ["2023-05-18 15:30:45.123", "2024-01-15 12:30:45.123", "-0001-01-01 00:00:00.009",
                  "24:00:00.02", "2024-02-28 24:59:59.999", "1969-12-31T23:59:59.999Z",
                  "12:00:00.1+01:00", 0, 2459717.08070103, "bad", None, "9999-12-31 24:00",
                  "2024-02-30", "2024-02-29 24:00", "2024-02-29 24:00+01:00"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        for fn in ("time", "datetime"):
            self.compare(f"SELECT id,{fn}(s,'subsec'),{fn}(s,'SUBSECOND','+1 second'),"
                         f"{fn}(s,'-90 minutes','SubSec') FROM t ORDER BY id",
                         f"SELECT {fn}(s,'subsecond') AS clock,count(*) FROM t GROUP BY 1 ORDER BY 1",
                         f"SELECT id FROM t WHERE {fn}(s,'subsec') IS NOT NULL ORDER BY id",
                         f"SELECT {fn}(-1,'unixepoch','subsecond'),{fn}('24:00','subsec'),"
                         f"{fn}('-0001-01-01','subsec','+0 days')")
            for args in ("'subsec'", "'subsecond'", "'now','subsec'", "'12:00:00.9995','subsec'",
                         "1,'subsec','unixepoch'", "1,'subsec','auto'", "1,'subsec','1.5 days'"):
                self.cli(f"SELECT {fn}({args})", error=True)

        # A table projection still needs a column input for each date function.
        self.cli("SELECT datetime('2024-02-30','subsec'),datetime(s,'subsec') FROM t", error=True)

    def test_strftime_milliseconds(self):
        # Pinned Turso strftime-modifiers-valid-boundaries and strftime-julianday-2.
        stamps = ["2025-01-02T13:10:30.567", "23:59:59.999", "1969-12-31 23:59:59.001",
                  "00:00:00.1+01:00", "24:00:00.02", "2024-02-28 24:59:59.999", "12:34",
                  0, 2459717.08070103, "2459717.08070103", 1721059, "bad", None,
                  "9999-12-31 23:59:58.999", "12:00:00.", "23:59:59.123bad", "00:00:00.007-02:00"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        for fmt in ("%f", "%H:%M:%f", "%Y-%m-%d %H:%M:%f", "%Y-%m-%dT%H:%M:%f",
                    "%Y-%m-%d %H:%M:%fZ", "%Y-%m-%dT%H:%M:%fZ"):
            self.compare(f"SELECT id,strftime('{fmt}',s),strftime('{fmt}',s,'+1 second'),"
                         f"strftime('{fmt}',s,'-90 minutes') FROM t ORDER BY id",
                         f"SELECT strftime('{fmt}',-1,'unixepoch'),strftime('{fmt}',0,'unixepoch','-1 second')",
                         f"SELECT strftime('{fmt}',s),count(*) FROM t GROUP BY 1 ORDER BY 1")
        self.compare("SELECT strftime('%Y-%m-%d %H:%M:%f',1,'-1 day'),strftime('%Y-%m-%d %H:%M:%fZ',2459717.08070103)",
                     "SELECT id FROM t WHERE strftime('%f',s)='59.999' ORDER BY strftime('%H:%M:%f',s),id",
                     "SELECT id,strftime('%f',lag(s) OVER (ORDER BY id)) FROM t ORDER BY id")
        for arg in ("'now'", "'23:59:59.9995'", "2440587.500000006"):
            self.cli(f"SELECT strftime('%f',{arg})", error=True)
        for other in ("%S", "%H:%M:%f", "%Y-%m-%d %H:%M:%f"):
            self.cli(f"SELECT strftime('%f',s),count(*) FROM t GROUP BY strftime('{other}',s)", error=True)

    def test_strftime_fraction_digits(self):
        rows = [(i, f"12:34:59.{i:03}") for i in range(1000)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=rows)
        self.compare("SELECT id,strftime('%f',s),strftime('%H:%M:%f',s,'1 second'),"
                     "strftime('%f',s,'-1 day') FROM t ORDER BY id")

    def test_strftime_display_fields(self):
        if sqlite3.sqlite_version_info < (3, 46):
            self.skipTest("SQLite 3.46 strftime formats")
        # Pinned Turso scalar-functions-datetime.sqltest plus UTC and hour-24 boundaries.
        stamps = ["2025-01-23T13:10:30.567", "2025-01-02T02:10:30.567", "2023-02-28 24:00",
                  "2024-01-01 24:00", "2024-01-29 24:00", "00:30+01:00", "23:30-01:00",
                  "-0001-02-03", 0, 1721059, 2440587.5, "bad", None]
        stamps.extend(f"{h:02}:59:59" for h in range(25))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        for fmt in ("%F", "%e", "%I", "%k", "%l", "%p", "%P"):
            self.compare(f"SELECT id,strftime('{fmt}',s),strftime('{fmt}',s,'0 days'),"
                         f"strftime('{fmt}',s,'+1 second') FROM t ORDER BY id",
                         f"SELECT strftime('{fmt}',s),count(*) FROM t GROUP BY 1 ORDER BY 1",
                         f"SELECT strftime('{fmt}',-1,'unixepoch'),strftime('{fmt}',0,'unixepoch','+12 hours')")
        self.compare("SELECT strftime('%F',s),count(*) FROM t GROUP BY strftime('%Y-%m-%d',s) ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%e',s)=' 2' ORDER BY strftime('%k',s),id",
                     "SELECT id,strftime('%p',lag(s) OVER (ORDER BY id)) FROM t ORDER BY id")
        for left, right in (("%e", "%d"), ("%I", "%l"), ("%k", "%H"), ("%p", "%P")):
            self.cli(f"SELECT strftime('{left}',s),count(*) FROM t GROUP BY strftime('{right}',s)", error=True)
        for fmt in ("%E", "%i", "%K", "%L", "%I %p"):
            self.cli(f"SELECT strftime('{fmt}',s) FROM t WHERE id<0", error=True)

    def test_strftime_calendar_inputs(self):
        stamps = [-1, 0, 0.5, 1721059, 1721060, 2440587, 2440587.5, "2440587.5", " 2460082 ",
                  "23:30-01:00", "00:30+01:00", "24:00", "24:59Z", "24:59-03:00",
                  "2024-01-28 24:00", "2024-01-29 24:00", "2021-01-03 24:00",
                  "2023-02-28 24:00", "2023-02-28 24:00-00:01", "-0001-02-03", 5373484.49, 5373484.5, None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        formats = ["%Y", "%m", "%Y-%m", "%d", "%Y-%m-%d", "%w", "%j", "%Y-%j", "%W"]
        if sqlite3.sqlite_version_info >= (3, 46):
            formats.extend(["%u", "%U", "%G", "%g", "%V", "%G-W%V", "%G-W%V-%u"])
        for fmt in formats:
            self.compare(f"SELECT id,strftime('{fmt}',s) FROM t ORDER BY id")
        self.compare("SELECT strftime('%Y-%m',s),count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%Y',s)=strftime('%Y',2440587.5) ORDER BY id",
                     "SELECT strftime('%j','24:00'),strftime('%j','24:00','0 days'),strftime('%Y',1721059)",
                     "SELECT id,strftime('%Y-%m-%d',lag(s) OVER (ORDER BY id)) FROM t ORDER BY id")
        for arg in ("'now'", "'00:00:00.1234'", "2440587.499999995", "'-0200-03-01'"):
            self.cli(f"SELECT strftime('%w',{arg})", error=True)

    def test_strftime_calendar_shifts(self):
        # Turso strftime-iso8601-week-year, plus month and ISO week boundaries.
        stamps = ["2025-01-23T13:14:30.567", "2024-03-01 00:30+01:00", "2024-01-28 24:30",
                  "2021-01-03 24:00", "2020-12-31 23:59:59.999", "2024-02-31",
                  "0000-01-01", "9999-12-31 24:00", "2024-13-01", None, "bad", "23:30-01:00", "2440587.5"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        formats = ["%Y", "%m", "%Y-%m", "%d", "%Y-%m-%d", "%w", "%j", "%Y-%j", "%W"]
        if sqlite3.sqlite_version_info >= (3, 46):
            formats.extend(["%u", "%U", "%G", "%g", "%V", "%G-W%V", "%G-W%V-%u"])
        for fmt in formats:
            self.compare(f"SELECT id,strftime('{fmt}',s,'+1 second'),strftime('{fmt}',s,'-90 minutes'),"
                         f"strftime('{fmt}',s,'0 days') FROM t ORDER BY id")
        self.compare("SELECT strftime('%Y-%m','2024-03-01','-1 second'),strftime('%d','2024-01-28 24:00','0 days')",
                     "SELECT strftime('%Y-%m',s,'1 day'),count(*) FROM t GROUP BY strftime('%Y-%m',s,'24 hours') ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%Y',s,'+1 hour')='2024' ORDER BY strftime('%j',s,'-1 day'),id",
                     "SELECT id,strftime('%d',lag(s) OVER (ORDER BY id),'-1 minute') FROM t ORDER BY id")
        for group in ("strftime('%d',s)", "strftime('%d',s,'1 day')", "strftime('%m',s,'0 days')"):
            self.cli(f"SELECT strftime('%d',s,'0 days'),count(*) FROM t GROUP BY {group}", error=True)
        for fmt in ("%j", "%W", "%G-W%V"):
            self.cli(f"SELECT strftime('{fmt}','0000-01-01','-94637902732 seconds')", error=True)
        self.cli("SELECT strftime('%Y',s,'+1 day','-1 minute') FROM t WHERE id<0", error=True)

    def test_strftime_clock_shifts(self):
        # Turso strftime-hour plus rollover, zone and Julian boundaries.
        stamps = ["2025-01-23T13:10:30.567", "2024-03-01 00:30+01:00", "24:00", "2024-01-28 24:30",
                  "1969-12-31 23:59:59.999", "9999-12-31 24:00", "bad", None, 0, 2440587.5]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        for delta in ("+1 second", "-90 minutes", "+0 days", "-24 hours"):
            self.compare(f"SELECT id,strftime('%H',s,'{delta}'),strftime('%M',s,'{delta}'),"
                         f"strftime('%S',s,'{delta}'),strftime('%s',s,'{delta}'),"
                         f"strftime('%Y-%m-%dT%H:%M:%S',s,'{delta}') FROM t ORDER BY id")
        self.compare("SELECT strftime('%H','24:00'),strftime('%H','24:00','0 seconds'),strftime('%H','12:00',NULL)",
                     "SELECT strftime('%H',s,'+1 hour'),count(*) FROM t GROUP BY strftime('%H',s,'60 minutes') ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%H:%M',s,'+1 hour')='01:00' ORDER BY strftime('%s',s,'-1 day'),id",
                     "SELECT id,strftime('%H:%M:%S',lag(s) OVER (ORDER BY id),'-1 minute') FROM t ORDER BY id",
                     "SELECT strftime('%Y-%m-%d %H:%M',max(s),'-1 hour') FROM t WHERE id<2")
        for arg in ("'localtime'", "'+5373485 days'", "'1 day','1 hour'", "'1 hour','unixepoch'"):
            self.cli(f"SELECT strftime('%H',s,{arg}) FROM t WHERE id<0", error=True)
        for group in ("strftime('%H',s)", "strftime('%H',s,'+1 day')", "strftime('%M',s,'0 seconds')"):
            self.cli(f"SELECT strftime('%H',s,'0 seconds'),count(*) FROM t GROUP BY {group}", error=True)

    def test_strftime_unixepoch(self):
        stamps = [-(2**63), -210866760001, -210866760000, -62167219201, -62167219200, -1, 0,
                  3661, 86399, 86400, 1709164800, 253402300799, 253402300800, 2**63-1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s INTEGER)", rows=list(enumerate(stamps)))
        formats = ["%H", "%M", "%S", "%H:%M", "%H:%M:%S", "%Y-%m-%d %H:%M",
                   "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"]
        if sqlite3.sqlite_version_info >= (3, 46):
            formats.extend(["%R", "%T"])
        for fmt in formats:
            self.compare(f"SELECT id,strftime('{fmt}',s,'unixepoch') FROM t ORDER BY id")
        self.compare("SELECT strftime('%H',0,'UNIXEPOCH'),strftime('%H',0),strftime(NULL,0,'unixepoch')",
                     "SELECT strftime('%H',s,'unixepoch'),count(*) FROM t GROUP BY strftime('%H',s,'unixepoch') ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%M',s,'unixepoch')='00' ORDER BY strftime('%S',s,'unixepoch'),id",
                     "SELECT strftime('%H:%M',max(s),'unixepoch') FROM t WHERE s<0",
                     "SELECT id,strftime('%S',lag(s) OVER (ORDER BY id),'unixepoch') FROM t ORDER BY id")
        for group in ("strftime('%H',s)", "strftime('%M',s,'unixepoch')", "time(s,'unixepoch')"):
            self.cli(f"SELECT strftime('%H',s,'unixepoch'),count(*) FROM t GROUP BY {group}", error=True)
        for args in ("'%H',s,'automatic'", "'%H',s,'1.5 hours'", "'%H',s,'unixepoch','1.5 hours'", "'%m',s,'automatic'"):
            self.cli(f"SELECT strftime({args}) FROM t WHERE id<0", error=True)
        for arg in ("'1.5'", "1.5", "x'31'"):
            self.cli(f"SELECT strftime('%H',{arg},'unixepoch')", error=True)

    def test_strftime_unix_calendar(self):
        stamps = [-(2**63), -210866760001, -210866760000, -62167219201, -62167219200, -1, 0,
                  1609459200, 1609718400, 1709164800, 253402300799, 253402300800, 2**63-1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s INTEGER)", rows=list(enumerate(stamps)))
        formats = ["%Y", "%m", "%Y-%m", "%d", "%Y-%m-%d", "%w", "%j", "%Y-%j", "%W"]
        if sqlite3.sqlite_version_info >= (3, 46):
            formats.extend(["%U", "%u", "%G", "%g", "%V", "%G-W%V", "%G-W%V-%u"])
        for fmt in formats:
            self.compare(f"SELECT id,strftime('{fmt}',s,'unixepoch') FROM t ORDER BY id")
        self.compare("SELECT strftime('%Y-%m-%d',-62167219201,'UNIXEPOCH'),date(-62167219201,'unixepoch')",
                     "SELECT strftime('%m',s,'unixepoch'),count(*) FROM t GROUP BY strftime('%m',s,'unixepoch') ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%w',s,'unixepoch')='4' ORDER BY strftime('%j',s,'unixepoch'),id",
                     "SELECT strftime('%Y-%m',max(s),'unixepoch') FROM t WHERE s<0",
                     "SELECT id,strftime('%d',lag(s) OVER (ORDER BY id),'unixepoch') FROM t ORDER BY id")
        for group in ("strftime('%m',s)", "strftime('%M',s,'unixepoch')", "date(s,'unixepoch')"):
            self.cli(f"SELECT strftime('%m',s,'unixepoch'),count(*) FROM t GROUP BY {group}", error=True)
        for args in ("'%Y',s,'1 month'", "'%m',s,'unixepoch','1 month'"):
            self.cli(f"SELECT strftime({args}) FROM t WHERE id<0", error=True)

    def test_unix_calendar_century(self):
        # SQLite 3.46 gives day 015 and week 02, 3.53 gives 016 and 03.
        for fmt in ("%j", "%Y-%j", "%W", "%U", "%V", "%G-W%V", "%G-W%V-%u"):
            self.cli(f"SELECT strftime('{fmt}',-156805121932,'unixepoch')", error=True)
            self.cli(f"SELECT strftime('{fmt}',625713,'julianday')", error=True)
        self.compare("SELECT strftime('%Y-%m-%d',-156805121932,'unixepoch'),strftime('%w',-156805121932,'unixepoch')")

    def test_shifted_unix_dates(self):
        # Turso date-unixepoch-at-1-millisecond-before-epochtime yields second -1.
        stamps = [-(2**63), -210866760001, -210866760000, -1, 0, 86399, 1709164800,
                  1709251199, 253402300799, 253402300800, 2**63-1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s INTEGER)", rows=list(enumerate(stamps)))
        for delta in ("+1 second", "-1 day", "+24 hours", "-90 minutes"):
            self.compare(f"SELECT id,date(s,'unixepoch','{delta}'),strftime('%Y-%m',s,'unixepoch','{delta}'),"
                         f"strftime('%H:%M',s,'unixepoch','{delta}'),strftime('%s',s,'unixepoch','{delta}') "
                         "FROM t ORDER BY id")
        self.compare("SELECT date(-1,'UNIXEPOCH','+1 second'),date(0,'unixepoch',NULL)",
                     "SELECT date(s,'unixepoch','+1 day'),count(*) FROM t GROUP BY date(s,'unixepoch','24 hours') ORDER BY 1",
                     "SELECT id FROM t WHERE date(s,'unixepoch','-1 hour')=date(0,'unixepoch','-1 second') ORDER BY id",
                     "SELECT id,date(lag(s) OVER (ORDER BY id),'unixepoch','+1 day') FROM t ORDER BY id",
                     "SELECT strftime('%Y-%m',s,'unixepoch','-1 day'),count(*) FROM t GROUP BY 1 ORDER BY 1")
        for args in ("'unixepoch','+5373485 days'", "'unixepoch','unixepoch'", "'unixepoch','+1 day','-1 hour'"):
            self.cli(f"SELECT date(s,{args}) FROM t WHERE id<0", error=True)
        for fn in ("date(s", "strftime('%m',s", "strftime('%H',s"):
            self.cli(f"SELECT {fn},'unixepoch','+1 day'),count(*) FROM t GROUP BY {fn},'unixepoch','-1 day')", error=True)
        self.cli("SELECT strftime('%j',-156805121933,'unixepoch','+1 second')", error=True)

    def test_unixepoch_dates(self):
        stamps = [-(2**63), -210866760001, -210866760000, -62167219201, -62167219200, -1, 0,
                  86399, 86400, 1709164800, 253402300799, 253402300800, 2**63-1, None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s INTEGER)", rows=list(enumerate(stamps)))
        self.compare("SELECT date(-1,'unixepoch'),date(0,'UNIXEPOCH'),date(NULL,'unixepoch')",
                     "SELECT id,date(s,'unixepoch') FROM t ORDER BY id",
                     "SELECT date(s,'unixepoch'),count(*) FROM t GROUP BY date(s,'unixepoch') ORDER BY 1",
                     "SELECT id FROM t WHERE date(s,'unixepoch')=date(0,'unixepoch') ORDER BY id",
                     "SELECT date(max(s),'unixepoch') FROM t WHERE s<0",
                     "SELECT id,date(lag(s) OVER (ORDER BY id),'unixepoch') FROM t ORDER BY id")
        for arg in ("'1.5'", "1.5", "x'31'", "'now'"):
            self.cli(f"SELECT date({arg},'unixepoch')", error=True)
        for args in ("'unixepoch','1 month'", "'1 day','unixepoch'", "'unixepoch','weekday 1'"):
            self.cli(f"SELECT date(s,{args}) FROM t WHERE id<0", error=True)
        for group in ("date(s)", "time(s,'unixepoch')", "datetime(s,'unixepoch')"):
            self.cli(f"SELECT date(s,'unixepoch'),count(*) FROM t GROUP BY {group}", error=True)

    def test_datetime(self):
        stamps = ["-0001-06-15 12:30:45", "0000-01-01 00:00+01:00", "2024-01-28 24:30",
                  "2024-01-29 24:30", "2024-02-31", "2024-03-01T00:30:45+01:00",
                  "2024-02-29 23:30:45Z", "2024-12-31 23:45-01:00", "9999-12-31 24:00", None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.compare("SELECT datetime('-0001-01-01'),datetime('2023-05-19 01:30:45+03:00'),datetime(NULL)",
                     "SELECT id,datetime(s),strftime('%Y-%m-%d %H:%M:%S',s) FROM t ORDER BY id",
                     "SELECT datetime(s),count(*) FROM t GROUP BY datetime(s) ORDER BY datetime(s)",
                     "SELECT id FROM t WHERE datetime(s)=datetime('2024-02-29 23:30:45') ORDER BY id",
                     "SELECT id FROM t ORDER BY datetime(s),id LIMIT 5",
                     "SELECT datetime(max(s)) FROM t WHERE id<3")
        for args in ("", "'now'", "'subsec'", "x'00'", "'23:59:59.9995+02:00'", "0,'automatic'"):
            self.cli(f"SELECT datetime({args})", error=True)
        self.cli("SELECT datetime(s,'start of day') FROM t WHERE id<0", error=True)
        self.cli("SELECT datetime(s),count(*) FROM t GROUP BY strftime('%Y-%m-%d %H:%M:%S',s)", error=True)

    def test_datetime_days(self):
        stamps = ["2024-02-28 12:30:45.999", "2024-01-28 24:30", "23:30-01:00",
                  "2024-03-01T00:30:45+01:00", "2024-12-31 23:45-01:00",
                  "9999-12-31 24:00", "-4713-11-23 12:00", "0000-01-01", 0, 2460082.2, None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT datetime('2024-01-01 10:00','+10 days'),datetime(0,'-1 day'),datetime(0,NULL)",
                     "SELECT datetime(0,'+5373484 days'),datetime(5373484,'-5373484 days')",
                     "SELECT id,datetime(s,'+1 day'),datetime(s,'-1 DAYS'),datetime(s,'0 days') FROM t ORDER BY id",
                     "SELECT datetime(s,'1 day'),count(*) FROM t GROUP BY datetime(s,'1 day') ORDER BY 1",
                     "SELECT id FROM t WHERE datetime(s,'1 day')>=datetime('2024-02-28','1 day') "
                     "ORDER BY datetime(s,'-1 day'),id",
                     "SELECT datetime(max(s),'+2 days') FROM t WHERE id<4")
        self.cli("SELECT datetime('-0200-03-01','0 days')", error=True)
        self.cli("SELECT datetime(s,'0 days'),count(*) FROM t GROUP BY datetime(s)", error=True)
        for args in ("'1.5 days'", "'5373485 days'", "'weekday 1'", "'1 day','-1 day'", "1"):
            self.cli(f"SELECT datetime(s,{args}) FROM t WHERE id<0", error=True)

    def test_date_clock_offsets(self):
        # Turso time-with-modifier-add-hours plus both sides of UTC midnight.
        stamps = ["2023-05-18 15:30:45", "2024-03-01 00:30+01:00", "2024-01-28 24:00",
                  "2024-12-31 23:59:59.999", "0000-01-01", "-0001-12-31 23:59:59",
                  "9999-12-31 24:00", "-4713-11-24 11:59:59", "23:30", 0, 2440587.5, None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT date('2024-03-01','-1 second'),date('0000-01-01','-1 minute')",
                     "SELECT id,date(s,'+2 hours'),date(s,'-90 MINUTES'),date(s,'1 second'),date(s,'0 hours') "
                     "FROM t ORDER BY id",
                     "SELECT date(s,'1 hour'),count(*) FROM t GROUP BY date(s,'60 minutes') ORDER BY 1",
                     "SELECT id FROM t WHERE date(s,'+30 minutes')=date('2024-03-01','1 second') "
                     "ORDER BY date(s,'-1 hour'),id",
                     "SELECT id,date(lag(s) OVER (ORDER BY id),'-1 minute') FROM t ORDER BY id",
                     "SELECT date(max(s),'-1 hour') FROM t WHERE id<4")
        for mod in ("128970000000 hours", "-7737900000000 minutes", "464270000000000 seconds",
                    "-9223372036854775808 hours", "1 hr", "1.5 seconds"):
            self.cli(f"SELECT date(s,'{mod}') FROM t WHERE id<0", error=True)
        self.cli("SELECT date(s,'+1 hour'),count(*) FROM t GROUP BY date(s,'-1 hour')", error=True)
        self.cli("SELECT date('-0200-03-01','1 minute')", error=True)

    def test_date_clock_weekday(self):
        stamps = ["2024-03-03 23:30", "2024-03-04 00:30+01:00", "2024-03-04 23:59:59",
                  "2024-03-05 00:00", "9999-12-31 23:59:59", "2024-13-01", "bad", "23:30", "2440587.5", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        for delta in ("+1 hour", "-30 minutes", "+1 second", "1 day"):
            self.compare(f"SELECT id,date(s,'{delta}','weekday 1') FROM t ORDER BY id")
        self.cli("SELECT date('0000-01-01','-1 second','weekday 1')", error=True)
        self.cli("SELECT date(s,'1 hour','1 minute') FROM t WHERE id<0", error=True)

    def test_datetime_clock_offsets(self):
        stamps = ["2024-03-01 00:30:45+01:00", "2024-02-29 23:30:45Z", "2024-12-31 23:59:59.999",
                  "2024-01-28 24:00", "23:30-01:00", "9999-12-31 24:00", "-4713-11-24 11:59:59",
                  0, 2460082.2, None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT datetime('2024-01-01 10:00','+13 hours'),datetime('23:59:59','1 second')",
                     "SELECT id,datetime(s,'+1 Hour'),datetime(s,'-45 MINUTES'),datetime(s,'62 seconds'),"
                     "datetime(s,'0 minutes') FROM t ORDER BY id",
                     "SELECT datetime(s,'1 hour'),count(*) FROM t GROUP BY datetime(s,'1 hour') ORDER BY 1",
                     "SELECT id FROM t WHERE datetime(s,'30 minutes')=datetime('2024-03-01','45 seconds') "
                     "ORDER BY datetime(s,'-1 hour'),id",
                     "SELECT datetime(max(s),'-1 minute') FROM t WHERE id<3")
        for unit, scale, limit in (("hours", 3600, 128970000000), ("minutes", 60, 7737900000000),
                                   ("seconds", 1, 464270000000000)):
            last = 464269060799 // scale
            self.compare(f"SELECT datetime(0,'{last} {unit}'),datetime(0,'{last+1} {unit}'),"
                         f"datetime(0,'{limit-1} {unit}'),datetime(0,'-{limit-1} {unit}')")
            for n in (limit, -limit, -9223372036854775808, 9223372036854775807):
                self.cli(f"SELECT datetime(s,'{n} {unit}') FROM t WHERE id<0", error=True)
        for mod in ("+0.5 hours", "+30.5 minutes", "2 seconds extra", "1 hr", "1  hour"):
            self.cli(f"SELECT datetime(s,'{mod}') FROM t WHERE id<0", error=True)
        self.cli("SELECT datetime(s,'1 hour','5 minutes') FROM t WHERE id<0", error=True)
        self.cli("SELECT datetime(s,'1 hour'),count(*) FROM t GROUP BY datetime(s,'1 minute')", error=True)
        self.cli("SELECT date(s,'1.5 hours') FROM t WHERE id<0", error=True)

    def test_datetime_negative_century(self):
        self.compare("SELECT datetime('-0200-03-01'),datetime('-0400-03-31'),datetime('-0200-02-28')",
                     "SELECT time('-0200-03-01 01:00+01:00')")
        for stamp in ("-0200-03-29", "-0200-03-01 01:00+01:00", "-0199-01-31"):
            self.cli(f"SELECT datetime('{stamp}')", error=True)
            self.cli(f"SELECT strftime('%Y-%m-%d %H:%M:%S','{stamp}')", error=True)

    def test_derived_time_filters(self):
        clocks = [None, "invalid", "00:15", "24:00", "23:30:45-03:00", "01:30:45+03:00",
                  "2026-11-19", "2023-05-18T15:30:45.123Z", 2460082, 2460082.2, "12:00\0bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,time)", rows=list(enumerate(clocks)))
        for source in ("t", "(SELECT id,time FROM t ORDER BY id LIMIT 11)"):
            for test in ("", " IS NULL", " IS NOT '00:00:00'", " IN ('12:00:00',NULL)",
                         " BETWEEN '00:00:00' AND '02:30:45'", " NOT BETWEEN '03:00:00' AND '22:30:45'",
                         " LIKE '%:30:45'", " GLOB '2*'", "=time('12:00Z')", "<'12:00:00'"):
                self.compare(f"SELECT id,time FROM {source} q WHERE time(q.time){test} ORDER BY id",
                             f"SELECT count(*) FROM {source} q WHERE NOT (time(time){test} OR id=1)")
        self.compare("WITH q AS (SELECT id,time AS stamp FROM t ORDER BY id LIMIT 8 OFFSET 1) "
                     "SELECT id FROM q WHERE time(stamp) IS NULL OR time(stamp)>='22:30:45' ORDER BY id",
                     "SELECT id FROM (SELECT id,time FROM t) q WHERE time IS NULL")
        count = "SELECT count(*) FROM (SELECT id,time FROM t) q WHERE time(time,'auto') IS NULL"
        self.compare(count)
        for arg in ("bad.time", "rowid", "time,'automatic'", "", "NULL", "1+time"):
            self.cli(f"SELECT id FROM (SELECT id,time FROM t) q WHERE time({arg}) IS NULL", error=True)
        # A later Unix REAL must fail before count(*) returns, even after valid mixed rows.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,time)", rows=list(enumerate(clocks + [5373484.5])))
        self.assertIn("auto requires", self.cli(count, error=True))
        for value in ("now", "subsec", "12:00:00.1234", b"12:00"):
            self.create("CREATE TABLE t(s)", rows=[(value,)])
            self.cli("SELECT count(*) FROM (SELECT s FROM t) q WHERE time(s) IS NULL", error=True)

    def test_time_column(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, time TEXT)",
                    rows=[(1, "13:00-02:00"), (2, "20:45"), (3, "invalid"), (4, None)])
        self.compare("SELECT time,time(time) FROM t ORDER BY id",
                     "SELECT time(min(time)),time(max(time)) FROM t WHERE id<=2",
                     "SELECT x.id,y.id FROM t x FULL JOIN t y ON x.id=y.id AND time(y.time) "
                     "WHERE time(x.time) IS NULL ORDER BY 1,2",
                     "SELECT time(stamp) FROM (SELECT time AS stamp FROM t ORDER BY id)")

    def test_date_days(self):
        # Pinned Turso scalar-functions-datetime.sqltest and SQLite calendar edges.
        self.compare(
            "SELECT date('2023-05-18'),date('2023-05-18','+10 days'),date('2023-05-18','-10 days')",
            "SELECT date('2024-02-28','+1 day'),date('2023-02-29'),date('2000-02-31','0 DAYS')",
            "SELECT date('2024-13-01'),date('2024-00-10'),date('2024-01-32'),date(NULL)",
            "SELECT date('9999-12-31','1 day'),date('0000-01-01','-1 day'),date('2023-05-18',NULL)",
            "SELECT date(date('1999-12-31','1 day'),'-1 day'),typeof(date('2024-01-01'))",
            "SELECT CASE WHEN 0 THEN date('now') ELSE date('2000-01-01') END")
        for year in (0, 1, 4, 100, 400, 1500, 1582, 1600, 1900, 2000, 2024, 2100, 2400, 9999):
            for delta in (-146097, -366, -1, 0, 1, 365, 146097):
                self.compare("SELECT " + ",".join(
                    f"date('{year:04}-{md}','{delta:+} days')" for md in ("01-01", "02-28", "03-01", "12-31")))

    def test_date_timestamps(self):
        stamps = ["2024-03-01T00:30+01:00", "2023-12-31 23:30:45.999-02:00",
                  "2024-01-28 24:00", "2024-01-29 24:00Z", "2024-01-28 24:15-00:00",
                  "2024-02-30 12:00", "2024-01-01T25:00", "2000-02-29T00:00+14:00",
                  "9999-12-31 23:59-01:00", "0000-01-01 00:30+01:00", "2025-12-22", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,date TEXT)", rows=list(enumerate(stamps)))
        for stamp in stamps[:-1]:
            self.compare(f"SELECT date('{stamp}'),date('{stamp}','0 days'),date('{stamp}','-1 day')")
        self.compare("SELECT id,date(date),time(date) FROM t ORDER BY date(date),id",
                     "SELECT date(date),count(*) FROM t GROUP BY date(date) ORDER BY 1",
                     "SELECT id FROM t WHERE date(date) IS NULL ORDER BY id",
                     "WITH q AS (SELECT id,date FROM t ORDER BY id LIMIT 10) "
                     "SELECT id,date(q.date) AS d FROM q WHERE date(date) BETWEEN '2024-01-01' AND '2024-02-29' ORDER BY id",
                     "SELECT id FROM t WHERE date(date)=date('2024-03-01','-1 day') ORDER BY id",
                     "SELECT date(lag(date) OVER (ORDER BY id)) AS prior FROM t ORDER BY id")
        self.compare("SELECT id,date(date),date(date,'0 days'),date(date,'-1 DAY'),date(date,NULL) FROM t ORDER BY id",
                     "SELECT date(date),date(date,'0 days'),date(date,'1 day') FROM t ORDER BY 1,2,3,id",
                     "SELECT date(date,'+1 day'),count(*) FROM t GROUP BY date(date,'+1 day') ORDER BY 1",
                     "SELECT id FROM t WHERE date(date,'-1 day')='2024-02-28' ORDER BY date(date,'+2 days'),id",
                     "SELECT date(lag(date) OVER (ORDER BY id),'+1 day') AS due FROM t ORDER BY id",
                     "SELECT date(max(date),'-1 day') FROM t")
        self.compare("SELECT date(date,'auto') FROM t ORDER BY id")
        for arg in ("date,'automatic'", "date,'+1 month'", "date,1", "date,date", "date,'1 day','1 day'"):
            self.cli(f"SELECT date({arg}) FROM t", error=True)
        for stamp in ("now", "2024-03-01T01:02:03.1234", b"2024-03-01", "subsec"):
            self.create("CREATE TABLE t(s)", rows=[(stamp,)])
            self.cli("SELECT date(s) FROM t", error=True)
            self.cli("SELECT count(*) FROM (SELECT s FROM t) q WHERE date(s) IS NULL", error=True)

    def test_date_clock_inputs(self):
        stamps = [-1, 0, 0.5, 2440587, 2440587.49999, 2440587.5, "2440587.5", " 2460082 ",
                  "23:30-01:00", "24:00", "00:30+01:00", "24:59Z", 5373484.49, 5373484.5,
                  "2024-01-28 24:00", "2024-01-29 24:00", "-0001-05-15", None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        self.compare("SELECT id,typeof(s),date(s) FROM t ORDER BY id",
                     "SELECT date(s),count(*) FROM t GROUP BY date(s) ORDER BY 1",
                     "SELECT id FROM t WHERE date(s)=date(2440587.5) ORDER BY id",
                     "SELECT date('24:00'),date(0),date(5373484.5),date(2460082)",
                     "SELECT date(s,'1 hour',NULL),date(s,NULL,'weekday 1') FROM t ORDER BY id")
        self.cli("SELECT date(2440587.499999995) FROM t", error=True)

    def test_date_timestamp_shifts(self):
        rng = random.Random(42)
        for _ in range(250):
            expressions = []
            for _ in range(20):
                stamp = (f"{rng.randrange(10000):04}-{rng.randrange(1,13):02}-{rng.randrange(1,32):02}T"
                         f"{rng.randrange(25):02}:{rng.randrange(60):02}:{rng.randrange(60):02}."
                         f"{rng.randrange(1000):03}{rng.choice('+-')}{rng.randrange(15):02}:{rng.randrange(60):02}")
                expressions.append(f"date('{stamp}','{rng.randrange(-5373484,5373485):+} days')")
            self.compare("SELECT " + ",".join(expressions))

    def test_date_matrix(self):
        rng = random.Random(1)
        for _ in range(500):
            expressions = []
            for _ in range(20):
                year, month, day = rng.randrange(10000), rng.randint(1, 12), rng.randint(1, 31)
                shift = rng.randint(-5373484, 5373484)
                expressions.append(f"date('{year:04}-{month:02}-{day:02}','{shift:+} days')")
            self.compare("SELECT " + ",".join(expressions))

    def test_date_periods(self):
        stamps = ["2024-01-31 24:00", "2024-01-31 24:00-00:01", "2024-02-31", "2024-02-31 12:00+01:00",
                  "2024-01-01T00:01+01:00", "2023-12-31 23:59-01:00", "2024-02-29 24:00Z",
                  "9999-12-31 24:00", "9999-12-31 23:59-01:00", "0000-01-01T00:01+01:00",
                  "2024-00-01", "2024-01-32", "2024-01-01 25:00", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        for unit in ("day", "month", "year"):
            for stamp in stamps[:-1]:
                self.compare(f"SELECT date('{stamp}','start of {unit}')")
            self.compare(f"SELECT date(s,'START OF {unit}'),count(*) FROM t GROUP BY 1 ORDER BY 1",
                         f"SELECT id FROM t WHERE date(s,'start of {unit}')='2024-02-01' ORDER BY id")
        self.compare("SELECT date(s,'start of year'),date(s,'start of month'),date(s,'start of day'),"
                     "date(s,'0 days') FROM t ORDER BY 1,2,3,4,id")
        for arg in ("'start of week'", "'start of'", "'start of month','1 hour'", "'start of months'"):
            self.cli(f"SELECT date(s,{arg}) FROM t WHERE id<0", error=True)

    def test_date_period_inputs(self):
        stamps = [-1, 0, 0.49, 0.5, 7.5, 38, 2440587, 2440587.5, "2440587.5", " 2460082 ",
                  "23:30-01:00", "24:00", "24:59-03:00", "00:30+01:00", "00:30+15:00",
                  "2000-01-01 00:30+01:00", "9999-12-31 24:00", 5373484.49, 5373484.5, None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        for unit in ("day", "month", "year"):
            self.compare(f"SELECT id,date(s,'start of {unit}') FROM t ORDER BY id",
                         f"SELECT date(s,'start of {unit}'),count(*) FROM t GROUP BY 1 ORDER BY 1")
        self.compare("SELECT date(0,'start of month','30 days'),date(0,'start of year','5000 years')",
                     "SELECT id,date(s,'start of month','-1 day') FROM t ORDER BY id",
                     "SELECT id,date(s,'start of month','+1 month','-1 day'),"
                     "date(s,'start of year','+1 year','-1 day') FROM t WHERE id>=7 ORDER BY id",
                     "SELECT id FROM t WHERE date(s,'start of month')=date(2440587.5) ORDER BY id")
        for arg in ("'now'", "'00:00:00.1234'", "2440587.499999995"):
            self.cli(f"SELECT date({arg},'start of month')", error=True)
        self.cli("SELECT date(4797,'start of month','1 day')", error=True)
        self.cli("SELECT date('-0001-02-27','start of year')", error=True)

    def test_date_weekday(self):
        stamps = [f"2023-01-0{day}" for day in range(1, 8)]
        stamps += ["2023-05-18", "2024-01-01T24:00", "2024-02-31",
                  "2024-03-01T00:30+01:00", "2023-12-31 23:59:59.999-01:00",
                  "9999-12-31", "0000-01-01T00:01+01:00", "2024-01-32", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        for day in range(7):
            self.compare(f"SELECT date('2023-01-01','WEEKDAY {day}'),date('2023-05-18','weekday {day}')",
                         f"SELECT id,date(s,'weekday {day}') FROM t ORDER BY id",
                         f"SELECT date(s,'weekday {day}'),count(*) FROM t GROUP BY 1 ORDER BY 1")
        self.compare("SELECT date(s,'weekday 1'),date(s,'weekday 0') FROM t ORDER BY 1,2,id",
                     "SELECT id FROM t WHERE date(s,'weekday 1')='2024-01-01' ORDER BY id")
        for arg in ("weekday", "weekday -1", "weekday 7", "weekday 1.5", "weekday 10", "weekday x"):
            self.cli(f"SELECT date(s,'{arg}') FROM t WHERE id<0", error=True)

    def test_date_day_inputs(self):
        stamps = [-1, 0, 0.49, 0.5, 2440587, 2440587.5, "2440587.5", "23:30-01:00",
                  "00:30+01:00", "24:00", "24:59-03:00", "24:30+01:00", "2000-01-01 00:30+01:00",
                  "9999-12-31 24:00", 5373484.49, 5373484.5, None, "bad"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s)", rows=list(enumerate(stamps)))
        for day in range(7):
            self.compare(f"SELECT id,date(s,'weekday {day}') FROM t ORDER BY id")
        self.compare("SELECT id,date(s,'+1 day'),date(s,'-1 day'),date(s,'0 days') FROM t ORDER BY id",
                     "SELECT date(s,'weekday 1'),count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE date(s,'1 day')=date(2440588.5) ORDER BY id",
                     "SELECT date('00:30+01:00','weekday 5'),date('00:30+01:00','0 days','weekday 5')")
        self.cli("SELECT date(4797,'weekday 3')", error=True)
        for mod in ("weekday 1", "1 day"):
            for arg in ("'now'", "'00:00:00.1234'", "2440587.499999995"):
                self.cli(f"SELECT date({arg},'{mod}')", error=True)

    def test_date_payment_terms(self):
        stamps = ["2024-01-01", "2024-01-01 24:00", "2024-03-01T00:30+01:00",
                  "2023-12-31T23:59-01:00", "0000-01-01", "9999-12-31", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        for day in range(7):
            self.compare(f"SELECT date('0000-01-01','-1721060 days','weekday {day}')")
            for n in (0, 1, 14):
                args = f"'{n} days','weekday {day}'"
                self.compare(f"SELECT date('0000-01-01',{args}),date('9999-12-31',{args})",
                             f"SELECT id,date(s,{args}) FROM t ORDER BY id")
        self.cli("SELECT date('1965-01-17','-1849548 days','weekday 6')", error=True)
        self.cli("SELECT date('0000-01-01','-1 day','weekday 6')", error=True)
        self.compare("SELECT date('2024-01-02','-1 day','weekday 1')",
                     "SELECT date(s,'1 day','weekday 1'),date(s,'14 days','weekday 1') FROM t ORDER BY 1,2,id",
                     "SELECT date(s,'1 day','weekday 1'),count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT date(s,NULL,'weekday 1'),date(s,'1 day',NULL) FROM t ORDER BY id",
                     "SELECT CASE WHEN 0 THEN date('now','1 day','weekday 8') ELSE 'skip' END")
        for args in ("'weekday 1','1 day'", "'1 day','weekday 7'", "'1 day','weekday 1','weekday 2'"):
            self.cli(f"SELECT date(s,{args}) FROM t WHERE id<0", error=True)

    def test_month_end(self):
        stamps = ["2024-03-01", "1900-03-01", "2000-03-31", "2024-02-31", "2024-01-31 24:00",
                  "2024-03-01T00:30+01:00", "2024-02-29 23:59:59.999-01:00",
                  "9999-12-31 24:00", "9999-12-31 23:59-01:00", "0000-01-01 00:00+01:00",
                  "2024-13-01", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        for n in (-5373484, -1, 0, 1, 31, 5373484):
            args = f"'START OF MONTH','{n:+} days'"
            self.compare(f"SELECT id,date(s,{args}) FROM t ORDER BY id",
                         f"SELECT date(s,{args}),count(*) FROM t GROUP BY 1 ORDER BY 1")
        self.compare("SELECT date('2024-03-01','start of month','-1 day')",
                     "SELECT date(s,'start of month','-1 day'),date(s,'start of month','1 day') FROM t ORDER BY 1,2",
                     "SELECT id FROM t WHERE date(s,'start of month','-1 day')='2024-02-29' ORDER BY id")
        for args in ("'1 day','start of month'", "'start of month','-1 day','1 day'"):
            self.cli(f"SELECT date(s,{args}) FROM t WHERE id<0", error=True)

    def test_current_month_end(self):
        stamps = [f"{year:04}-{month:02}-01" for year in (0, 1900, 2000, 2024, 9999) for month in range(1, 13)]
        stamps += ["2024-02-31", "2024-02-29 24:00", "2024-03-01T00:30+01:00",
                   "2024-02-29 23:59-01:00", "0000-01-01 00:00+01:00", "9999-12-31 24:00", "2024-13-01", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        args = "'start of month','+1 month','-1 day'"
        self.compare(f"SELECT id,date(s,{args}) FROM t ORDER BY id",
                     f"SELECT date(s,{args}),count(*) FROM t GROUP BY 1 ORDER BY 1",
                     f"SELECT id FROM t WHERE date(s,{args})='2024-02-29' ORDER BY id",
                     f"SELECT date('9999-12-01',{args}),date('2024-02-01',{args})",
                     "SELECT date(s,'START OF MONTH','1 MONTH','-1 DAYS') FROM t ORDER BY id")
        for bad in ("'start of month','1.5 months'", "'start of month','+2 months','1 day'",
                    "'start of month','+1 month','-2 days'", "'start of year','+1 month','-1 day'", args + ",'1 day'"):
            self.cli(f"SELECT date(s,{bad}) FROM t WHERE id<0", error=True)

    def test_month_offsets(self):
        stamps = ["2024-01-31", "2024-02-31", "2024-12-31 24:00", "2024-03-01T00:30+01:00",
                  "2023-12-31 23:30-01:00", "0000-01-01", "9999-12-01", "2024-13-01", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.cli("SELECT date('0000-04-01','start of month','-55200 months')", error=True)
        self.compare("SELECT date('0000-01-01','start of month','-56546 months')")
        for n in (-176546, -13, -1, 0, 1, 2, 12, 119999, 176546):
            args = f"'start of month','{n:+} MONTHS'"
            if n in (-13, -1):
                self.compare(f"SELECT id,date(s,{args}),date(s,{args},'-1 day') FROM t WHERE id<5 ORDER BY id")
                continue
            self.compare(f"SELECT id,date(s,{args}),date(s,{args},'-1 day') FROM t ORDER BY id",
                         f"SELECT date('2024-01-31',{args}),date('0000-01-01',{args})")
        self.compare("SELECT date(s,'start of month','-1 month'),date(s,'start of month','1 month') "
                     "FROM t WHERE id<5 ORDER BY 1,2,id")
        for bad in ("'1 month'", "'start of year','1 month'", "'start of month','176547 months'"):
            self.cli(f"SELECT date(s,{bad}) FROM t WHERE id<0", error=True)

    def test_year_offsets(self):
        stamps = ["1900-02-28", "2000-02-29", "2024-12-31 24:00", "2024-01-01T00:30+01:00",
                  "2023-12-31 23:30-01:00", "9999-12-31", "2024-13-01", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        for n in (-14713, -100, -1, 0, 1, 400, 14713):
            args = f"'START OF YEAR','{n:+} years'"
            self.compare(f"SELECT id,date(s,{args}),date(s,{args},'-1 day') FROM t ORDER BY id",
                         f"SELECT date(s,{args}),count(*) FROM t GROUP BY 1 ORDER BY 1")
        self.compare("SELECT date('0000-01-01','start of year','0 years','-1 day')",
                     "SELECT date('9999-12-31','start of year','+1 year','-1 day')",
                     "SELECT date(s,'start of year','1 year'),date(s,'start of month','1 month') FROM t ORDER BY 1,2")
        self.cli("SELECT date('0000-01-01','start of year','-99 years')", error=True)
        for args in ("'1 year'", "'start of month','1 year'", "'start of year','1.5 years'",
                     "'start of year','14714 years'", "'start of year','1 year','-2 days'"):
            self.cli(f"SELECT date(s,{args}) FROM t WHERE id<0", error=True)

    def test_strftime(self):
        stamps = [None, "2024-02-31", "2024-01-31 24:00", "2024-03-01T00:30+01:00",
                  "2023-12-31 23:30-02:00", "0000-01-01 00:00+01:00", "2024-13-01"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.compare("SELECT strftime('%Y','0001-02-03'),strftime('%m',NULL),strftime(NULL,'2024-03-01')",
                     "SELECT id,strftime('%Y',s),strftime('%m',s),strftime('%Y-%m',s) FROM t ORDER BY id",
                     "SELECT strftime('%Y-%m',s),count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT strftime('%m',s),count(*) FROM t GROUP BY strftime('%m',s) ORDER BY strftime('%m',s)",
                     "SELECT id,strftime('%m',s) AS period FROM t ORDER BY strftime('%Y',s),id LIMIT 3",
                     "SELECT strftime('%Y',max(s)) FROM t WHERE id<4",
                     "SELECT id FROM t WHERE strftime('%Y-%m',s)='2024-02' ORDER BY id")
        for args in ("'%f%f',s", "s,s", "'%Y',s,'utc'", "'%y',s"):
            self.cli(f"SELECT strftime({args}) FROM t WHERE id<0", error=True)
        self.cli("SELECT strftime('%Y',s),count(*) FROM t GROUP BY strftime('%m',s)", error=True)
        self.cli("SELECT strftime('%Y','now')", error=True)

    def test_strftime_days(self):
        stamps = [None, "2023-10-25 14:30:00", "2024-01-28 24:00", "2024-01-29 24:00Z",
                  "2024-02-31", "2024-03-01T00:30+01:00", "2023-12-31 23:30-02:00",
                  "0000-01-01 00:00+01:00", "9999-12-31 24:00", "2024-13-01", "2024-01-28"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.compare("SELECT strftime('%Y-%m-%d','2023-10-25 14:30:00')",
                     "SELECT id,strftime('%d',s),strftime('%Y-%m-%d',s),strftime('%w',s) FROM t ORDER BY id",
                     "SELECT strftime('%Y-%m-%d',s),count(*) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%d',s)='28' ORDER BY strftime('%w',s),id")
        if sqlite3.sqlite_version_info >= (3, 46):
            self.compare("SELECT strftime('%u',s),count(*) FROM t GROUP BY strftime('%u',s) ORDER BY 1")
        self.cli("SELECT strftime('%w',s),count(*) FROM t GROUP BY strftime('%u',s)", error=True)
        self.cli("SELECT strftime('%Y-%m-%d',s,'utc') FROM t WHERE id<0", error=True)

    def test_strftime_ordinal(self):
        stamps = [None, "2023-02-01", "2025-01-23T13:10:30.567", "1900-03-01", "2000-02-29",
                  "2024-01-01 24:00", "2024-02-29 24:30", "2023-12-31 24:59", "2024-02-31",
                  "2024-03-01 00:30+01:00", "2023-12-31 23:30-02:00", "2024-12-31",
                  "0000-01-01 00:00+01:00", "9999-12-31 24:00", "2024-13-01"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.compare("SELECT strftime('%j','2023-02-01'),strftime('%j','2025-01-23T13:10:30.567')",
                     "SELECT id,strftime('%j',s),strftime('%Y-%j',s),strftime('%W',s) FROM t ORDER BY id",
                     "SELECT strftime('%j',s),count(*) FROM t GROUP BY strftime('%j',s) ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%j',s)='060' ORDER BY strftime('%Y-%j',s),id")
        if sqlite3.sqlite_version_info >= (3, 46):
            self.compare("SELECT id,strftime('%U',s) FROM t ORDER BY id")
        self.cli("SELECT strftime('%U',s),count(*) FROM t GROUP BY strftime('%W',s)", error=True)
        self.cli("SELECT strftime('%Y-W%V',s) FROM t WHERE id<0", error=True)

    def test_strftime_iso(self):
        if sqlite3.sqlite_version_info < (3, 46):
            self.skipTest("ISO week formats require SQLite 3.46")
        stamps = [None, "2025-01-23T13:10:30.567", "2025-01-23T13:14:30.567",
                  "2015-01-04 24:00", "2015-01-05 00:00", "2015-12-31 24:00", "2021-01-01",
                  "2021-01-03 24:00", "2024-12-29 23:45-01:00", "2024-12-30 00:30+01:00",
                  "0000-01-01", "0000-01-01 00:00+01:00", "9999-12-31", "9999-12-31 24:00", "2024-13-01"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=list(enumerate(stamps)))
        self.compare("SELECT id,strftime('%G',s),strftime('%g',s),strftime('%V',s),strftime('%G-W%V-%u',s) "
                     "FROM t ORDER BY id",
                     "SELECT strftime('%G-W%V',s),count(*) FROM t GROUP BY strftime('%G-W%V',s) ORDER BY 1",
                     "SELECT id FROM t WHERE strftime('%G',s)='2020' ORDER BY strftime('%V',s),id")
        self.cli("SELECT strftime('%G',s),count(*) FROM t GROUP BY strftime('%Y',s)", error=True)
        self.cli("SELECT strftime('%V',s,'utc') FROM t WHERE id<0", error=True)

    def test_strftime_gregorian_cycle(self):
        # One full cycle includes century exceptions and every January 1 weekday.
        from datetime import date, timedelta
        start = date(1800, 1, 1)
        days = (date(2200, 1, 1) - start).days
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)",
                    rows=[(i, (start + timedelta(days=i)).isoformat()) for i in range(days)])
        fields = "strftime('%j',s),strftime('%Y-%j',s),strftime('%W',s)"
        if sqlite3.sqlite_version_info >= (3, 46):
            fields += ",strftime('%U',s),strftime('%G-W%V-%u',s),strftime('%g',s)"
        for lo in range(0, days, 10000):
            self.compare(f"SELECT id,{fields} FROM t WHERE id>={lo} AND id<{lo+10000} ORDER BY id")

    def test_date_errors(self):
        for args in ("", "'now'", "'2024-01-01 12:00:00.1234'", "'subsecond'", "'2024-01-01','1.5 days'",
                     "'2024-01-01','1 month'", "'2024-01-01','1 day','2 days'", "'2024-01-01','--1 day'"):
            self.cli(f"SELECT date({args})", error=True)

    def test_time_errors(self):
        for arg in ("", "'now'", "'NoW'", "'subsec'", "'subsecond'", "'23:59:59.9995+02:00'",
                    "'12:00', '+0.5 hours'", "1,'automatic'", "X'31323A3030'", "0.000011568287037"):
            self.cli(f"SELECT time({arg})", error=True)
        for value in ["now", "subsec", "12:00:00.1234", b"12:00"]:
            self.create("CREATE TABLE t(s)", rows=[(value,)])
            self.cli("SELECT time(s) FROM t", error=True)
            self.cli("SELECT count(*) FROM t WHERE time(s)", error=True)

    def test_integer_format(self):
        # Both spellings in Turso agg-functions.sqltest truncate a REAL.
        self.compare("SELECT printf('%d',3.9),format('%d',3.9),format('%+05i',-3.9)",
                     "SELECT typeof(printf('%x',NULL)),format('雪 %% [%06d]%%', 1+22)",
                     "SELECT format('%d',x'202d31322eff'),printf('%d','1e6'),printf('%d',1e6)",
                     "SELECT format('%d',-9223372036854775808),format('%u',9223372036854775807)",
                     "SELECT format('%4096d',1),printf('%d',9223372036854775808.0)",
                     "SELECT json_array(format('%03d',1),printf('%02X',-2))",
                     "SELECT format('Track %04d',id) AS label,printf('% x',b) FROM t ORDER BY id",
                     "SELECT printf('%03d',count(*)),format('%+5i',avg(r)) FROM t",
                     "SELECT format('n=%+03d',max(n)) AS label FROM t GROUP BY s ORDER BY label",
                     "SELECT format('%d',sum(id)) FROM t WHERE id<0",
                     "SELECT printf('[%d]',min(id) FILTER (WHERE n>=0)) FROM t",
                     "SELECT label FROM (SELECT format('%02d',id) AS label FROM t) ORDER BY label")
        values = [None, 0, -1, 1, 15, -42, 9.9, -3.5, 2**63-1, -(2**63), 1e30, -1e30,
                  '  +00123ms', ' -88.7', '12e2', 'a', '0x2a', '9223372036854775809',
                  '-9223372036854775810', '3\0tail', b"\xff32", b"\v-10\xff", b" 34.0", b'']
        self.create("CREATE TABLE t(v)", rows=[(value,) for value in values])
        for name in ("format", "printf"):
            for code in "diuoxX":
                terms = [f"{name}('x%% {spec}{code}%%',v)" for spec in
                         ("%", "%1", "%5", "%05", "%-5", "%+6", "% 6", "%-05", "%+023", "% 023",
                          "%+ 04", "% +04")]
                self.compare("SELECT " + ",".join(terms) + " FROM t ORDER BY rowid")

    def test_integer_format_flags(self):
        # The last of '+' and space wins, but zero padding takes priority
        # over left alignment in either order. Check all flag strings up to
        # length four, including duplicates, on 40 values (81,840 cells).
        rng = random.Random(81641)
        values = [0, None, 1, -21, -(2**63), 2**63-1, b"\v-322.5\xff", "+3.1e2", 5.022, -1.2e28]
        values.extend(rng.choice(("-", "+", "")) + str(rng.randrange(2**66)) for _ in range(30))
        self.create("CREATE TABLE t(v)", rows=[(v,) for v in values])
        for code in "diuoxX":
            specs = ["%" + "".join(flags) + str(rng.randint(1, 25)) + code
                     for n in range(5) for flags in itertools.product("+0 -", repeat=n)]
            for i in range(0, len(specs), 16):
                terms = [f"format('{s}',v)" for s in specs[i:i+16]]
                self.compare("SELECT " + ",".join(terms) + " FROM t ORDER BY rowid")

    def test_invalid_integer_format(self):
        for spec in ("", "%%", "%", "%f", "%s", "%n", "%*d", "%d %d", "%.3d", "%#x", "%4097i",
                     "%999999999999999999999d", "x"*4095+"%u", "%d%"):
            for tail in ("1)", "id) FROM t LIMIT 0"):
                with self.subTest(spec=spec[:32], tail=tail):
                    self.cli(f"SELECT printf('{spec}',{tail}", error=True)
        for sql in ("SELECT printf('%d')", "SELECT format('%d',1,2)",
                    "SELECT printf(s,n) FROM t", "SELECT format('%i',missing) FROM t",
                    "SELECT printf('%d',*) FROM t", "SELECT format('%d',id,n) FROM t",
                    "SELECT format('%d',id) FROM t GROUP BY n"):
            self.cli(sql, error=True)

    def test_format_limits_and_names(self):
        self.create("CREATE TABLE t(printf INTEGER, format INTEGER)", rows=[(i, -i) for i in range(4097)])
        self.compare("SELECT printf,format,printf('%04d',format),format('%i',printf) FROM t LIMIT 2",
                     "SELECT printf('%04d',printf) AS n FROM t WHERE printf<4",
                     "SELECT printf('%d',count(*)) FROM t WHERE format>10")
        # 4,097 groups at 4 KiB per label exceed the 16 MiB shared result limit.
        self.assertIn("payload limit", self.cli("SELECT printf('%4096d',count(*)) "
                                                "FROM t GROUP BY printf", error=True))

    def test_byte_comparison(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(s TEXT,raw,id INTEGER PRIMARY KEY,folded TEXT COLLATE NOCASE)" + layout,
                        512, [(v, v, i, v) for i, v in enumerate([
                            None, "", "a", "A", "a\0b", "雪", "雪", "it's", "雪"*900, b"a", 7])])
            for op in ("=", "==", "<>", "!="):
                for literal in ("'a'", "'雪'", "'7'", "'it''s'", "NULL"):
                    expr = f"s {op} {literal}"
                    self.compare(f"SELECT id,{expr} AS flag,raw {op} {literal} FROM t ORDER BY id",
                                 f"SELECT {expr},count(*) FROM t GROUP BY {expr} ORDER BY 1",
                                 f"SELECT {expr} AS flag,count(*) FROM t GROUP BY flag ORDER BY flag",
                                 f"SELECT count(*) FROM t GROUP BY {expr} ORDER BY {expr}",
                                 f"SELECT {expr} AS flag,length(s),count(*) FROM t GROUP BY 1,2 ORDER BY 1,2")
            self.compare("SELECT s='a' AS a,s='A' AS b,count(*) FROM t GROUP BY a,b ORDER BY a,b",
                         "SELECT (s='a'),count(*) FROM t GROUP BY 1 ORDER BY 1",
                         "SELECT s='a',s='a',count(*) FROM t GROUP BY t.s='a' ORDER BY 1",
                         "SELECT flag,n FROM (SELECT s='雪' AS flag,count(*) AS n FROM t GROUP BY s='雪') ORDER BY n,flag",
                         "WITH q AS (SELECT s='雪' AS flag,count(*) AS n FROM t GROUP BY 1) SELECT * FROM q ORDER BY flag",
                         "SELECT id FROM (SELECT id,raw='a' AS flag FROM t) WHERE flag=1 ORDER BY id",
                         "SELECT id FROM (SELECT id,s='a' AS flag FROM t) WHERE flag IS NULL ORDER BY id")
            join = "FROM t x LEFT JOIN t y ON x.id=y.id AND y.id>3"
            for sql in (f"SELECT x.s='a',y.s='雪' {join} ORDER BY x.id",
                        f"SELECT y.s='雪',count(*) {join} GROUP BY y.s='雪' ORDER BY 1"):
                if layout:
                    self.cli(sql, error=True)
                else:
                    self.compare(sql)
            self.assertEqual(self.cli("SELECT id FROM (SELECT id,s=? AS flag FROM t) WHERE flag=1", "text:雪"),
                             "[5]\n[6]\n")
            self.compare("SELECT id,s=s,s IS s,raw IS NOT raw FROM t ORDER BY id")
            for expr in ("folded='A'", "id='7'", "s=7", "folded > 'a'", "s=raw", "s='a'=1", "upper(s)='A'"):
                self.cli("SELECT " + expr + " FROM t", error=True)
            for clause in ("s", "s='b'", "s!='a'", "raw='a'"):
                self.cli("SELECT s='a',count(*) FROM t GROUP BY " + clause, error=True)
            self.cli("SELECT count(*) FROM t GROUP BY folded='a'", error=True)
        self.create("CREATE TABLE t(s TEXT,id INTEGER PRIMARY KEY); CREATE INDEX i ON t(s);",
                    rows=[("a",1), ("b",2), (None,3)])
        self.compare("SELECT s='a' AS flag FROM t INDEXED BY i WHERE s='a'",
                     "SELECT x.s='a' FROM t x WHERE x.s IN ('a','b') ORDER BY id")
        self.cli("SELECT s='a' FROM t INDEXED BY i WHERE s='a' GROUP BY 1", error=True)

    def test_text_range_flags(self):
        # Move the interval from Turso's price-and-name filter into
        # SELECT on the names. Keep missing and out-of-range separate.
        values = [None, "", "00", "A", "a", "a ", "a\0b", "a\0c", "É", "é", "雪🪐", "it's",
                  "sneakers", "sweatshirt", "甲"*800]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(s VARCHAR(80),id INTEGER PRIMARY KEY)" + layout, 512,
                        [(v, i) for i, v in enumerate(values*2)])
            for op in ("<'a'", "<='É'", ">'a'", ">='雪'", "<NULL", "BETWEEN 'A' AND 'a'",
                       "BETWEEN 'a' AND 'a'", "BETWEEN 'é' AND ''", "NOT BETWEEN '' AND 'a'",
                       "NOT BETWEEN NULL AND 'a'", "BETWEEN 'A' AND NULL", "BETWEEN NULL AND NULL",
                       "BETWEEN 'it''s' AND '雪🪐'", "BETWEEN 'sneakers' AND 'sweatshirt'"):
                expr = "s " + op
                self.compare(f"SELECT id,({expr}) AS f FROM t ORDER BY f,id",
                             f"SELECT {expr} AS f,count(*) FROM t GROUP BY {expr} ORDER BY f",
                             f"SELECT id FROM t ORDER BY {expr} DESC,id LIMIT 4 OFFSET 2",
                             f"SELECT DISTINCT {expr} FROM t ORDER BY 1",
                             f"SELECT sum({expr}),count({expr}),sum(DISTINCT {expr}) FROM t",
                             f"SELECT q.id,q.s {op} AS f FROM (SELECT s,id FROM t) q ORDER BY id",
                             f"SELECT {expr} AS f,count(*) FROM (SELECT s FROM t) q GROUP BY f ORDER BY 1")
            self.compare("SELECT s BETWEEN 'A' AND 'a' AS f,s BETWEEN 'A' AND 'é' AS g,count(*) "
                         "FROM t GROUP BY g,f ORDER BY f,g",
                         "SELECT s<'a',s>='a',count(*) FROM t GROUP BY 1,2 ORDER BY 1,2")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT); CREATE INDEX ix ON t(s);",
                    rows=list(enumerate(values)))
        self.compare("SELECT a.id,b.s>='A',b.s BETWEEN 'A' AND 'é' FROM t a LEFT JOIN t b "
                     "ON a.id=b.id AND b.id>=4 ORDER BY a.id",
                     "SELECT s>'A',s BETWEEN '' AND 'a' FROM t INDEXED BY ix WHERE s='a'",
                     "SELECT count(*) FROM (SELECT s BETWEEN 'A' AND 'é' AS f FROM t) q WHERE f=1")

    def test_text_range_flag_errors(self):
        self.create("CREATE TABLE t(s TEXT,i INTEGER,b BLOB,n TEXT COLLATE NOCASE,r TEXT COLLATE RTRIM)")
        for expr in ("s<1", "s>=x'41'", "s BETWEEN 'A' AND 2", "s NOT BETWEEN 1.5 AND NULL",
                     "s BETWEEN 'A' AND s", "i BETWEEN '1' AND NULL", "b>'A'", "n>='A'",
                     "r BETWEEN 'A' AND 'Z'", "s BETWEEN 'A' OR 'Z'", "s NOT BETWEEN NULL AND x'42'"):
            for source in ("t", "(SELECT s,i,b,n,r FROM t) q"):
                self.cli(f"SELECT {expr} FROM {source} LIMIT 0", error=True)
            self.cli(f"SELECT s FROM t ORDER BY {expr} LIMIT 0", error=True)
        self.create("CREATE TABLE t(s TEXT)", rows=[(b"A",)])
        for expr in ("s>='A'", "s BETWEEN '' AND 'Z'", "s NOT BETWEEN NULL AND 'A'"):
            for sql in (f"SELECT {expr} FROM t", f"SELECT count(*) FROM t GROUP BY {expr}",
                        f"SELECT sum({expr}) FROM t", f"SELECT {expr} FROM (SELECT s FROM t) q"):
                self.assertIn("stored text", self.cli(sql, error=True))

    def test_storage_filters(self):
        for source in ("t", "(SELECT id,n,r,b,s FROM t ORDER BY id LIMIT 5) q"):
            for column in ("id", "s", "n", "r", "b"):
                for test in ("='real'", " IS 'null'", " IS NULL", "!='text'", " IN ('blob','integer',NULL)",
                             " BETWEEN 'blob' AND 'real'", " LIKE 't%'", " GLOB 'n*'", "", " IS FALSE"):
                    expr = f"typeof({column}){test}"
                    self.compare(f"SELECT id FROM {source} WHERE {expr} ORDER BY id",
                                 f"SELECT count(*) FROM {source} WHERE NOT ({expr} OR id=1)")
        self.compare("SELECT id FROM t WHERE typeof(rowid)='integer' ORDER BY id",
                     "SELECT x.id FROM t x LEFT JOIN t y ON x.id=y.id AND typeof(y.r)='real' "
                     "WHERE typeof(y.id)='null' ORDER BY x.id",
                     "WITH q AS (SELECT x.id,y.r FROM t x LEFT JOIN t y ON x.id=y.id AND y.id>2) "
                     "SELECT id,r FROM q WHERE typeof(q.r)='null' OR typeof(r)='real' ORDER BY id")
        for arg in ("rowid", "bad.s", "s,n", "NULL", "1", "s+1", "*"):
            self.cli(f"SELECT s FROM (SELECT s,n FROM t) q WHERE typeof({arg})='text'", error=True)
        self.create("CREATE TABLE t(typeof TEXT COLLATE NOCASE,n REAL,k TEXT PRIMARY KEY) WITHOUT ROWID",
                    rows=[("a",2,"x"), ("b",None,"y"), ("c",1.25,"z")])
        self.compare("SELECT typeof FROM t WHERE typeof(n)='real' ORDER BY k",
                     "SELECT k FROM t WHERE typeof(typeof)='TEXT' ORDER BY k",
                     "SELECT k FROM (SELECT typeof,k FROM t) q WHERE typeof IS NOT NULL ORDER BY k")

    def test_derived_lengths(self):
        page = "SELECT id,s,n,r,b FROM t ORDER BY id LIMIT 5"
        for fn in ("length", "octet_length"):
            for col in ("id", "q.n", "s", "q.b"):
                for test in ("", " IS NULL", " IN (0,1,NULL)", " BETWEEN 2 AND 20", ">1"):
                    expr = f"{fn}({col}){test}"
                    self.compare(f"SELECT id FROM ({page}) q WHERE {expr} ORDER BY id",
                                 f"WITH q AS ({page}) SELECT count(*) FROM q WHERE NOT ({expr} OR id=2)")
            for bad in ("r", "bad.s", "rowid", "s,b", "1", "NULL", "*"):
                self.cli(f"SELECT id FROM ({page}) q WHERE {fn}({bad})=1", error=True)
        self.compare("SELECT octet_length(lag(s) OVER (ORDER BY id)) AS previous FROM t ORDER BY id",
                     "SELECT octet_length(group_concat(s)) AS bytes FROM t",
                     "SELECT id FROM t ORDER BY length(s),octet_length(s),id")
        self.compare("SELECT length(s),octet_length(s),count(*) FROM t GROUP BY 1,2 ORDER BY 1,2",
                     "SELECT octet_length(s),octet_length(b),octet_length(n) FROM t ORDER BY id",
                     "SELECT id FROM t WHERE octet_length(b)>1 ORDER BY octet_length(s),id",
                     "SELECT id FROM t WHERE octet_length(rowid)=1 ORDER BY id",
                     "SELECT octet_length(s),count(*) FROM t GROUP BY octet_length(s) ORDER BY 1")
        self.create("CREATE TABLE t(length TEXT,octet_length TEXT,v);"
                    "INSERT INTO t VALUES('雪','a',1.5);")
        self.compare("SELECT length,octet_length FROM (SELECT length,octet_length FROM t) q "
                     "WHERE length(length)=1 AND octet_length(length)=3")
        self.cli("SELECT v FROM (SELECT v FROM t) q WHERE octet_length(v)", error=True)

    def test_length_filter(self):
        for col in ("id", "s", "t.n", "b", "rowid"):
            for test in ("", " IS NULL", " NOT IN (1,NULL)", " BETWEEN 1 AND 10", ">=2", "=0", "<>1"):
                condition = f"length({col}){test}"
                self.compare(f"SELECT id FROM t WHERE {condition} ORDER BY id",
                             f"SELECT count(*) FROM t WHERE NOT ({condition}) OR id=4")
        self.compare("SELECT count(*) FROM t WHERE length(s) AND id>2",
                     "SELECT count(*) FROM t WHERE NOT length(s)",
                     "SELECT count(*) FROM t WHERE id IN (SELECT id FROM t z WHERE length(z.s)>1)",
                     "SELECT x.id,y.id FROM t x LEFT JOIN t y ON x.id=y.id AND length(y.s)>1 ORDER BY x.id",
                     "SELECT count(*) FROM t WHERE length(s) IN (0,1,2,3)")
        self.assertEqual(self.cli("SELECT id FROM t WHERE length(b)=?", "700"), "[4]\n")
        for sql in ("SELECT count(*) FROM t WHERE length(r)=3", "SELECT id FROM t WHERE length(*)",
                    "SELECT count(*) FROM t WHERE length(b) LIKE '7%'", "SELECT id FROM t WHERE length()",
                    "SELECT count(*) FROM t INDEXED BY words WHERE length(s)>2"):
            self.cli(sql, error=True)

    def test_length_group(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(s TEXT, payload BLOB, n INTEGER, id INTEGER PRIMARY KEY)" + layout, 512,
                        [(s, b, n, i) for i,(s,b,n) in enumerate([
                            (None,None,None), ("",b"",1), ("雪",b"123",22), ("a\0b",b"\0",22),
                            ("a",bytes(750),10), ("雪🪐",bytes(750),-10), ("b",b"xyz",441),
                            ("雪"*950,b"a",5), ("ab",b"xy",6)])])
            self.compare("SELECT length(s),count(*) FROM t GROUP BY length(s) ORDER BY 1",
                         "SELECT count(*),length(s) AS k FROM t GROUP BY k ORDER BY k DESC",
                         "SELECT length(s) AS k,sum(id),count(s) FROM t GROUP BY 1 ORDER BY k",
                         "SELECT length(payload),count(DISTINCT id) FROM t GROUP BY length(payload) ORDER BY 1",
                         "SELECT length(s),length(n),count(*) FROM t GROUP BY length(s),length(n) ORDER BY 1,2",
                         "SELECT length(id),sum(id) FROM t WHERE length(payload) GROUP BY length(id)",
                         "SELECT length(s),count(*) FROM t GROUP BY length(s) HAVING count(*)>1 ORDER BY 1",
                         "SELECT count(*) FROM t GROUP BY length(s) ORDER BY count(*)",
                         "SELECT length(s),count(s) FROM t WHERE length(n)>99 GROUP BY length(s)",
                         "SELECT id FROM t WHERE length(payload)>3 ORDER BY id",
                         "SELECT DISTINCT length(s) FROM t GROUP BY length(s) ORDER BY 1")
            self.compare("SELECT s FROM t GROUP BY length(s)")
            for query in ("SELECT length(s) FROM t GROUP BY s",
                          "SELECT length(s) FROM t GROUP BY length(payload)", "SELECT count(*) FROM t GROUP BY length(*)"):
                self.cli(query, error=True)
        self.create("CREATE TABLE t(length INTEGER, id INTEGER PRIMARY KEY)", rows=[(1, 11), (0, 3)])
        self.compare("SELECT id FROM t WHERE length=1", "SELECT length(length),count(*) FROM t GROUP BY length(length)")
        self.create("CREATE TABLE t(s TEXT,id INTEGER PRIMARY KEY); INSERT INTO t VALUES('a',1),('b',2),('abc',3)")
        self.compare("SELECT length(s),count(*) FROM t GROUP BY length(s) ORDER BY length(s)",
                     "SELECT count(*) FROM t GROUP BY length(s) ORDER BY length(s)",
                     "SELECT length(rowid),count(*) FROM t GROUP BY length(rowid)",
                     "SELECT length(x.s),count(y.s) FROM t x JOIN t y ON x.id=y.id "
                     "GROUP BY length(x.s) ORDER BY 1",
                     "SELECT count(*) FROM (SELECT length(s) AS size FROM t GROUP BY length(s)) WHERE size>1")

    def test_columns(self):
        self.compare("SELECT upper(s), lower(s),length(s),typeof(s),s FROM t ORDER BY id",
                     "SELECT length(b),typeof(b),length(n),typeof(n),upper(n),lower(id),typeof(r) FROM t ORDER BY n,id",
                     "SELECT typeof(rowid),length(rowid),upper(t.s) AS label FROM t WHERE id=3",
                     "SELECT upper(s),lower(s) FROM t INDEXED BY words WHERE s='a' ORDER BY id",
                     "SELECT upper(s),length(s) FROM t INDEXED BY words WHERE s='' ORDER BY id",
                     "SELECT upper(a.s),lower(b.s) FROM t a LEFT JOIN t b ON a.id=b.n ORDER BY a.id",
                     "WITH w AS (SELECT s AS x FROM t ORDER BY id LIMIT 4) SELECT lower(x), upper(w.x), x FROM w",
                     "SELECT length(x.s), upper(x.s) FROM (SELECT s FROM t ORDER BY id DESC LIMIT 3) x",
                     "SELECT typeof(n),length(n) FROM (SELECT count(*) AS n FROM t WHERE id>900)")
        self.create("CREATE TABLE t(upper TEXT,length INTEGER); INSERT INTO t VALUES('a',2);")
        self.compare("SELECT upper, length, upper(upper), length(length) FROM t")

    def test_concat(self):
        if sqlite3.sqlite_version_info < (3, 44):
            self.skipTest("SQLite concat needs 3.44")
        self.compare("SELECT concat(s),concat('a',s,'b'),concat(n,'!'),concat(NULL,s,NULL) FROM t ORDER BY id",
                     "SELECT upper(x.v),concat('☽ ',v,'?') FROM "
                     "(SELECT concat(t.s,'!!!') AS v FROM t ORDER BY id LIMIT 4) x",
                     "WITH x AS (SELECT concat('O''Brien ',s) AS v FROM t WHERE id=1) SELECT x.* FROM x")

    def test_table_fallbacks(self):
        for col in ("n", "s", "b", "r", "rowid"):
            for default in ("NULL", "0", "0.5", "-9223372036854775808", "'no credit'", "x'ff00'", "''"):
                self.compare(f"SELECT id,coalesce(NULL,{col},NULL,{default}),ifnull({default},t.{col}) "
                             "FROM t ORDER BY id",
                             f"SELECT coalesce({default},NULL,{col}), ifnull({col},{default}) FROM t ORDER BY id")
        self.compare("SELECT coalesce(NULL,1),ifnull('x','y') FROM t ORDER BY id LIMIT 1",
                     "SELECT coalesce(NULL,NULL),coalesce(NULL,n) FROM t WHERE id>100",
                     "SELECT coalesce(NULL," + "NULL,"*62 + "id) FROM t ORDER BY id",
                     "SELECT coalesce(s,'lost'),ifnull(NULL,1) FROM t INDEXED BY words WHERE s='' ORDER BY id",
                     "SELECT x.id,coalesce(y.id,-1),ifnull(y.s,'?') FROM t x LEFT JOIN t y "
                     "ON x.id=y.id AND y.id>2 ORDER BY x.id",
                     "SELECT x FROM (SELECT coalesce(NULL,s,'empty') AS x FROM t ORDER BY id LIMIT 2)",
                     "SELECT ifnull(t.r,0),ifnull(s,'?') AS s FROM t ORDER BY t.s,id")
        self.create("CREATE TABLE t(v TEXT,k INTEGER PRIMARY KEY) WITHOUT ROWID", rows=[(None,1),("two",2)])
        self.compare("SELECT coalesce(v,'one'),ifnull(NULL,1),coalesce(k,NULL) FROM t ORDER BY k")
        self.create("CREATE TABLE t(coalesce,ifnull)", rows=[(1,2)])
        self.compare("SELECT coalesce,ifnull,coalesce(NULL,ifnull),ifnull(coalesce,1) FROM t")

    def test_fallback_errors(self):
        for expr in ("coalesce()", "coalesce(s)", "ifnull(s)", "ifnull(n,1,2)", "coalesce(1,missing)",
                     "coalesce(x.s,1)", "coalesce(id,s)", "ifnull(1,*)", "coalesce(1,?,'two')",
                     "coalesce(" + "NULL,"*64 + "1)", "coalesce(s,length(n))", "ifnull(1,1+2)"):
            self.cli("SELECT " + expr + " FROM t", error=True)
        for sql in ("SELECT DISTINCT ifnull(n,0) FROM t", "SELECT ifnull(n,1) FROM t GROUP BY n",
                    "SELECT ifnull(n,1) AS k FROM t ORDER BY k", "SELECT coalesce(s,0) FROM t ORDER BY 1"):
            self.cli(sql, error=True)

    def test_pattern_functions(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(s TEXT, id INTEGER PRIMARY KEY, glob TEXT)" + layout, 512,
                        [(v, i, "a") for i, v in enumerate([None,"","A","aa","a\0b","é","雪","🐍","a"*7000])])
            for fn, patterns in (("glob", ("'*'", "'a*'", "'[A-a]*'", "'?'", "'[^a]*'", "'['", "NULL")),
                                 ("like", ("'%'", "'a%'", "'_'", "'é'", "'雪%'", "NULL"))):
                for pattern in patterns:
                    call = f"{fn}({pattern}, t.s)"
                    infix = f"s {fn} {pattern}"
                    self.compare(f"SELECT id,{call},{infix},s NOT {fn} {pattern} FROM t ORDER BY id",
                                 f"SELECT id FROM t WHERE {call} ORDER BY id",
                                 f"SELECT count(*) FROM t WHERE NOT {call}=0 OR {call} IS NULL",
                                 f"SELECT count(*) FROM t WHERE {call} IN (1,NULL) AND id>0",
                                 f"SELECT {call} AS hit,count(*) FROM t GROUP BY hit ORDER BY hit",
                                 f"SELECT {call},count(*) FROM t GROUP BY {infix} ORDER BY 1",
                                 f"SELECT {infix},count(*) FROM t GROUP BY {call} ORDER BY 1")
            self.compare("SELECT glob('a',glob),glob FROM t WHERE glob='a' ORDER BY id",
                         "SELECT count(*) FROM t WHERE CASE WHEN glob('A*',s) THEN 1 ELSE 0 END",
                         "SELECT glob('*',s),like('*',s),count(*) FROM t GROUP BY 1,2 ORDER BY 1,2",
                         "SELECT count(*) FROM t WHERE glob('x','x')",
                         "SELECT count(*) FROM t WHERE NOT glob(NULL,s)",
                         "SELECT id FROM t WHERE glob('a*',s) NOT NULL ORDER BY id")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT); CREATE INDEX words ON t(s)",
                    rows=[(1,"ok"), (2,""), (3,None)])
        self.compare("SELECT glob('o*',s) FROM t INDEXED BY words WHERE s='ok' ORDER BY id",
                     "SELECT x.id,y.id,glob('o*',y.s) FROM t x LEFT JOIN t y ON x.id=y.id AND glob('o*',y.s) "
                     "ORDER BY x.id")
        self.assertEqual(self.cli("SELECT glob(?,s) FROM t WHERE like(?,s)=? ORDER BY id",
                                  "text:o*", "text:O%", "1"), "[1]\n")

    def test_sort_calculated_keys(self):
        # Turso orderby.sqltest repeats the projected name. Also repeat
        # functions with different operands, which must stay independent.
        self.compare("SELECT glob('a',s) FROM t ORDER BY 1",
                     "SELECT id,s,s,length(s) AS n FROM t ORDER BY length(s) DESC NULLS FIRST,id",
                     "SELECT id,length(s),length(s),length(b) FROM t ORDER BY 2 DESC,4,id",
                     "SELECT DISTINCT length(s) AS n FROM t ORDER BY length(s) DESC NULLS FIRST",
                     "SELECT rowid,length(rowid) AS digits,rowid IS NULL FROM t ORDER BY digits,id DESC",
                     "SELECT id FROM t ORDER BY length(b) DESC,id LIMIT 2 OFFSET 1",
                     "SELECT id,s LIKE 'a%' AS hit FROM t ORDER BY hit DESC NULLS LAST,id",
                     "SELECT id,s='A',s='a' FROM t ORDER BY s='a',s='A',id",
                     "SELECT DISTINCT s LIKE 'A%',s IS NULL FROM t ORDER BY 1,2",
                     "SELECT id,upper(s),n+1 FROM t ORDER BY substr(s,1,2),id",
                     "SELECT id,n,r FROM t WHERE id>1 ORDER BY n ISNULL,r,id",
                     "SELECT id FROM t INDEXED BY words WHERE s='' ORDER BY length(s),id",
                     "SELECT id FROM t WHERE s='' AND n=0 ORDER BY b IS NULL,id",
                     "SELECT * FROM (SELECT id,length(b) AS n FROM t ORDER BY n DESC,id LIMIT 3) ORDER BY id")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", rows=[
            (1, '{"k":1}'), (2, '{"k":null}'), (3, '{"k":"1"}'), (4, '{}'), (5, '{"k":1.5}')])
        self.compare("SELECT id,json_extract(s,'$.k') AS k FROM t ORDER BY k NULLS LAST,id",
                     "SELECT id FROM t ORDER BY json_extract(s,'$.k') DESC,id",
                     "SELECT DISTINCT json_extract(s,'$.k') AS k FROM t ORDER BY 1")

    def test_null_sort_prefix(self):
        # Turso orderby.sqltest lines 219–239 mix predicates, directions
        # and pagination. Cross the boundary between both flag values.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, s TEXT, r REAL);
                       CREATE INDEX bucket ON t(k);""", 512, [
            (i, i % 3, None if i in (-9, 2, 8, 20, 31) else str(i), i / 2)
            for i in range(-16, 42)])
        for test, first, tie, source in itertools.product(
                ("IS NULL", "NOTNULL"), ("ASC", "DESC"), ("ASC", "DESC"),
                ("t", "t WHERE id BETWEEN -10 AND 12",
                 "t INDEXED BY bucket WHERE k=2", "t WHERE k=2 AND r>0",
                 "t WHERE rowid IN (2,7,7,42,8,-7,-10)")):
            query = (f"SELECT id,s,r,s {test} AS priority FROM {source} "
                     f"ORDER BY priority {first} NULLS LAST,rowid {tie}")
            self.compare(*(f"{query} LIMIT {n} OFFSET {i}" for n, i in [
                (0, 0), (1, 0), (3, 1), (3, 4), (5, 5), (2, 14), (5, 58)]))
        self.compare("SELECT id FROM t ORDER BY s IS NULL DESC,id DESC LIMIT 2,3",
                     "SELECT id FROM t WHERE s IS NOT NULL ORDER BY s IS NULL DESC,id LIMIT 3",
                     "SELECT id FROM t WHERE s IS NULL ORDER BY s IS NOT NULL DESC,id DESC LIMIT 4",
                     "SELECT id FROM t ORDER BY s ISNULL DESC,s,id LIMIT 3",
                     "SELECT id FROM t ORDER BY s IS NULL DESC,r DESC LIMIT 2",
                     "SELECT id FROM t ORDER BY s ISNULL DESC,id LIMIT 9223372036854775807 "
                     "OFFSET 9223372036854775807",
                     "SELECT id FROM (SELECT id FROM t ORDER BY s ISNULL DESC,id DESC LIMIT 6) ORDER BY id")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", 512,
                    [(i, None if i == 65537 else "x") for i in range(1, 65538)])
        # The only preferred row is last. Retaining every fallback would
        # exceed the ordinary sort limit before reaching it.
        self.compare("SELECT id FROM t ORDER BY s IS NULL DESC,id LIMIT 3",
                     "SELECT id FROM t ORDER BY s IS NULL DESC,id LIMIT 3 OFFSET 1",
                     "SELECT id FROM t ORDER BY s IS NULL DESC,id DESC LIMIT 1")
        self.compare("SELECT id FROM t ORDER BY s IS NULL DESC,s,id LIMIT 3",
                     "SELECT id FROM t ORDER BY s IS NULL DESC,id LIMIT 1 OFFSET 32768")
        for order in ("s IS NULL DESC,s,id", "s IS NULL DESC,id LIMIT 1 OFFSET 65536"):
            self.assertIn("sort row or field limit", self.cli("SELECT id FROM t ORDER BY "+order, error=True))

    def test_top_k_ties(self):
        # Turso orderby.sqltest lines 186–239. Force even and odd heap
        # widths. Ties without an explicit id retain forward table order.
        rng = random.Random(984)
        values = [None, -(2**63), -2.5, -1, 0.0, 1, 1.0, 2**53+1, float(2**53),
                  2**63-1, float(2**63), b"", b"a", b"a\0", "Z", "a", "a\0", "雪", ""]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,r REAL,label TEXT)", 512, [
            (i, rng.choice(values), rng.choice([None, -1, 1.5, 3]), rng.choice([None, "", "A", "雪", "xyz"]))
            for i in range(-79, 78)])
        for order in ("k", "k DESC NULLS FIRST", "k NULLS LAST,r DESC", "r DESC,k,id DESC",
                      "r DESC NULLS FIRST,id", "length(label) DESC,k", "label IS NULL DESC,k,r",
                      "label LIKE 'a%' NULLS LAST,r DESC,id", "label,k,r,id DESC"):
            for size in (1, 2, 3, 4, 7, 8, 9, 16, 63, 64, 128, 156, 157, 158):
                skip = size//3
                self.compare(f"SELECT id,k,r,label FROM t ORDER BY {order} LIMIT {size-skip} OFFSET {skip}")
        self.compare("SELECT label IS NULL AS n,k,id FROM t ORDER BY n,k LIMIT 3 OFFSET 2",
                     "SELECT id,k FROM t WHERE id>=-17 ORDER BY r,k DESC LIMIT 3 OFFSET 2",
                     "SELECT id FROM t ORDER BY label,r,k,r,k,r,k,k LIMIT 5",
                     "SELECT id FROM (SELECT id FROM t ORDER BY k,id LIMIT 7 OFFSET 4) ORDER BY id DESC")

    def test_sort_key_errors(self):
        for sql in ("SELECT DISTINCT s IS NULL FROM t ORDER BY s",
                    "SELECT DISTINCT s IS NULL FROM t ORDER BY s IS NOT NULL",
                    "SELECT id FROM t ORDER BY length(r)", "SELECT id FROM t ORDER BY x.s IS NULL",
                    "SELECT id FROM t ORDER BY s IS NOT 1", "SELECT id FROM t ORDER BY absent ISNULL",
                    "SELECT id FROM t INDEXED BY words ORDER BY s IS NULL",
                    "SELECT row_number() OVER (),s IS NULL AS n FROM t ORDER BY n",
                    "SELECT id FROM t ORDER BY s ISNULL, row_number() OVER ()"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)
        # Eight unique operations fit. A repeat shares an existing slot.
        keys = ",".join(f"substr(s,{i},1)" for i in range(1, 9))
        self.compare("SELECT DISTINCT " + keys + ",substr(s,1,1) FROM t ORDER BY 1,2")
        self.cli("SELECT DISTINCT " + keys + ",substr(s,9,1) FROM t", error=True)

    def test_pattern_refusals(self):
        for sql in ("SELECT glob('a',id) FROM t", "SELECT glob('a',missing) FROM t",
                    "SELECT glob('a',x.s) FROM t", "SELECT glob(?,s) FROM t",
                    "SELECT glob(1,s) FROM t", "SELECT like('%',s,'!!') FROM t",
                    "SELECT id FROM t WHERE glob('a',s,1)", "SELECT id FROM t ORDER BY glob('a',s,1)",
                    "SELECT glob('a',s),count(*) FROM t GROUP BY like('a',s)",
                    "SELECT glob('a',s),count(*) FROM t GROUP BY glob('b',s)",
                    "SELECT s LIKE 'a_' ESCAPE 'a',count(*) FROM t GROUP BY like('a_',s,'!')",
                    "SELECT glob('a',b) FROM t WHERE id=2"):
            self.cli(sql, error=True)
        self.cli("SELECT glob(?,s) FROM t", "text:" + "é"*25001, error=True)
        self.cli("SELECT id FROM t WHERE like(?,s)", "text:" + "é"*25001, error=True)

    def test_reject(self):
        for sql in ("SELECT upper(*) FROM t", "SELECT length(s,s) FROM t", "SELECT concat() FROM t",
                    "SELECT concat(s,n) FROM t", "SELECT lower(missing.s) FROM t",
                    "SELECT upper(s) AS s FROM t ORDER BY s", "SELECT lower(s) FROM t ORDER BY 1",
                    "SELECT DISTINCT upper(s) FROM t", "SELECT lower(s) FROM t GROUP BY s",
                    "SELECT typeof(b)+1 FROM t", "SELECT lower(b) FROM t WHERE id=3",
                    "SELECT length(r) FROM t WHERE id=2", "SELECT upper(x.s) FROM (SELECT s FROM t) y"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_output_budget_is_shared(self):
        self.create("CREATE TABLE t(s TEXT)", rows=[("x" * 1048577,)])
        sql = "SELECT " + ",".join(["lower(s)"] * 16) + " FROM t"
        self.assertIn("payload limit", self.cli(sql, error=True))
