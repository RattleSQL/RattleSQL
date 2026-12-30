"""Compare grouped and scalar aggregates with the SQLite file that produced the rows."""
import itertools
import json
import random
from contextlib import closing
import sqlite3
import subprocess
import unittest

from support import BINARY, DatabaseCase


class GroupTests(DatabaseCase):
    def test_two_keys_distinct_tracks(self):
        self.create("""CREATE TABLE t(track COLLATE RTRIM,artist TEXT COLLATE NOCASE,region,v);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT CASE i%9 WHEN 0 THEN 'a' WHEN 1 THEN 'a ' WHEN 2 THEN X'61'
                  WHEN 3 THEN 1 WHEN 4 THEN 1.0 WHEN 5 THEN 9007199254740992.0 WHEN 6 THEN 9007199254740993 END,
                CASE i%4 WHEN 0 THEN 'Echo' WHEN 1 THEN 'ECHO' WHEN 2 THEN 'Solo' END,
                CASE i%5 WHEN 0 THEN 1 WHEN 1 THEN 1.0 WHEN 2 THEN '1' WHEN 3 THEN X'31' END,
                nullif(i%7,0) FROM s;
            INSERT INTO t VALUES(NULL,'Zero',1,NULL);""")
        self.compare(
            "SELECT region,artist,count(*),count(track),count(DISTINCT track),count(v),count(DISTINCT region) "
            "FROM t GROUP BY artist,region ORDER BY region,artist",
            "SELECT artist,region,count(track),count(DISTINCT track) FILTER (WHERE rowid>999960),"
            "count(DISTINCT track) FILTER (WHERE v IS NULL),count(v) FILTER (WHERE rowid<=7) "
            "FROM t GROUP BY region,artist ORDER BY count(DISTINCT track) FILTER (WHERE v=1),artist,region",
            "SELECT artist,region FROM t GROUP BY artist,region HAVING count(DISTINCT track)=0 ORDER BY artist,region",
        )

    def test_two_keys_distinct_budget(self):
        self.create("""CREATE TABLE t(a,b,k);
            WITH RECURSIVE s(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM s WHERE i<65535)
            INSERT INTO t SELECT i%2,(i/2)%2,printf('%d',i/4) FROM s;
            INSERT INTO t VALUES(0,0,'0'),(0,1,'new');""")
        self.compare("SELECT a,b,count(DISTINCT k),count(k) FROM t WHERE rowid<=65537 GROUP BY a,b ORDER BY a,b",
                     "SELECT a,b,count(DISTINCT k) FILTER (WHERE rowid>65536),count(k) "
                     "FROM t GROUP BY a,b ORDER BY a,b")
        self.assertIn("sort row or field limit", self.cli(
            "SELECT a,b,count(DISTINCT k) FROM t GROUP BY a,b LIMIT 1", error=True))
        self.assertIn("sort row or field limit", self.cli(
            "SELECT a,count(DISTINCT k),count(DISTINCT b) FROM t GROUP BY a", error=True))

    def test_group_distinct_sparse_filters(self):
        self.create("""CREATE TABLE t(a TEXT COLLATE NOCASE,k TEXT COLLATE RTRIM);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65537)
            INSERT INTO t SELECT 'Echo',printf('%d',i) FROM s;
            INSERT INTO t VALUES('Solo','none'),('Solo',NULL),('Echo','1'),('ECHO','1 '),
                ('Echo','2'),('Echo',NULL),('Echo','late');""")
        self.compare(
            "SELECT a,count(*),count(k),count(k) FILTER (WHERE rowid<=65537),"
            "count(DISTINCT k) FILTER (WHERE rowid>65539),"
            "count(DISTINCT k) FILTER (WHERE rowid=65542),"
            "count(DISTINCT k) FILTER (WHERE k IS NULL) FROM t GROUP BY a ORDER BY a",
            "SELECT a,count(k) FROM t GROUP BY a HAVING count(DISTINCT k) FILTER (WHERE rowid>65539)=0",
            "SELECT a,count(DISTINCT k) FILTER (WHERE rowid>1) FROM t WHERE rowid<=65537 GROUP BY a",
        )
        for expr in ("count(DISTINCT k) FILTER (WHERE rowid>0)",
                     "count(DISTINCT k) FILTER (WHERE rowid<2),count(DISTINCT k)"):
            self.assertIn("sort row or field limit", self.cli(
                f"SELECT a,{expr} FROM t WHERE rowid<=65537 GROUP BY a", error=True))

    def test_group_distinct_late_payload(self):
        self.create("""CREATE TABLE t(a INTEGER,k);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<17)
            INSERT INTO t SELECT i,0 FROM s;
            INSERT INTO t SELECT a,zeroblob(1048576) FROM t;""", 65536)
        sql = "SELECT a,count(k),count(DISTINCT k) FILTER (WHERE rowid>17) FROM t"
        self.compare(sql + " WHERE rowid<=33 GROUP BY a ORDER BY a",
                     "SELECT a,count(k),count(DISTINCT k) FILTER (WHERE rowid<18) FROM t GROUP BY a ORDER BY a")
        self.assertIn("sort payload limit", self.cli(sql + " GROUP BY a", error=True))

    def test_group_distinct_track(self):
        self.create("""CREATE TABLE t(artist TEXT COLLATE NOCASE,track COLLATE RTRIM,v INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT CASE i%4 WHEN 1 THEN 'Echo' WHEN 2 THEN 'ECHO' WHEN 3 THEN 'Solo' END,
                CASE WHEN i%4<>3 THEN CASE (i/4)%8 WHEN 0 THEN 1.0 WHEN 1 THEN 1 WHEN 2 THEN 'a'
                    WHEN 3 THEN 'a ' WHEN 4 THEN X'61' WHEN 5 THEN 9007199254740992.0
                    WHEN 6 THEN 9007199254740993 END END,nullif(i%5,0) FROM s;""")
        self.compare(
            "SELECT artist,count(*),count(track),count(DISTINCT track),count(v),count(DISTINCT artist) "
            "FROM t GROUP BY artist ORDER BY artist",
            "SELECT artist,count(DISTINCT track) FILTER (WHERE rowid>999980),"
            "count(DISTINCT track) FILTER (WHERE v IS NULL),count(track) FILTER (WHERE rowid<5) "
            "FROM t GROUP BY artist ORDER BY count(DISTINCT track),artist",
            "SELECT artist,count(*) FROM t GROUP BY artist HAVING count(DISTINCT track)=0 ORDER BY artist",
            "SELECT artist,count(DISTINCT track) FROM t GROUP BY artist COLLATE BINARY ORDER BY artist COLLATE BINARY",
        )

    def test_group_distinct_track_limits(self):
        self.create("""CREATE TABLE t(a INTEGER,k TEXT);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
            INSERT INTO t SELECT i%2,printf('%d',(i-1)/2) FROM s;
            INSERT INTO t VALUES(1,'0'),(2,'0');""")
        self.compare("SELECT a,count(DISTINCT k),count(k) FROM t WHERE rowid<=65537 GROUP BY a ORDER BY a")
        self.assertIn("sort row or field limit", self.cli(
            "SELECT a,count(DISTINCT k) FROM t GROUP BY a LIMIT 1", error=True))

    def test_scalar_distinct_stream(self):
        self.create("""CREATE TABLE t(a TEXT COLLATE NOCASE,b TEXT COLLATE RTRIM,k,v INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT CASE i%4 WHEN 1 THEN 'a' WHEN 2 THEN 'A' WHEN 3 THEN X'41' END,
                CASE i%3 WHEN 1 THEN 'x' WHEN 2 THEN 'x ' ELSE 'X' END,
                CASE i%8 WHEN 1 THEN 1 WHEN 2 THEN 1.0 WHEN 3 THEN -0.0 WHEN 4 THEN 0
                    WHEN 5 THEN 9007199254740993 WHEN 6 THEN 9007199254740992.0
                    WHEN 7 THEN X'31' ELSE '1' END,nullif(i%5,0) FROM s;""")
        self.compare(
            "SELECT count(DISTINCT a),count(DISTINCT b),count(DISTINCT k),count(*),count(v) FROM t",
            "SELECT count(DISTINCT a) FILTER (WHERE rowid>999998),count(DISTINCT a) FILTER (WHERE rowid=2),"
            "count(DISTINCT k) FILTER (WHERE rowid<=2),count(v) FILTER (WHERE rowid<=3) FROM t "
            "HAVING count(DISTINCT b)=2",
            "SELECT count(DISTINCT k),count(*) FROM t WHERE rowid<0",
            "SELECT count(DISTINCT k) FILTER (WHERE rowid<0),count(DISTINCT a) FROM t WHERE a IS NULL",
            "SELECT count(DISTINCT k) FROM (SELECT k FROM t) q",
        )

    def test_scalar_distinct_limits(self):
        self.create("""CREATE TABLE t(k INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
            INSERT INTO t SELECT i FROM s;
            INSERT INTO t VALUES(NULL),(1),(65537);""")
        self.compare("SELECT count(DISTINCT k),count(*) FROM t WHERE rowid<=65538",
                     "SELECT count(DISTINCT k) FILTER (WHERE k<65537),count(*) FROM t")
        self.assertIn("sort row or field limit", self.cli("SELECT count(DISTINCT k) FROM t", error=True))
        self.create("""CREATE TABLE t(k TEXT);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<4096)
            INSERT INTO t SELECT printf('%04096d',i) FROM s;
            INSERT INTO t VALUES(printf('%04096d',1)),('x');""")
        self.compare("SELECT count(DISTINCT k),count(DISTINCT k) FILTER (WHERE rowid=4097) "
                     "FROM t WHERE rowid<=4097")
        self.assertIn("sort payload limit", self.cli("SELECT count(DISTINCT k) FROM t", error=True))

    def test_collated_distinct_counts(self):
        self.create("""CREATE TABLE t(a TEXT COLLATE NOCASE,b TEXT COLLATE RTRIM,v INTEGER);
            INSERT INTO t VALUES('a','x ',1),('A','x',2),('a','x  ',NULL),('A','x'||char(9),3),
                ('Ä',' ',4),('ä','',5),('a'||char(0)||'b','q',6),('A'||char(0)||'c','q ',7),
                ('a'||char(0)||'bc','q',8),(X'61',X'78',9),(X'41',X'7820',10),(NULL,NULL,NULL),
                ('a ','X',11),('a  ','x',12);""")
        self.compare(
            "SELECT count(DISTINCT a),count(DISTINCT b),count(DISTINCT a) FILTER (WHERE v>5) FROM t",
            "SELECT count(DISTINCT a) FROM t WHERE v>99",
            "SELECT a,count(DISTINCT a),count(DISTINCT b) FROM t GROUP BY a ORDER BY a",
            "SELECT b,count(DISTINCT b),count(DISTINCT b) FILTER (WHERE v=2) FROM t GROUP BY b ORDER BY b",
            "SELECT a,count(DISTINCT a) FROM t GROUP BY a COLLATE RTRIM ORDER BY a COLLATE BINARY",
            "SELECT b,count(DISTINCT b),sum(v) FROM t GROUP BY b COLLATE NOCASE ORDER BY b COLLATE BINARY",
            "SELECT a,count(DISTINCT a),sum(v) FROM t GROUP BY a COLLATE RTRIM ORDER BY a COLLATE BINARY",
            "SELECT a FROM t GROUP BY a COLLATE RTRIM HAVING count(DISTINCT a)>1 ORDER BY a",
        )
        for expr in ("sum(DISTINCT a)", "max(a)", "count(DISTINCT b COLLATE BINARY)"):
            self.cli(f"SELECT {expr} FROM t", error=True)

    def test_collated_distinct_index(self):
        self.create("""CREATE TABLE t(k TEXT COLLATE NOCASE);
            INSERT INTO t VALUES('a'),('A'),('a '),(X'41'),(NULL);
            CREATE INDEX ix ON t(k);""")
        self.compare("SELECT count(DISTINCT k) FROM t NOT INDEXED",
                     "SELECT k,count(DISTINCT k) FROM t NOT INDEXED GROUP BY k ORDER BY k")
        for hint in ("", " INDEXED BY ix"):
            self.cli(f"SELECT count(DISTINCT k) FROM t{hint}", error=True)
        with closing(sqlite3.connect(self.file)) as db:
            db.create_collation("private", lambda a, b: (a > b) - (a < b))
            db.execute("CREATE TABLE u(k TEXT COLLATE private)")
        self.cli("SELECT count(DISTINCT k) FROM u LIMIT 0", error=True)

    def test_collated_distinct_limits(self):
        self.create("""CREATE TABLE t(k TEXT COLLATE NOCASE,v INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<100000)
            INSERT INTO t SELECT CASE i%4 WHEN 1 THEN 'a' WHEN 2 THEN 'a ' WHEN 3 THEN 'A' END,i FROM s;""")
        self.compare("SELECT k,count(DISTINCT k),count(DISTINCT k) FILTER (WHERE v>1) FROM t GROUP BY k ORDER BY k",
                     "SELECT k,count(DISTINCT k),count(DISTINCT k) FILTER (WHERE v<=1) FROM t "
                     "GROUP BY k COLLATE RTRIM ORDER BY k COLLATE BINARY")
        self.compare("SELECT count(DISTINCT k) FROM t")

    def test_explicit_group_collations(self):
        # Turso groupby/memory.sqltest, group-by-key-collate-limit.
        self.create("""CREATE TABLE t(x TEXT,z INT);
            INSERT INTO t VALUES ('C',1),('A',2),('B',3);""")
        self.compare("SELECT min(x) FROM t GROUP BY x COLLATE NOCASE ORDER BY x COLLATE NOCASE, min(z) LIMIT 1")
        self.create("""CREATE TABLE t(x TEXT,y TEXT COLLATE NOCASE,z INTEGER);
            INSERT INTO t VALUES('a','a',1),('A','A',2),('a ','a ',3),('a  ','a  ',4),
                ('B','B',5),('b','b',6),('A','A',7),(NULL,NULL,8),(X'41',X'41',9);""")
        self.compare(
            "SELECT x,count(*) FROM t GROUP BY x COLLATE NOCASE ORDER BY x COLLATE BINARY",
            "SELECT y,count(*) FROM t GROUP BY y COLLATE BINARY ORDER BY y COLLATE BINARY DESC",
            "SELECT x AS k,count(*) FROM t GROUP BY k COLLATE RTRIM ORDER BY k LIMIT 3 OFFSET 1",
            "SELECT x,count(*) FROM t GROUP BY 1 COLLATE NOCASE ORDER BY x",
            "SELECT x,count(*) FROM t GROUP BY x COLLATE NOCASE,x COLLATE BINARY ORDER BY x",
            "SELECT x,count(*) FROM t GROUP BY x COLLATE RTRIM,x COLLATE NOCASE ORDER BY x",
            "SELECT x,sum(z) FROM t GROUP BY x COLLATE NOCASE HAVING sum(z)>2 ORDER BY x",
            "SELECT x,count(*) FROM t WHERE z<8 GROUP BY x COLLATE NOCASE HAVING x='a' ORDER BY x",
        )
        for term in ("x COLLATE unknown", "x COLLATE", "x COLLATE NOCASE COLLATE BINARY",
                     "x COLLATE NOCASE DESC", "2 COLLATE NOCASE"):
            self.cli(f"SELECT x,count(*) FROM t GROUP BY {term}", error=True)

    def test_explicit_group_distinct(self):
        self.create("""CREATE TABLE t(x TEXT,y TEXT,z INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<100000)
            INSERT INTO t SELECT CASE i%4 WHEN 1 THEN 'a' WHEN 2 THEN 'A' WHEN 3 THEN 'a' END,
                CASE i%4 WHEN 1 THEN 'x' WHEN 2 THEN 'x ' ELSE 'x  ' END,i FROM s;""")
        self.compare("SELECT x,y,count(*),count(DISTINCT x),count(DISTINCT y),"
                     "count(DISTINCT x) FILTER (WHERE z<=1),count(DISTINCT y) FILTER (WHERE z>99998) "
                     "FROM t GROUP BY x COLLATE NOCASE,y COLLATE RTRIM ORDER BY x,y",
                     "SELECT x FROM t GROUP BY x COLLATE NOCASE HAVING count(DISTINCT x)>1 ORDER BY x")

    def test_declared_group_collations(self):
        self.create("""CREATE TABLE t(a TEXT COLLATE NOCASE,b TEXT COLLATE RTRIM,v INTEGER);
            INSERT INTO t VALUES('a','x ',1),('A','x',2),('a','x  ',NULL),('A','x'||char(9),3),
                ('Ä',' ',4),('ä','',5),('a'||char(0)||'b','q',6),('A'||char(0)||'c','q ',7),
                ('a'||char(0)||'bc','q',8),(X'61',X'78',9),(X'41',X'7820',10),(NULL,NULL,NULL);""")
        self.compare("SELECT a,count(*),sum(v) FROM t GROUP BY a ORDER BY a DESC",
                     "SELECT b,count(*) FROM t GROUP BY b ORDER BY b",
                     "SELECT b,a,count(v),count(*) FILTER (WHERE v>1) FROM t GROUP BY a,b ORDER BY a,b",
                     "SELECT a AS name,count(*) FROM t GROUP BY name HAVING count(*)>1 ORDER BY name COLLATE BINARY",
                     "SELECT a,count(*) FROM t GROUP BY a ORDER BY a COLLATE RTRIM,a")
        for sql in ("SELECT a,sum(DISTINCT b) FROM t GROUP BY a", "SELECT min(a) FROM t GROUP BY b",
                    "SELECT a,count(*) FROM t GROUP BY a COLLATE unknown"):
            self.cli(sql, error=True)

    def test_declared_group_index(self):
        self.create("""CREATE TABLE t(k TEXT COLLATE NOCASE);
            INSERT INTO t VALUES('a'),('A'),('b');
            CREATE INDEX ix ON t(k DESC);""")
        self.compare("SELECT k,count(*) FROM t NOT INDEXED GROUP BY k ORDER BY k")
        for hint in ("", " INDEXED BY ix"):
            self.cli(f"SELECT k,count(*) FROM t{hint} GROUP BY k ORDER BY k", error=True)

    def test_declared_group_limit(self):
        self.create("""CREATE TABLE t(k TEXT COLLATE RTRIM);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
            INSERT INTO t SELECT printf('%d',i) FROM s;
            INSERT INTO t VALUES('1'),('1 ');""")
        self.compare("SELECT k,count(*) FROM t WHERE rowid<=65537 GROUP BY k HAVING count(*)>1")
        self.assertIn("sort row or field limit", self.cli("SELECT count(*) FROM t GROUP BY k LIMIT 1", error=True))

    def test_real_group_counts(self):
        values = [-0.0, 0.0, 1.0, 1, 1.5, float(2**53), 2**53, 2**53+1,
                  2**63-1, float(2**63), -2**63, float(-2**63)]
        for order in (values, values[::-1]):
            self.create("CREATE TABLE t(k,tag TEXT,v INTEGER)", 4096,
                        [(k, tag, i % 3 or None) for i in range(6000) for tag in ("a", b"a") for k in order])
            sql = "SELECT k,count(*),count(v) FROM t GROUP BY k ORDER BY k"
            self.compare(sql,
                         "SELECT tag,k,count(*),count(k) FILTER (WHERE v IS NULL),"
                         "count(DISTINCT k) FILTER (WHERE v=2) FROM t GROUP BY k,tag ORDER BY tag,k",
                         "SELECT k,tag,count(*) FROM t GROUP BY tag,k HAVING count(*)>12000 ORDER BY k,tag")
            # Python equality alone misses a changed sign on the first zero.
            zero = next(json.loads(line)[0] for line in self.cli(sql).splitlines() if json.loads(line)[0] == 0)
            with closing(sqlite3.connect(self.file)) as db:
                expected = next(k for k, *_ in db.execute(sql) if k == 0)
            self.assertEqual(zero.hex(), expected.hex())

    def test_real_group_limit(self):
        self.create("""CREATE TABLE t(k);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
            INSERT INTO t SELECT i+0.5 FROM s;
            INSERT INTO t VALUES(1.5),(65537.5);""")
        self.compare("SELECT k,count(*) FROM t WHERE rowid<=65537 GROUP BY k HAVING count(*)>1")
        self.assertIn("sort row or field limit", self.cli("SELECT count(*) FROM t GROUP BY k LIMIT 1", error=True))

    def test_dual_label_counts(self):
        self.create("""CREATE TABLE t(a,b,v INTEGER);
            INSERT INTO t VALUES('a','bc',1),('ab','c',NULL),('a',X'6263',1),(X'61','bc',2),
                (X'61',X'6263',NULL),('a'||char(0),'b',2),('a',char(0)||'b',1),
                ('','',NULL),(X'',X'',2),(NULL,'bc',0),('a',NULL,1),(1,'bc',NULL);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<10000)
            INSERT INTO t SELECT a,b,v FROM t,s;""")
        self.compare(
            "SELECT b,a,count(*),count(a),count(b),count(v) FROM t GROUP BY a,b ORDER BY b,a",
            "SELECT a,b,count(DISTINCT a) FILTER (WHERE v=1),count(v) FILTER (WHERE b IS NULL) "
            "FROM t GROUP BY b,a HAVING count(*)>10000 ORDER BY a,b",
            "SELECT a,count(*) FROM t GROUP BY a,a ORDER BY a",
        )

    def test_dual_label_limits(self):
        for size, width, limit in [(4096, 2048, "payload"), (65536, 5, "row or field")]:
            self.create(f"""CREATE TABLE t(a TEXT,b TEXT);
                WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<{size})
                INSERT INTO t SELECT printf('%0{width}d',1),printf('%0{width}d',i) FROM s;
                INSERT INTO t SELECT * FROM t WHERE rowid=1;
                INSERT INTO t VALUES('x','');""")
            self.compare(f"SELECT count(*) FROM t WHERE rowid<={size+1} GROUP BY a,b HAVING count(*)>1")
            self.assertIn(f"sort {limit} limit", self.cli("SELECT count(*) FROM t GROUP BY b,a LIMIT 1", error=True))

    def test_mixed_label_counts(self):
        self.create("""CREATE TABLE t(k,c);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT CASE i%4 WHEN 0 THEN NULL WHEN 1 THEN 'a'
                WHEN 2 THEN X'61' ELSE 'a'||char(0)||'b' END,nullif((i/4)%4,0)-2 FROM s;""")
        self.compare(
            "SELECT c,k,count(*),count(k),count(c) FROM t GROUP BY k,c ORDER BY c,k",
            "SELECT k,c,count(DISTINCT k) FILTER (WHERE c IS NULL),count(c) FILTER (WHERE k IS NULL) "
            "FROM t GROUP BY c,k HAVING count(*)>1 ORDER BY k DESC,c",
        )
        self.create("""CREATE TABLE t(k,c);
            INSERT INTO t VALUES(1,'a'),('a',1.0),('a',1),(NULL,'a'),('a',NULL),
                ('a',1),(1,'a'),('a','a'),(X'61',1),('A',1),('a',X'61');""")
        self.compare("SELECT k,c,count(*) FROM t GROUP BY k,c ORDER BY k,c",
                     "SELECT c,k,count(*) FROM t GROUP BY c,k ORDER BY c,k")

    def test_mixed_label_limits(self):
        for size, width, limit in [(4096, 4096, "payload"), (65536, 1, "row or field")]:
            self.create(f"""CREATE TABLE t(k TEXT,c INTEGER);
                WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<{size})
                INSERT INTO t SELECT printf('%0{width}d',1),i FROM s;
                INSERT INTO t VALUES(printf('%0{width}d',1),1),('x',0);""")
            self.compare(f"SELECT k,c,count(*) FROM t WHERE rowid<={size+1} GROUP BY k,c HAVING count(*)>1")
            self.assertIn(f"sort {limit} limit", self.cli("SELECT count(*) FROM t GROUP BY c,k LIMIT 1", error=True))

    def compare(self, *statements):
        with closing(sqlite3.connect(self.file)) as db:
            for sql in statements:
                with self.subTest(sql=sql):
                    expected = [[{"hex": x.hex()} if isinstance(x, bytes) else x for x in row]
                                for row in db.execute(sql)]
                    actual = [json.loads(r) for r in self.cli(sql).splitlines()]
                    self.assertEqual(actual, expected)
                    for row, reference in zip(actual, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, reference)))

    def test_forced_range_extrema(self):
        rows = [(i, i // 2 if i % 2 else float(i // 2), str(i)) for i in range(1, 601)]
        for direction in ("ASC", "DESC"):
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k {direction})",
                        512, rows + [(601, None, "null")])
            source = " FROM t INDEXED BY ix WHERE "
            for predicate in ("k>=30", "k<280", "k BETWEEN 41 AND 261", "k>301", "k BETWEEN 40 AND 31"):
                self.compare(*("SELECT " + cols + source + predicate for cols in (
                    "count(*),min(k),max(k)", "min(k),max(k)", "id,min(k)", "id,max(k)",
                    "count(*),id,max(k)", "count(*),id,min(k)", "count(k),min(k) FILTER (WHERE id>180)")))
            self.cli("SELECT v,max(k)" + source + "k>=30", error=True)
            self.cli("SELECT min(k) FILTER (WHERE v='x')" + source + "k>=30", error=True)
            for clause in ("k!=5", "v>'0'", "k>20 OR id=1"):
                self.cli("SELECT min(k),max(k)" + source + clause, error=True)

    def test_forced_text_extrema(self):
        # Ties span leaves. Comparing the two long keys needs overflow bytes.
        values = [None, "", "a", "a\0b", "b" * 700, "b" * 700 + "c", "雪", b"blob"]
        for direction in ("ASC", "DESC"):
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v); CREATE INDEX ix ON t(k {direction})",
                        512, [(i, values[i % len(values)], i) for i in range(-400, 400)])
            source = " FROM t INDEXED BY ix WHERE "
            for predicate in ("k<=''", "k<''", "k<'雪'", "k BETWEEN 'a' AND '雪'",
                              "k BETWEEN '雪' AND 'a'", "k<'雪' AND k>'a'", "k>='b' AND k<'c'"):
                self.compare(*("SELECT " + cols + source + predicate for cols in (
                    "id,min(k)", "id,max(k)", "count(*),min(k),max(k)", "id,count(k),max(k)",
                    "id,max(k) FILTER (WHERE id<0),count(*) FILTER (WHERE id>10)",
                    "min(k) FILTER (WHERE id>0),max(k) FILTER (WHERE id<0)")))
            for predicate in ("k>'a'", "k NOT BETWEEN 'a' AND '雪'", "k COLLATE NOCASE<'z'"):
                self.cli("SELECT min(k),max(k)" + source + predicate, error=True)
            self.cli("SELECT v,min(k)" + source + "k<'雪'", error=True)

    def test_extrema_across_index_pages(self):
        # The largest key is a BLOB. Ties at both ends span several leaves.
        values = [None, 1, 1.0, 7, "text", b"xyz"]
        ids = [-2**63, *range(-600, 600), 2**63 - 1]
        for direction in ("ASC", "DESC"):
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k {direction})",
                        512, [(i, values[i % len(values)]) for i in ids])
            self.assertEqual(self.file.read_bytes()[1024], 2)
            for predicate in ("k>=1", "k<7", "k BETWEEN 1 AND 1", "k>8"):
                source = " FROM t INDEXED BY ix WHERE " + predicate
                self.compare("SELECT id,min(k)" + source, "SELECT id,max(k)" + source,
                             "SELECT id,max(k),count(*)" + source, "SELECT count(*),min(k),max(k)" + source,
                             "SELECT max(k) FILTER (WHERE id<0),min(k) FILTER (WHERE id>0)" + source)

    def test_forced_extrema_stop_at_endpoint(self):
        for direction in ("ASC", "DESC"):
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k {direction})",
                        4096, [(i, i // 3) for i in range(70000)])
            for fields, predicate, decoded in (
                    ("id,max(k)", "k>=0", 1), ("id,min(k)", "k<25000", 1),
                    ("max(k),max(k)", "k BETWEEN 0 AND 25000", 1),
                    ("max(k)", "k>25000", 0), ("id,min(k)", "k>=0 LIMIT 1 OFFSET 1", 1),
                    ("count(*),min(k),max(k)", "k>=0", 70000),
                    ("count(k),min(k),max(k)", "k BETWEEN 0 AND 21845", 65538),
                    ("id,count(*),max(k)", "k>=0 HAVING count(*)>65536", 70000),
                    ("count(*),max(k)", "k BETWEEN 1 AND 100", 300),
                    ("min(k),max(k)", "k BETWEEN 1 AND 100", 300),
                    ("max(k) FILTER (WHERE id<9)", "k BETWEEN 1 AND 100", 300)):
                sql = f"SELECT {fields} FROM t INDEXED BY ix WHERE {predicate}"
                self.compare(sql)
                run = subprocess.run([BINARY, self.file, "--stats", sql], check=True, timeout=10,
                                     text=True, capture_output=True)
                stats = dict(field.split("=") for field in run.stderr.splitlines()[-1].split())
                self.assertEqual((stats["root"], int(stats["records_decoded"])), ("3", decoded), sql)

    def test_range_summary_payload(self):
        # Numeric lower bounds include TEXT and BLOB keys. Dropping input
        # rows must not remove the copy budget for repeated output fields.
        self.create("""CREATE TABLE t(k); CREATE INDEX ix ON t(k);
                       INSERT INTO t VALUES (1),(zeroblob(1048576));""", 65536)
        source = " FROM t INDEXED BY ix WHERE k>=1"
        self.compare("SELECT count(*),min(k),length(max(k))" + source)
        sql = "SELECT count(*)," + ",".join(["max(k)"] * 17) + source
        self.assertIn("group payload limit", self.cli(sql, error=True))

    def test_filtered_range_payload(self):
        # Replacing the winner 17 times consumes more than 16 MiB in total
        # but only one key is retained by each filtered measure.
        self.create("""CREATE TABLE t(k); CREATE INDEX ix ON t(k);
                       WITH RECURSIVE sizes(n) AS (VALUES(0) UNION ALL SELECT n+1 FROM sizes WHERE n<17)
                       INSERT INTO t SELECT zeroblob(1048576-n) FROM sizes;""", 65536)
        source = " FROM t INDEXED BY ix WHERE k>=1"
        self.compare("SELECT count(*),length(max(k) FILTER (WHERE rowid>0))" + source)
        fields = ",".join(f"max(k) FILTER (WHERE rowid<={i})" for i in range(1, 18))
        self.assertIn("group payload limit", self.cli("SELECT " + fields + source, error=True))

    def test_range_filter_winners(self):
        for direction in ("ASC", "DESC"):
            rows = [(i, float(i // 3) if i % 3 == 1 else i // 3) for i in range(-600, 601)]
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k {direction})",
                        512, rows)
            source = " FROM t INDEXED BY ix WHERE k BETWEEN -150 AND 150"
            for guard in ("id>97", "id<-114", "k>=2 AND id!=6", "id>900", "NULL"):
                self.compare(f"SELECT id,k,min(k) FILTER (WHERE {guard}),count(*)" + source,
                             f"SELECT id,k,max(k) FILTER (WHERE {guard}),count(k) FILTER (WHERE k<0)" + source,
                             f"SELECT count(id) FILTER (WHERE {guard}),min(k) FILTER (WHERE id>3),"
                             f"max(k) FILTER (WHERE {guard}),max(k) FILTER (WHERE id<0)" + source)

    def test_range_summary_single_tie(self):
        # Only the representation and the rowid distinguish the first
        # entry of the run. Neither may be replaced by a later tie.
        for direction in ("ASC", "DESC"):
            rows = [(i, 3.0 if i == 1 else 3) for i in range(1, 65538)]
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k {direction})",
                        4096, rows)
            source = " FROM t INDEXED BY ix WHERE k>=3"
            self.compare("SELECT count(*),min(k),max(k)" + source,
                         "SELECT id,k,count(*),max(k)" + source,
                         "SELECT id,k,count(id),min(k)" + source,
                         "SELECT count(*),max(k)" + source + " HAVING count(*)=65537 LIMIT 1 OFFSET 1")
            self.compare("SELECT count(*),min(k) FILTER (WHERE id>2)" + source,
                         "SELECT id,k,count(id) FILTER (WHERE id<5),max(k) FILTER (WHERE id>1)" + source,
                         "SELECT id,k,max(k) FILTER (WHERE id<0),count(*) FILTER (WHERE NULL)" + source,
                         "SELECT min(k) FILTER (WHERE id=1),max(k) FILTER (WHERE id>1)" + source)

    def test_descending_group_ties(self):
        # Issue #1. Reversing ix reverses the rowid suffix too. A different
        # representative changes the outer count, even for equal numbers.
        ddl = "CREATE TABLE t(k); CREATE INDEX ix ON t(k DESC);"
        for values in ((3.0, 3), (3, 3.0)):
            self.create(ddl, 512, [(k,) for k in values])
            self.cli("SELECT count(*) FROM (SELECT quote(k) AS q FROM t GROUP BY k ORDER BY k) WHERE q='3'",
                     error=True)
            self.compare("SELECT k,count(*) FROM t GROUP BY k ORDER BY k",
                         "SELECT k,count(*) FROM t WHERE k>=3 GROUP BY k ORDER BY k",
                         "SELECT k,count(*) FROM t NOT INDEXED WHERE k>=3 GROUP BY k ORDER BY k",
                         "SELECT k,count(*) FROM t WHERE k>=3 GROUP BY k ORDER BY k DESC",
                         "SELECT quote(k),hex(k),count(*) FROM t GROUP BY k ORDER BY k",
                         "SELECT count(*) FROM (SELECT quote(k) AS q FROM t GROUP BY k ORDER BY k LIMIT 1) WHERE q='3'")
        rows = [(k,) for k in [None, -4.0, -4, 3, 3.0, "a", "B", b"z"] * 150]
        self.create(ddl, 512, rows)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for hint in ("", " INDEXED BY ix", " NOT INDEXED"):
            for order in ("k", "k DESC", "k COLLATE BINARY", "k DESC NULLS FIRST"):
                tail = f" FROM t{hint} GROUP BY k ORDER BY {order}"
                self.compare("SELECT k,count(*)" + tail,
                             "SELECT k,min(rowid)" + tail,
                             "SELECT k,max(rowid)" + tail + " LIMIT 3 OFFSET 1")
        self.compare("SELECT k,count(*) FROM t INDEXED BY ix WHERE k>1 GROUP BY k ORDER BY k")

    def test_descending_group_bounds(self):
        # Issue #1 follow-up. Include the separators within the tie, or
        # exclude the entire run, regardless of which rowid supplies its type.
        ddl = "CREATE TABLE t(k); CREATE INDEX ix ON t(k DESC);"
        for size, (first, last) in itertools.product((512, 4096), ((3, 3.0), (3.0, 3))):
            rows = [(None,), (2,), (first,)] + [(3,)] * 1300 + [(last,), (4,), (5,)]
            self.create(ddl, size, rows)
            self.assertEqual(self.file.read_bytes()[size*2], 2)
            # A strict seek should decode only the two surviving keys.
            sql = "SELECT k,count(*) FROM t WHERE k>3 GROUP BY k ORDER BY k"
            run = subprocess.run([BINARY, self.file, "--stats", sql], check=True, timeout=10,
                                 text=True, capture_output=True)
            stats = dict(field.split("=") for field in run.stderr.splitlines()[-1].split())
            self.assertEqual(stats["root"], "3")
            self.assertEqual(stats["records_decoded"], "2")
            for where, order in itertools.product(
                    ("k>=3", "k>3", "k<=3", "k<3", "k BETWEEN 3 AND 4", "k BETWEEN 2 AND 3",
                     "k BETWEEN 3 AND 3", "k BETWEEN 6 AND 8", "k=3", "k IS NULL", "k IS NOT NULL",
                     "k IN (4,3,2,3,NULL)"), ("k", "k DESC")):
                tail = f" WHERE {where} GROUP BY k ORDER BY {order}"
                self.compare("SELECT k,count(*) FROM t" + tail,
                             "SELECT k,count(*) FROM t INDEXED BY ix" + tail + " LIMIT 2 OFFSET 1")

    def test_descending_group_table_fallback(self):
        self.create("CREATE TABLE t(k,s); CREATE INDEX ix ON t(k DESC);", 512,
                    [(3.0, 1), (3, 1), (4, 2)])
        sql = "SELECT k,count(*) FROM t {} WHERE k BETWEEN 1 AND 4 AND s=1 GROUP BY k ORDER BY k"
        self.assertIn("ambiguous numeric group", self.cli(sql.format(""), error=True))
        self.compare(sql.format("NOT INDEXED"), sql.format("") + " DESC", sql.format("").replace("s=1", "s=2"))
        self.cli(sql.format("INDEXED BY ix"), error=True)

    def test_ordered_counts(self):
        # A descending index walk takes the last rowid in a numeric tie.
        # A separate result sort (including DESC NULLS FIRST) does not.
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k COLLATE BINARY ASC);"
        self.create(schema, 512)
        self.compare("SELECT k,count(*) FROM t INDEXED BY ix GROUP BY k")
        values = [None, -2**63, 1, 1.0, 2**53, float(2**53), 2**53+1, 2**63-1, "a", "a\0", "A", b"a"]
        rows = [(-2**63, 0), *enumerate(values * 300, -1800), (2**63-1, 0.0),
                (2000, "雪" * 2000), (2001, b"b" * 6000)]
        self.create(schema, 512, rows)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            base = f"SELECT k,count(*) AS n,count(k),k FROM t {hint} GROUP BY k "
            for order in ("k", "k DESC", "k DESC NULLS FIRST", "k COLLATE BINARY DESC", "1 NULLS LAST", "n DESC,k DESC"):
                self.compare(base + "ORDER BY " + order)
            self.compare(base + "HAVING n>=300 ORDER BY k LIMIT 5 OFFSET 2",
                         base + "ORDER BY k DESC LIMIT 0", base + "ORDER BY k LIMIT 5 OFFSET 300",
                         f"SELECT count(*) FROM t {hint} GROUP BY k ORDER BY k",
                         f"SELECT k FROM t {hint} GROUP BY k HAVING count(*)>300 ORDER BY k")
        self.cli("SELECT DISTINCT count(k) FROM t INDEXED BY ix GROUP BY k ORDER BY 1", error=True)
        self.compare("SELECT DISTINCT count(k) FROM t GROUP BY k ORDER BY 1",
                     "SELECT DISTINCT count(k) FROM t NOT INDEXED GROUP BY k ORDER BY 1")
        self.compare("SELECT k,count(*) AS n FROM t INDEXED BY ix GROUP BY k ORDER BY n DESC",
                     "SELECT k,count(k) FROM t WHERE rowid<0 GROUP BY k ORDER BY k",
                     "SELECT k,count(*) FROM t WHERE rowid>5000 GROUP BY k ORDER BY k",
                     "SELECT k,count(*) FROM t WHERE k IS NULL GROUP BY k")
        self.create("CREATE TABLE t(x,k REAL); CREATE INDEX ix ON t(k)", 512,
                    [(i, v) for i, v in enumerate(values * 50)])
        self.compare("SELECT k,count(*) FROM t INDEXED BY ix GROUP BY k ORDER BY k DESC",
                     "SELECT k,count(k) FROM t GROUP BY k ORDER BY k NULLS LAST")

    def test_ordered_distinct_summary(self):
        # Equal INTEGER and REAL keys share a run. Text and BLOBs remain
        # distinct, even across interior entries and overflow chains.
        keys = [None, None, -2**63, -1, -1.0, 0, 1, 1.0, 2**53, float(2**53),
                2**53+1, 2**63-1, "a", "a\0", "A", b"a", b"", ""]
        rows = [(-2**63, "a"), (2**63-1, None), *enumerate(keys * 120, -901),
                (2001, "雪" * 2000), (2002, "雪" * 2000), (2003, bytes(6000))]
        for affinity in ("", "REAL", "INTEGER", "TEXT", "BLOB"):
            schema = f"CREATE TABLE t(id INTEGER PRIMARY KEY,k {affinity}); CREATE INDEX ix ON t(k);"
            self.create(schema, 512)
            self.compare("SELECT count(DISTINCT k),count(*),count(k) FROM t INDEXED BY ix",
                         "SELECT count(DISTINCT k) AS n FROM t INDEXED BY ix HAVING n=0")
            self.create(schema, 512, rows)
            self.assertEqual(self.file.read_bytes()[1024], 2)
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                base = f" FROM t {hint} "
                self.compare(
                    "SELECT count(DISTINCT k),count(k),count(*),count(id),count(rowid)" + base,
                    "SELECT count(DISTINCT k) FILTER (WHERE id<0),count(DISTINCT k) FILTER (WHERE id>0),"
                    "count(DISTINCT k) FILTER (WHERE id>2000),count(k) FILTER (WHERE id<10),"
                    "count(id) FILTER (WHERE k IS NULL),count(*) FILTER (WHERE k IS NOT NULL)" + base,
                    "SELECT count(*)-count(DISTINCT k),typeof(count(DISTINCT k))" + base,
                    "SELECT count(*) AS n" + base + "HAVING count(DISTINCT k)>0 ORDER BY count(DISTINCT k)",
                    "SELECT count(DISTINCT k)" + base + "WHERE k IS NULL",
                    "SELECT count(DISTINCT k) AS n" + base + "HAVING n=0",
                    "SELECT count(DISTINCT k)" + base + "LIMIT 1 OFFSET 1",
                    "SELECT count(DISTINCT k)" + base + "LIMIT 0")

    def test_ordered_distinct_ranges(self):
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,x,k INTEGER); CREATE INDEX ix ON t(k)"
        self.create(schema, 512, [(i, i % 4, None if i % 7 == 0 else i % 15) for i in range(-800, 801)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            for where in ("k BETWEEN 2 AND 9", "k BETWEEN 9 AND 2", "k IS NULL", "k=15", "k>12", "k IS NOT NULL",
                          "k IN (12,1,3,12,NULL) AND id>93", "k BETWEEN 0 AND 8 AND id>9999", "k=4 AND id<=30"):
                self.compare("SELECT count(DISTINCT k),count(*),count(k),count(DISTINCT k) FILTER (WHERE id>100),"
                             "count(DISTINCT k) FILTER (WHERE id<0),count(*) FILTER (WHERE k IS NULL)"
                             f" FROM t {hint} WHERE {where}")
        for call in ("count(DISTINCT x)", "count(DISTINCT k),count(DISTINCT x)",
                     "count(DISTINCT k) FILTER (WHERE x>1)", "count(DISTINCT k),x", "count(DISTINCT k),sum(k)"):
            self.cli(f"SELECT {call} FROM t INDEXED BY ix", error=True)
        # A physical column named rowid is nullable. Only the alias id
        # and the unshadowed _rowid_ are guaranteed to be non-NULL.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,rowid); CREATE INDEX ix ON t(rowid)", 512,
                    [(-1, None), (2, 1), (3, 1), (4, 1.0)])
        self.compare("SELECT count(DISTINCT rowid),count(rowid),count(_rowid_),count(id) FROM t INDEXED BY ix")

    def test_descending_scalar_summary(self):
        keys = [None, -1, 2, 2.0, 2, 2.25, 3, 4, 4.0, "abc", b"abc"]
        ids = [-(2**63), *range(-650, 650), 2**63-1]
        rows = [(i, keys[i % len(keys)]) for i in ids]
        for size in (512, 4096):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k DESC)", size, rows)
            self.assertEqual(self.file.read_bytes()[size*2], 2)
            for hint, guard in itertools.product(("", "INDEXED BY ix", "NOT INDEXED"), (
                    "", "WHERE k>=2", "WHERE k<4", "WHERE k BETWEEN 4 AND 1", "WHERE k IS NULL",
                    "WHERE k IN (4,2,NULL,3,2) AND id>99", "WHERE k BETWEEN 2 AND 4 AND id>9000")):
                source = f" FROM t {hint} {guard}"
                with self.subTest(size=size, source=source):
                    self.compare("SELECT count(DISTINCT k),count(k),count(*),min(id),max(id)" + source,
                                 "SELECT count(DISTINCT k) FILTER (WHERE id<0),max(id) FILTER (WHERE k=2),"
                                 "min(id) FILTER (WHERE id>0),sum(id>7),avg(DISTINCT id>7)" + source)
                    if guard:
                        self.compare("SELECT count(*),min(id),max(id)" + source)

    def test_summary_rowid_bounds(self):
        # The largest rowid belongs to the first key. The smallest belongs
        # to a middle key. Neither endpoint of the index is the answer.
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,k INTEGER); CREATE INDEX ix ON t(k)"
        self.create(schema, 512)
        self.compare("SELECT count(DISTINCT k),min(id),max(id) FROM t INDEXED BY ix")
        # Turso's test_update_min_max visits 5, 3, 10 in that order.
        self.create(schema, 512, [(5, 0, 1), (3, 0, 2), (10, 0, 3)])
        self.compare("SELECT count(DISTINCT k),min(id),max(id),min(id)+ -max(id) FROM t INDEXED BY ix")
        rows = [(2**63-1, 0, 1), (-2**63, 0, 2), (0, 1, None)]
        rows.extend((i, i%4, i%3+1) for i in range(1, 801))
        self.create(schema, 512, rows)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for hint, guard in itertools.product(("", "INDEXED BY ix", "NOT INDEXED"),
                                             ("", "WHERE k BETWEEN 1 AND 3", "WHERE k IN (3,2,1,NULL,2)",
                                              "WHERE k IS NULL", "WHERE k=1 AND id<0", "WHERE k BETWEEN 3 AND 1",
                                              "WHERE k IN (2,1,3) AND id>=7")):
            source = f" FROM t {hint} {guard}"
            self.compare(
                "SELECT count(DISTINCT k),min(id),max(rowid),count(k),count(*)" + source,
                "SELECT min(oid) FILTER (WHERE k=1),min(id) FILTER (WHERE id>30),"
                "max(id) FILTER (WHERE k=2),max(_rowid_) FILTER (WHERE 0),count(DISTINCT k)" + source,
                "SELECT count(DISTINCT k) FILTER (WHERE id<0),sum(id>3),avg(DISTINCT id>3),"
                "min(id) FILTER (WHERE id>3),max(id) FILTER (WHERE id<=3)" + source,
                "SELECT min(id)" + source + " HAVING count(DISTINCT k)>0 ORDER BY max(id) DESC",
                "SELECT count(DISTINCT k),min(id)+max(id),typeof(max(id))" + source)
            if guard:
                self.compare("SELECT count(*),min(id),max(id)" + source,
                             "SELECT min(id) FILTER (WHERE k=1),max(id) FILTER (WHERE k=3)" + source)
        for expr in ("max(x)", "min(k)", "min(id) FILTER (WHERE x=2)", "k,max(id)"):
            self.cli(f"SELECT count(DISTINCT k),{expr} FROM t INDEXED BY ix", error=True)
        self.create("CREATE TABLE t(rowid INTEGER,k INTEGER); CREATE INDEX ix ON t(k)", 512,
                    [(None, 2), (200, 1), (3, 1)])
        self.compare("SELECT count(DISTINCT k),min(rowid),max(rowid),min(oid),max(oid) FROM t")
        self.cli("SELECT count(DISTINCT k),max(rowid) FROM t INDEXED BY ix", error=True)

    def test_mixed_index_summary(self):
        # A scalar DISTINCT comparison has at most two answers across all
        # keys. Each filtered DISTINCT key count starts over on every run.
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,k INTEGER); CREATE INDEX ix ON t(k)"
        rows = [(-2**63, 0, 1), (2**63-1, 1, None)]
        rows.extend((i, i % 3, k) for i, k in enumerate([1, 2, None, 2, 3, 4] * 120, -311))
        self.create(schema, 512)
        self.compare("SELECT count(DISTINCT k),sum(id>0),avg(id>0),total(id>0) FROM t INDEXED BY ix")
        self.create(schema, 512, rows)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for hint, where in itertools.product(("", "INDEXED BY ix", "NOT INDEXED"),
                                             ("", "WHERE k BETWEEN 1 AND 4 AND id>12", "WHERE k IS NULL",
                                              "WHERE k IN (4,2,NULL,1,2) AND id<=20", "WHERE k BETWEEN 4 AND 1",
                                              "WHERE k=3 AND id>9000")):
            source = f" FROM t {hint} {where}"
            self.compare(
                "SELECT count(DISTINCT k),sum(id>0),avg(id>0),total(id>0),count(id>0),count(k),count(id)" + source,
                "SELECT count(DISTINCT id>0),avg(DISTINCT id>0),count(DISTINCT k),"
                "sum(DISTINCT id>0),total(DISTINCT id>0),avg(id>0),sum(id>0)" + source,
                "SELECT count(DISTINCT k) FILTER (WHERE id>0),count(DISTINCT k) FILTER (WHERE id<0),"
                "avg(DISTINCT id>0) FILTER (WHERE id<0),avg(DISTINCT id>0) FILTER (WHERE id>=1),"
                "sum(id>0) FILTER (WHERE k IS NULL),avg(id>0) FILTER (WHERE 0)" + source,
                "SELECT count(DISTINCT k),sum(id>NULL),avg(k>NULL),total(k>NULL),count(k>NULL),"
                "sum(k IS NULL),count(DISTINCT id IN (1,2,NULL))" + source,
                "SELECT count(DISTINCT k),sum(k<id),avg(id>k),total(DISTINCT k=id),count(k IS id)" + source,
                "SELECT avg(id>0) AS share" + source + " HAVING count(DISTINCT k)>0 ORDER BY sum(id>0)",
                "SELECT count(DISTINCT k)-sum(DISTINCT id>0),typeof(avg(id>0))" + source + " LIMIT 1 OFFSET 1")
        for expr in ("sum(x>1)", "avg(id>x)", "sum(k)", "avg(id)", "sum(DISTINCT id)", "sum(id>0) FILTER (WHERE x=1)"):
            self.cli(f"SELECT count(DISTINCT k),{expr} FROM t INDEXED BY ix LIMIT 0", error=True)

    def test_comparison_summary_intervals(self):
        rows = [(i, i % 3, k) for i, k in enumerate([1, 2, None, 2, 3, 4] * 140, -301)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,k INTEGER); CREATE INDEX ix ON t(k)",
                    512, rows)
        # No GROUP BY or DISTINCT key identifies the index. Every aggregate
        # still sees exactly the entries selected by WHERE and its own FILTER.
        for hint, where in itertools.product(("", "INDEXED BY ix", "NOT INDEXED"),
                                             ("k BETWEEN 1 AND 4", "k>2", "k IS NULL", "k IS NOT NULL",
                                              "k=4", "k BETWEEN 3 AND 1", "k BETWEEN 2 AND NULL", "k=99",
                                              "k IN (4,2,1,NULL,2)", "k IN (1,3) AND id>=-20",
                                              "id<=0 AND k=1", "k BETWEEN 1 AND 3 AND (id<-20 OR id>25)")):
            source = f" FROM t {hint} WHERE {where}"
            self.compare(
                "SELECT sum(id>10),avg(id>10),count(*),count(id),count(k)" + source,
                "SELECT count(DISTINCT id>0),avg(DISTINCT id>0),sum(DISTINCT id>0),total(DISTINCT id>0)" + source,
                "SELECT sum(k>1) FILTER (WHERE id<5),avg(k<id),count(id=k),total(id>NULL)" + source,
                "SELECT count(*)" + source + " HAVING sum(id>1)>0 ORDER BY avg(id>1) DESC")
        for clause in ("k=1 OR id=5", "NOT (k=1 AND id=5)", "k BETWEEN 1 AND 3 AND x>0"):
            self.compare(f"SELECT avg(id>0) FROM t WHERE {clause}")
            self.cli(f"SELECT avg(id>0) FROM t INDEXED BY ix WHERE {clause}", error=True)
        for expr in ("avg(id>x)", "sum(x>0)", "count(*) FILTER (WHERE x=1),avg(id>0)", "sum(id),avg(id>0)"):
            self.cli(f"SELECT {expr} FROM t INDEXED BY ix WHERE k BETWEEN 1 AND 3", error=True)

    def test_distinct_group_key(self):
        # Extend Turso's distinct-agg-group-by fixture with an index,
        # repeated runs, a NULL group and independent first matches.
        schema = "CREATE TABLE t(a,b); CREATE INDEX ix ON t(a);"
        rows = [(1, 10), (1, 10), (1, 20), (2, None), (2, None), (None, 10),
                (3, 20), (3.0, 10), (4, None), ("a", 1), (b"a", 2)]
        self.create(schema, 512, rows * 100)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        self.compare("SELECT a,count(DISTINCT b),count(DISTINCT a) FROM t GROUP BY a ORDER BY a")
        self.cli("SELECT a,count(DISTINCT b) FROM t INDEXED BY ix GROUP BY a", error=True)
        self.cli("SELECT a,sum(DISTINCT a) FROM t INDEXED BY ix GROUP BY a", error=True)
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            for where in ("", "WHERE a IS NULL", "WHERE a IN (2,2,NULL,1,4) AND rowid>300",
                          "WHERE a BETWEEN 1 AND 2 AND rowid>1000", "WHERE a BETWEEN 4 AND 1"):
                base = f" FROM t {hint} {where} GROUP BY a "
                counts = ("SELECT a,count(DISTINCT a) AS present,count(DISTINCT rowid),count(a),"
                          "count(DISTINCT a) FILTER (WHERE rowid<=2),count(DISTINCT a) FILTER (WHERE rowid>900),"
                          "count(DISTINCT a) FILTER (WHERE a IS NULL),count(DISTINCT rowid>900)")
                self.compare(counts + base + "ORDER BY a", counts + base + "ORDER BY a DESC",
                             counts + base + "HAVING present>0 ORDER BY a DESC LIMIT 2 OFFSET 1",
                             "SELECT a,count(*)" + base + "HAVING count(DISTINCT a)=0 ORDER BY a",
                             "SELECT a,count(*)" + base + "ORDER BY count(DISTINCT a) DESC,a LIMIT 3")

    def test_distinct_rowid(self):
        schema = "CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k);"
        self.create(schema, 512, [(-2**63, 1), (2**63-1, 2)] +
                    [(i, None if i%5 == 0 else i%5) for i in range(-600, 601)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            for guard in ("k BETWEEN 1 AND 3", "k IN (3,1,NULL,3,2)", "k IS NULL", "k BETWEEN 3 AND 1"):
                source = f" FROM t {hint} WHERE {guard} AND id>-300"
                self.compare(
                    "SELECT count(DISTINCT id)" + source,
                    "SELECT count(DISTINCT k),count(DISTINCT rowid) FILTER (WHERE id<=0),"
                    "count(DISTINCT _rowid_) FILTER (WHERE id>0),count(DISTINCT id>0)" + source,
                    "SELECT k,count(DISTINCT oid) FILTER (WHERE k>1)" + source +
                    " GROUP BY k HAVING count(DISTINCT id)>1 ORDER BY count(DISTINCT rowid) DESC,k LIMIT 2",
                    "SELECT k,count(DISTINCT id),count(*)" + source + " GROUP BY k ORDER BY k DESC")
        self.compare("SELECT count(DISTINCT id) FROM t WHERE id IN (1,NULL,1,2,2,3)",
                     "SELECT count(DISTINCT id) FROM t WHERE k=2 AND id<0",
                     "SELECT count(DISTINCT id),count(DISTINCT id>0) FROM t NOT INDEXED")

    def test_distinct_rowid_scope(self):
        # Turso distinct.sqltest. A join repeats the physical row, and a
        # derived column called id can contain duplicates or NULLs.
        self.create("""CREATE TABLE t1(id INTEGER PRIMARY KEY,a);
                       INSERT INTO t1 VALUES(1,'x');
                       CREATE TABLE t2(b);
                       INSERT INTO t2 VALUES(5),(5),(NULL);""")
        self.compare("SELECT count(DISTINCT t1.id),count(*) FROM t1 JOIN t2 ON t2.b=5",
                     "SELECT count(DISTINCT id),count(*) FROM (SELECT b AS id FROM t2) q")
        for layout in ("", " WITHOUT ROWID"):
            self.create(f"CREATE TABLE t(id INTEGER,k,PRIMARY KEY(k,id)){layout}", 512,
                        [(1, 1), (1, 2), (2, 3)])
            self.compare("SELECT count(DISTINCT id),count(*) FROM t")

    def test_distinct_index_limits(self):
        # Mixed numeric aggregates still need the bounded buffer
        # unless the planner can prove that its complete input is ordered.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k);
                       WITH RECURSIVE s(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM s WHERE i<65536)
                       INSERT INTO t SELECT i,CASE WHEN i<>0 THEN i END FROM s;
                       CREATE INDEX ix ON t(k);""")
        self.compare("SELECT count(DISTINCT k),count(k),count(*) FROM t",
                     "SELECT count(DISTINCT k) FROM t INDEXED BY ix HAVING count(*)=65537",
                     "SELECT count(DISTINCT k),count(DISTINCT id) FROM t",
                     "SELECT count(DISTINCT id) FROM t NOT INDEXED",
                     "SELECT id>120,count(DISTINCT id) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT k,count(DISTINCT id) FROM t INDEXED BY ix GROUP BY k ORDER BY k LIMIT 3",
                     "SELECT k,count(DISTINCT k),count(DISTINCT id) FROM t GROUP BY k ORDER BY k LIMIT 3",
                     "SELECT k,count(DISTINCT k) FILTER (WHERE id>3) FROM t GROUP BY k ORDER BY k LIMIT 2 OFFSET 3")
        self.compare("SELECT count(DISTINCT k) FROM t NOT INDEXED")
        mixed = "SELECT count(DISTINCT k),sum(id>120),avg(id>120),count(DISTINCT id>120) FROM t"
        self.compare(mixed, mixed + " INDEXED BY ix")
        self.cli(mixed + " NOT INDEXED", error=True)
        self.compare("SELECT count(DISTINCT k),min(id),max(id) FROM t",
                     "SELECT count(*),min(id),max(id) FROM t INDEXED BY ix WHERE k>0",
                     "SELECT count(*),min(id),max(id) FROM t NOT INDEXED")
        self.cli("SELECT count(DISTINCT k),min(id),max(id) FROM t NOT INDEXED", error=True)
        self.cli("SELECT k,min(id) FROM t", error=True)
        for ddl in ("(k DESC)", "(k) WHERE k>0", "(k,id)", "(k COLLATE NOCASE)"):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t" + ddl, 512,
                        [(1, "A"), (2, "a"), (3, None), (4, "A")])
            self.compare("SELECT count(DISTINCT k),count(*) FROM t")
            forced = "SELECT count(DISTINCT k) FROM t INDEXED BY ix"
            if ddl == "(k DESC)":
                self.compare(forced)
            else:
                self.cli(forced, error=True)

    def test_ordered_count_ranges(self):
        # The key is neither the rowid nor the first field. Repeated values
        # straddle interior entries at both ends of the requested interval.
        keys = [None, -1, 0, 1, 1.0, 1.5, 2, 2.0, 3, 2**53, 2**53 + 1, "A", "a", b"a"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s,k); CREATE INDEX ix ON t(k);", 512,
                    [(i, i % 3, k) for i, k in enumerate(keys * 140, -1000)])
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for clause in ("BETWEEN 1 AND 2", "BETWEEN 1 AND 1", "BETWEEN 3 AND 1", "BETWEEN 4 AND 9",
                       "BETWEEN NULL AND 2", "BETWEEN 1 AND NULL", "BETWEEN NULL AND NULL",
                       "=1", "IS 1", "IS NULL", "IS NOT NULL", "<1.5", "<=1.5", ">1", ">=9007199254740993",
                       "IN (1)", "IN (1,1)", "IN (1,NULL)", "IN ()", "IN (2,NULL,1,2,'a',X'61')"):
            for hint in ("", "INDEXED BY ix"):
                base = f"SELECT k,count(*) AS n,count(k) FROM t {hint} WHERE k {clause} GROUP BY k "
                self.compare(base + "ORDER BY k", base + "ORDER BY k DESC",
                             base + "HAVING n>=140 ORDER BY k DESC LIMIT 2 OFFSET 1",
                             base + "ORDER BY n DESC,k LIMIT 2")
        self.compare("SELECT count(*) FROM t WHERE k BETWEEN -1 AND 3 GROUP BY k ORDER BY k DESC",
                     "SELECT k,count(*) FROM t WHERE k BETWEEN 1 AND 3 AND s=2 GROUP BY k ORDER BY k",
                     "SELECT k,count(*) FROM t WHERE k NOT BETWEEN 1 AND 3 GROUP BY k ORDER BY k",
                     "SELECT k,count(*) FROM t WHERE k BETWEEN 1 AND 3 OR s=2 GROUP BY k ORDER BY k")
        for test in ("k BETWEEN 1 AND 3 AND s=2", "k NOT BETWEEN 1 AND 3", "s>0", "k>1 OR k IS NULL",
                     "k NOT IN (1,2)", "k IN (1.5,2)"):
            self.cli(f"SELECT k,count(*) FROM t INDEXED BY ix WHERE {test} GROUP BY k", error=True)

    def test_ordered_rowid_bounds(self):
        # The row with the last distinct extremum supplies the group key.
        # Put equal values with different storage classes at opposite ends.
        rows = [(-2**63, 1), (-2**63+1, None),
                *enumerate([None, 1.0, 1, 2.0, 2, "A", b"A"] * 300, -1000),
                (2**63-2, None), (2**63-1, 1.0)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k);", 512, rows)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            for where in ("", "WHERE k IS NULL", "WHERE k BETWEEN 1 AND 2", "WHERE k IN (2,1,NULL,1)",
                          "WHERE k=1", "WHERE k BETWEEN 8 AND 10"):
                source = f" FROM t {hint} {where} GROUP BY k "
                for order in ("k", "k DESC", "k DESC NULLS FIRST", "n DESC,k"):
                    for ends in ("min(id)", "max(rowid)", "min(id),max(id)", "max(id),min(id)",
                                 "min(id),max(id),min(id)"):
                        self.compare(f"SELECT k,count(id) AS n,count(k),{ends}" + source + "ORDER BY " + order)
                self.compare("SELECT k,count(_rowid_) AS n,max(oid)" + source + "HAVING n>0 ORDER BY k DESC",
                             "SELECT k,count(rowid)" + source + "ORDER BY min(id) LIMIT 2 OFFSET 1",
                             "SELECT k,max(id),lag(min(id)) OVER (ORDER BY k)" + source + "ORDER BY k DESC")

    def test_ordered_filters(self):
        # SQLite groups 1 and 1.0 together. Which type survives can depend
        # on a filtered extremum, including when its filter never succeeds.
        rows = [(-2**63, "start", 1), (-2**63+1, "start", None),
                *((i, "skip", k) for i, k in enumerate([1.0, 1, 2, 2.0, 3, None, b"a", "a"]*100, -401)),
                (2**63-2, "end", None), (2**63-1, "end", 1.0)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s,k); CREATE INDEX ix ON t(k)", 512, rows)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        calls = [
            "count(*) FILTER (WHERE id>0),count(k) FILTER (WHERE rowid<0),count(oid) FILTER (WHERE k IS NULL)",
            "count(*) FILTER (WHERE k IN (1,NULL)),count(id) FILTER (WHERE k=2 OR _rowid_<-2)",
            "count(*) FILTER (WHERE 0),count(*) FILTER (WHERE NULL),count(*) FILTER (WHERE 1)",
            "min(id) FILTER (WHERE id>-1),max(id) FILTER (WHERE id<3)",
            "max(id) FILTER (WHERE id BETWEEN -3 AND 2),min(id) FILTER (WHERE NULL)",
            "min(id),max(id) FILTER (WHERE id<0),min(id)",
            "max(rowid) FILTER (WHERE id<0),min(id),count(k)",
        ]
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            for where in ("", "WHERE k IS NULL", "WHERE k IN (2,1,1,NULL)", "WHERE k BETWEEN 1 AND 3"):
                source = f" FROM t {hint} {where} GROUP BY k "
                self.compare(*(f"SELECT k,count(*) AS n,{call}" + source + "ORDER BY " + key
                               for call, key in itertools.product(calls, ("k", "k DESC", "n DESC,k"))))
                self.compare("SELECT k,count(*) FILTER (WHERE id>10) AS n" + source +
                             "HAVING count(*)>1 ORDER BY n DESC,k LIMIT 3 OFFSET 1",
                             "SELECT k,count(*) FILTER (WHERE id>10) AS n,lag(count(*)) OVER (ORDER BY k)" +
                             source + "HAVING n>=0 ORDER BY k DESC",
                             "SELECT k,count(*)-count(*) FILTER (WHERE id>0)" + source + "ORDER BY k")
        for guard in ("s='start'", "k=2 OR s IS NULL", "length(s)>2"):
            sql = "SELECT k,count(*) FILTER (WHERE " + guard + ") FROM t {} GROUP BY k ORDER BY k"
            self.compare(sql.format(""))
            self.cli(sql.format("INDEXED BY ix"), error=True)

    def test_comparison_aggregates(self):
        # A false argument contributes zero to SUM and one to COUNT.
        # Empty, all-NULL and fully filtered inputs have no contribution.
        rows = [(-2**63, None, 0), (2**63-1, 2, None),
                *((i, k, i % 5) for i, k in enumerate([1, 2, 3, 4, None]*160, -401))]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,x INTEGER); CREATE INDEX ix ON t(k)", 512, rows)
        self.assertEqual(self.file.read_bytes()[1024], 2)
        calls = [
            "sum(id>5),count(id>5),count(*) FILTER (WHERE id>5)",
            "sum(id>NULL),count(id>NULL),sum(k IS NULL),count(k IS NULL)",
            "sum(k<id),count(id=k),sum(k IS rowid),count(k<>k)",
            "sum(id IN (-1,2,NULL)),count(id IN (-1,2,NULL)),sum(k NOT BETWEEN 1 AND NULL)",
            "sum(id<=0) FILTER (WHERE id>0),count(id>2) FILTER (WHERE k IS NULL)",
            "sum(k=2) FILTER (WHERE 0),count(k>1) FILTER (WHERE 0),min(id),max(id)",
            "count(id>5)-sum(id>5),sum(id<1)+sum(id>=1),typeof(sum(k=2))",
            "avg(id>0),total(id>0),sum(id>0),count(id>0),avg(id>NULL),total(id>NULL)",
            "avg(k<id),total(k<id),avg(id IN (1,-2,NULL)),total(id IN (1,-2,NULL))",
            "avg(id>1) FILTER (WHERE id<4),avg(id>1) FILTER (WHERE id>4),total(id>1) FILTER (WHERE 0)",
            "avg(k IS NULL),total(k IS NULL),typeof(total(id>1)),typeof(avg(id>1))",
        ]
        for hint, where in itertools.product(("", "INDEXED BY ix", "NOT INDEXED"),
                                             ("", "WHERE k BETWEEN 1 AND 4 AND id>-55",
                                              "WHERE k IN (2,3,NULL,1,2) AND id<41")):
            source = f" FROM t {hint} {where} GROUP BY k "
            self.compare(*(f"SELECT k,{call}" + source + "ORDER BY k DESC" for call in calls))
            self.compare("SELECT k,sum(id>0) AS n,count(id>0) AS known" + source +
                         "HAVING known>1 ORDER BY n DESC,k LIMIT 2 OFFSET 1",
                         "SELECT k,sum(id>0) FILTER (WHERE id>2)" + source +
                         "HAVING sum(id>0)>1 ORDER BY sum(id>=1) DESC,k",
                         "SELECT k,avg(id>2) FILTER (WHERE id<=3) AS share,total(k>2)" + source +
                         "HAVING total(id>2)>0 ORDER BY avg(id>2) DESC,k LIMIT 3 OFFSET 1")
        self.compare("SELECT sum(id=0),count(id=0),sum(k>0),count(k>0) FROM t",
                     "SELECT sum(k=1),count(k=1) FROM t WHERE id IS NULL",
                     "SELECT avg(k=1),total(k=1) FROM t WHERE id IS NULL",
                     "SELECT avg(k=1),total(k=1),avg(id>=0) FILTER (WHERE k IS NULL) FROM t",
                     "SELECT k,sum(x>k),count(x>k) FROM t GROUP BY k ORDER BY k",
                     "SELECT k>2,sum(id<0),count(k>0) FROM t GROUP BY 1 ORDER BY 1",
                     "SELECT sum(id>0),count(id>0) FROM (SELECT id FROM t WHERE id>-4)",
                     "SELECT count(*),sum(q.x<2),count(q.x<2) FROM t LEFT JOIN t q ON q.id=t.id+1")
        self.cli("SELECT k,sum(x>k) FROM t INDEXED BY ix GROUP BY k", error=True)
        self.cli("SELECT k,sum(id>0),sum(id) FROM t INDEXED BY ix GROUP BY k", error=True)
        self.cli("SELECT k,total(id>0),avg(id) FROM t INDEXED BY ix GROUP BY k", error=True)

    def test_distinct_comparisons(self):
        # The same flag can be false, true or NULL. Each FILTER chooses
        # its own first occurrence, even after a group rejects every row.
        rows = [(i, k) for i, k in enumerate([1, 2, None, 2, 3, 4] * 120, -311)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER); CREATE INDEX ix ON t(k)", 512, rows)
        for hint, where in itertools.product(("", "INDEXED BY ix", "NOT INDEXED"),
                                             ("", "WHERE k IN (4,2,1,3,1) AND id>-150")):
            source = f" FROM t {hint} {where} GROUP BY k "
            self.compare(
                "SELECT k,count(DISTINCT id>0),avg(DISTINCT id>0),sum(DISTINCT id>0),total(DISTINCT id>0),"
                "count(id>0),sum(id>0)" + source + "ORDER BY k DESC",
                "SELECT k,avg(DISTINCT k<id) FILTER (WHERE id<0),avg(DISTINCT k<id) FILTER (WHERE id>5),"
                "count(DISTINCT k<id) FILTER (WHERE k<>3),sum(DISTINCT k<id) FILTER (WHERE k=2),"
                "total(DISTINCT k<id) FILTER (WHERE k IS NULL)" + source + "ORDER BY k",
                "SELECT k,count(DISTINCT id IN (4,7,NULL)) AS n,avg(DISTINCT k>1)" + source +
                "HAVING sum(DISTINCT id>0)=1 ORDER BY count(DISTINCT id=k) DESC,n,k LIMIT 3 OFFSET 1",
                "SELECT k,count(DISTINCT id>1)-sum(DISTINCT id>1),sum(DISTINCT k>NULL)" + source + "ORDER BY k")
        self.compare("SELECT count(DISTINCT k=id),total(DISTINCT k=id) FROM t WHERE id IS NULL",
                     "SELECT count(DISTINCT k=id),total(DISTINCT k=id) FROM (SELECT k,id FROM t)",
                     "SELECT count(DISTINCT k),avg(DISTINCT k>3) FROM t")
        for expr in ("count(DISTINCT id>1) OVER ()", "avg(DISTINCT k IS NULL) FILTER (WHERE id>1) OVER ()",
                     "sum(DISTINCT id>0 OR k=1)", "total(DISTINCT id>0,k)", "count(DISTINCT *)"):
            self.cli(f"SELECT {expr} FROM t LIMIT 0", error=True)
        self.compare("SELECT k,count(DISTINCT id) FROM t INDEXED BY ix GROUP BY k ORDER BY k")
        self.cli("SELECT k,sum(DISTINCT id) FROM t INDEXED BY ix GROUP BY k", error=True)

    def test_comparison_aggregate_layout(self):
        for layout in ("", "WITHOUT ROWID"):
            self.create(f"CREATE TABLE t(s TEXT,x INTEGER,y REAL,id INTEGER PRIMARY KEY) {layout}", 512,
                        [("a", 1, 1.0, 4), ("A", None, -1.5, 2), (None, 4, 2.5, 3), ("a", 2, None, 1)])
            self.compare("SELECT s,sum(x<id),count(y<1.5),avg(y>x),total(y>x),sum(y>x) FILTER (WHERE id<=3) "
                         "FROM t GROUP BY s ORDER BY s",
                         "SELECT sum(s LIKE 'a'),count(s='a'),sum(id IN (2,3,NULL)),count(id=1) FROM t",
                         "SELECT sum(id>1),sum(id>2),sum(id>1) FILTER (WHERE id<3),sum(x IS NULL) FROM t")
            self.compare("SELECT count(DISTINCT x=1),sum(DISTINCT s LIKE 'a'),avg(DISTINCT y>x) FROM t")
            for expr in ("sum(s>2)", "count(x=s)", "sum(id>0 OR x=1)", "count(DISTINCT missing=1)",
                         "sum(unknown>1)", "count(id>0) FILTER (WHERE unknown>0)", "sum(id>1) OVER ()+sum(id>1)"):
                self.cli(f"SELECT {expr} FROM t LIMIT 0", error=True)

    def test_ordered_where(self):
        rows = [(i, "x", k) for i, k in enumerate([1, 1.0, 2, 2.0, 3, None, 4, 5]*100, -401)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s,k); CREATE INDEX ix ON t(k)", 512, rows)
        guards = ("k BETWEEN 1 AND 5 AND id BETWEEN -20 AND 8",
                  "rowid>0 AND k BETWEEN 1 AND 5 AND _rowid_<=2",
                  "k BETWEEN 1 AND 5 AND (id<-30 OR id>40)",
                  "k IN (1,2,NULL,1) AND id BETWEEN -8 AND 5",
                  "k IS NULL AND id<0", "k=2 AND id IS NULL",
                  "k BETWEEN 5 AND 1 AND id>0", "k BETWEEN 1 AND NULL AND id>0")
        for hint, guard in itertools.product(("", "INDEXED BY ix"), guards):
            table = f" FROM t {hint} WHERE {guard} GROUP BY k "
            for order in ("k", "k DESC", "n DESC,k"):
                self.compare("SELECT k,count(*) AS n,count(k),min(id),max(id)" + table + "ORDER BY " + order,
                             "SELECT k,count(id) FILTER (WHERE id>2) AS n" + table +
                             "HAVING count(*)>0 ORDER BY " + order + " LIMIT 2 OFFSET 1")
            self.compare("SELECT k,count(*),lag(count(*)) OVER (ORDER BY k)" + table + "ORDER BY k DESC")

    def test_ordered_where_fallback(self):
        # SQLite can convert OR to rowid IN. Sorting the table instead of
        # walking the index backwards can make the group key 1 instead of 1.0.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s,k); CREATE INDEX ix ON t(k)", 512,
                    [(1, "x", 1), (2, "y", 1.0), (3, "x", 2)])
        for guard in ("k BETWEEN 0 AND 2 AND (id=1 OR id=2)", "k BETWEEN 0 AND 2 AND id IN (1,2)",
                      "k BETWEEN 1 AND 2 OR id=3", "k BETWEEN 1 AND 2 AND s='x'"):
            sql = "SELECT k,count(*) FROM t {} WHERE " + guard + " GROUP BY k ORDER BY k DESC"
            self.compare(sql.format(""))
            self.cli(sql.format("INDEXED BY ix"), error=True)

    def test_ordered_rowid_shadow(self):
        # Only the real rowid is non-null. A column named rowid or a
        # non-alias primary key does not refer to the index suffix.
        self.create("CREATE TABLE t(id INT PRIMARY KEY,rowid,k); CREATE INDEX ix ON t(k);", 512,
                    [(None, 10, None), (40, None, None), (9, 40, "a")])
        self.compare("SELECT k,count(oid),min(_rowid_),max(oid) FROM t INDEXED BY ix GROUP BY k",
                     "SELECT k,count(rowid),count(id),min(id),max(rowid) FROM t GROUP BY k ORDER BY k")
        self.compare("SELECT k,count(DISTINCT oid) FROM t INDEXED BY ix GROUP BY k ORDER BY k",
                     "SELECT count(DISTINCT id),count(DISTINCT rowid),count(DISTINCT oid) FROM t")
        for expr in ("count(id)", "count(rowid)", "min(rowid)", "max(id)", "count(DISTINCT rowid)",
                     "min(oid) FILTER (WHERE id>0)", "sum(oid)"):
            self.cli(f"SELECT k,{expr} FROM t INDEXED BY ix GROUP BY k", error=True)
        base = "SELECT k,count(oid),max(oid) FROM t INDEXED BY ix "
        self.cli(base + "WHERE k>8 AND k<10 GROUP BY k", error=True)
        self.compare(base + "GROUP BY k HAVING max(oid)>0 ORDER BY k")
        for condition in ("max(id)>0", "min(rowid)>0", "max(k)>0"):
            self.cli("SELECT count(*) FROM t HAVING " + condition, error=True)

    def test_having_null(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,v INTEGER); CREATE INDEX ix ON t(k)",
                    512, [(-2, None, 2), (1, 1, None), (2, 1, None), (3, 2, 1), (4, 2, None), (5, 3, 2)])
        for test in ("IS NULL", "IS NOT NULL", "ISNULL", "NOTNULL", "NOT NULL"):
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                source = f" FROM t {hint} GROUP BY k HAVING "
                self.compare("SELECT k,min(id) FILTER (WHERE id>2) AS lo" + source +
                             f"lo {test} AND max(id) IS NOT NULL ORDER BY k DESC LIMIT 2 OFFSET 1",
                             "SELECT k,max(rowid) FILTER (WHERE rowid<0) AS hi" + source +
                             f"hi {test} ORDER BY k")
            self.compare(f"SELECT k,sum(v) AS s FROM t GROUP BY k HAVING s {test} ORDER BY k",
                         f"SELECT k,count(*) FROM t GROUP BY k HAVING avg(v) {test} ORDER BY k",
                         f"SELECT k,count(*) FROM t GROUP BY k HAVING count(*) / 0 {test} ORDER BY k",
                         f"SELECT min(id),count(*) FROM t WHERE id>9 HAVING min(id) {test}",
                         f"SELECT count(*) FROM t WHERE id>9 HAVING count(*) {test}",
                         f"SELECT sum(v) FROM (SELECT v FROM t LIMIT 0) q HAVING sum(v) {test}")
        self.compare("SELECT min(id) AS lo FROM t HAVING lo IS NULL OR count(*)>0")
        for condition in ("lo IS", "lo IS NOT", "lo IS ?", "lo NOT NULL NULL", "lo IS NULL OR count(*)>"):
            self.cli("SELECT min(id) AS lo FROM t HAVING " + condition, error=True)

    def test_hidden_filters(self):
        # Extend Turso's two HAVING conditions. Every occurrence reads
        # the same input rows but each FILTER qualifies its own subset.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)",
                    512, [(-2**63, None, 2), (1, 1, None), (2, 1, None), (3, 2, 1),
                          (4, 2, 2), (5, 3, 0), (6, 3, 7), (2**63-1, 4, 1)])
        self.compare("SELECT k,count(*) FROM t GROUP BY k ORDER BY count(*) FILTER (WHERE v>1),k")
        for hint, cutoff in itertools.product(("", "INDEXED BY ix", "NOT INDEXED"), ("NULL", "-1", "1", "4", "8")):
            src = f" FROM t {hint} GROUP BY k"
            early, late = (f"FILTER (WHERE id{op}{cutoff})" for op in ("<=", ">"))
            self.compare(
                "SELECT k" + src + f" HAVING min(id) {late} IS NULL ORDER BY k",
                "SELECT k,count(*) AS n" + src + f" HAVING count(*) {early}>0 AND count(*) {late}>0 ORDER BY k",
                f"SELECT k,count(*) {early} AS n" + src + f" HAVING count(*) {late} IN (1,2) AND n=0 ORDER BY k",
                "SELECT k,count(*)" + src + f" ORDER BY count(*) {late} DESC,k LIMIT 2 OFFSET 1",
                "SELECT k" + src + f" HAVING count(DISTINCT k) {early}>=0 ORDER BY min(id) {late},k",
                "SELECT k,max(id)" + src + f" HAVING max(id) {early} IS DISTINCT FROM 2 ORDER BY k",
                "SELECT k" + src + f" HAVING count(*) {late}=0 ORDER BY count(*) {early} DESC,k")
        self.compare(
            "SELECT k,count(*) OVER () FROM t GROUP BY k HAVING count(*) FILTER (WHERE id>1)>0 ORDER BY k",
            "SELECT k FROM t GROUP BY k HAVING avg(v) FILTER (WHERE v>0) BETWEEN 1.5 AND 4 ORDER BY k",
            "SELECT k,sum(v) FROM t GROUP BY k HAVING sum(v) FILTER (WHERE v>0)+1>1 "
            "ORDER BY total(v) FILTER (WHERE id<=5) DESC,k",
            "SELECT count(*) FROM t WHERE id=0 HAVING min(id) FILTER (WHERE id<0) IS NULL",
            "SELECT count(*) FROM t WHERE id=0 HAVING count(*) FILTER (WHERE id>0)>0",
            "SELECT count(*) FROM (SELECT id FROM t LIMIT 0) q HAVING count(*) FILTER (WHERE id>1)=0",
            "SELECT k FROM t AS a GROUP BY k HAVING count(*) FILTER (WHERE a.id>1)>0 ORDER BY k")

    def test_hidden_extremum_key(self):
        # Integer 1 and REAL 1.0 form one group. SQLite visits the aggregates
        # in ORDER BY before HAVING even though it binds the parameters later.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k); CREATE INDEX ix ON t(k)",
                    512, [(1, 1), (2, 1.0), (3, 2.0), (4, 2), (5, None)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            source = f" FROM t {hint} GROUP BY k "
            for first, last in (("min(id)", "max(id)"), ("max(id)", "min(id)")):
                self.compare(
                    "SELECT k" + source + f"HAVING {first}>0 ORDER BY {last}",
                    "SELECT k" + source + f"HAVING {first} FILTER (WHERE id>0)>0 ORDER BY {last} FILTER (WHERE id>0)",
                    "SELECT k" + source + f"HAVING {first} FILTER (WHERE NULL) IS NULL ORDER BY {last}",
                    "SELECT k" + source + f"HAVING {last}>0 AND {first}>0 ORDER BY {first}",
                    "SELECT k" + source + f"HAVING {last}>0 AND {first}>0 ORDER BY {first},{last}",
                    f"SELECT k,{first}" + source + f"HAVING {last}>0 ORDER BY {first}",
                    "SELECT k,count(*) OVER ()" + source +
                    f"HAVING {first} FILTER (WHERE id>0)>0 ORDER BY {last},k",
                    f"SELECT k,lag({last}) OVER (ORDER BY k)" + source + f"HAVING {first}>0 ORDER BY k",
                    f"SELECT k,lag({last}) OVER (ORDER BY k)" + source +
                    f"HAVING {first}>0 ORDER BY lag({first}) OVER (ORDER BY k),k",
                    f"SELECT k,lag({last}) OVER (ORDER BY {first})" + source + f"HAVING {first}>0 ORDER BY k",
                    f"SELECT k,lag({last}) OVER (ORDER BY k),lag({first}) OVER (ORDER BY k DESC)" +
                    source + f"HAVING {last}>0 ORDER BY k",
                    f"SELECT k,lag({first}) OVER (ORDER BY k)" + source +
                    f"HAVING {first}>0 AND {last}>0 ORDER BY k")

    def test_hidden_filter_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v)", 512, [(1, 1, 2**63-1), (2, 1, 1)])
        for clause in ("HAVING count(*) FILTER (WHERE n>0)>0", "ORDER BY count(*) FILTER (WHERE n>0)",
                       "HAVING count(*) FILTER (id>0)>0", "HAVING n FILTER (WHERE id>0)>0",
                       "HAVING count(*) FILTER (WHERE id>0) FILTER (WHERE id<3)>0",
                       "HAVING count(*) FILTER (WHERE count(*)>0)>0", "HAVING min(k) FILTER (WHERE id>0)>0",
                       "ORDER BY count(*) FILTER (WHERE missing>0)", "ORDER BY max(v) FILTER (WHERE id>0)",
                       "HAVING min(id) FILTER (WHERE id>0)>0 ORDER BY min(id) FILTER (WHERE id>1)"):
            self.cli(f"SELECT k,count(*) AS n FROM t GROUP BY k {clause} LIMIT 0", error=True)
        self.compare("SELECT k FROM t GROUP BY k HAVING sum(v) FILTER (WHERE id=2)>0 ORDER BY k")
        for clause in ("HAVING sum(v) FILTER (WHERE id>0)>0", "ORDER BY sum(v) FILTER (WHERE id>0)"):
            sql = f"SELECT k FROM t GROUP BY k {clause}"
            with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
                db.execute(sql).fetchall()
            self.assertIn("overflow", self.cli(sql, error=True))

    def test_having_pairs(self):
        # Turso's grouped HAVING fixture uses two aggregate tests. Compare
        # the aggregates directly, including two filters on the same input.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)",
                    512, [(-2**63, None, -1), (1, 1, None), (2, 1.0, 5), (3, 2.0, None), (4, 2, None),
                          (5, 3, 4), (6, 3, 5), (2**53+1, 4, float(2**53)), (2**63-1, 5, 0)])
        for op in ("=", "==", "!=", "<>", ">", ">=", "<", "<=", "IS", "IS NOT",
                   "IS DISTINCT FROM", "IS NOT DISTINCT FROM"):
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                src = f" FROM t {hint} GROUP BY k HAVING "
                self.compare(
                    "SELECT k,count(*) AS n" + src + f"n {op} count(k) ORDER BY k",
                    "SELECT k" + src + f"count(*) FILTER (WHERE id<=3) {op} count(*) FILTER (WHERE id>3) ORDER BY k",
                    "SELECT k,count(*) OVER ()" + src + f"min(id) {op} max(id) ORDER BY k DESC LIMIT 3 OFFSET 1",
                    "SELECT k,min(id) FILTER (WHERE id>2) AS lo,max(id) FILTER (WHERE id<6) AS hi" +
                    src + f"lo {op} hi AND count(*)>=1 ORDER BY k")
            self.compare(
                f"SELECT k FROM t GROUP BY k HAVING count(*) {op} count(v) ORDER BY k",
                f"SELECT k,avg(v) AS mean FROM t GROUP BY k HAVING sum(v) {op} mean ORDER BY k",
                f"SELECT k,count(*) AS n FROM t GROUP BY k HAVING n*2 {op} count(v)+1 ORDER BY k",
                f"SELECT k,sum(v)+1 AS s FROM t GROUP BY k HAVING sum(v) {op} s ORDER BY k",
                f"SELECT k FROM t GROUP BY k HAVING min(id) {op} avg(v) ORDER BY k",
                f"SELECT count(*) FROM t WHERE id=8 HAVING sum(v) {op} avg(v)",
                f"SELECT sum(v),total(v) FROM t WHERE id=8 HAVING count(*) {op} total(v)",
                f"SELECT k FROM (SELECT k,v FROM t LIMIT 8) q GROUP BY k HAVING count(*) {op} count(v) ORDER BY k")
        self.compare("SELECT k,count(*) AS n FROM t GROUP BY k HAVING count(DISTINCT k)<n "
                     "AND n>count(v) AND min(id) IS NOT max(id) ORDER BY n DESC,k",
                     "SELECT k,lag(count(*)) OVER (ORDER BY k) AS prev,count(v) AS present "
                     "FROM t GROUP BY k HAVING count(*)>present ORDER BY k")

    def test_having_pair_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v)", rows=[(1, 1, 2**63-1), (2, 1, 1)])
        for rhs in ("k", "v", "t.id", "rowid", "min(v)", "max(k)", "sum(missing)", "sum(v) AS x",
                    "count(*) FILTER (WHERE n>0)", "count(*) OVER ()", "group_concat(v)", "(SELECT count(*) FROM t)",
                    "count(*) + count(*)", "count(*)=count(v)", "count(*) OR n=", "count(*) COLLATE NOCASE"):
            self.cli(f"SELECT k,count(*) AS n FROM t GROUP BY k HAVING n > {rhs} LIMIT 0", error=True)
        for alias in ("count(*) AS k", "v AS a", "group_concat(v) AS a", "row_number() OVER (ORDER BY k) AS a"):
            name = "k" if alias.endswith(" AS k") else "a"
            self.cli(f"SELECT k,{alias} FROM t GROUP BY k HAVING count(*) IS {name} LIMIT 0", error=True)
        bounded = "SELECT count(*) FROM t HAVING count(*)<avg(v)"
        self.assertIn("AVG integer bound", self.cli(bounded, error=True))
        sql = "SELECT k FROM t GROUP BY k HAVING count(*)<0 AND count(*)>sum(v)"
        with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
            db.execute(sql).fetchall()
        self.assertIn("overflow", self.cli(sql, error=True))

    def test_having_alternatives(self):
        # FALSE and NULL both try the next OR arm, including after BETWEEN.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)", 512,
                    [(-10, None, None), (1, 1, None), (2, 1, 3), (3, 2, 2), (4, 2, 2), (5, 3, -1), (6, 4, None)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            source = f" FROM t {hint} GROUP BY k HAVING "
            for predicate in ("n=count(k) OR n>0 AND max(id)<0",
                              "n>0 AND min(id)=1 OR n=1 AND max(id)>0",
                              "min(id) FILTER (WHERE id>3) IS NULL OR n>1",
                              "min(id) FILTER (WHERE id>3)=max(id) OR n=2",
                              "(n=0 OR n=1) AND n<2", "n=1 OR (n=2 AND n<3)",
                              "n IN (NULL,2) OR min(id)<0 OR n NOT BETWEEN NULL AND 0",
                              "n BETWEEN 2 AND 4 AND max(id)>2 OR n=1 AND min(id)>0",
                              "count(*) FILTER (WHERE id<=3)>0 OR count(*) FILTER (WHERE id>3)>0",
                              " OR ".join(f"n={n}" for n in range(8))):
                self.compare("SELECT k,count(*) AS n" + source + predicate + " ORDER BY k",
                             "SELECT k,count(*) OVER () AS kept,count(*) AS n" + source + predicate +
                             " ORDER BY k DESC LIMIT 2 OFFSET 1")
        self.compare("SELECT k,count(*) AS n,count(v) AS m FROM t GROUP BY k HAVING n=m OR m=0 ORDER BY k",
                     "SELECT count(*) FROM t WHERE id>100 HAVING sum(v)>0 OR count(*)=0",
                     "SELECT count(*) FROM t WHERE id>100 HAVING count(*)>0 OR sum(v)>0",
                     "SELECT k FROM (SELECT k,v FROM t LIMIT 6) q GROUP BY k "
                     "HAVING sum(v) IS NULL OR sum(v)>count(v) ORDER BY k",
                     "SELECT k FROM t GROUP BY k HAVING (k || min(v)) LIKE '1%' OR count(*)=1 ORDER BY k")
        for expr in ("OR n=0", "n=0 OR OR n>1", "n=1 OR AND n=2", "n=1 OR k=3", "n=1 OR n BETWEEN 1 OR 2",
                     "(n=0 OR n=1 AND n<2", "n=1 OR (n=2 AND n<3))", "n=1 OR n=0 AND n>2 OR",
                     " OR ".join(["n=1"] * 9), "n=1 OR " + " AND ".join(["n=1"] * 8)):
            self.cli("SELECT k,count(*) AS n FROM t GROUP BY k HAVING " + expr + " LIMIT 0", error=True)

    def test_having_parentheses(self):
        # Adapt Turso's nested-parens-and-inside-or regression to grouped rows.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)", 512,
                    [(1, None, None), (2, 1, 1), (3, 1, None), (4, 2, 1), (5, 2, 2), (6, 3, -1), (7, 4, None)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            base = f" FROM t {hint} GROUP BY k HAVING "
            for expr in ("((((min(id)!=5) AND (min(id)=5 OR n>0)) OR n=0) AND (min(id)=6 OR n<0))",
                         "(n=2 OR min(id)<0) AND (max(id)>4 OR count(k)=0)",
                         "NOT (n=2 OR (NOT min(id)<4 AND count(k)>0))",
                         "NOT (n IN (NULL,2) AND (min(id)<4 OR n=2))",
                         "NOT (n BETWEEN NULL AND 1 OR count(k) IS 0)",
                         "NOT NOT (min(id) FILTER (WHERE id>4) BETWEEN 4 AND 6 OR n=2)",
                         "NOT (min(id) FILTER (WHERE id>4) = max(id) OR n<>1)",
                         "NOT (min(id) FILTER (WHERE id>4) IS max(id) AND (count(k)=0 OR n=1))",
                         "(n>0 OR n>1) AND (n=1 OR n=2) AND (n=0 OR n=1) AND (n<2 OR n=3)"):
                self.compare("SELECT k,count(*) AS n" + base + expr + " ORDER BY k",
                             "SELECT k,count(*) OVER () AS kept,count(*) AS n" + base + expr +
                             " ORDER BY k DESC LIMIT 2 OFFSET 1")
        self.compare("SELECT k FROM t GROUP BY k HAVING NOT ((k || count(*)) LIKE '1%' OR count(v)=0) ORDER BY k",
                     "SELECT k FROM t GROUP BY k HAVING (k || count(*) LIKE '1%' OR count(v)=0) ORDER BY k",
                     "SELECT k,k || count(*) AS tag FROM t GROUP BY k HAVING NOT (tag GLOB '2*' AND count(v)>0) ORDER BY k",
                     "SELECT count(*) FROM t WHERE id>99 HAVING NOT (sum(v)>0 OR count(*)>0)",
                     "SELECT count(*) FROM t WHERE id>99 HAVING NOT (sum(v)>0 AND count(*)>0)",
                     "SELECT k FROM (SELECT k,v FROM t LIMIT 6) q GROUP BY k "
                     "HAVING NOT (sum(v) IS NULL OR (sum(v)<0 AND count(v)=1)) ORDER BY k")
        for label in ("(k || count(*))", "k || count(*)"):
            self.compare(f"SELECT k FROM t GROUP BY k HAVING ({label} LIKE '1%' AND count(*)=2) ORDER BY k")

    def test_having_nesting_limits(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k)", 512, [(1, 1), (2, 1)])
        query = "SELECT k,count(*) AS n FROM t GROUP BY k HAVING "
        self.compare(query + "(" * 16 + "n=2" + ")" * 16, query + "NOT " * 16 + "n=2")
        for expr in ("()", "(NOT)", "n>0 AND ()", "(n>0 OR )", "NOT (n=2 AND)", "(n=2) (n=2)",
                     "(n>0 OR (n=1 AND missing=2))", "n>0 OR NOT (n>0 OR k=2)", "(n=2) IS TRUE",
                     "n>0 OR ((n>0) AND n IN (1,))", "n>0 OR NOT (count(*) OVER ()=1)",
                     "(" * 17 + "n=2" + ")" * 17, "NOT " * 17 + "n=2",
                     " OR ".join(["(n>0 AND n<3)"] * 4) + " OR NOT (n=1)"):
            self.cli(query + expr + " LIMIT 0", error=True)

    def test_having_alternative_overflow(self):
        # All aggregates finish before testing the first arm, even if it wins.
        self.create("CREATE TABLE t(k,v)", rows=[(1, 2**63-1), (1, 1)])
        for expr in ("count(*)>0 OR sum(v)>0", "NOT (count(*)=0 AND (sum(v)>0 OR count(*)>1))"):
            sql = "SELECT k FROM t GROUP BY k HAVING " + expr
            with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
                db.execute(sql).fetchall()
            self.assertIn("overflow", self.cli(sql, error=True))

    def test_having_identity(self):
        # Move Turso's IS NULL and IS NOT NULL checks to the result of a
        # FILTER. DISTINCT FROM flips IS, including when both sides are NULL.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)",
                    512, [(-2**63, None, 2), (1, 1, None), (2, 1, None), (3, 2, 1), (4, 2, 2),
                          (2**53+1, 3, 2), (2**63-1, 4, 5)])
        for op, arg in itertools.product(("IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM"),
                                         ("NULL", "0", "1", "1.5", "3.0", "-9223372036854775808.0",
                                          "9007199254740992.0", "9007199254740993", "9223372036854775807")):
            test = f"{op} {arg}"
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                source = f" FROM t {hint} GROUP BY k HAVING "
                self.compare("SELECT k,min(id) FILTER (WHERE id>2) AS lo" + source +
                             f"lo {test} AND count(*) IS NOT 0 ORDER BY k DESC LIMIT 2 OFFSET 1",
                             "SELECT k,count(*)" + source + f"min(id) {test} ORDER BY k")
            self.compare(f"SELECT k,avg(v) AS a FROM t GROUP BY k HAVING a {test} ORDER BY k",
                         f"SELECT k,count(*),count(*) OVER () FROM t GROUP BY k HAVING sum(v)/2 {test} ORDER BY k",
                         f"SELECT min(id) FROM t WHERE id=9 HAVING min(id) {test}",
                         f"SELECT count(*) FROM (SELECT k FROM t LIMIT 0) q HAVING count(*) {test}")

    def test_having_text_keys(self):
        # Move the name list in Turso's grouped alias case into HAVING.
        keys = [None, "", "0", "00", "A", "a", "a ", "a\0b", "a\0c", "É", "é", "雪🪐", "O'Brien", "z"*1400]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v VARCHAR(30)); CREATE INDEX ix ON t(k)",
                    512, [(i, k, keys[i//len(keys)]) for i, k in enumerate(keys*len(keys))])
        self.assertEqual(self.file.read_bytes()[1024], 2)  # interior index page
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            source = f" FROM t {hint} GROUP BY k HAVING "
            for test in ("k='a'", "t.k=='0'", "k<>''", "k!='É'", "k IS NULL", "k NOTNULL", "k IS NOT 'A'",
                         "k IS DISTINCT FROM 'a '", "k IS NOT DISTINCT FROM ''", "k<>NULL", "NOT (k=NULL)",
                         "k IN ()", "k NOT IN ()", "k IN ('a','A','a',NULL)", "k NOT IN ('a',NULL)",
                         "k LIKE 'a%'", "k NOT GLOB '[a-z]*'", "k LIKE NULL", "NOT (k GLOB 'A' OR k='a')",
                         "k LIKE '雪_' AND count(*)>2", "k IS NULL OR k='O''Brien'"):
                self.compare("SELECT k,count(*)" + source + test + " ORDER BY k DESC",
                             "SELECT min(id)" + source + test + " ORDER BY k",
                             "SELECT k,count(*) OVER () AS kept" + source + test + " ORDER BY k LIMIT 5 OFFSET 1")
            self.compare(f"SELECT k AS name,count(*) AS n FROM t {hint} GROUP BY name "
                         "HAVING name IN ('A','a','a ') AND n>=10 ORDER BY name",
                         f"SELECT k AS x FROM t {hint} GROUP BY 1 HAVING x IS NULL OR k='' ORDER BY x",
                         f"SELECT count(*) AS k FROM t {hint} GROUP BY t.k HAVING k='A' ORDER BY t.k")
        for op in ("=", "<>", "<", "<=", ">", ">=", "IS", "IS NOT", "IS DISTINCT FROM"):
            self.compare(f"SELECT k,v,count(*) FROM t GROUP BY v,k HAVING k {op} v ORDER BY k,v",
                         f"SELECT count(*) FROM t GROUP BY k,v HAVING NOT (v {op} k) ORDER BY k,v")
        self.compare("SELECT k FROM (SELECT k FROM t ORDER BY id LIMIT 24) q GROUP BY k HAVING k LIKE 'A%' ORDER BY k",
                     "SELECT a.k,count(*) FROM t a JOIN t b ON a.id=b.id GROUP BY a.k HAVING a.k='A' ORDER BY a.k")
        values = ",".join(["'a'"]*64)
        self.compare(f"SELECT k FROM t GROUP BY k HAVING k IN ({values})")
        self.cli(f"SELECT k FROM t GROUP BY k HAVING k IN ({values},NULL) LIMIT 0", error=True)

    def test_text_ranges(self):
        # A failed comparison wins even if the other endpoint is NULL.
        # Use the same ranges on rows, on grouped aliases and inside FILTER.
        keys = [None, "", "0", "00", "A", "a", "a ", "a\0b", "a\0c", "É", "é", "雪🪐", "z"*1800]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT); CREATE INDEX ix ON t(k)",
                    512, list(enumerate(keys*3)))
        for test in ("{}<'a'", "{}<='a'", "{}>'a'", "{}>='a'", "{}<NULL", "{}>NULL",
                     "{} BETWEEN 'A' AND 'a'", "{} BETWEEN 'a' AND 'a'", "{} BETWEEN 'a' AND 'A'",
                     "{} BETWEEN '' AND 'é'", "{} NOT BETWEEN 'a' AND 'é'", "{} NOT BETWEEN NULL AND 'a'",
                     "{} NOT BETWEEN 'a' AND NULL", "NOT ({} BETWEEN NULL AND NULL)", "NOT ({} BETWEEN 'a' AND NULL)"):
            expr = test.format("k")
            self.compare(f"SELECT id,k FROM t WHERE {expr} ORDER BY k,id",
                         f"SELECT count(*) FILTER (WHERE {expr}),count(*) FILTER (WHERE NOT ({expr})) FROM t")
            outer = f"SELECT id FROM (SELECT id,k FROM t ORDER BY id LIMIT 20) q WHERE {expr} ORDER BY id"
            self.compare(outer)
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                source = f" FROM t {hint} GROUP BY k HAVING "
                self.compare("SELECT k AS s,count(*) AS n" + source + test.format("s") + " AND n>=2 ORDER BY s",
                             "SELECT min(id)" + source + "NOT (" + expr + ") OR k IS NULL ORDER BY k DESC")
        self.compare("SELECT k FROM t WHERE NOT (k BETWEEN NULL AND 'a' OR k='é') ORDER BY k",
                     "SELECT a.id,b.k FROM t a LEFT JOIN t b ON a.id=b.id AND b.k BETWEEN 'A' AND 'é' ORDER BY a.id",
                     "SELECT k,count(*) FROM t WHERE k>='a' GROUP BY k HAVING k<'雪' ORDER BY k")

    def test_text_range_errors(self):
        self.create("CREATE TABLE t(k TEXT,b BLOB,i INTEGER,n TEXT COLLATE NOCASE,r TEXT COLLATE RTRIM)")
        for test in ("k<1", "k>=1.5", "k<x'61'", "k NOT BETWEEN 1 AND 'a'", "k BETWEEN 'a' AND x'62'",
                     "k BETWEEN 'a' OR 'b'", "k BETWEEN 'a' AND", "k BETWEEN 'a' AND k",
                     "b<'a'", "i>'1'", "n>'a'", "r BETWEEN 'a' AND 'b'"):
            for clause in ("WHERE", "GROUP BY k HAVING"):
                self.cli(f"SELECT k FROM t {clause} {test} LIMIT 0", error=True)
        self.create("CREATE TABLE t(k TEXT); CREATE INDEX ix ON t(k)", 512, [(b"z",)])
        for expr in ("k>'a'", "k NOT BETWEEN '' AND 'a'"):
            self.assertIn("stored text", self.cli(f"SELECT k FROM t WHERE {expr}", error=True))
            for hint in ("INDEXED BY ix", "NOT INDEXED"):
                sql = f"SELECT k FROM t {hint} GROUP BY k HAVING {expr} ORDER BY k"
                self.assertIn("text group key", self.cli(sql, error=True))

    def test_having_text_key_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v TEXT,i INTEGER,b BLOB)", 512,
                    [(1, "1", "", 1, b"1")])
        for test in ("k", "k+0=1", "k=1", "k=1.5", "k IS FALSE", "k IS 1", "k IN (NULL,1)", "k=x'31'",
                     "k<>x'31'", "k IS x'31'", "k IN ('1',x'31')", "k LIKE x'31'", "k>count(*)",
                     "count(*)>k", "v='1'", "k=v", "k=i", "i IS k", "k BETWEEN 'a' AND 1",
                     "k IN (SELECT v FROM t)", "k LIKE 'q' ESCAPE '__'"):
            self.cli("SELECT k FROM t GROUP BY k,i HAVING " + test + " LIMIT 0", error=True)
        self.cli("SELECT b FROM t GROUP BY b HAVING b=x'31' LIMIT 0", error=True)
        for collation in ("NOCASE", "RTRIM"):
            self.create(f"CREATE TABLE t(k TEXT COLLATE {collation})")
            self.cli("SELECT k FROM t GROUP BY k HAVING k='a' LIMIT 0", error=True)
        self.create("CREATE TABLE t(k TEXT); CREATE INDEX ix ON t(k)", 512,
                    [(None,), ("",), ("a",), (b"a",)])
        for hint in ("INDEXED BY ix", "NOT INDEXED"):
            for test in ("k='a'", "k IS NULL", "k LIKE '%'", "k IN ('a',NULL)"):
                sql = f"SELECT k FROM t {hint} GROUP BY k HAVING {test} ORDER BY k LIMIT 1"
                self.assertIn("text group key", self.cli(sql, error=True))

    def test_having_group_keys(self):
        # Turso collects hidden GROUP BY expressions for HAVING too.
        # Projection order and names need not match the grouping slots.
        keys = [None, -2**63, -1, 0, 1, 2, 2, 2.5, 2**53+1, 2**63-1]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,v INTEGER); CREATE INDEX ix ON t(k)", 512,
                    [(i, k, i%3) for i, k in enumerate(keys*15)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            source = f" FROM t {hint} GROUP BY k HAVING "
            for test in ("k>=2 AND count(*)>=15", "t.k IS NULL OR k=-1", "NOT k", "k IS TRUE",
                         "k NOT BETWEEN 0 AND 2", "k IN (-1,NULL,2.5)", "NOT (k>=2 OR k IS NULL)",
                         "k > 9007199254740992", "k < count(*)", "count(*) > k", "count(*) IS NOT k",
                         "min(id) FILTER (WHERE id>5) IS k", "k+1>=count(*)-1"):
                self.compare("SELECT k,count(*)" + source + test + " ORDER BY k DESC",
                             "SELECT count(*)" + source + test + " ORDER BY k",
                             "SELECT k,count(*) OVER () AS kept" + source + test + " ORDER BY k LIMIT 4 OFFSET 1")
            self.compare(f"SELECT k AS a,count(*) AS n FROM t {hint} GROUP BY a HAVING a<n ORDER BY a",
                         f"SELECT k AS a FROM t {hint} GROUP BY 1 HAVING k=2 OR a IS NULL ORDER BY 1",
                         f"SELECT count(*) AS k FROM t {hint} GROUP BY t.k HAVING k>2 ORDER BY t.k")
        self.compare("SELECT v,count(*) FROM t GROUP BY k,v HAVING k>v OR v=0 ORDER BY k,v",
                     "SELECT k,v FROM t GROUP BY v,k HAVING k=v ORDER BY k,v",
                     "SELECT a.k,count(*) FROM t a JOIN t b ON a.id=b.id GROUP BY a.k HAVING a.k>0 ORDER BY a.k",
                     "SELECT k,count(*) FROM t WHERE id<0 GROUP BY k HAVING k IS NULL",
                     "SELECT k FROM (SELECT k FROM t ORDER BY id LIMIT 12) q GROUP BY k HAVING k>=0 ORDER BY k")

    def test_having_group_key_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,v INTEGER,s TEXT,r REAL)", 512,
                    [(1, 1, 2, "1", 1.5)])
        for tail in ("GROUP BY k HAVING v>0", "GROUP BY k HAVING count(*)>v",
                     "GROUP BY k HAVING k.id>0", "GROUP BY s HAVING s=1", "GROUP BY r HAVING r>0",
                     "GROUP BY id HAVING id=1", "GROUP BY k HAVING k='1'", "HAVING k=1",
                     "GROUP BY k HAVING k IN ('a')", "GROUP BY k HAVING sum(v)>0 OR k=v"):
            self.cli("SELECT count(*) FROM t " + tail + " LIMIT 0", error=True)
        self.cli("SELECT a.k FROM t a JOIN t b ON a.id=b.id GROUP BY a.k HAVING k=1 LIMIT 0", error=True)
        for bad in ("bad", b"bad"):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER); CREATE INDEX ix ON t(k)",
                        512, [(1, 0), (2, bad)])
            for hint in ("INDEXED BY ix", "NOT INDEXED"):
                for test in ("k", "NOT k", "k=0", "count(*)<k", "k+1=0"):
                    sql = f"SELECT k FROM t {hint} GROUP BY k HAVING {test} ORDER BY k LIMIT 1"
                    self.assertIn("numeric group key", self.cli(sql, error=True))

    def test_having_truth(self):
        # As in Turso's IsTrue, IS TRUE uses nonzero truth. Ordinary
        # equality to TRUE still compares to the integer 1.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)", 512,
                    [(-3, None, None), (-1, 1, -2), (0, 2, 0), (1, 3, 1), (2, 3, 1), (3, 4, 0.25),
                     (4, 4, -0.25), (5, 5, -0.25), (6, 6, 1)])
        for test in ("{}", "NOT {}", "NOT NOT {}", "{} IS TRUE", "{} IS NOT TRUE", "{} IS FALSE",
                     "{} IS NOT FALSE", "NOT ({} IS FALSE)", "{} IS DISTINCT FROM TRUE",
                     "{} IS NOT DISTINCT FROM FALSE", "{} = TRUE", "{} <> FALSE", "{} IN (TRUE,FALSE)",
                     "{} NOT BETWEEN FALSE AND TRUE", "NOT ({} OR count(*)=2)"):
            self.compare("SELECT k,sum(v) AS s FROM t GROUP BY k HAVING " + test.format("s") + " ORDER BY k",
                         "SELECT k FROM t GROUP BY k HAVING " + test.format("avg(v)") + " ORDER BY k",
                         "SELECT count(*) FROM t WHERE id>10 HAVING " + test.format("min(id)"),
                         "SELECT k FROM (SELECT k,v FROM t LIMIT 8) q GROUP BY k HAVING " +
                         test.format("total(v)") + " ORDER BY k")
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                source = f" FROM t {hint} GROUP BY k HAVING "
                self.compare("SELECT k,count(k) AS n" + source + test.format("n") + " ORDER BY k",
                             "SELECT k" + source + test.format("min(id) FILTER (WHERE id<5)") + " ORDER BY k",
                             "SELECT k,count(*) OVER () AS kept" + source +
                             test.format("count(*) FILTER (WHERE id>0)") + " ORDER BY k LIMIT 2 OFFSET 1")
        self.compare("SELECT count(*) FROM t HAVING count(*)-8", "SELECT k FROM t GROUP BY k HAVING NOT sum(v)/0",
                     "SELECT count(*) FROM t WHERE id>10 HAVING NOT count(*)",
                     "SELECT count(*) FROM t WHERE id>10 HAVING NOT sum(v)",
                     "SELECT count(*) FROM t WHERE id>10 HAVING sum(v) IS NOT TRUE")

    def test_having_truth_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v)", rows=[(1, 0, 1)])
        for expr in ("k", "id", "count(*) AS n", "count(*) IS NOT NOT TRUE", "count(*) IS TRUE FALSE",
                     "NOT group_concat(v)", "NOT max(v)", "count(*) > 1 IS TRUE", "count(*) OR missing"):
            self.cli("SELECT k FROM t GROUP BY k HAVING " + expr + " LIMIT 0", error=True)
        for name in ("true", "FaLsE"):
            for op in ("IS", "IS NOT", "IS DISTINCT FROM", "=", "<>"):
                having = f"HAVING count(*) {op} {name}"
                self.cli(f"SELECT count(*) AS {name} FROM t {having} LIMIT 0", error=True)
                # The inner name becomes column1. TRUE and FALSE in
                # the outer HAVING are constants again.
                query = f"SELECT count(*) FROM (SELECT k AS {name} FROM t) q {having}"
                self.compare(query, query + " LIMIT 0")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,TrUe,FALSE)", rows=[(1, 1, 0, 1)])
        for test in ("IS TRUE", "IS NOT FALSE", "=TRUE", "IN (TRUE,FALSE)", "BETWEEN FALSE AND TRUE"):
            self.cli(f"SELECT count(*) FROM t HAVING count(*) {test} LIMIT 0", error=True)
        self.compare("SELECT count(*) FROM t HAVING count(*)", "SELECT count(*) FROM t HAVING count(*) IS 1")

    def test_having_identity_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k, true, false)", 512, [(1, 1, 0, 1)])
        for test in ("IS DISTINCT", "IS NOT DISTINCT 1", "IS DISTINCT FROM", "IS NOT NOT 1",
                     "IS TRUE", "IS NOT FALSE", "IS '1'", "IS NOT x'01'", "IS DISTINCT FROM k",
                     "IS NOT DISTINCT FROM (SELECT id FROM t)", "IS 1 OR n IS", "LIKE NULL"):
            self.cli(f"SELECT count(*) AS n FROM t HAVING n {test} LIMIT 0", error=True)
        self.compare("SELECT count(*) AS n FROM t HAVING n IS 1 OR n IS 0")
        guard = " AND ".join(["n IS NOT NULL"] * 8)
        sql = "SELECT count(*) AS n FROM t HAVING " + guard
        self.compare(sql)
        self.cli(sql + " AND n IS NOT 0", error=True)

    def test_having_lists(self):
        # Move Turso's empty IN and NOT IN tests to completed aggregates.
        # An empty list decides even for a NULL from an empty FILTER.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)",
                    512, [(-2**63, None, -1), (0, 1, None), (1, 1, 5), (2, 2, 6),
                          (3, 2, 5), (4, 2, None), (2**53+1, 3, 1), (2**63-1, 3, 2)])
        for negate, items in itertools.product(("", "NOT "), (
                "", "NULL", "1", "NULL,1,1.0,2", "1,2,NULL", "2+1,1,5.5", "-9223372036854775808,9223372036854775807",
                "9007199254740992.0", "9007199254740993", ",".join(map(str, range(64))))):
            test = f"{negate}IN ({items})"
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                source = f" FROM t {hint} GROUP BY k HAVING "
                self.compare("SELECT k,count(*) AS n" + source + f"n {test} ORDER BY n DESC,k LIMIT 2 OFFSET 1",
                             "SELECT k,min(id) FILTER (WHERE id>1) AS next_id" + source +
                             f"next_id {test} AND count(*)>0 ORDER BY k DESC",
                             "SELECT k,count(*)" + source + f"min(id) {test} ORDER BY k",
                             "SELECT k,count(*)" + source + f"count(*)>=1 AND count(DISTINCT k) {test} ORDER BY k")
            self.compare(f"SELECT k,avg(v) FROM t GROUP BY k HAVING avg(v) {test} ORDER BY k",
                         f"SELECT k,sum(v) FROM t GROUP BY k HAVING sum(v)+1 {test} ORDER BY k",
                         f"SELECT count(*) FROM t WHERE id=7 HAVING sum(v) {test}",
                         f"SELECT count(*) FROM (SELECT k FROM t LIMIT 2) q HAVING count(*) {test}",
                         f"SELECT k,count(*) AS n,count(*) OVER () FROM t GROUP BY k HAVING n {test} ORDER BY k")

    def test_hidden_empty_list(self):
        # SQLite 3.46 folds the test to a constant, dropping the aggregate entirely.
        # Pin the 3.53 behavior even on hosts with the earlier optimizer.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v)", 512,
                    [(1, 1, 2**63-1), (2, 1.0, 1)])
        sql = "SELECT k,count(*) FROM t GROUP BY k HAVING min(id) FILTER (WHERE id>1) NOT IN ()"
        key, n = json.loads(self.cli(sql))
        self.assertEqual((key, n), (1.0, 2))
        self.assertIs(type(key), float)
        with closing(sqlite3.connect(self.file)) as db:
            kept = any(row[1] == "AggStep" and row[5] == "min(1)" for row in db.execute("EXPLAIN " + sql))
            ref, = db.execute(sql)
            self.assertEqual(ref, (1, 2))
            self.assertIs(type(ref[0]), float if kept else int)
            for test in ("NOT IN ()", "IN ()", "IN () OR count(*)=2"):
                overflow = "SELECT count(*) FROM t HAVING sum(v) " + test
                self.assertIn("overflow", self.cli(overflow, error=True))
                if kept:
                    with self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
                        db.execute(overflow).fetchall()
                else:
                    self.assertEqual(db.execute(overflow).fetchall(), [] if test == "IN ()" else [(2,)])

    def test_having_list_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v)", 512,
                    [(1, 1, 2**63-1), (2, 1, 1)])
        for condition in ("IN", "IN 2", "IN (1,)", "IN (1,,2)", "IN (k)", "IN (SELECT id FROM t)",
                          "NOT IN ('2')", "IN (NULL,x'32')", "IN ((1,2))", "IN (2) OR n IN (2,)",
                          "IN (" + ",".join(map(str, range(65))) + ")"):
            self.cli("SELECT count(*) AS n FROM t HAVING n " + condition + " LIMIT 0", error=True)
        self.compare("SELECT count(*) AS n FROM t HAVING n IN (2) OR n=2")
        for test in ("IN ()", "NOT IN (NULL)", "IN (1)"):
            sql = f"SELECT sum(v) FROM t HAVING count(*) {test}"
            with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
                db.execute(sql).fetchall()
            self.assertIn("overflow", self.cli(sql, error=True))

    def test_having_ranges(self):
        # Extend Turso's multiple HAVING conditions with a range. Only
        # its first AND belongs to BETWEEN. The next one starts a new test.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k)",
                    512, [(-2**63, None, -1), (0, 1, None), (1, 1, 5), (2, 2, 6),
                          (3, 2, 5), (4, 2, None), (2**53+1, 3, 1), (2**63-1, 3, 2)])
        for op in ("=", "==", "!=", "<>", ">", "<", ">=", "<="):
            self.compare(f"SELECT k,count(*) FROM t GROUP BY k HAVING count(*) {op} NULL ORDER BY k",
                         f"SELECT min(id) AS lo FROM t HAVING lo {op} NULL")
        for negation in ("", "NOT "):
            for interval in ("0 AND 2", "3 AND 1", "NULL AND NULL", "NULL AND 2", "1 AND NULL", "-1.5 AND 2.5",
                             "-9223372036854775808 AND 9223372036854775807", "9007199254740992.0 AND 9007199254740992"):
                test = f"{negation}BETWEEN {interval}"
                for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                    src = f" FROM t {hint} GROUP BY k HAVING "
                    self.compare("SELECT k,min(id) FILTER (WHERE id>1) AS first_id" + src +
                                 f"first_id {test} AND count(*)>=1 ORDER BY k DESC LIMIT 2 OFFSET 1",
                                 "SELECT k,count(DISTINCT id) AS n" + src +
                                 f"n {test} AND count(DISTINCT k) BETWEEN 0 AND 1 ORDER BY k",
                                 "SELECT k,count(*)" + src + f"min(id) {test} ORDER BY k")
                self.compare(f"SELECT k,count(*) FROM t GROUP BY k HAVING count(*)>=1 AND avg(v) {test} ORDER BY k",
                             f"SELECT k,sum(v) FROM t GROUP BY k HAVING sum(v)+1 {test} ORDER BY k",
                             f"SELECT count(*) FROM t WHERE id=7 HAVING count(*) {test}",
                             f"SELECT count(*) FROM (SELECT k FROM t LIMIT 2) q HAVING count(*) {test}")
        for condition in ("n BETWEEN", "n BETWEEN 1", "n BETWEEN NULL AND", "n BETWEEN NULL OR 1",
                          "n NOT > NULL", "n LIKE NULL", "n ! NULL", "n IS NULL AND", "n BETWEEN '1' AND 2"):
            self.cli("SELECT count(*) AS n FROM t HAVING " + condition, error=True)

        eight = " AND ".join(["n BETWEEN 1 AND 3"] * 8)
        sql = "SELECT k,count(*) AS n FROM t GROUP BY k HAVING " + eight
        self.compare(sql + " ORDER BY k")
        self.cli(sql + " AND n BETWEEN 1 AND 3", error=True)
        # An unknown condition skips the result only after the sum is complete.
        for condition in ("count(*) >= NULL", "count(*) BETWEEN NULL AND 1", "sum(id) NOT BETWEEN 2 AND NULL"):
            sql = "SELECT sum(id) FROM t WHERE id>4 HAVING " + condition
            with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
                db.execute(sql).fetchall()
            self.assertIn("overflow", self.cli(sql, error=True))

    def test_having_rowid_bounds(self):
        # Turso's grouped HAVING case uses a numeric alias and orders by
        # that alias. A filtered alias and the raw aggregate can differ.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER); CREATE INDEX ix ON t(k)", 512,
                    [(-2**63, 1), (-1, 2), (0, None), (3, 1), (5, 3), (2**63-1, 2)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            source = " FROM t " + hint
            self.compare(
                "SELECT k,max(id) AS last_id" + source + " GROUP BY k HAVING last_id>=0 ORDER BY last_id",
                "SELECT k,min(id) FILTER (WHERE id>0) AS lo" + source +
                " GROUP BY k HAVING lo>0 AND min(id)<0 ORDER BY lo",
                "SELECT k,max(id) FILTER (WHERE id<0) AS hi" + source +
                " GROUP BY k HAVING hi<0 AND max(id)>0 ORDER BY k DESC LIMIT 1 OFFSET 1",
                "SELECT k,count(*)" + source + " GROUP BY k HAVING min(_rowid_)<0 AND max(oid)>0 ORDER BY k",
                "SELECT count(DISTINCT k)" + source + " HAVING max(t.id)>9007199254740992",
                "SELECT count(DISTINCT k),min(id) FILTER (WHERE id>9) AS first_id" + source +
                " HAVING first_id>0 AND min(id)<0",
                "SELECT count(DISTINCT k)" + source + " WHERE k BETWEEN 5 AND 2 HAVING max(id)>0")
        self.compare("SELECT id>0 AS positive,min(id) AS lo FROM t GROUP BY positive HAVING lo<=0 ORDER BY lo",
                     "SELECT k>1 AS flag,count(*) FROM t GROUP BY flag HAVING max(id)>0 ORDER BY flag",
                     "SELECT k,min(id) AS first_id FROM t GROUP BY k HAVING first_id+1>1 ORDER BY k")
        for sql in ("SELECT max(k) AS hi FROM t HAVING hi>0",
                    "SELECT count(*) FROM (SELECT id FROM t) q HAVING max(id)>0",
                    "SELECT max(id) AS k FROM t HAVING k>0"):
            self.cli(sql, error=True)

    def test_ordered_count_limits(self):
        self.create("""CREATE TABLE t(k INTEGER);
                       WITH RECURSIVE seq(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM seq WHERE i<65537)
                       INSERT INTO t SELECT i FROM seq;
                       CREATE INDEX ix ON t(k);""")
        base = "SELECT k,count(*) FROM t INDEXED BY ix GROUP BY k "
        self.assertIn("sort row or field limit", self.cli(base + "ORDER BY k", error=True))
        self.compare(base + "HAVING count(*)>1 ORDER BY k",
                     base + "ORDER BY k LIMIT 3 OFFSET 65535",
                     base + "ORDER BY k DESC LIMIT 3 OFFSET 65535",
                     base + "ORDER BY k LIMIT 3 OFFSET 9223372036854775807",
                     base + "LIMIT 2 OFFSET 65536",
                     "SELECT k FROM (" + base + "ORDER BY k DESC LIMIT 100 OFFSET 65437) LIMIT 5 OFFSET 95")
        self.compare(base + "ORDER BY count(*) DESC,k LIMIT 1",
                     base + "ORDER BY k DESC NULLS FIRST LIMIT 1",
                     base + "ORDER BY count(*) LIMIT 1 OFFSET 65535")
        bounded = "SELECT k,count(*) FROM t {} WHERE k BETWEEN 1 AND 65537 GROUP BY k ORDER BY k DESC LIMIT 3"
        self.compare(bounded.format(""), bounded.format("INDEXED BY ix"))
        self.assertIn("sort row or field limit", self.cli(bounded.format("NOT INDEXED"), error=True))
        for suffix in ("ORDER BY count(*) DESC,k", "ORDER BY count(*) LIMIT 1 OFFSET 65536"):
            self.assertIn("sort row or field limit", self.cli(base + suffix, error=True))
        sql = "SELECT DISTINCT count(*) FROM t GROUP BY k ORDER BY 1 LIMIT 1"
        self.assertIn("sort row or field limit", self.cli(sql, error=True))

    def test_ordered_count_page(self):
        # Even keys occur twice, odd keys once. OFFSET counts only the groups
        # that survive HAVING. The hidden sort key has to survive projection.
        self.create("""CREATE TABLE t(k INTEGER);
                       WITH RECURSIVE seq(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM seq WHERE i<131080)
                       INSERT INTO t SELECT i FROM seq UNION ALL SELECT i FROM seq WHERE i%2=0;
                       CREATE INDEX ix ON t(k);""")
        base = " FROM t GROUP BY k HAVING count(*)>1 ORDER BY k "
        self.compare("SELECT k,count(k)" + base + "LIMIT 5 OFFSET 65535",
                     "SELECT k,count(*)" + base + "DESC LIMIT 5 OFFSET 65535",
                     "SELECT count(*)" + base + "DESC LIMIT 3 OFFSET 65538",
                     "SELECT k,count(*)+1 AS n FROM t GROUP BY k HAVING n>2 ORDER BY k LIMIT 2 OFFSET 65537",
                     "SELECT k,count(*) AS n FROM t GROUP BY k ORDER BY n DESC LIMIT 5 OFFSET 10",
                     "SELECT k FROM t GROUP BY k HAVING count(*)>1 ORDER BY count(*) DESC,k DESC LIMIT 3 OFFSET 5",
                     "SELECT k FROM (SELECT k,count(*) AS n FROM t GROUP BY k "
                     "ORDER BY n DESC,k DESC LIMIT 20 OFFSET 5) LIMIT 4 OFFSET 7")

    def test_ordered_count_payload(self):
        # Repeating a key in the projection takes the unpaged result over
        # 16 MiB. Scratch used for a skipped group must be reusable.
        self.create("CREATE TABLE t(k BLOB); CREATE INDEX ix ON t(k);", 4096,
                    [(i.to_bytes(2, "big") + bytes(1022),) for i in range(1030)])
        base = "SELECT " + "k," * 16 + "count(*) FROM t GROUP BY k HAVING count(*)>0 ORDER BY k"
        self.assertIn("payload limit", self.cli(base, error=True))
        self.compare(base + " LIMIT 2 OFFSET 1028",
                     base.replace("ORDER BY k", "ORDER BY count(*),k DESC") + " LIMIT 2 OFFSET 1")

    def test_ordered_count_ties(self):
        # The last group displaces the earlier winners. Replacing the heap
        # root must not reorder the remaining equal counts or collated keys.
        keys = [None, 0, 2**53+1, "A", "a", "a ", "B", "b", "Z", b"long" * 900, b"z"]
        rows = [(k,) for i, k in enumerate(keys) for _ in range(1 if i % 3 else 2)] + [(b"z",)] * 8
        self.create("CREATE TABLE t(k); CREATE INDEX ix ON t(k);", 512, rows)
        for order in ("n DESC", "n DESC,k DESC", "n DESC,k COLLATE NOCASE", "k DESC NULLS FIRST",
                      "k COLLATE RTRIM DESC", "n,k NULLS LAST"):
            base = "SELECT k,count(*) AS n FROM t INDEXED BY ix GROUP BY k ORDER BY " + order
            self.compare(base + " LIMIT 5", base + " LIMIT 2 OFFSET 2", base + " LIMIT 10 OFFSET 9")

    def test_ordered_count_hints(self):
        for ddl in ("(k,s)", "(k COLLATE NOCASE)", "(k) WHERE k IS NOT NULL", "(s)", "(k+1)"):
            self.create(f"CREATE TABLE t(k INTEGER,s); CREATE INDEX ix ON t{ddl};", 512,
                        [(None, 1), (2, 2), (2, 3)])
            self.compare("SELECT k,count(*) FROM t GROUP BY k ORDER BY k")
            self.cli("SELECT k,count(*) FROM t INDEXED BY ix GROUP BY k", error=True)
        self.create("CREATE TABLE t(k INTEGER,s); CREATE INDEX ix ON t(k)")
        for sql in ("SELECT k,count(s) FROM t INDEXED BY ix GROUP BY k",
                    "SELECT k,count(*) FROM t INDEXED BY ix WHERE rowid>3 GROUP BY k",
                    "SELECT k,count(*) FROM t INDEXED BY ix GROUP BY k,s",
                    "SELECT k,count(*) FILTER (WHERE s IS NULL) FROM t INDEXED BY ix GROUP BY k",
                    "SELECT k,count(*) FROM t INDEXED BY ix GROUP BY k HAVING sum(s)>0"):
            self.cli(sql, error=True)

    def test_filter_primary_layout(self):
        # Move the last column to the front. Ordinary predicates use schema
        # order until planning, while computed and paired tests already bind
        # their physical inputs. Exercise all three in the same FILTER.
        for direction in ("ASC", "DESC"):
            self.create(f"""CREATE TABLE t(g INTEGER,s TEXT,r REAL,v INTEGER,id INTEGER PRIMARY KEY {direction})
                            WITHOUT ROWID""", 512,
                        [(i % 4, None if i % 5 == 0 else str(i), i / 2, i % 13, i) for i in range(-100, 160)])
            self.compare(
                "SELECT count(*) FILTER (WHERE id<0),count(*) FILTER (WHERE g=3),"
                "count(*) FILTER (WHERE s IS NULL),count(*) FILTER (WHERE r>1.5) FROM t",
                "SELECT g,sum(v) FILTER (WHERE id>0 AND (s IS NULL OR mod(v,g)=1)),"
                "max(id) FILTER (WHERE v<id AND length(s)>1),min(r) FILTER (WHERE mod(r,v)) "
                "FROM t WHERE g<>3 GROUP BY g ORDER BY g",
                "SELECT count(DISTINCT v) FILTER (WHERE s LIKE '1%'),avg(r) FILTER (WHERE g=id),"
                "total(v) FILTER (WHERE r<0 AND id>0) FROM t",
                "SELECT g,count(*) FILTER (WHERE v>g) AS n FROM t WHERE id>10 "
                "GROUP BY g HAVING n>0 ORDER BY n,g",
                "SELECT count(*) FILTER (WHERE v IS NULL),sum(id) FILTER (WHERE id<10) FROM t WHERE g=5",
            )
            if sqlite3.sqlite_version_info >= (3, 45):
                self.compare(
                    "SELECT group_concat(s ORDER BY id) FILTER (WHERE g=1),"
                    "json_group_array(v ORDER BY id) FILTER (WHERE id<0 AND s IS NULL),"
                    "json_group_object(s,v ORDER BY id) FILTER (WHERE id<4 AND s IS NOT NULL) FROM t")
            for guard in ("rowid>0", "t._rowid_=1", "mod(g,oid)", "bad.id=1", "n=1"):
                self.cli(f"SELECT count(*) FILTER (WHERE {guard}) AS n FROM t", error=True)

    def test_numeric_flags(self):
        rows = [(v, i, v, v) for i, v in enumerate((
            None, 1, -1.5, 0, 2**53, 2**53+1, -2**63, 2**63-1, float(2**63), "7z", b"7"), 1)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(x INTEGER,id INTEGER PRIMARY KEY,r REAL,v)" + layout, 512, rows)
            for op in ("=", "==", "!=", "<>", "<", "<=", ">", ">="):
                for rhs in ("NULL", "-1.5", "9007199254740992.0", "9007199254740993", "9223372036854775807"):
                    expr = f"x {op} {rhs}"
                    self.compare(f"SELECT id,({expr}) AS flag,r {op} {rhs},v {op} {rhs} FROM t ORDER BY flag DESC,id",
                                 f"SELECT id FROM t ORDER BY r {op} {rhs},id LIMIT 5 OFFSET 1",
                                 f"SELECT {expr},count(*) FROM t GROUP BY {expr} ORDER BY {expr} DESC")
            self.compare("SELECT DISTINCT x>0,x>=0,x<>0,x<NULL FROM t ORDER BY 1,2,3",
                         "SELECT id>5 AS flag,count(*) FROM t GROUP BY flag ORDER BY 1",
                         "SELECT id,x<0 AS neg FROM t WHERE id<=4 UNION ALL "
                         "SELECT id,r<0 FROM t WHERE id>4 ORDER BY neg,id")
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, x INTEGER, s TEXT);
                       CREATE INDEX by_x ON t(x);
                       INSERT INTO t VALUES(1,2,'1'),(2,2,'2'),(3,NULL,'3');""")
        for hint in ("INDEXED BY by_x", "NOT INDEXED"):
            self.compare(f"SELECT id,rowid>1,x<3 FROM t {hint} WHERE x=2 ORDER BY id",
                         f"SELECT id,x>0 FROM t {hint} WHERE x IS NULL ORDER BY 1")
        self.compare("SELECT a.id,b.id,b.id<2 FROM t a LEFT JOIN t b ON a.x=b.id ORDER BY a.id")
        self.compare("SELECT id,s>'1' FROM t ORDER BY s>'1',id")
        for expr in ("x<'1'", "x=X'31'", "s<=1", "s>x'31'", "rowid=-9223372036854775808.0", "x NOT =1"):
            self.cli(f"SELECT {expr} FROM t WHERE id<0", error=True)
            self.cli(f"SELECT id FROM t ORDER BY {expr}", error=True)

    def test_list_flags(self):
        values = (None, -1.5, 0, 1, 2**53, 2**53+1, -2**63, 2**63-1, float(2**63), "1", b"1", "", b"")
        rows = [(v, i, v, v) for i, v in enumerate(values, 1)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(x INTEGER,id INTEGER PRIMARY KEY,r REAL,v)" + layout, 512, rows)
            for items in ("", "NULL", "1", "NULL,1,1", "0,-1.5,NULL", "9007199254740992.0,9007199254740993",
                          "-9223372036854775808,9223372036854775807", ",".join(map(str, range(-62, 2)))):
                for op in ("IN", "NOT IN"):
                    test = f"{op} ({items})"
                    self.compare(
                        f"SELECT id,(x {test}) AS f,r {test},v {test} FROM t ORDER BY f DESC,id",
                        f"SELECT id FROM t ORDER BY v {test} DESC,id LIMIT 5 OFFSET 1",
                        f"SELECT DISTINCT r {test} FROM t ORDER BY 1",
                        f"SELECT x {test},count(*) FROM t GROUP BY x {test} ORDER BY x {test} DESC",
                        f"SELECT q.v {test} AS f,count(*) FROM (SELECT v FROM t) q GROUP BY f ORDER BY 1",
                    )
            self.compare("SELECT v IN ('1',1,x'31') AS a,v NOT IN ('1',1,x'31') AS b,v IN ('1',1,NULL) AS c,"
                         "count(*) FROM t GROUP BY a,b,c ORDER BY a,b,c",
                         "SELECT id,v IN (x'',NULL,''),v NOT IN (x'31',NULL) FROM t ORDER BY id",
                         "SELECT v IN (1) AS a,v IN (0) AS b,count(*) FROM t GROUP BY a,b ORDER BY a,b")
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,s TEXT);
                       INSERT INTO t VALUES(1,1,'a'),(2,2,'b'),(3,NULL,'c');""")
        self.compare("SELECT a.id,b.id IN (NULL,1),b.id NOT IN () FROM t a LEFT JOIN t b ON a.x=b.id ORDER BY a.id")
        for expr in ("s IN (1)", "x IN (x)", "x NOT IN ('1')", "x IN (1,)", "x IN (SELECT id FROM t)",
                     "id IN (-9223372036854775808.0)", "x IN (" + "0,"*64 + "1)"):
            self.cli(f"SELECT {expr} FROM t LIMIT 0", error=True)
            self.cli(f"SELECT {expr} FROM (SELECT id,x,s FROM t) q LIMIT 0", error=True)
            self.cli(f"SELECT x FROM t ORDER BY {expr}", error=True)

    def test_range_flags(self):
        rows = [(v, i, v, v) for i, v in enumerate((
            None, 1, -1.5, 0, 2**53, 2**53+1, -2**63, 2**63-1, float(2**63), "7z", b"7"), 1)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(x INTEGER,id INTEGER PRIMARY KEY,r REAL,v)" + layout, 512, rows)
            for bounds in ("-1.5 AND 1", "1 AND -1.5", "NULL AND NULL", "0 AND NULL", "NULL AND 0",
                           "9007199254740992.0 AND 9007199254740993", "9223372036854775807 AND 9223372036854775807"):
                for op in ("BETWEEN", "NOT BETWEEN"):
                    test = f"{op} {bounds}"
                    self.compare(
                        f"SELECT id,(x {test}) AS f,r {test},v {test} FROM t ORDER BY f DESC,id",
                        f"SELECT id FROM t ORDER BY v {test} DESC,id LIMIT 5 OFFSET 1",
                        f"SELECT DISTINCT r {test} FROM t ORDER BY 1",
                        f"SELECT x {test},count(*) FROM t GROUP BY x {test} ORDER BY x {test} DESC",
                        f"SELECT q.v {test} AS f,count(*) FROM (SELECT v FROM t) q GROUP BY f ORDER BY 1",
                    )
            self.compare("SELECT v BETWEEN 1 AND 2 AS a,v BETWEEN 1 AND 3 AS b,count(*) FROM t GROUP BY a,b ORDER BY a,b",
                         "SELECT q.x=1,q.r<=0,q.x IS 1,q.r IS q.x,q.x<q.r FROM (SELECT x,r,id FROM t) q ORDER BY id",
                         "SELECT q.x NOT BETWEEN 0 AND 1 AS flag FROM (SELECT x,id FROM t) q ORDER BY flag,id")
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,s TEXT);
                       INSERT INTO t VALUES(1,1,'a'),(2,2,'b'),(3,NULL,'c');""")
        self.compare("SELECT a.id,b.id BETWEEN 1 AND 3 FROM t a LEFT JOIN t b ON a.x=b.id ORDER BY a.id")
        for expr in ("s BETWEEN 0 AND 1", "x BETWEEN x AND 1", "x NOT BETWEEN 1 AND x", "x BETWEEN 1",
                     "x BETWEEN NULL AND '1'", "x BETWEEN 0 AND 1+2"):
            self.cli(f"SELECT {expr} FROM t LIMIT 0", error=True)
            self.cli(f"SELECT {expr} FROM (SELECT x,s FROM t) q LIMIT 0", error=True)
            self.cli(f"SELECT x FROM t ORDER BY {expr}", error=True)
        for expr in ("s=1", "s=x", "x=q.bad", "x=bad.x", "x LIKE '1'"):
            self.cli(f"SELECT {expr} FROM (SELECT x,s FROM t) q LIMIT 0", error=True)

    def test_comparison_flags(self):
        rows = [(None, 1, None, None), (1, 2, None, 1), (0, 3, 0, 1), (2, 4, 3, 2), (2**53+1, 5, 2**53, 2**53),
                (2**63-1, 6, float(2**63), 1), (b"a", 7, b"a", -1), ("x", 8, "x", 7)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(x INTEGER,id INTEGER PRIMARY KEY,r REAL,y INTEGER)" + layout, 512, rows)
            for op in ("=", "==", "!=", "<>", "<", ">", "<=", ">=", "IS", "IS NOT",
                       "IS DISTINCT FROM", "IS NOT DISTINCT FROM"):
                expr = f"x {op} t.r"
                self.compare(f"SELECT id,({expr}) AS flag FROM t ORDER BY flag DESC,id",
                             f"SELECT id FROM t ORDER BY {expr},id LIMIT 5 OFFSET 1",
                             f"SELECT DISTINCT {expr} FROM t ORDER BY 1",
                             f"SELECT {expr} AS flag,count(*) FROM t GROUP BY flag ORDER BY 1",
                             f"SELECT {expr},count(*) FROM t GROUP BY {expr} ORDER BY {expr} DESC")
            self.compare("SELECT x IS r,x IS y,x=r,count(*) FROM t GROUP BY 1,2,3 ORDER BY 1,2,3",
                         "SELECT id,x<r,x<=r,r<x,x IS r FROM t ORDER BY x<r DESC,r<x,x IS r,id",
                         "SELECT id,x IS r AS f FROM t WHERE id<=3 UNION ALL "
                         "SELECT id,y IS x FROM t WHERE id>3 ORDER BY f,id")
        self.create("""CREATE TABLE t(x INTEGER,id INTEGER PRIMARY KEY,y INTEGER);
                       CREATE INDEX by_x ON t(x);
                       INSERT INTO t VALUES(1,1,NULL),(1,2,1),(NULL,3,3),(2,4,NULL);""")
        for hint in ("INDEXED BY by_x", "NOT INDEXED"):
            self.compare(f"SELECT id,x IS rowid,_rowid_=x FROM t {hint} WHERE x=1 ORDER BY id",
                         f"SELECT id,y IS x,x IS y FROM t {hint} WHERE x=1 ORDER BY id",
                         f"SELECT id,x IS y,x<>y FROM t {hint} WHERE x IS NULL ORDER BY id")
        self.compare("SELECT a.id,b.id,a.x=b.y,a.x IS b.y FROM t a LEFT JOIN t b ON a.id=b.x ORDER BY a.id,b.id",
                     "SELECT a.x IS b.y,count(*) FROM t a FULL JOIN t b ON a.id=b.x GROUP BY 1 ORDER BY 1")

    def test_identity_flags(self):
        rows = [(1, None, None, None), (2, 0, 0, ""), (3, 1, 1.5, "A"), (4, "1x", 1, "a"),
                (5, b"1\xff", 2, "a "), (6, b"", -1, None), (7, 2**53+1, 2, "雪")]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,v,r REAL,s TEXT COLLATE NOCASE)" + layout, 512, rows)
            for expr in ("v IS 0", "v IS NOT FALSE", "v IS X''", "v IS NOT '1x'", "r IS 1.5",
                         "r IS NOT DISTINCT FROM 2", "s IS 'a'", "id IS TRUE", "v IS 9007199254740992.0",
                         "v IS DISTINCT FROM NULL", "s IS DISTINCT FROM 'a'", "s IS NOT DISTINCT FROM TRUE"):
                self.compare(f"SELECT id,{expr} AS flag FROM t ORDER BY flag DESC,id LIMIT 4 OFFSET 1",
                             f"SELECT id FROM t ORDER BY ({expr}),id",
                             f"SELECT DISTINCT {expr} FROM t ORDER BY 1",
                             f"SELECT {expr} AS flag,count(*) FROM t GROUP BY flag ORDER BY 1",
                             f"SELECT {expr},count(*) FROM t GROUP BY {expr} ORDER BY {expr} DESC")
            self.compare("SELECT v IS 0,v IS FALSE,v IS NOT 1,count(*) FROM t GROUP BY 1,2,3 ORDER BY 1,2,3",
                         "SELECT id,v IS 0 AS flag,v IS 1 AS other FROM t ORDER BY other,flag,id",
                         "SELECT id,s IS 'a',s IS 'A ' FROM t ORDER BY s IS 'a',s IS 'A ',id")
            for bad in ("v IS s", "v IS DISTINCT", "r IS '1'", "s IS 1", "r IS 0 AND v IS TRUE"):
                self.cli(f"SELECT {bad} FROM t", error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v, true, false)")
        self.cli("SELECT v IS TRUE FROM t", error=True)
        self.cli("SELECT v FROM t ORDER BY v IS FALSE", error=True)

    def test_null_flags(self):
        # The storage class alone decides the flag. Zero, empty text and
        # empty bytes all count as present irrespective of column affinity.
        rows = [(None, 1, None, None), (0, 2, 0, ""), ("", 3, 3.5, "A"),
                (b"", 4, 2, "a"), ("\0", 5, None, None), (b"\0", 6, 1.25, "z")]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(v,id INTEGER PRIMARY KEY,r REAL,s TEXT COLLATE NOCASE)" + layout, 512, rows)
            for column in ("id", "v", "r", "s"):
                for op in ("IS NULL", "IS NOT NULL", "ISNULL", "NOTNULL", "NOT NULL"):
                    expr = f"t.{column} {op}"
                    self.compare(f"SELECT id,({expr}) AS flag FROM t ORDER BY id",
                                 f"SELECT id,{expr} AS gap FROM t ORDER BY gap DESC,id LIMIT 3 OFFSET 1",
                                 f"SELECT id,v,r FROM t ORDER BY ({expr}),id DESC",
                                 f"SELECT DISTINCT {expr} FROM t ORDER BY 1 DESC",
                                 f"SELECT {expr} AS flag,count(*) FROM t GROUP BY flag ORDER BY 1",
                                 f"SELECT {expr},count(*) FROM t GROUP BY ({expr}) ORDER BY {expr} DESC",
                                 f"SELECT count(*) FROM t GROUP BY {expr} ORDER BY {expr}")
            self.compare("SELECT v IS NULL AS s,id FROM t ORDER BY s,id",
                         "SELECT v IS NULL AS v,id FROM t ORDER BY t.v,id",
                         "SELECT id,v IS NULL AS gap,v ISNULL AS again,v NOTNULL AS filled FROM t "
                         "ORDER BY v IS NULL DESC,4,id",
                         "SELECT DISTINCT v IS NULL AS gap,r IS NOT NULL FROM t ORDER BY gap DESC,2",
                         "SELECT * FROM t WHERE id>1 ORDER BY r ISNULL DESC,id",
                         "SELECT id FROM (SELECT id,v FROM t) q ORDER BY (q.v IS NULL) DESC,id",
                         "SELECT v IS NULL AS absent,v IS NOT NULL AS present,count(*) FROM t "
                         "GROUP BY 1,2 ORDER BY present",
                         "SELECT s ISNULL AS flag,count(*) FROM t GROUP BY s IS NULL ORDER BY flag",
                         "SELECT v IS NULL AS gap,id FROM t WHERE r IS NOT NULL ORDER BY id",
                         "SELECT id,v IS NOT NULL FROM (SELECT id,v FROM t ORDER BY id LIMIT 4) ORDER BY id",
                         "WITH q AS (SELECT id,v FROM t) SELECT v IS NULL AS flag,count(*) FROM q "
                         "GROUP BY flag ORDER BY flag",
                         "SELECT id FROM (SELECT id,v IS NULL AS gap FROM t) WHERE gap=1 ORDER BY id")
            for bad in ("v IS", "v IS NOT", "v IS NOT DISTINCT 0", "v IS NOT NOT FALSE", "v IS NULL IS NULL",
                        "v AS flag IS NULL", "v IS NULL AND r IS NULL", "missing IS NULL", "* IS NULL"):
                self.cli("SELECT " + bad + " FROM t", error=True)

    def test_null_flags_join(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, v);
            CREATE TABLE u(id INTEGER PRIMARY KEY, v);
            INSERT INTO t VALUES(1,1),(2,NULL),(3,3);
            INSERT INTO u VALUES(1,NULL),(3,0),(4,4);""")
        for join in ("LEFT", "RIGHT", "FULL"):
            source = f" FROM t {join} JOIN u ON t.id=u.id"
            self.compare("SELECT t.id,u.id,t.v IS 1,u.v IS NOT FALSE,t.id IS DISTINCT FROM 2"
                         + source + " ORDER BY t.id,u.id",
                         "SELECT t.id,u.id,t.v IS NULL AS absent,u.v IS 0 AS zero"
                         + source + " ORDER BY zero,absent,t.id,u.id",
                         "SELECT t.id,u.id,t.id IS NULL,u.id IS NULL,t.v IS NOT NULL,u.v IS NULL"
                         + source + " ORDER BY t.id,u.id",
                         "SELECT t.id,u.id,t.v ISNULL AS a,u.id NOTNULL AS b" + source +
                         " ORDER BY a DESC,4,t.id IS NULL,t.id,u.id",
                         "SELECT DISTINCT t.id ISNULL,u.id ISNULL" + source + " ORDER BY 1,2",
                         "SELECT t.id ISNULL AS a,u.id ISNULL AS b,count(*)" + source +
                         " GROUP BY a,b ORDER BY a,b")
        self.cli("SELECT id IS NULL FROM t LEFT JOIN u ON t.id=u.id", error=True)

    def test_grouped_case(self):
        self.create("""
            CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT, price REAL, n INTEGER);
            INSERT INTO products VALUES (1,'cap',50,1),(2,'hat',80,2),(3,'coat',80,4),
                                        (4,NULL,NULL,NULL),(5,'lamp',70,5),(6,'jar',70.5,NULL);
        """)
        self.compare(
            # Pinned Turso groupby.sqltest, including its implicit alias.
            "SELECT CASE WHEN price > 70 THEN group_concat(name, ',') ELSE '<undisclosed>' END names "
            "FROM products GROUP BY price ORDER BY price",
            "SELECT CASE WHEN rowid >= 5 THEN group_concat(name, ',') ELSE '<undisclosed>' END names "
            "FROM products GROUP BY rowid ORDER BY rowid",
            "SELECT price,CASE WHEN p.price <> 70 THEN count(*) END AS hits, "
            "CASE WHEN price<=70.5 THEN sum(n) ELSE 'over' END AS total "
            "FROM products p GROUP BY 1 ORDER BY hits,3,price",
            "SELECT DISTINCT CASE WHEN price<70.5 THEN count(*) ELSE NULL END AS v "
            "FROM products GROUP BY price ORDER BY v",
            "SELECT CASE WHEN count(*)>1 THEN group_concat(name) ELSE 'solo' END AS names,"
            "CASE WHEN sum(n)>=5 THEN avg(n) ELSE x'00ff' END AS mean FROM products GROUP BY price ORDER BY price",
            "SELECT price,CASE WHEN count(DISTINCT name)=2 THEN sum(n) FILTER (WHERE n>=3) ELSE 0 END AS hits "
            "FROM products GROUP BY price HAVING count(*)>0 ORDER BY sum(n),price",
            "SELECT CASE WHEN count(*)=0 THEN count(*) ELSE 1 END FROM products WHERE id<0",
            "SELECT CASE WHEN sum(n)!=0 THEN sum(n) ELSE 'empty' END FROM products WHERE id<0",
            "SELECT CASE WHEN count(*)>0 THEN count(*) ELSE 1 END FROM products WHERE id<0 GROUP BY price",
            "SELECT x.v FROM (SELECT CASE WHEN price>=70 THEN max(n) ELSE 0 END AS v FROM products "
            "GROUP BY price) AS x ORDER BY x.v",
            "SELECT CASE WHEN price>=70 THEN count(*) ELSE 0 END AS v FROM "
            "(SELECT price FROM products) AS p GROUP BY price ORDER BY price",
            "SELECT p.price,CASE WHEN count(q.name)>0 THEN min(q.id) ELSE 'none' END AS first_id "
            "FROM products p LEFT JOIN products q ON q.price=p.price GROUP BY p.price ORDER BY p.price",
        )
        if sqlite3.sqlite_version_info >= (3, 44):
            self.compare(
                "SELECT CASE WHEN count(*)>1 THEN json_group_array(name ORDER BY id DESC) "
                "FILTER (WHERE n>1) ELSE '[]' END AS names FROM products GROUP BY price ORDER BY price",
            )

    def test_grouped_case_matrix(self):
        rows = [(None if i%7 == 0 else i%6, None if i%3 == 0 else i%5, i) for i in range(45)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(k INTEGER,n INTEGER,id INTEGER PRIMARY KEY)" + layout, 512, rows)
            queries = []
            for key, op, other in itertools.product(
                ("k", "count(*)", "count(DISTINCT n)", "sum(n)", "avg(n)", "total(n)"),
                ("=", "<>", "<", ">", "<=", ">="), ("NULL", "x'00ff'", "'short'", "2.5")
            ):
                queries.append(f"SELECT k,CASE WHEN {key}{op}2 THEN sum(n) ELSE {other} END AS s, "
                               "count(*) FROM t GROUP BY k ORDER BY s,k")
            self.compare(*queries)

    def test_grouped_case_rejections(self):
        self.create("CREATE TABLE t(k INTEGER, x TEXT, y INTEGER); INSERT INTO t VALUES(1,'a',3),(1,'b',4);")
        for expr in (
            "CASE WHEN y>1 THEN count(*) END",
            "CASE WHEN k>1 THEN count(*) ELSE x END",
            "CASE WHEN k>1 THEN count(*) ELSE 1 END+1",
            "CASE WHEN k>1 THEN sum(y) END + count(*)",
            "CASE WHEN k>1 THEN k ELSE 0 END",
            "CASE WHEN k>1 THEN 2 ELSE count(*) END",
            "CASE WHEN x>1 THEN count(*) END",
            "CASE WHEN max(x)>1 THEN count(*) END",
            "CASE WHEN count(*)>1 THEN count(*) ELSE sum(y) END",
            "CASE WHEN * > 1 THEN count(*) END",
            "CASE WHEN k>1 THEN count(*) WHEN k<1 THEN sum(y) END",
            "CASE WHEN k>1 THEN count(*)",
        ):
            with self.subTest(expr=expr):
                self.cli(f"SELECT {expr} FROM t GROUP BY k", error=True)
        expr = "CASE WHEN k>1 THEN count(*) ELSE 'small' END AS n"
        for tail in ("", "GROUP BY 1", "GROUP BY k HAVING n>0", "GROUP BY k ORDER BY 2",
                     "GROUP BY k ORDER BY CASE WHEN k>1 THEN count(*) END"):
            self.cli(f"SELECT {expr} FROM t {tail}", error=True)
        # Aggregation precedes the branch, even for a guard that is never true.
        self.create("CREATE TABLE t(k INTEGER,y INTEGER); INSERT INTO t VALUES(1,9223372036854775807),(1,1);")
        self.cli("SELECT CASE WHEN k>2 THEN sum(y) ELSE 1 END FROM t GROUP BY k", error=True)

    def test_aggregate_filters(self):
        self.create("""
            CREATE TABLE t(id INTEGER PRIMARY KEY, album TEXT, n INTEGER, flag INTEGER);
            INSERT INTO t VALUES(1,'a',5,0),(2,'a',5,1),(3,'a',NULL,1),(4,'a',7,NULL),
                                (5,'b',11,0),(6,'c',2,1),(7,'c',3,1),(8,NULL,4,NULL);
            CREATE INDEX by_album ON t(album);
        """)
        self.compare(
            "SELECT count(*) FILTER (WHERE flag=1) FROM t",
            "SELECT count(*) FILTER (WHERE flag IS NULL OR n=5) FROM t WHERE id>=2",
            "SELECT album,count(*) AS all_rows,count(*) FILTER (WHERE flag=1) AS keep,"
            "sum(n) FILTER (WHERE flag=1),sum(n) FILTER (WHERE flag=0),count(n) FILTER (WHERE flag=1) "
            "FROM t GROUP BY album ORDER BY keep DESC,album",
            "SELECT x.album,count(DISTINCT n) FILTER (WHERE x.flag=1),sum(DISTINCT n) FILTER (WHERE x.flag=1),"
            "avg(n) FILTER (WHERE x.id<3),total(n) FILTER (WHERE NULL) FROM t AS x GROUP BY 1 ORDER BY 1",
            "SELECT count(*) FILTER (WHERE flag=1),sum(n) FILTER (WHERE 1) FROM t WHERE id<0",
            "SELECT album,count(*) FILTER (WHERE 0) FROM t WHERE id<0 GROUP BY album",
            "SELECT album,count(*) FILTER (WHERE flag=1) AS kept FROM t GROUP BY album "
            "HAVING count(*)>1 AND kept>0 ORDER BY count(*) DESC,1",
            "SELECT count(*) FILTER (WHERE n IS NULL) FROM t INDEXED BY by_album WHERE album='a'",
            "SELECT count(*) FILTER (WHERE album='b') FROM t INDEXED BY by_album WHERE album='a'",
            "SELECT count(*) FILTER (WHERE n=5) FROM (SELECT n FROM t ORDER BY id LIMIT 3)",
            "SELECT count(*) FILTER (WHERE flag=1) AS n FROM t AS x WHERE x.id<5",
        )

    def test_filter_matrix(self):
        # Grouping treats 1 and 1.0 as equal. Compare the type that survives,
        # including the key SQLite takes from a qualifying MIN or MAX row.
        rng = random.Random(2)
        rows = [(i, rng.choice([1, 1.0, 2, 2.0, 3.0, None]), rng.choice([None, 1, 1.0, -2, 7.5]),
                 rng.choice([0, 1, None]), rng.choice(["a", "b", None])) for i in range(-27, 65)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g,v,flag INTEGER,s TEXT); CREATE INDEX ix ON t(flag)",
                    rows=rows)
        calls = ["count(*)", "count(v)", "sum(v)", "avg(v)", "total(v)", "max(v)", "min(v)", "min(s)",
                 "count(DISTINCT v)", "sum(DISTINCT v)", "total(DISTINCT v)", "avg(DISTINCT v)"]
        guards = ["0", "1", "NULL", "id<0", "flag=1", "flag=0 OR flag IS NULL",
                  "s LIKE 'a%' AND id>=-18", "flag=id", "v IS NULL"]
        scans = ["", "WHERE id>66", "WHERE flag=1", "NOT INDEXED WHERE flag=1", "WHERE id>=-13",
                 "WHERE flag=0 AND id>2"]
        self.compare(*(f"SELECT g,{fn} FILTER (WHERE {guard}) AS m,count(*) FROM t {scan} GROUP BY g ORDER BY g"
                       for fn, guard, scan in itertools.product(calls, guards, scans)))

    def test_filter_before_sum(self):
        self.create("CREATE TABLE t(x INTEGER)", rows=[(2**63-1,), (1,), (None,)])
        self.compare("SELECT sum(x) FILTER (WHERE rowid=2),sum(x) FILTER (WHERE x>1) FROM t")
        self.cli("SELECT sum(x) FILTER (WHERE rowid<=2) FROM t", error=True)
        self.create("CREATE TABLE t(x INTEGER PRIMARY KEY) WITHOUT ROWID")
        self.compare("SELECT count(*) FILTER (WHERE x=1),sum(x) FILTER (WHERE x>1) FROM t")
        self.cli("SELECT count(*) FILTER (WHERE rowid=1) FROM t", error=True)

    def test_filtered_extremum_key(self):
        # Equal numeric keys can have different storage classes. Retain the
        # winner, the last qualifying NULL, or the group's first row if empty.
        self.create("CREATE TABLE t(k,v,flag)", rows=[
            (1, 9, 0), (1.0, 3, 1), (1, 2, 0), (2, None, 1), (2.0, None, 1),
            (2, 4, 0), (3.0, 8, None), (3, 9, 0), (4, 10, 1), (4.0, 10, 1)])
        self.compare(
            "SELECT k,min(v) FILTER (WHERE flag=1) FROM t GROUP BY k",
            "SELECT k,min(v),max(v) FILTER (WHERE flag=1) FROM t GROUP BY k",
            "SELECT k,min(v) FILTER (WHERE flag=1),min(v) FROM t GROUP BY k",
            "SELECT k,count(*),min(v) FILTER (WHERE NULL) FROM t GROUP BY k",
            "SELECT min(v) FILTER (WHERE flag=1),min(v) FILTER (WHERE flag=0) FROM t",
            "SELECT min(v) FILTER (WHERE 0),max(k) FILTER (WHERE NULL) FROM t WHERE 0",
        )

    def test_invalid_aggregate_filters(self):
        self.create("CREATE TABLE t(x,y); INSERT INTO t VALUES(1,2)")
        for sql in [
            "SELECT count(*) FILTER (WHERE missing=1) FROM t LIMIT 0",
            "SELECT x,min(y) FILTER (WHERE x=1),min(y) FILTER (WHERE x=2) FROM t GROUP BY x",
            "SELECT count(*) AS c,sum(y) FILTER (WHERE c>0) FROM t",
            "SELECT count(*) FILTER (x>1) FROM t",
            "SELECT count(*) FILTER (WHERE x>1;) FROM t",
            "SELECT count(*) FILTER (WHERE ?) FROM t",
            "SELECT count(*) FILTER (WHERE t.x>1) FROM t AS a",
            "SELECT count(*) FILTER (WHERE count(*)>0) FROM t",
            "SELECT count(*) FILTER (WHERE x>0) FROM t JOIN t AS b ON t.x=b.x",
            "SELECT x,count(*) FILTER (WHERE y>0),rank() OVER (ORDER BY y) FROM t GROUP BY x",
            "SELECT x,count(*) AS c FROM t GROUP BY x HAVING count(*) FILTER (WHERE c>0)>0",
            "SELECT x,count(*) FROM t GROUP BY x ORDER BY count(*) FILTER (WHERE y>1) FILTER (WHERE x=1)",
        ]:
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_bare_columns(self):
        # Turso agg-functions.sqltest, select-non-agg-cols and both
        # select-with-group-by-and-agg cases. Include ambiguous ties on a
        # fixed scan, all NULLs, skipped rows and empty input.
        rows = [(1, 1, "first", 2, b""), (2, 1, "second", 8, b"a\0b"),
                (3, 1, "tied", 8, b"c"), (4, 2, "missing", None, None),
                (5, 2, "last", None, b"\xff"), (6, None, None, -1, 1.0),
                (7, None, "low", -(2**63), 1)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,label TEXT,n INTEGER,v)" + layout,
                        rows=rows)
            self.compare(
                "SELECT id,label,sum(g) FROM t LIMIT 1",
                "SELECT id,label,avg(g) FROM t GROUP BY n LIMIT 1",
                "SELECT label,g FROM t WHERE id>1 GROUP BY g LIMIT 10",
                "SELECT id,label,v,max(n) FROM t",
                "SELECT g,id,label,v,min(n),count(*) FROM t GROUP BY g ORDER BY g",
                "SELECT g,id,label,v,max(n) FROM t GROUP BY 1 ORDER BY g",
                "SELECT g,label AS name,id,max(n) AS peak FROM t GROUP BY g ORDER BY peak DESC,name LIMIT 2 OFFSET 1",
                "SELECT id,label FROM t GROUP BY g ORDER BY max(n),g",
                "SELECT id,label,max(n) FROM t WHERE g=2",
                "SELECT id,label,v,max(n),count(*) FROM t WHERE id<0",
                "SELECT id,label,v,sum(g) FROM t WHERE id<0 GROUP BY g",
                "SELECT id,label,v,count(*) FROM t WHERE id<0",
                "SELECT id,label,avg(g) FROM t LIMIT 1 OFFSET 1",
            )
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,label TEXT,n INTEGER,v);"
                    "CREATE INDEX by_g ON t(g)", rows=rows)
        self.compare(
            "SELECT rowid,label,max(n) FROM t INDEXED BY by_g WHERE g=1",
            "SELECT rowid,g,max(id) FROM t INDEXED BY by_g WHERE g=1",
            "SELECT rowid,g,min(id) FROM t INDEXED BY by_g WHERE g=0",
            "SELECT rowid,label,v,max(n) FROM t WHERE g=1 GROUP BY g",
            "SELECT rowid,label,max(n),max(n) FROM t",
            "SELECT id,label,min(n) FILTER (WHERE id>1) FROM t",
            "SELECT id,label,max(n) FILTER (WHERE id<0) FROM t",
            "SELECT g,id,label,max(n) FILTER (WHERE id<5) FROM t GROUP BY g ORDER BY g",
            "SELECT g,id,label,max(n) FILTER (WHERE id>5) FROM t GROUP BY g ORDER BY g",
            "SELECT g,id,label,max(n) FROM t GROUP BY g HAVING count(*)>=2 ORDER BY id",
            "SELECT t.id,x.label,max(t.g) FROM t JOIN t AS x ON x.id=t.id WHERE t.id=2",
        )
        for sql in (
            "SELECT label,min(g),max(n) FROM t",
            "SELECT label,max(g) FROM t GROUP BY g ORDER BY min(n)",
            "SELECT label,min(n),min(n) FILTER (WHERE id=2) FROM t",
            "SELECT label,rank() OVER (ORDER BY g) FROM t GROUP BY g",
            "SELECT g,count(*) FROM t GROUP BY g ORDER BY label",
            "SELECT g,count(*) FROM t GROUP BY g HAVING n>0",
            "SELECT id,CASE WHEN n>2 THEN count(*) END FROM t GROUP BY g",
        ):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_groups(self):
        rows = [(i, ["j", None, "é", "A", "B", "a"][i % 6], None if i%7 == 0 else i%31,
                 float(i % 8)) for i in range(-120, 300)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, n TEXT, v INTEGER, r REAL)", 512, rows)
        self.compare("SELECT n, count(*) AS items, sum(v) AS total FROM t GROUP BY n ORDER BY n",
                     "SELECT count(v), n, min(v), max(v), sum(v), count(1) FROM t GROUP BY n",
                     "SELECT n, sum(v) AS total FROM t GROUP BY n ORDER BY total DESC, n LIMIT 3 OFFSET 1",
                     "SELECT x.n, sum(x.id) FROM t AS x GROUP BY x.n ORDER BY x.n DESC LIMIT 3",
                     "SELECT v, n, count(*) AS c FROM t GROUP BY v,n ORDER BY c DESC, n, v LIMIT 25",
                     "SELECT v, n, count(1) FROM t GROUP BY 1,2 ORDER BY 2,1 DESC LIMIT 2,11",
                     "SELECT n FROM t GROUP BY n LIMIT 5", "SELECT count(*) FROM t GROUP BY n",
                     "SELECT count(*) FROM t WHERE v IS NULL GROUP BY n ORDER BY 1 DESC",
                     "SELECT n, count(id), count(v), sum(v) FROM t WHERE id>5 AND v>3 GROUP BY n",
                     "SELECT sum(v), count(*), min(r), max(n), min(id), max(id) FROM t",
                     "SELECT n, min(r), max(r) FROM t GROUP BY n ORDER BY n",
                     "SELECT count(v) FROM t WHERE id>0 LIMIT 1 OFFSET 1")
        self.compare("SELECT sum(n) FROM t")
        self.assertTrue(self.cli("SELECT count(*) FROM t GROUP BY n ORDER BY 1 LIMIT ?", "1"))
        self.compare("SELECT n, count(*) FROM t", "SELECT n, sum(v) FROM t GROUP BY v")
        self.compare("SELECT v, count(*) FROM t GROUP BY v HAVING count(*)>1 OR count(*)<0 ORDER BY v")
        for bad in ("SELECT *, count(*) FROM t GROUP BY n",
                    "SELECT count(*) FROM t GROUP BY 1", "SELECT n FROM t GROUP BY 2",
                    "SELECT n, sum(v) FROM t GROUP BY n ORDER BY r", "SELECT sum(*) FROM t"):
            self.cli(bad, error=True)

    def test_aggregate_arithmetic(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(g INTEGER, n INTEGER, id INTEGER PRIMARY KEY)" + layout, 512,
                        [(i % 13, None if i % 7 == 0 or i % 13 == 4 else i % 37 - 25, i) for i in range(300)])
            for expr in ("count(*)%3", "count() % 3", "count(1)+100", "sum(n)*-1", "count(DISTINCT n)-1",
                         "avg(n)/2", "avg(n)%3", "sum(n)/0", "sum(n)+count(1)", "sum(n)/count(n)",
                         "(count(*) - count(n))", "sum(DISTINCT n)*avg(g)", "count(*)-sum(n)", "sum(n)+NULL"):
                self.compare(f"SELECT g,{expr} AS v FROM t GROUP BY g ORDER BY v,g",
                             f"SELECT {expr} FROM t WHERE id<0", f"SELECT {expr} FROM t WHERE id<0 GROUP BY g",
                             f"SELECT {expr} FROM t WHERE id>4 GROUP BY g ORDER BY 1 DESC,g LIMIT 5 OFFSET 2")
            self.compare("SELECT count() FROM t", "SELECT count(*)+1 FROM t WHERE id>=200 LIMIT 1 OFFSET 1",
                         "SELECT DISTINCT count(n)%3 AS r FROM t GROUP BY g ORDER BY r",
                         "SELECT sum(n)*-1 AS r,g FROM t GROUP BY g HAVING sum(n)<-10 ORDER BY sum(n),g",
                         "SELECT g,sum(n)+count(*),count(*)-sum(n),count(n)-count(n),sum(n) FROM t GROUP BY g ORDER BY g",
                         "SELECT g, count(*)*0 FROM t GROUP BY g HAVING count(*)+1>24 ORDER BY count(*) DESC,g",
                         "SELECT sum(n)-1 FROM t HAVING sum(n)/0=1",
                         "SELECT avg(n)+1 FROM t HAVING avg(n)*2<0",
                         "SELECT x FROM (SELECT g,sum(n)+count(*) AS x FROM t GROUP BY g ORDER BY g) WHERE x<0")
            query = ("SELECT g,count(*)+? AS total FROM t WHERE id>=? GROUP BY g "
                     "HAVING count(*)+?>? ORDER BY total DESC,g LIMIT ?")
            with closing(sqlite3.connect(self.file)) as db:
                params = (5, 35, 9, 29, 3)
                expected = [list(row) for row in db.execute(query, params)]
            self.assertEqual([json.loads(row) for row in self.cli(query, *map(str, params)).splitlines()], expected)
            self.assertEqual(self.cli("SELECT count(*)%? FROM t WHERE id>=?", "11", "35"), "[1]\n")

    def test_group_arithmetic_matrix(self):
        totals = ("count(1)", "count(n)", "sum(n)", "sum(DISTINCT n)", "avg(n)", "count(DISTINCT n)")
        queries = []
        for left, op, right in itertools.product(totals, "+-*/%", (*totals, "0", "-1", "0.5", "NULL")):
            # Spaces separate subtraction from the sign on the next operand.
            expr = f"{left} {op} {right}"
            queries.extend((f"SELECT {expr},g FROM t GROUP BY g ORDER BY 1,g",
                            f"SELECT DISTINCT {expr} AS r FROM t GROUP BY g ORDER BY r",
                            f"SELECT g,{expr} AS p FROM t GROUP BY g HAVING {left}+1>0 "
                            f"ORDER BY {left} DESC,g LIMIT 7 OFFSET 1"))
        rows = [(i%11, None if i%7 == 0 or i%11 == 0 else i%8-2, i) for i in range(213)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(g INTEGER,n INTEGER,id INTEGER PRIMARY KEY)" + layout, 512, rows)
            self.compare(*queries)

    def test_left_operands_and_bits(self):
        self.create("CREATE TABLE t(g INTEGER, n INTEGER, id INTEGER PRIMARY KEY)", 512,
                    [(1, -3, 1), (1, 4, 2), (2, None, 3), (3, 0, 4), (4, -64, 5), (5, 65, 6)])
        for left, op, right in itertools.product(("7", "-9223372036854775808", "1.5", "NULL"),
                                                ("+", "-", "*", "/", "%", "&", "|", "<<", ">>"),
                                                ("count(*)", "-sum(n)", "min(n)", "avg(n)")):
            expr = f"{left} {op} {right}"
            self.compare(f"SELECT g,({expr}) AS v FROM t GROUP BY g ORDER BY v DESC,g",
                         f"SELECT {expr} FROM t WHERE id<0")
        for op in ("&", "|", "<<", ">>"):
            self.compare(f"SELECT n {op} 2 FROM t ORDER BY id",
                         f"SELECT g,count(*) {op} sum(n),max(n) {op} -2 FROM t GROUP BY g ORDER BY g",
                         f"SELECT g FROM t GROUP BY g HAVING sum(n) {op} 1>0 ORDER BY g")
        self.compare("SELECT g,100-count(*) AS places FROM t GROUP BY g HAVING places>98 ORDER BY places,g",
                     "SELECT DISTINCT 7200/sum(n) AS n FROM t GROUP BY g ORDER BY n",
                     "SELECT -9223372036854775808 / -count(*) FROM t WHERE id=1",
                     "SELECT 2.5 * count(*) FROM t LIMIT 1 OFFSET 1",
                     "SELECT 100 - count(*) FROM t WHERE id=99")
        self.assertEqual(self.cli("SELECT ?-count(*),? / sum(n) FROM t WHERE id<=?", "20", "6", "2"), "[18,6]\n")
        self.compare("SELECT 1 << n FROM t ORDER BY id")
        for bad in ("1-count(*)+2", "1 | sum(n) << 2", "1 << n + 1", "5 * unknown(n)", "1 & group_concat(n)"):
            self.cli("SELECT " + bad + " FROM t", error=True)

    def test_aggregate_comparisons(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER)", rows=[(1, 3),(2, None),(3, 1),(4, 3)])
        for op in ("=", "==", "!=", "<>", ">", ">=", "<", "<="):
            self.compare(f"SELECT x,count(*){op}1 AS flag FROM t GROUP BY x ORDER BY flag,x",
                         f"SELECT sum(x){op}3,avg(x){op}2,count(x){op}0 FROM t",
                         f"SELECT sum(x){op}1,avg(x){op}1 FROM t WHERE id=2",
                         f"SELECT count(1){op}5 FROM t WHERE id=0")
        self.compare("SELECT DISTINCT count(x)>0 FROM t GROUP BY x ORDER BY 1",
                     "SELECT avg(x)>2 AS a FROM t HAVING a=1")
        self.cli("SELECT count(*)>? FROM t", "text:2", error=True)

    def test_mod_aggregates(self):
        rows = [(1, 1.5, 1), (1, 2, 2), (1, 2, 3), (2, None, 4), (3, -4.25, 5), (3, 0, 6)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(g INTEGER,v REAL,id INTEGER PRIMARY KEY)" + layout, 512, rows)
            for source in ("t", "(SELECT id,g,v FROM t ORDER BY id LIMIT 6) AS q"):
                self.compare(
                    f"SELECT mod(count(*),4),mod(7,count(*)),mod(count(*),0),mod(NULL,count(*)) FROM {source}",
                    f"SELECT mod(count(*),2) FROM {source} WHERE g=9",
                    f"SELECT mod(sum(v),count(*)),mod(2,avg(v)),mod(total(v),2) FROM {source} WHERE g=9",
                    f"SELECT g,mod(sum(DISTINCT v),2.5) AS r,mod(5.25,min(v)),mod(total(v),avg(v)) "
                    f"FROM {source} GROUP BY g ORDER BY r,g",
                    f"SELECT g,mod(max(v),sum(id)) AS r FROM {source} GROUP BY g HAVING r<1 ORDER BY r,g",
                    f"SELECT DISTINCT mod(count(*),2) AS r FROM {source} GROUP BY g ORDER BY r",
                    f"SELECT mod(sum(v) FILTER (WHERE id>1),2),mod(9,count(*) FILTER (WHERE v>1)) FROM {source}",
                    f"SELECT g,mod(sum(v) FILTER (WHERE id>1),count(*) FILTER (WHERE mod(id,2))) AS r,"
                    f"count(*) FROM {source} GROUP BY g ORDER BY r,g",
                )
        self.create("""CREATE TABLE t(g INTEGER,v INTEGER,id INTEGER PRIMARY KEY);
                       CREATE INDEX ix ON t(g);
                       INSERT INTO t VALUES(4,1,-1),(4,1,0),(4,3,2),(5,-4,4);""")
        for access in ("INDEXED BY ix", "NOT INDEXED"):
            self.compare(
                f"SELECT mod(sum(id),count(*) FILTER (WHERE mod(g,id))) FROM t {access} WHERE g=4",
                f"SELECT mod(sum(rowid),sum(id) FILTER (WHERE v>1)) FROM t {access} WHERE g=4",
                f"SELECT mod(sum(id),sum(id) FILTER (WHERE id>0)) FROM t {access} WHERE g=4",
            )
        self.compare("SELECT mod(sum(a.id),count(b.id) FILTER (WHERE b.v>0)) FROM t a LEFT JOIN t b ON b.id=a.v",
                     "WITH q AS (SELECT v,id FROM t) SELECT mod(count(*),sum(q.v)) FROM q")
        for expr in ("mod(sum(v),g)", "mod(g,count(*))", "mod(group_concat(v),2)", "mod(sum(v),*)",
                     "mod(?,count(*))", "mod(sum(v),count(*) FILTER (WHERE missing=1))",
                     "mod(count(*),min(bad.v))", "mod(1,sum(v),2)"):
            self.cli(f"SELECT {expr} FROM t LIMIT 0", error=True)
        self.cli("SELECT id FROM t WHERE mod(sum(v),2)", error=True)
        self.create("CREATE TABLE t(v)", rows=[(2**63-1,), (1,)])
        self.cli("SELECT mod(count(*),sum(v)) FROM t", error=True)
        self.compare("SELECT mod(count(*),sum(v) FILTER (WHERE v<5)) FROM t")
        self.create("CREATE TABLE t(s TEXT)", rows=[("8",)])
        self.cli("SELECT mod(3,min(s)) FROM t", error=True)

    def test_aggregate_pairs(self):
        rows = [(1, 1, 3), (2, 1, 3), (3, 2, None), (4, 3, 0), (5, 4, -4), (6, 4, 2)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,n INTEGER)", 512, rows)
        for source in ("t", "(SELECT g,n FROM t ORDER BY id LIMIT 6) AS q"):
            for op in ("=", "==", "!=", "<>", ">", ">=", "<", "<="):
                self.compare(f"SELECT g,count(DISTINCT n){op}count(*) AS ok,count(n){op}count(*),"
                             f"-min(n){op}+max(n),avg(n){op}sum(n) FROM {source} GROUP BY g ORDER BY ok,g",
                             f"SELECT sum(n){op}min(n),count(n){op}count(*) FROM {source} WHERE g=99",
                             f"SELECT g,(count(*){op}count(n)) AS ok FROM {source} GROUP BY g "
                             f"HAVING ok=1 ORDER BY count(n),g",
                             f"SELECT DISTINCT count(*){op}count(n) AS ok FROM {source} GROUP BY g ORDER BY ok")
        subquery = "(SELECT g,n FROM t ORDER BY id LIMIT 4 OFFSET 1)"
        for expr in ("count(*)-count(n)", "count(*)=count(n)", "-count(*)", "-count(*)<-2", "2<=count(*)",
                     "count(*)+5", "min(n) + -max(n)", "3/count(*)", "avg(n)=avg(n)", "sum(n)/count(*)"):
            self.compare(f"SELECT {expr} FROM {subquery}", f"SELECT {expr} FROM {subquery} WHERE g=99")
        self.compare("WITH q AS (SELECT id,g,n FROM t) SELECT q.g,count(*)=count(t.n),"
                     "sum(q.n) - sum(t.n) FROM q JOIN t ON q.id=t.id GROUP BY q.g ORDER BY q.g",
                     "SELECT count(DISTINCT id)=count(*) FROM json_tree('{\"a\":[1,2],\"a\":[3]}')",
                     "SELECT count(*)=count(atom),count(DISTINCT fullkey)=count(*) FROM json_tree('{\"a\":1,\"a\":2}')",
                     "SELECT count(*)=count(id) FROM json_tree(NULL)")
        for bad in ("count(*)=count(*)=1", "count(*)=n", "sum(n)+count(*)<2", "min(n)=max(bad)",
                    "count(*) AS x=count(*)", "length(count(*))=count(*)", "count(*)=group_concat(n)"):
            self.cli(f"SELECT {bad} FROM {subquery}", error=True)

    def test_signed_aggregates(self):
        rows = [(1,1,-(2**63), -1.25), (2,2,None,None), (3,3,2**63-1,1e30),
                (4,4,0,0), (5,4,-100,-0.1), (6,5,12,1), (7,5,8,2)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,n INTEGER,r REAL)", 512, rows)
        self.compare("SELECT -min(n), +max(n),min(n) + -max(n),min(n) + +max(n) FROM t",
                     "SELECT -min(n),-avg(n),-sum(n),-count(1) FROM t WHERE id>99",
                     "SELECT +count(*),-min(rowid),-max(r) FROM t WHERE g=1",
                     "SELECT -count(*) FROM t WHERE g=2",
                     "SELECT -max(t.n) AS neg,g FROM t GROUP BY g HAVING neg<=0 ORDER BY max(n),g",
                     "SELECT g,max(n)-min(n) AS span FROM t GROUP BY g HAVING span>0 ORDER BY span,g",
                     "SELECT g,-min(n) AS value FROM t GROUP BY g ORDER BY min(n) DESC,g",
                     "SELECT g,(-min(n) + +max(n)) AS delta FROM t GROUP BY g ORDER BY delta DESC,g",
                     "SELECT g,-sum(n)*0.5,+avg(id)>0,-count(DISTINCT n) FROM t GROUP BY g ORDER BY g",
                     "SELECT n FROM (SELECT -max(n) AS n FROM t GROUP BY g) WHERE n<0 ORDER BY n")
        for left, op, sign, right in itertools.product(
                ("min(n)", "-max(r)", "+count(1)", "-sum(n)"), "+-*/%", "+-", ("max(n)", "min(r)", "avg(id)")):
            self.compare(f"SELECT g,{left} {op} {sign}{right} AS value FROM t GROUP BY g ORDER BY value,g")
        self.assertIn("AVG integer bound", self.cli("SELECT -avg(n) FROM t WHERE g=1", error=True))
        self.assertIn("AVG integer bound", self.cli("SELECT max(n)+ -avg(n) FROM t WHERE g=1", error=True))
        self.create("CREATE TABLE t(n); INSERT INTO t VALUES(3),('4'),(NULL);")
        self.compare("SELECT min(n),max(n),-min(n) FROM t")
        for expr in ("-max(n)", "sum(n) - +max(n)", "min(n)+max(n)", "-group_concat(n)", "-n",
                     "-count(*) AS n+1", "+max(n) AS n+1", "count(*) + -n", "-length(n)"):
            self.cli("SELECT " + expr + " FROM t", error=True)

    def test_round_total_and_having(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,n INTEGER,r REAL); CREATE INDEX i ON t(g);",
                    512, [(1,1,1,0.5), (2,1,2,-0.5), (3,2,-1,0.49999999999999994),
                          (4,2,-2,-1.5), (5,3,None,None), (6,4,1,2**52-0.5),
                          (7,4,1,2**52), (8,4,2,2**53), (9,5,0,-1.25)])
        self.compare("SELECT round(n),round(r),r FROM t ORDER BY id",
                     "SELECT round(id),round(c) FROM (SELECT id,r AS c FROM t) ORDER BY id",
                     "SELECT round(avg(n)),total(n),total(DISTINCT n) FROM t",
                     "SELECT total(n),round(total(n)),round(sum(n)),round(avg(n)) FROM t WHERE g=6",
                     "SELECT total(n),round(count(*)) FROM t WHERE g=3",
                     "SELECT total(n) FROM t WHERE g=0 GROUP BY g",
                     "SELECT round(count(*)) FROM t WHERE id>7",
                     "SELECT g,round(avg(n)) AS m FROM t GROUP BY g ORDER BY avg(n),g",
                     "SELECT g,round(avg(n)) AS m FROM t GROUP BY g ORDER BY m,g",
                     "SELECT g,round(avg(n)) AS m FROM t GROUP BY g HAVING m>0 AND avg(n)<2 ORDER BY g",
                     "SELECT g,total(n)-count(n),min(n)+ -total(n) FROM t GROUP BY g ORDER BY total(n),g",
                     "SELECT g,total(n) AS a FROM t GROUP BY g HAVING a>=0 AND count(*)>0 ORDER BY g",
                     "SELECT g,round(min(r)),round(max(r)) FROM t GROUP BY g ORDER BY g",
                     "SELECT total(n),round(avg(n)) FROM t INDEXED BY i WHERE g=1 HAVING count(*)>1 AND sum(n)=3",
                     "SELECT count(*) FROM t WHERE id<0 HAVING count(*)=0 AND total(n)=0",
                     "SELECT DISTINCT count(*) FROM t GROUP BY g HAVING count(*)>0 AND sum(n)>0 ORDER BY 1 LIMIT 1",
                     "SELECT g FROM t GROUP BY g HAVING " + " AND ".join(["count(*)>0"]*8) + " ORDER BY g")
        self.compare("SELECT g FROM t GROUP BY g HAVING count(*)>0 OR sum(n)<0 ORDER BY g")
        for suffix in ("HAVING count(*)>0 OR", "HAVING count(*)>0 AND",
                       "HAVING " + " AND ".join(["count(*)>0"]*9)):
            self.cli("SELECT g FROM t GROUP BY g " + suffix, error=True)
        self.compare("SELECT total(r) FROM t")
        for expr in ("length(total(n))", "round(n,1)", "round(total(n),2)", "round(*)"):
            self.cli("SELECT " + expr + " FROM t", error=True)
        self.create("CREATE TABLE t(v); INSERT INTO t VALUES(9007199254740992),(1),(-1),('1');")
        self.compare("SELECT total(v) FROM t WHERE rowid=1", "SELECT round(v) FROM t WHERE rowid<4 ORDER BY rowid")
        self.cli("SELECT total(v) FROM t WHERE rowid<4", error=True)
        self.compare("SELECT total(v) FROM t WHERE rowid=4")
        self.cli("SELECT round(v) FROM t WHERE rowid=4", error=True)

    def test_calculated_order(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,n INTEGER,s TEXT);
                       CREATE INDEX by_g ON t(g);""", 512, [
            (1,1,-(2**63),"a"), (2,2,None,None), (3,3,2**63-1,"A"), (4,4,-3,"雪"),
            (5,4,-2,"É"), (6,5,1,"hi"), (7,5,4,"there"), (8,6,3,"abc")])
        self.compare("SELECT g,group_concat(s) FROM t GROUP BY g ORDER BY -1 * length(group_concat(s)),g",
                     "SELECT g,count(*) FROM t GROUP BY g ORDER BY length(group_concat(s,'/')) DESC,g",
                     "SELECT g,sum(n) FROM t GROUP BY g ORDER BY -1 * sum(n),sum(n) DESC,g",
                     "SELECT g FROM t GROUP BY g ORDER BY -min(n),g",
                     "SELECT g FROM t GROUP BY g ORDER BY +max(n) DESC,g",
                     "SELECT g FROM t GROUP BY g ORDER BY 0 * min(n),g DESC LIMIT 3 OFFSET 1",
                     "SELECT g FROM t GROUP BY g ORDER BY -2 * sum(n) DESC,g",
                     "SELECT g,round(avg(id)) AS m FROM t GROUP BY g ORDER BY round(avg(id)),avg(id),g",
                     "SELECT g FROM t GROUP BY g HAVING count(*)>0 ORDER BY upper(min(s)),g",
                     "SELECT g FROM t GROUP BY g ORDER BY length(group_concat(s)),length(group_concat(s)),g",
                     "SELECT g FROM t INDEXED BY by_g WHERE g=4 GROUP BY g ORDER BY -2 * count(*)",
                     "SELECT g FROM t GROUP BY g ORDER BY -9223372036854775808 * count(*),g")
        for factor, expr, direction in itertools.product(
                (-(2**63), -3, -1, 0, 1, 2**63-1),
                ("count(*)", "sum(n)", "max(n)", "total(id)", "length(group_concat(s))", "round(avg(id))"),
                ("ASC", "DESC")):
            self.compare(f"SELECT g,count(n) FROM t GROUP BY g ORDER BY {factor} * {expr} {direction},g")
        query = "SELECT g FROM t GROUP BY g ORDER BY ? * sum(n),g LIMIT ?"
        self.assertEqual(self.cli(query, "-1", "4"), self.cli(query.replace("?", "-1", 1), "4"))
        for expr in ("2 * g", "2 * group_concat(s)", "length(count(*)) AS x", "-max(s)",
                     "-9223372036854775809 * count(*)", "-1 * count(*) + count(*)", "round(avg(n))",
                     "length(group_concat(s)),2"):
            self.cli("SELECT g FROM t GROUP BY g ORDER BY " + expr, error=True)
        self.cli(query, "text:x", "2", error=True)

    def test_math_limits(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, x INTEGER, y TEXT);
                       INSERT INTO t VALUES(1,9223372036854775807,'a'),(2,1,'b');""")
        self.compare("SELECT sum(x)+1, sum(x)/count(*) FROM t WHERE id=1",
                     "SELECT count(*)+9223372036854775807 FROM t")
        self.assertIn("overflow", self.cli("SELECT count(*)+sum(x) FROM t", error=True))
        self.assertIn("overflow", self.cli("SELECT sum(x)*0 FROM t", error=True))
        self.compare("SELECT count(*)+sum(y),sum(y)+count(*) FROM t WHERE id=1")
        for expr in ("sum(x)+x", "count(*)+sum(x)+1", "count(DISTINCT)",
                     "count(*)/max(y)", "min(y)*2", "sum(x)+'oops'", "count(*) AS n+1",
                     "count(*)+count(*) AS a AS b", "sum(x)+count(not_here)"):
            self.cli(f"SELECT {expr} FROM t WHERE id=1", error=True)
        self.cli("SELECT count(*)+? FROM t", "text:x", error=True)
        self.cli("SELECT count(*)+count(*) FROM t GROUP BY 2", error=True)

    def test_filtered_arithmetic(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,v INTEGER);
                       INSERT INTO t VALUES (1,1,5),(2,1,-3),(3,2,7),(4,2,NULL),(5,3,NULL);""")
        self.compare(
            "SELECT sum(id)-count(*) FILTER (WHERE id>=3) FROM t",
            "SELECT k,count(*) OVER (),sum(id)-count(*) FILTER (WHERE id>=3) AS diff,lag(count(*)) OVER w "
            "FROM t GROUP BY k WINDOW w AS (ORDER BY k) ORDER BY diff,k",
            "SELECT k,count(*) FILTER (WHERE v<0)-count(*) FILTER (WHERE v>0) AS net FROM t GROUP BY k "
            "HAVING net<1 ORDER BY net,k",
            "SELECT 5 - sum(id) FILTER (WHERE v>=1),sum(v) FILTER (WHERE id>1) + -count(*) FILTER (WHERE id<3) FROM t",
            "SELECT -sum(v) FILTER (WHERE v<0),count(*)>sum(id) FILTER (WHERE v>5) FROM t",
            "SELECT k,lag(sum(v)) OVER (ORDER BY k),sum(v)+sum(v) FILTER (WHERE v>0) "
            "FROM t GROUP BY k ORDER BY k",
        )
        for sql in (
            "SELECT count(*)+sum(v) FILTER (WHERE missing>1) FROM t LIMIT 0",
            "SELECT count(*)+sum(v) FILTER (WHERE count(*)>1) FROM t",
            "SELECT sum(v)+count(*) FILTER (WHERE id>0) FILTER (WHERE id<2) FROM t",
            "SELECT sum(v)+count(*) FILTER (WHERE v>1) OVER () FROM t",
        ):
            self.cli(sql, error=True)

    def test_streaming_summary(self):
        # One more row than a sort buffer can hold. Keep every aggregate
        # independent, including hidden HAVING and window inputs.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,v INTEGER,r REAL);
                       WITH RECURSIVE s(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM s WHERE i<65536)
                       INSERT INTO t SELECT i,CASE WHEN i%3>0 THEN i END,i%5 FROM s;""")
        self.compare(
            "SELECT count(*) FROM t GROUP BY v",
            "SELECT 'summary',count(*),sum(id),NULL,avg(v),x'ff' FROM t",
            "SELECT 'summary',count(*),sum(id) FROM (SELECT id FROM t)",
            "SELECT 'summary',count(*),count(*) OVER (),sum(id) FROM t",
            "SELECT count(*),count(v),sum(id),avg(v),total(v),sum(r),sum(rowid) FROM t",
            "SELECT count(DISTINCT v<3),avg(DISTINCT v<3),sum(DISTINCT id>65535),total(DISTINCT v>NULL) FROM t",
            "SELECT id<32768,v IS NULL,avg(DISTINCT v>3),count(DISTINCT id=1) FILTER (WHERE id<2) "
            "FROM t GROUP BY 1,2 ORDER BY 1,2",
            "SELECT sum(v) FILTER (WHERE id<10),count(*) FILTER (WHERE v IS NULL),total(v) FILTER (WHERE id<0),"
            "sum(v) FILTER (WHERE v IS NULL),avg(r) FILTER (WHERE id<6) FROM t",
            "SELECT count(*) OVER (),sum(id),count(*) FILTER (WHERE id<5) AS hits,"
            "first_value(count(*)) OVER () FROM t HAVING hits=5",
            "SELECT count(*) OVER (),sum(id) FROM t HAVING count(*)>65537",
            "SELECT sum(id) FROM t LIMIT 1 OFFSET 1",
            "SELECT count(*)-count(v),sum(r) FROM (SELECT id,v,r FROM t)",
            "WITH q AS (SELECT id,v FROM t ORDER BY id) SELECT count(*),sum(v),count(*) OVER () FROM q",
            "SELECT count(*),sum(id),avg(v),total(r) FROM t WHERE id<0",
            "SELECT v<=25000 AS early,id>40000 AS late,count(*) FROM t GROUP BY 1,2 ORDER BY 1,2",
            "SELECT v<=25000 AS early,count(*) FROM t WHERE id<65536 GROUP BY 1 ORDER BY 1",
            "SELECT v<=25000 AS early,count(*) FILTER (WHERE v>0) FROM t GROUP BY 1 ORDER BY 1",
            "SELECT count(*) FILTER (WHERE v<=25000),count(*) FILTER (WHERE v>25000),"
            "count(*) FILTER (WHERE v IS NULL) FROM t",
        )
        for sql in (
            "SELECT sum(DISTINCT v) FROM t",
            "SELECT count(*) FROM t GROUP BY v HAVING sum(id)>0",
            "SELECT v<=25000 AS early,count(DISTINCT v) FROM t GROUP BY 1 ORDER BY 1",
            "SELECT v<=25000 AS early,id,count(*) FROM t GROUP BY 1 ORDER BY 1",
            "SELECT id,sum(v) FROM t",
            "SELECT min(v),sum(v) FROM t",
        ):
            self.cli(sql, error=True)

    def test_streaming_flags(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create(f"""CREATE TABLE t(v INTEGER, label TEXT, id INTEGER PRIMARY KEY DESC){layout};
                        WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65538)
                        INSERT INTO t SELECT CASE WHEN i%3>0 THEN i%3 END,
                                             CASE WHEN i%3>0 THEN printf('%d',i%3) END,i FROM s;""")
            for flag in ("v=1", "v<id", "v IS NULL", "v IS 2", "label LIKE '2%'"):
                self.compare(f"SELECT {flag} AS f,count(*) AS n FROM t GROUP BY f ORDER BY f",
                             f"SELECT count(*) FROM t GROUP BY {flag} ORDER BY count(*) LIMIT 2")
            self.compare(
                "SELECT v=1 AS f,count(*) AS n FROM t GROUP BY 1 ORDER BY f DESC NULLS FIRST LIMIT 2 OFFSET 1",
                "SELECT v=1 AS f,count(*),count(*)+1 FROM t GROUP BY 1 HAVING count(*)>0 ORDER BY 1 NULLS LAST",
                "SELECT v=1 AS f,count(*) FROM t WHERE v IS NULL GROUP BY 1 ORDER BY 1",
                "SELECT v=1 AS f,count(*) FROM t WHERE id<0 GROUP BY 1",
                "SELECT v=1 AS f,count(*) FROM t GROUP BY 1 HAVING count(*)>30000",
                "SELECT v IS NULL AS f,count(*) FROM (SELECT v FROM t LIMIT 65537) a GROUP BY 1 ORDER BY 1",
                "SELECT count(*) FROM (SELECT v FROM t LIMIT 65537) a GROUP BY v=1 ORDER BY 1",
                "SELECT v=1 AS f,count(*) FROM (SELECT v FROM t LIMIT 65537) a GROUP BY 1 ORDER BY 1",
                "SELECT v BETWEEN 1 AND 1 AS f,count(*) FROM (SELECT v FROM t LIMIT 65537) a GROUP BY 1 ORDER BY 1",
                "SELECT v NOT BETWEEN NULL AND 1 AS f,count(*) FROM t GROUP BY 1 ORDER BY 1",
                "SELECT v IN (NULL,1,1) AS f,count(*) FROM (SELECT v FROM t LIMIT 65537) q GROUP BY f ORDER BY 1",
                "SELECT v NOT IN () AS f,count(*) FROM t GROUP BY f ORDER BY 1",
                "SELECT label IN ('1','1') AS f,count(*),sum(id) FILTER (WHERE v=2) FROM t GROUP BY f ORDER BY f",
                "SELECT DISTINCT count(*) FROM t GROUP BY v=1 ORDER BY 1",
            )
            # A grouping key with many possible values still needs the sort buffer.
            self.assertIn("sort row or field limit", self.cli("SELECT count(*) FROM t GROUP BY id", error=True))

    def test_distinct_flag_matrix(self):
        values = (None, 0, -1, 1, 2**53, 2**53+1, 2**63-1, -2**63, .5, "", "test", b"", b"test")
        rows = [(v, w, i, v) for i, (v, w) in enumerate(itertools.product(values, repeat=2))]
        flags = ("x IN (1,0,NULL)", "x NOT IN ()", "x IN ('test',x'74657374')", "x NOT IN ('',x'')",
                 "v<1", "v IS NULL", "v BETWEEN NULL AND 3", "w<>v", "w>9007199254740992", "w IS NOT v")
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(v INTEGER,w REAL,id INTEGER PRIMARY KEY DESC,x)" + layout, 512, rows)
            for a, b in itertools.product(flags, repeat=2):
                self.compare(*(f"SELECT DISTINCT {a} AS f,{b} AS g FROM t {order} LIMIT 5 OFFSET 1"
                               for order in ("ORDER BY 2,1 DESC NULLS FIRST", "ORDER BY 1 DESC,2 NULLS LAST", "")))

    def test_distinct_flags(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create(f"""CREATE TABLE t(v INTEGER,w INTEGER,id INTEGER PRIMARY KEY DESC){layout};
                        WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65537)
                        INSERT INTO t SELECT nullif(i%3,0),nullif((i/3)%3,0),i FROM s;""")
            self.compare(
                "SELECT DISTINCT v=1 FROM t",
                "SELECT DISTINCT v=1,w=1 FROM t",
                "SELECT DISTINCT v=1 AS a,w>1 AS b FROM t ORDER BY b DESC,a NULLS LAST LIMIT 5 OFFSET 2",
                "SELECT DISTINCT v=1 AS a,v=1 AS again,w=1 AS b FROM t ORDER BY b,a",
                "SELECT DISTINCT w>1,v IN (NULL,1) FROM t ORDER BY 2,1",
                "SELECT DISTINCT w>1,v IN (NULL,1) FROM t LIMIT 2 OFFSET 1",
                "SELECT DISTINCT w>1,v IN (NULL,1) FROM t LIMIT 2 OFFSET 6",
                "SELECT DISTINCT w=1,v=1 FROM t WHERE id<0 ORDER BY 1,2",
            )
            for projection in ("v=1,id", "v=1,w=1,id>10", "v=1,w"):
                self.assertIn("sort row or field limit", self.cli(
                    f"SELECT DISTINCT {projection} FROM t ORDER BY 1,2", error=True))
        # These three distinct tuples need only six flags. Keeping their
        # original BLOBs would exceed the 16 MiB sort payload budget.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,v INTEGER,b BLOB);
                       INSERT INTO t VALUES(1,NULL,zeroblob(6200000)),(2,0,zeroblob(6200000)),
                                           (3,1,zeroblob(6200000));""", 65536)
        self.compare("SELECT DISTINCT b IN (x''),v=1 FROM t ORDER BY 2")
        self.assertIn("sort payload limit", self.cli("SELECT DISTINCT b,v FROM t ORDER BY 2", error=True))
        # Even with every possible result seen, a later bad input must fail before output.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT);
                       INSERT INTO t VALUES(1,NULL),(2,'no'),(3,'yes'),(4,x'00');""")
        self.cli("SELECT DISTINCT s LIKE 'y%' FROM t LIMIT 1", error=True)

    def test_streaming_flag_pairs(self):
        # Cycle the inputs independently so every combination of NULL, 0
        # and 1 occurs. Change the physical key order and the SELECT order.
        for layout in ("", " WITHOUT ROWID"):
            self.create(f"""CREATE TABLE t(v INTEGER,w INTEGER,id INTEGER PRIMARY KEY DESC){layout};
                        WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65537)
                        INSERT INTO t SELECT nullif(i%3,0),nullif((i/3)%3,0),i FROM s;""")
            for source in ("t", "(SELECT w,id,v FROM t) q"):
                self.compare(
                    f"SELECT v IN (1,1) AS a,w>1 AS b,count(*),count(v),sum(id),avg(w),total(w) "
                    f"FROM {source} GROUP BY b,a ORDER BY a,b",
                    f"SELECT v=1 AS a,w>1 AS b,count(*) FILTER (WHERE v=2),sum(id) FILTER (WHERE w=1) AS s "
                    f"FROM {source} GROUP BY 1,2 HAVING count(*)>1 ORDER BY s DESC,a,b LIMIT 5 OFFSET 1",
                    f"SELECT v=1 AS a,v=1 AS again,count(*) AS n FROM {source} GROUP BY w>1,a ORDER BY n,a",
                    f"SELECT count(*) FROM {source} GROUP BY v=1,w>1 ORDER BY 1",
                    f"SELECT v=1 AS a,count(*) FROM {source} GROUP BY a,a ORDER BY a",
                    f"SELECT v=1 AS a,w=1 AS b,count(*) FROM {source} WHERE id<0 GROUP BY 2,1 ORDER BY 1,2",
                )
            for by in ("v=1,id", "v=1,w=1,id>10"):
                self.assertIn("sort row or field limit", self.cli(f"SELECT count(*) FROM t GROUP BY {by}", error=True))
            self.assertIn("sort row or field limit", self.cli(
                "SELECT count(DISTINCT id) FROM t GROUP BY v=1,w=1", error=True))
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,v INTEGER);
                       INSERT INTO t VALUES(1,-1),(2,9223372036854775807),(3,1);""")
        self.assertIn("overflow", self.cli(
            "SELECT v>0 AS a,id>1 AS b,sum(v) FROM t GROUP BY b,a ORDER BY a,b LIMIT 1", error=True))

    def test_streaming_flag_measures(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create(f"""CREATE TABLE t(v INTEGER,r REAL,id INTEGER PRIMARY KEY){layout};
                        WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65538)
                        INSERT INTO t SELECT CASE WHEN i%3>0 THEN i%3 END,i%5,i FROM s;""")
            self.compare(
                "SELECT v=1 AS f,count(v),sum(id),avg(v),total(r) FROM t GROUP BY f ORDER BY f",
                "SELECT v=1 AS f,count(*) FILTER (WHERE id<0) FROM t GROUP BY f ORDER BY f",
                "SELECT v=1 AS f,count(*) FILTER (WHERE v=1),count(v) FILTER (WHERE r>1),"
                "sum(r) FILTER (WHERE v IS NULL),avg(r) FILTER (WHERE v=2),total(id) FILTER (WHERE id<0) "
                "FROM t GROUP BY f ORDER BY f DESC NULLS FIRST",
                "SELECT v NOT BETWEEN 1 AND 1 AS f,sum(id)-sum(id) FILTER (WHERE r>2) AS n "
                "FROM t GROUP BY f HAVING count(*)>1 ORDER BY n DESC,f LIMIT 2 OFFSET 1",
                "SELECT v<=1 AS f,count(*)-count(v) AS missing FROM t "
                "GROUP BY 1 HAVING count(*)>0 ORDER BY missing DESC,1",
                "SELECT sum(id),avg(r) FROM t GROUP BY v=1 ORDER BY sum(id)",
                "SELECT v>1 AS f,count(v),sum(id),total(r) FROM (SELECT v,id,r FROM t LIMIT 65537) q "
                "GROUP BY f ORDER BY f",
                "SELECT v=1 AS f,sum(id),count(v) FROM t WHERE id<0 GROUP BY f ORDER BY f",
            )
            if layout:
                self.assertIn("sort row or field limit", self.cli(
                    "SELECT v=1 AS f,min(id) FROM t GROUP BY f ORDER BY f", error=True))
            else:
                self.compare("SELECT v=1 AS f,min(id),max(oid) FROM t GROUP BY f ORDER BY f",
                             "SELECT v=1 AS f,id<100 AS early,count(*),min(id) FILTER (WHERE id>20),"
                             "max(id) FILTER (WHERE v IS NULL) AS hi FROM t GROUP BY early,f ORDER BY hi,f,early",
                             "SELECT v=1 AS f,count(*) FROM t GROUP BY f HAVING max(id)>65536 ORDER BY f",
                             "SELECT v=1 AS f,max(id) FILTER (WHERE id<3) AS hi FROM t "
                             "GROUP BY f HAVING hi>0 ORDER BY hi,f")
            for expr in ("min(r)", "max(v)", "sum(DISTINCT v)", "group_concat(v)"):
                self.assertIn("sort row or field limit", self.cli(
                    f"SELECT v=1 AS f,{expr} FROM t GROUP BY f ORDER BY f", error=True))
        # No group is delivered if another group's sum overflows late.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,v INTEGER);
                       INSERT INTO t VALUES(1,-1),(2,9223372036854775807),(3,1);""")
        self.assertIn("overflow", self.cli("SELECT v>0 AS f,sum(v) FROM t GROUP BY f ORDER BY f LIMIT 1", error=True))

    def test_summary_copy_budget(self):
        # Repeated projections can copy one BLOB many times in a subquery.
        # Drop each transient row, but keep the 16 MiB limit within a row.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,b BLOB);
                       INSERT INTO t VALUES (1,zeroblob(1048576)),(2,zeroblob(1048576));""", 65536)

        def query(n):
            fields = ",".join(f"b AS b{i}" for i in range(n))
            counts = ",".join(f"count(b{i})" for i in range(n))
            return f"SELECT {counts} FROM (SELECT {fields} FROM t)"

        self.compare(query(16))
        self.assertIn("payload limit", self.cli(query(17), error=True))

    def test_arithmetic_preserves_count_shortcut(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, n INTEGER);
                       WITH RECURSIVE s(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM s WHERE i<65536)
                       INSERT INTO t SELECT i,i%3 FROM s;""")
        run = subprocess.run([BINARY, self.file, "--stats", "SELECT count(*)-1 FROM t"],
                             check=True, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.stdout, "[65536]\n")
        signed = subprocess.run([BINARY, self.file, "--stats", "SELECT -count(*) FROM t"],
                                check=True, capture_output=True, text=True, timeout=10)
        self.assertEqual(signed.stdout, "[-65537]\n")
        remainder = subprocess.run([BINARY, self.file, "--stats", "SELECT mod(count(*),2) FROM t"],
                                   check=True, capture_output=True, text=True, timeout=10)
        self.assertEqual(remainder.stdout, "[1.0]\n")
        self.assertEqual(remainder.stderr, run.stderr)
        self.compare("SELECT mod(9,count(*)) FROM (SELECT id FROM t)")
        # One row beyond the group buffer. Count the inner stream once,
        # then apply the sign and comparison to the final count.
        self.compare("SELECT count(*) FROM (SELECT n FROM t)",
                     "SELECT -count(*)<-65536 FROM (SELECT n FROM t)",
                     "SELECT 65537-count(*) FROM (SELECT n FROM t LIMIT 65537 OFFSET 1)")
        self.assertIn("records_decoded=0", signed.stderr.splitlines()[-1])
        self.assertIn("records_decoded=0", run.stderr.splitlines()[-1])

    def test_labelled_counts(self):
        for layout in ("", " WITHOUT ROWID"):
            self.create("""CREATE TABLE t(n INTEGER,id INTEGER PRIMARY KEY)""" + layout + """;
                           WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<2500)
                           INSERT INTO t SELECT CASE WHEN i%3>0 THEN i END,i FROM s;""", 512)

            def stats(sql):
                self.compare(sql)
                result = subprocess.run([BINARY, self.file, "--stats", sql],
                                        capture_output=True, check=True, text=True, timeout=10)
                return dict(field.split("=") for field in result.stderr.splitlines()[-1].split())

            plain = stats("SELECT count(*) FROM t")
            self.assertGreater(int(plain["pages_visited"]), 1)
            self.assertEqual(plain["records_decoded"], "0")
            for query in (
                "SELECT 'table',count(*) FROM t",
                "SELECT count(*),x'ffee',NULL,-2,1.5,'',count(*) FROM t",
                "SELECT DISTINCT count(*) AS n,'t' AS tag FROM t ORDER BY tag,1 DESC LIMIT 1",
                "SELECT 't',count(*) AS size FROM t ORDER BY count(*)",
                "SELECT 't',-count(*),count(*)+2,typeof(count(*)),mod(count(*),7) FROM t",
                "SELECT n,tag FROM (SELECT 't' AS tag,count(*) AS n FROM t)",
            ):
                self.assertEqual(stats(query), plain, query)
            for query in ("SELECT 't',count(n) FROM t",
                          "SELECT 't',count(*) FILTER (WHERE n IS NULL) FROM t",
                          "SELECT 't',count(*) FROM t WHERE n>0",
                          "SELECT 't',count(*),sum(n) FROM t"):
                self.assertEqual(stats(query)["records_decoded"], "2500", query)
            self.compare("SELECT 't',count(*) FROM t WHERE id>3500",
                         "SELECT 't',count(*) FROM t GROUP BY 't' HAVING count(*)>0",
                         "SELECT 't',count(*) FROM t HAVING count(*)=0",
                         "SELECT 't',count(*) FROM t LIMIT 0",
                         "SELECT 't',count(*) FROM t LIMIT 1 OFFSET 1",
                         "SELECT 't',count(*) FROM t UNION ALL SELECT 'u',count(*) FROM t LIMIT 1 OFFSET 1")
            self.cli("SELECT 't',count(*) FROM t ORDER BY 3", error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY);")
        self.compare("SELECT 'empty',count(*),1.25,x'ff' FROM t",
                     "SELECT 'empty',count(*) FROM t GROUP BY 1",
                     "SELECT 'empty',count(*) FROM t HAVING count(*)=0")

    def test_wrapped_aggregates(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,s TEXT,k INTEGER);
                       CREATE INDEX i ON t(g);""", 512,
                    [(1,1,"É",1), (2,1,"a",2), (3,2,"",3), (4,2,"a\0b",4), (5,3,None,None),
                     (6,4,"雪"*1200,-300), (7,5,"Hello",0)])
        self.compare("SELECT g,length(group_concat(s)) AS size FROM t GROUP BY g ORDER BY size,g",
                     "SELECT g,length(group_concat(s)) AS size FROM t GROUP BY g HAVING size>=1 ORDER BY g",
                     "SELECT length(group_concat(s,'/')),typeof(group_concat(s)),length(count()) FROM t WHERE g=2",
                     "SELECT g,upper(min(s)),lower(max(s)),typeof(sum(k)) FROM t GROUP BY g ORDER BY g",
                     "SELECT typeof(avg(k)),length(sum(k)),upper(count(DISTINCT k)) FROM t",
                     "SELECT g,typeof(sum(k)) AS storage FROM t GROUP BY g ORDER BY sum(k),g",
                     "SELECT g,length(group_concat(s)),sum(k)+count(*) FROM t GROUP BY g ORDER BY g",
                     "SELECT length(group_concat(s)) FROM t INDEXED BY i WHERE g=1",
                     "SELECT length(group_concat(s)),typeof(sum(k)),upper(min(s)) FROM t WHERE g=100",
                     "SELECT DISTINCT length(count(*)) FROM t GROUP BY g ORDER BY 1",
                     "SELECT length(count(*)) FROM t WHERE id=17",
                     "SELECT length(count(*)) FROM t WHERE id>2 LIMIT 1",
                     "SELECT typeof(count(1)) FROM t WHERE g=4",
                     "SELECT size FROM (SELECT g,length(group_concat(s)) AS size FROM t GROUP BY g ORDER BY g) WHERE size>1")
        if sqlite3.sqlite_version_info >= (3, 44):
            self.compare("SELECT g,concat('x',count(1),' items') AS label FROM t GROUP BY g ORDER BY count(1),g",
                         "SELECT concat(count(*),' tracks') FROM t",
                         "SELECT concat('(',sum(k),')') FROM t WHERE id=80",
                         "SELECT g,length(group_concat(s,'|' ORDER BY id DESC)) FROM t GROUP BY g ORDER BY g",
                         "SELECT length(string_agg(s,'::' ORDER BY id)) FROM t WHERE g=1")
        for expr in ("length(*)", "length(sum(k)+1)", "length(group_concat(s)) * 2", "length(count(*) AS n)",
                     "upper(upper(count(*)))", "concat(count(*),max(s))", "upper(avg(k))", "length(avg(k))"):
            self.cli("SELECT " + expr + " FROM t", error=True)
        self.compare("SELECT length(count(*)) FROM (SELECT g FROM t)")
        self.cli("SELECT length(count(*)) FROM (SELECT g FROM t) GROUP BY bad", error=True)
        self.cli("SELECT concat(count(*),' items') AS label FROM t HAVING label=7", error=True)

    def test_aggregate_labels(self):
        # Turso groupby.sqltest 360 and 367. The product price is REAL.
        self.create("CREATE TABLE products(id INTEGER PRIMARY KEY,name TEXT,price REAL);"
                    "CREATE INDEX by_price ON products(price); INSERT INTO products VALUES"
                    "(1,'cap',10),(2,'jacket',49.95),(3,'case',10),(4,'cap',2),"
                    "(5,NULL,3),(6,'cap',NULL),(7,'hat',4.5),(8,'雪',0.001)")
        self.compare(
            "SELECT group_concat(name, ',') FROM products GROUP BY price "
            "HAVING (group_concat(name, ',') || price) LIKE 'ca%'",
            "SELECT group_concat(name, ',') FROM products GROUP BY price ORDER BY (group_concat(name, ',') || price)",
            "SELECT price,group_concat(name, ',') || price AS label FROM products GROUP BY price ORDER BY label,price",
            "SELECT price,(price || count(*)) AS label FROM products GROUP BY price ORDER BY 2,1",
            "SELECT price,count(*) FROM products GROUP BY price ORDER BY price || sum(id),price",
            "SELECT p.price,p.price || max(p.name) AS label FROM products p GROUP BY p.price ORDER BY label,1",
            "SELECT price,count(*) || price AS label FROM products GROUP BY price "
            "HAVING label GLOB '1*' AND count(*)=1 ORDER BY price",
            "SELECT price,group_concat(name) || price AS label FROM products GROUP BY price "
            "HAVING label NOT LIKE 'ca%' ORDER BY price",
            "SELECT price,min(name) || price FROM products GROUP BY price HAVING (price || max(name)) NOT GLOB '*at'",
            "SELECT price,avg(id) || price FROM products GROUP BY price HAVING count(*)>0 ORDER BY 1",
            "SELECT DISTINCT min(name) || price AS p FROM products GROUP BY price ORDER BY p",
            "SELECT p.price,group_concat(p.name) || p.price FROM products p INDEXED BY by_price "
            "WHERE price=10 GROUP BY p.price",
            "SELECT count(*) || price FROM products INDEXED BY by_price WHERE price=10 GROUP BY price",
            "SELECT count(*) || id FROM products WHERE id<0 GROUP BY id",
            "SELECT id,min(name) || id FROM (SELECT id,name FROM products) GROUP BY id ORDER BY 1",
            "SELECT label FROM (SELECT price,price || count(*) AS label FROM products GROUP BY price) ORDER BY label",
        )
        if sqlite3.sqlite_version_info >= (3, 44):
            self.compare("SELECT price,group_concat(name ORDER BY id DESC) || price AS title FROM products "
                         "GROUP BY price HAVING title LIKE 'ca%' ORDER BY title")
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(k TEXT, n INTEGER, id INTEGER PRIMARY KEY)" + layout,
                        rows=[("a\0b", 1, 1), ("c", 2, 2), ("雪", 3, 3), ("a\0b", 4, 4), (None, 5, 5)])
            self.compare("SELECT k,k || sum(n),count(DISTINCT n) || k FROM t GROUP BY k ORDER BY k",
                         "SELECT k,min(n) || k FROM t GROUP BY k HAVING (k || count(*)) LIKE 'A' ORDER BY k",
                         "SELECT k,count(*) || k FROM t GROUP BY k HAVING (k || sum(n)) LIKE NULL",
                         "SELECT k FROM t GROUP BY k HAVING (k || sum(n)) LIKE 'c~2' ESCAPE '~' ORDER BY k",
                         "SELECT k FROM t GROUP BY k ORDER BY (count(*) || k) DESC,k LIMIT 2 OFFSET 1")

    def test_aggregate_label_matrix(self):
        values = [None, "", "A", "a", "a\0b", "3", "x-y", "雪", "a%", "a_B", "🪐"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v TEXT,n INTEGER)", 512,
                    [(i, values[i % 11], values[i % 7], i % 3) for i in range(75)])
        for fn, sep, first in itertools.product(
                ("count(*)", "min(v)", "count(DISTINCT v)", "group_concat(v,'||')", "sum(n)"),
                ("", "':' || ", "' / ' || ", "NULL || "), (False, True)):
            expr = f"k || {sep}{fn}" if first else f"{fn} || {sep}k"
            self.compare(
                f"SELECT k,{expr} AS label FROM t GROUP BY k ORDER BY label,k",
                f"SELECT k FROM t GROUP BY k ORDER BY ({expr}) DESC,k LIMIT 8 OFFSET 1",
                f"SELECT k FROM t GROUP BY k HAVING ({expr}) LIKE '%a%' ORDER BY k",
                f"SELECT k,{expr} AS label FROM t GROUP BY k HAVING label NOT GLOB '*3*' ORDER BY k",
            )
        self.compare(
            "SELECT k,k || ': ' || count(*) FILTER (WHERE n=1) AS label FROM t "
            "GROUP BY k HAVING label LIKE 'a%' ORDER BY label,k",
            "SELECT a.k,a.k || ' - ' || min(b.id) AS label FROM t a JOIN t b ON a.id=b.id "
            "GROUP BY a.k ORDER BY label,a.k",
            "SELECT k || ' / ' || count(*) AS label FROM (SELECT k FROM t WHERE n=1) "
            "GROUP BY k ORDER BY label",
        )

    def test_aggregate_label_numbers(self):
        rng = random.Random(9811)
        # Stay in the supported fixed-point band for successful labels.
        values = [0.0, -0.0, 0.001, -0.001, 1e11, 999_999_999_999.0, -0.125, 0.99]
        for _ in range(8192):
            n = rng.randint(1, 999_999_999_999)
            point = rng.randint(0, len(str(n))+2)
            values.append(float(f"{rng.choice(('-', ''))}{n}e-{point}"))
        self.create("CREATE TABLE t(n REAL)", rows=[(v,) for v in values])
        self.compare("SELECT rowid || ' / ' || max(n),min(n) || rowid FROM t GROUP BY rowid ORDER BY rowid")
        # SQLite 3.46 prints 0.000981, while 3.53 prints 0.0009810000000000001.
        # The two versions also disagree on the two 14-digit examples.
        for value in (0.000981, 0.095544385468841, 6452487368960.9, 1e12, 1.2345678901234567):
            self.create("CREATE TABLE t(n REAL)", rows=[(value,)])
            self.cli("SELECT min(n) || rowid FROM t GROUP BY rowid", error=True)

    def test_aggregate_label_budget(self):
        self.create("CREATE TABLE t(k INTEGER)", rows=[(i,) for i in range(4097)])
        self.assertIn("group payload limit", self.cli(
            "SELECT k || ? || count(*) FROM t GROUP BY k", "text:" + "x"*4096, error=True))

    def test_invalid_aggregate_labels(self):
        self.create("CREATE TABLE t(k TEXT,x INTEGER,r REAL); INSERT INTO t VALUES('a',2,1.2345678901234567)")
        for expr in ("count(*) || x", "k || k", "k | | sum(x)", "k || sum(x) || k", "sum(x) || missing",
                     "count(*) || k+1", "count(*) || k COLLATE nocase", "count(*) || x AS label",
                     "k || sum(x) OVER ()", "sum(x) || k || 'x'", "k || sum(x) + 1",
                     "sum(x) || 'x' | | k", "sum(x) || 1 || k", "k || ? || count(*)"):
            with self.subTest(expr=expr):
                self.cli(f"SELECT {expr} FROM t GROUP BY k LIMIT 0", error=True)
        for tail in ("ORDER BY (count(*) || x)", "HAVING (count(*) || k) LIKE 4",
                     "HAVING (count(*) || x) LIKE 'x'", "HAVING (k || min(x)) LIKE 'a%' OR x=1",
                     "HAVING (sum(x) || k) LIKE 'ab' ESCAPE 'cc'", "HAVING (k || sum(x)) LIKE ?"):
            self.cli("SELECT k FROM t GROUP BY k " + tail, error=True)
        self.cli("SELECT max(r) || k FROM t GROUP BY k", error=True)
        self.create("CREATE TABLE t(k,x); INSERT INTO t VALUES (x'00ff',1)")
        self.cli("SELECT k || sum(x) FROM t GROUP BY k", error=True)

    def test_json_on_aggregates(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, g INTEGER, k TEXT, v, doc TEXT);"
                    "CREATE INDEX by_g ON t(g)", 512, [
            (-5, 1, "first", None, '{"a":[1,2]}'), (2, 1, "雪", -9223372036854775808, '{"a":true}'),
            (3, 1, "雪", 42, '{}'), (4, 2, "a\0b", "text\0end", '{"a":null}'),
            (7, 2, "x", 'slash/\\\n🪐"', '{"a":"t"}'), (8, 2, "z", "[1]", '{"a":"[1]"}'),
            (9, 3, "last", 42, '{"a": [0, true]}')])
        self.compare(
            "SELECT json_array_length(json_group_array(v)),json_type(json_group_object(k,v)) FROM t",
            "SELECT json_extract(json_group_array(v),'$[1]','$[2]','$[3]','$[99]') FROM t",
            "SELECT json_extract(json_group_array(v),'$[1]'),json_valid(json_group_object(k,v)) FROM t",
            "SELECT json_type(json_group_array(json_extract(doc,'$.a')),'$[1]') FROM t",
            "SELECT json_extract(json_group_object(k,v),'$.first') FROM t",
            "SELECT json_array_length(json_group_object(k,json_extract(doc,'$.a')),'$.last') FROM t",
            "SELECT json_type(json_group_array(v),NULL),json_extract(json_group_array(v)) FROM t",
            "SELECT json(json_group_array(v)),json(json_group_object(k,v)) FROM t WHERE id<0",
            "SELECT json_array_length(json_group_array(DISTINCT v)) FROM t WHERE id>0",
            "SELECT g,json_type(json_group_array(v),'$[0]') AS kind FROM t GROUP BY g ORDER BY kind,g",
            "SELECT g FROM t GROUP BY g ORDER BY json_array_length(json_group_array(v)),g",
            "SELECT g,count(*) FROM t GROUP BY g ORDER BY json_extract(json_group_array(k),'$[0]') DESC,g",
            "SELECT g FROM t GROUP BY g ORDER BY json(json_group_object(k,v)) DESC,g",
            "SELECT g,json_array_length(json_group_array(v) FILTER (WHERE id>2)) AS n "
            "FROM t GROUP BY g HAVING n>=1 ORDER BY n DESC,g",
            "SELECT json_extract(json_group_array(json_object('id',id,'value',v)),'$[0].value') "
            "FROM t INDEXED BY by_g WHERE g=2",
            "SELECT json_array_length(json_group_array(rowid)) FROM t INDEXED BY by_g WHERE g=4",
            "SELECT json(json_group_array(a.k)) FROM t a JOIN t b ON a.id=b.id WHERE a.id=3",
            "SELECT json_extract(json_group_array(v),'$[1]') FROM (SELECT v FROM t ORDER BY id LIMIT 4)",
            "WITH q AS (SELECT g,json_array_length(json_group_array(v)) AS n FROM t GROUP BY g) "
            "SELECT n FROM q ORDER BY g",
        )
        if sqlite3.sqlite_version_info >= (3, 44):
            self.compare("SELECT json_extract(json_group_array(v ORDER BY id DESC),'$[0]') FROM t",
                         "SELECT g,json(json_group_array(DISTINCT v ORDER BY v)) FROM t GROUP BY g")
        if sqlite3.sqlite_version_info >= (3, 45):
            # Turso agg-functions.sqltest lines 271 and 278. Compare the text
            # consumer on nonempty rows too. Empty raw JSONB differs by version.
            for tail in (" WHERE 1=0", "", " GROUP BY g ORDER BY g", " WHERE id>=3"):
                self.compare(
                    "SELECT json(jsonb_group_array(v)),json(jsonb_group_object('k',v)) FROM t" + tail,
                    "SELECT json(jsonb_group_object(k,v ORDER BY id DESC)) FROM t" + tail,
                    "SELECT json(jsonb_group_array(json_object('k',k,'a',doc -> '$.a') ORDER BY id)) FROM t" + tail,
                    "SELECT json(jsonb_group_array(DISTINCT v) FILTER (WHERE id>2)) FROM t" + tail,
                )
        self.create("CREATE TABLE t(v TEXT, id INTEGER PRIMARY KEY) WITHOUT ROWID;"
                    "INSERT INTO t VALUES ('first',1), ('last',2)")
        self.compare("SELECT json_extract(json_group_array(v),'$[1]') FROM t")

    def test_json_aggregate_limits(self):
        self.create("CREATE TABLE t(v)", rows=[("["*999 + "]"*999,), ("["*1000 + "]"*1000,)])
        self.compare("SELECT json_type(json_group_array(json(v))) FROM t WHERE rowid=1",
                     "SELECT json_valid(json_group_array(json(v))) FROM t WHERE rowid=2")
        for expr in ("json(json_group_array(json(v)))", "json(jsonb_group_array(json(v)))",
                     "json_extract(json_group_array(json(v)),'$[0]')"):
            self.cli(f"SELECT {expr} FROM t WHERE rowid=2", error=True)
        self.create("CREATE TABLE t(v); INSERT INTO t VALUES (CAST(zeroblob(1500000) AS TEXT))")
        # The 9 MB encoded array fits once but a second copy cannot fit.
        self.compare("SELECT json_array_length(json_group_array(v)) FROM t",
                     "SELECT length(a) FROM (SELECT json(json_group_array(v)) AS a FROM t)")
        self.assertIn("payload limit", self.cli(
            "SELECT json_extract(json_group_array(v),'$') FROM t", error=True))
        for expr in ("jsonb_group_array(v)", "jsonb_group_object('k',v)",
                     "json_type(jsonb_group_array(v))", "json(jsonb_group_array(v), '$')",
                     "json(json_group_array(missing))", "json(json_group_array(v) AS a)",
                     "json_array_length(json_group_array(v),'bad')", "json(json_group_array(v)) FILTER (WHERE 1)",
                     "json(json_group_array(v)) OVER ()", "json(json_group_array(*))"):
            with self.subTest(expr=expr):
                self.cli(f"SELECT {expr} FROM t LIMIT 0", error=True)

    def test_json_groups(self):
        controls = "".join(map(chr, range(32)))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v,r REAL)", 512,
                    [(-(2**63), "雪", "", 1.0), (-1, "雪", None, 2), (1, '"key"', "hi\\there", 3),
                     (2, "a\0b", controls, 4), (3, "x", 2**63-1, 5), (4, "y", -(2**63), 6),
                     (5, "雪", '雪/🪐"', 7), (6, "x", "null", 8), (7, "x", None, 9),
                     (8, "x", "null", 10), (2**63-1, "y", '{"n":1}', 11)])
        self.compare("SELECT json_group_array(v),json_group_array(id),json_group_array(k) FROM t",
                     "SELECT json_group_array(DISTINCT v) FROM t",
                     "SELECT json_group_array(json_object('n',v)) FROM t",
                     "SELECT json_group_object(k,v),json_group_object('x',v) FROM t",
                     "SELECT json_group_object(CAST(rowid AS TEXT),v) FROM t",
                     "SELECT json_group_object(rowid,v) FROM t",
                     "SELECT k,json_group_object(CAST(id AS TEXT),v) FROM t GROUP BY k ORDER BY k",
                     "SELECT json_group_array(v),json_group_object(k,v) FROM t WHERE id=0",
                     "SELECT json_group_array(v),json_group_object('tag',v) FROM t WHERE v IS NULL",
                     "SELECT json_group_array(v) AS a FROM t GROUP BY k ORDER BY a",
                     "SELECT k,length(json_group_array(v)) FROM t GROUP BY k ORDER BY 2,k",
                     "SELECT k,json_group_object(k,v) FROM (SELECT k,v FROM t ORDER BY id LIMIT 5) GROUP BY k ORDER BY k",
                     "SELECT k FROM t GROUP BY k ORDER BY length(json_group_array(v)),k")
        if sqlite3.sqlite_version_info >= (3,44):
            self.compare("SELECT json_group_array(v ORDER BY id DESC),json_group_object(k,id ORDER BY k,id) FROM t",
                         "SELECT json_group_array(DISTINCT v ORDER BY v DESC) FROM t",
                         "SELECT k,json_group_object(CAST(id AS TEXT),v ORDER BY id DESC) FROM t GROUP BY k ORDER BY k",
                         "SELECT json_group_array(id ORDER BY v,id),json_group_array(v ORDER BY k,id) FROM t")
        for expr in ("json_group_array(*)", "json_group_array(v,k)", "json_group_array(r)",
                     "json_group_object(k)", "json_group_object(k,v,id)", "json_group_object(DISTINCT k,v)",
                     "json_group_array(json_object(k,v))", "json_group_array(DISTINCT json_object('k',v))",
                     "json_group_object(CAST(id AS REAL),v)", "json_group_array(v ORDER BY unknown)"):
            self.cli(f"SELECT {expr} FROM t", error=True)

    def test_json_records(self):
        self.create("""
            CREATE TABLE t(id INTEGER PRIMARY KEY, g INTEGER, name TEXT, doc TEXT, price REAL);
            CREATE INDEX ix ON t(g);
            INSERT INTO t VALUES (-1,1,'a"b','{"a":[1]}',1.0), (2,1,NULL,'{"a":true}',2.0),
                                 (3,1,'雪','{}',3.0), (4,2,'[1]','bad',4.0);
        """)
        self.compare(
            "SELECT json_group_array(json_object('id',id,'g',g)) FROM t INDEXED BY ix WHERE g=1",
            "SELECT json_group_array(json_object('g',g,'id',rowid)) FROM t WHERE g=1",
            "SELECT json_group_array(json_object('id',x.id,'g',x.g,'name',x.name)) FROM t x WHERE g=1",
            "SELECT json_group_array(json_object('name',name,'name',id,'',g)) FROM t WHERE id<0",
            "SELECT json_group_array(json_object('a',doc->'a','s',doc->>'a','n',name)) "
            "FILTER (WHERE g=1) FROM t",
            "SELECT g,json_group_array(json_object('id',id,'a',json_extract(doc,'$.a'))) "
            "FILTER (WHERE g=1) FROM t GROUP BY g ORDER BY g",
            "SELECT json_group_array(json_object('id',id,'name',name)) FROM t WHERE g=9",
            "SELECT json_group_array(json_object('id',id,'name',name)) FROM "
            "(SELECT id,name FROM t ORDER BY id DESC LIMIT 2)",
            "SELECT x.id,json_group_array(json_object('id',y.id,'name',y.name,'g',x.g)) "
            "FROM t x LEFT JOIN t y ON x.id=y.id GROUP BY x.id ORDER BY x.id",
        )
        if sqlite3.sqlite_version_info >= (3, 45):
            self.compare(
                "SELECT json_group_array(json_object('id',id,'title',name) ORDER BY id DESC) "
                "FROM t INDEXED BY ix WHERE g=1",
                "SELECT g,json_group_array(json_object('a',json_extract(doc,'$.a'),'id',id,'j',json(doc)) "
                "ORDER BY name,id) FILTER (WHERE id<4) FROM t GROUP BY g ORDER BY g",
                "SELECT g FROM t GROUP BY g ORDER BY length(json_group_array(json_object('id',id,'n',name))),g",
            )
        for field in ("'price',price", "'name',x.name", "'name',missing", "g,name", "'id',NULL", "'x',doc->'a'",
                      "'x',json_extract(doc,'$[')", "'x',*", "'id'", "'x',json_object('y',g)"):
            with self.subTest(field=field):
                self.cli(f"SELECT json_group_array(json_object('id',id,{field})) FROM t", error=True)
        keys = ",".join(f"'k{i}',g" for i in range(16))
        self.compare(f"SELECT json_group_array(json_object({keys})) FROM t")
        self.cli(f"SELECT json_group_array(json_object({keys},'x',name)) FROM t", error=True)
        self.create("""
            CREATE TABLE t(name TEXT,g INTEGER,id INTEGER PRIMARY KEY DESC) WITHOUT ROWID;
            INSERT INTO t VALUES ('a',8,3),('b',7,4);
        """)
        self.compare("SELECT json_group_array(json_object('name',name,'g',g,'id',id)) FROM t")

    def test_json_record_budget(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, data TEXT)", 65536, [(1, "x" * (2**20))])
        keys = ",".join(f"'k{i}',data" for i in range(16))
        self.assertIn("payload limit", self.cli(f"SELECT json_group_array(json_object({keys})) FROM t", error=True))
        self.compare(f"SELECT json_group_array(json_object({keys})) FILTER (WHERE 0) FROM t")

    def test_json_order(self):
        if sqlite3.sqlite_version_info < (3, 44):
            self.skipTest("aggregate ORDER BY needs SQLite 3.44")
        values = [None, "null", "雪", 0, "0", -2**63, 2**63-1, '"', "[1,2]", "é", "a\0b", "", "a/b"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,k TEXT,v)", 512,
                    [(i, i % 5, f"key {i%9}", values[i*7 % len(values)]) for i in range(221)])
        for order in ("id", "id DESC", "k,id", "v DESC,id", "g DESC,k,v,id"):
            for clause in ("", " GROUP BY g ORDER BY g", " GROUP BY k ORDER BY k"):
                self.compare(f"SELECT json_group_array(v ORDER BY {order}),json_group_object(k,v ORDER BY {order}) "
                             f"FROM t{clause}",
                             f"SELECT json_group_array(DISTINCT v ORDER BY {order}) FROM t{clause}")
                if sqlite3.sqlite_version_info >= (3, 45):
                    self.compare(f"SELECT json_group_array(json_object('v',v) ORDER BY {order}) FROM t{clause}")

    def test_json_storage_and_bounds(self):
        self.create("CREATE TABLE t(k TEXT,v,g INTEGER); CREATE INDEX i ON t(g);"
                    "INSERT INTO t VALUES('x',1,2),('y',NULL,2),('z',2,4);")
        self.compare("SELECT json_group_array(rowid) FROM t INDEXED BY i WHERE g=2",
                     "SELECT json_group_object(CAST(rowid AS TEXT),g) FROM t INDEXED BY i WHERE g=2",
                     "SELECT json_group_object(k,v) FROM t WHERE g=2")
        self.create("CREATE TABLE t(k TEXT,v,id INTEGER PRIMARY KEY DESC) WITHOUT ROWID;"
                    "INSERT INTO t VALUES('a',10,1),('b',20,2),('b',NULL,3);")
        self.compare("SELECT json_group_object(k,v) FROM t", "SELECT json_group_array(id) FROM t")
        self.create("CREATE TABLE t(k,v);"
                    "INSERT INTO t VALUES('x',X'00FF'),(NULL,'a'),('r',1.25),(X'01','bad');")
        for sql in ("SELECT json_group_array(v) FROM t WHERE rowid=1",
                    "SELECT json_group_object(k,v) FROM t WHERE rowid=2",
                    "SELECT json_group_array(v) FROM t WHERE rowid=3",
                    "SELECT json_group_object(k,v) FROM t WHERE rowid=4"):
            self.cli(sql, error=True)
        # JSON expands each zero byte to six characters. The input fits in the
        # group buffer and the encoded value exceeds the shared output budget.
        self.create("CREATE TABLE t(v); INSERT INTO t VALUES(CAST(zeroblob(2800000) AS TEXT));")
        self.assertIn("group payload limit", self.cli("SELECT json_group_array(v) FROM t", error=True))

    def test_filtered_lists(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, g TEXT, name TEXT, sep TEXT, ok INTEGER);
                       CREATE INDEX by_g ON t(g);""", rows=[
            (1, "a", "same", "?", 0), (2, "a", "雪", ":", 1), (3, "a", None, "#", 1),
            (4, "a", "same", None, 1), (5, "a", "same", "/", 1), (6, "b", "?", ".", None),
            (7, "c", "", "/", 1), (8, "c", "a\0b", ":", 1)])
        self.compare(
            "SELECT g,count(*),group_concat(name,sep) FILTER (WHERE ok=1),"
            "json_group_array(name) FILTER (WHERE ok=1),json_group_object(id,name) FILTER (WHERE ok=1) "
            "FROM t GROUP BY g ORDER BY g",
            "SELECT group_concat(DISTINCT name) FILTER (WHERE ok=1),json_group_array(DISTINCT name) "
            "FILTER (WHERE ok=1),group_concat(name,'?') FILTER (WHERE name LIKE '?') FROM t",
            "SELECT group_concat(name) FILTER (WHERE 0),json_group_array(name) FILTER (WHERE NULL),"
            "json_group_object(name,g) FILTER (WHERE 0) FROM t WHERE id<0",
            "SELECT g,length(group_concat(name) FILTER (WHERE ok=1)) AS bytes,"
            "typeof(group_concat(id) FILTER (WHERE id=2)) FROM t GROUP BY g HAVING bytes>0 ORDER BY bytes,g",
            "SELECT json_group_array(json_object('title',name)) FILTER (WHERE ok=1) AS titles FROM t",
            "SELECT json_group_object(name,id) FILTER (WHERE name IS NOT NULL) FROM t",
            "SELECT group_concat(id) FILTER (WHERE g='a' AND rowid>2) FROM t INDEXED BY by_g WHERE g='a'",
            "SELECT group_concat(name,sep) FILTER (WHERE ok=1) FROM t INDEXED BY by_g WHERE g='a'",
            "WITH q AS (SELECT g,name,ok FROM t ORDER BY id LIMIT 6) SELECT g,json_group_array(name) "
            "FILTER (WHERE ok=1) FROM q GROUP BY g ORDER BY g",
            "SELECT x.id,json_group_array(y.name) FILTER (WHERE y.id IS NOT NULL) FROM t x "
            "LEFT JOIN t y ON x.id=y.id AND y.ok=0 WHERE x.id<=2 GROUP BY x.id ORDER BY x.id",
        )

    @unittest.skipIf(sqlite3.sqlite_version_info < (3, 44), "ordered aggregates require SQLite 3.44")
    def test_ordered_list_filters(self):
        # The first copy of a is excluded. Its sort key must not survive DISTINCT.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, g INTEGER, v TEXT, k INTEGER, sep TEXT, ok INTEGER);
                       INSERT INTO t VALUES(1,1,'a',0,';',0),(2,1,'b',1,'/',1),(3,1,'a',3,':',1),
                       (4,2,'y',NULL,'|',0),(5,1,'c',2,NULL,1),(6,1,'a',4,'-',1),(7,2,'',2,',',NULL),
                       (8,2,NULL,1,'#',1),(9,2,'雪',2,'!',0),(10,3,NULL,0,NULL,NULL);""")
        for order, guard in itertools.product(("k,id", "k DESC,id", "v NULLS LAST,id DESC", "id DESC"),
                                               ("ok=1", "NOT (ok=0)", "ok IS NULL", "ok IN (1,NULL)", "0")):
            self.compare(
                f"SELECT g,group_concat(DISTINCT v ORDER BY {order}) FILTER (WHERE {guard}),"
                f"json_group_array(DISTINCT v ORDER BY {order}) FILTER (WHERE {guard}) FROM t GROUP BY g ORDER BY g",
                f"SELECT string_agg(v,sep ORDER BY {order}) FILTER (WHERE {guard}),"
                f"group_concat(v,id ORDER BY {order}) FILTER (WHERE ok=0),"
                f"json_group_object(CAST(id AS TEXT),v ORDER BY {order}) FILTER (WHERE {guard}) FROM t",
            )
        self.compare(
            "SELECT g,group_concat(v ORDER BY k) FILTER (WHERE ok=1) AS names FROM t "
            "GROUP BY g ORDER BY group_concat(v ORDER BY k),g",
            "SELECT length(string_agg(v,'/' ORDER BY id) FILTER (WHERE k>1)) FROM t",
            "SELECT x.id,json_group_array(y.v ORDER BY y.id) FILTER (WHERE y.id IS NOT NULL) "
            "FROM t x LEFT JOIN t y ON x.id=y.ok WHERE x.id<=2 GROUP BY x.id ORDER BY x.id",
        )

    def test_list_filter_boundaries(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,v); INSERT INTO t VALUES(1,'ok'),(2,X'ff'),(3,NULL)")
        self.compare("SELECT json_group_array(v) FILTER (WHERE id<>2),group_concat(v) FILTER (WHERE id=1) FROM t")
        for expr in ("group_concat(v) FILTER (WHERE id=2)", "json_group_array(v) FILTER (WHERE id=2)",
                     "json_group_object(v,id) FILTER (WHERE id=3)", "json_group_array(v) FILTER (WHERE miss=1)",
                     "group_concat(v) FILTER (WHERE id=1) OVER ()", "group_concat(v) FILTER (id=1)",
                     "json_group_array(v) FILTER (WHERE id=?)", "length(v) FILTER (WHERE id=1)",
                     "group_concat(v) AS x FILTER (WHERE id=1)", "json_group_object(id,v) FILTER (WHERE 1;)"):
            with self.subTest(expr=expr):
                self.cli("SELECT " + expr + " FROM t", error=True)
        self.cli("SELECT id FROM t GROUP BY id ORDER BY length(group_concat(v) FILTER (WHERE id=1))", error=True)

    def test_distinct_list_types(self):
        # A single ORDER BY key identical to the argument can make SQLite
        # keep 1.0 instead of 1. A filtered-out REAL must not cause an error.
        self.create("CREATE TABLE t(v); INSERT INTO t VALUES(1),(1.0);")
        for name in ("group_concat", "json_group_array"):
            for order in (("", " ORDER BY v") if sqlite3.sqlite_version_info >= (3, 44) else ("",)):
                sql = f"SELECT {name}(DISTINCT v{order})"
                self.cli(sql + " FROM t", error=True)
                self.cli(sql + " FILTER (WHERE rowid>0) FROM t", error=True)
                self.compare(sql + " FILTER (WHERE rowid=1) FROM t")

    def test_group_concat(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,s TEXT,r REAL)",
                    rows=[(-(2**63), 1, "", 1.0), (-1, 1, None, 1.0), (1, 1, "雪", None),
                          (2, 2, None, None), (3, 1, "雪", 1.25), (4, 3, "a\0b", 1.0),
                          (5, 3, "", 0.5), (2**63-1, 1, "", None)])
        self.compare("SELECT group_concat(s),group_concat(id),group_concat(s,NULL) FROM t",
                     "SELECT k, group_concat(s,'|'), group_concat(s,''), group_concat(s,'雪') "
                     "FROM t GROUP BY k ORDER BY k",
                     "SELECT k,group_concat(DISTINCT s),group_concat(DISTINCT k) FROM t GROUP BY k ORDER BY k",
                     "SELECT k FROM t GROUP BY k ORDER BY group_concat(s,':'),k",
                     "SELECT group_concat(s,'''') AS names, count(*) FROM t GROUP BY k ORDER BY names DESC",
                     "SELECT group_concat(id) FROM t WHERE id=0",
                     "SELECT group_concat(s) FROM t WHERE id=2",
                     "SELECT group_concat(s) FROM t WHERE id=5",
                     "SELECT group_concat(s) FROM t GROUP BY k HAVING count(*)>1 ORDER BY k")
        if sqlite3.sqlite_version_info >= (3, 44):
            self.compare("SELECT string_agg(s,'::') FROM t GROUP BY k ORDER BY k")
        for bad in ("group_concat(DISTINCT s,',')", "group_concat(r)", "group_concat(s,unknown)",
                    "group_concat(s ORDER BY missing)", "string_agg(s)", "group_concat(*)"):
            self.cli("SELECT " + bad + " FROM t", error=True)
        self.create("CREATE TABLE t(v); INSERT INTO t VALUES(X'00FF');")
        self.cli("SELECT group_concat(v) FROM t", error=True)

    def test_input_order(self):
        if sqlite3.sqlite_version_info < (3, 44):
            self.skipTest("aggregate ORDER BY needs SQLite 3.44")
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, g INTEGER, v TEXT, k INTEGER, sep TEXT);
                       INSERT INTO t VALUES(1,1,'a',3,';'),(2,1,'b',2,'/'),(3,1,'a',1,':'),
                       (4,2,'y',NULL,'|'),(5,1,'c',4,'-'),(6,1,'b',5,NULL),(7,2,'',2,','),
                       (8,2,NULL,1,'#'),(9,2,'雪',2,'!'),(10,3,NULL,0,NULL);""")
        self.compare("SELECT group_concat(v ORDER BY k,g),group_concat(v ORDER BY k DESC,g DESC),count(*) FROM t",
                     "SELECT g,group_concat(v,sep ORDER BY k,id),string_agg(v,id ORDER BY k DESC,id) "
                     "FROM t GROUP BY g ORDER BY g DESC",
                     "SELECT g,group_concat(DISTINCT v ORDER BY k),group_concat(DISTINCT v ORDER BY k DESC) "
                     "FROM t GROUP BY g ORDER BY g",
                     "SELECT group_concat(v,'|' ORDER BY id DESC),group_concat(v, NULL ORDER BY k) FROM t",
                     "SELECT g, group_concat(v ORDER BY k DESC) AS result FROM t GROUP BY g "
                     "ORDER BY group_concat(v ORDER BY k),g LIMIT 2 OFFSET 1",
                     "SELECT group_concat(v ORDER BY k) FROM t WHERE id<0",
                     "SELECT x.g,group_concat(y.v,x.sep ORDER BY x.id DESC,y.id) "
                     "FROM t x LEFT JOIN t y USING(g) GROUP BY x.g ORDER BY x.g",
                     "SELECT group_concat(v ORDER BY t.rowid DESC) FROM t")
        self.create("""CREATE TABLE t(g TEXT,v TEXT,k REAL,sep TEXT,id INTEGER PRIMARY KEY) WITHOUT ROWID;
                       INSERT INTO t VALUES('a','x',1,'*',9),('a','y',2,'?',7),('b','z',1,NULL,1);""")
        self.compare("SELECT g,group_concat(v,sep ORDER BY k,id) FROM t GROUP BY g ORDER BY g")
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT,k TEXT COLLATE NOCASE,r REAL);
                       INSERT INTO t VALUES(1,'x','X',2.5);""")
        for expr in ("group_concat(s ORDER BY k)", "group_concat(s ORDER BY 1)", "group_concat(s ORDER BY q.id)",
                     "group_concat(s ORDER BY id NULLS LAST FIRST)", "group_concat(s,r)", "group_concat(s,unknown)",
                     "group_concat(DISTINCT s,id ORDER BY id)", "group_concat(s ORDER BY " + "id,"*8 + "id)"):
            self.cli("SELECT " + expr + " FROM t", error=True)

    def test_separator_columns(self):
        self.create("CREATE TABLE t(v TEXT,k INTEGER,sep TEXT);", rows=[
            ("a", 2, "b"), (None, 3, "/"), ("雪", -8, None), ("", 0, "o\0k"), ("p", 10, "☽")])
        self.compare("SELECT group_concat(v,sep),group_concat(v,k),group_concat(v,rowid) FROM t",
                     "SELECT group_concat(v,';' || '|'),group_concat(v,''||NULL) FROM t",
                     "SELECT group_concat(v,sep) FROM t GROUP BY k ORDER BY k")
        for sep in ("'x' | '|'", "'x' | | 'y'", "v || 'a'", "1 || 3"):
            self.cli(f"SELECT group_concat(v, {sep}) FROM t", error=True)

    def test_constant_groups(self):
        self.create("CREATE TABLE t(k INTEGER, v TEXT); INSERT INTO t VALUES(2,'a'),(1,'b'),(2,'c');")
        self.compare("SELECT count(*) FROM t GROUP BY 'one'",
                     "SELECT group_concat(v,k) FROM t GROUP BY '1'",
                     "SELECT count(*) FROM t WHERE k<0 GROUP BY 'one'",
                     "SELECT group_concat(v) FROM t WHERE k>3 GROUP BY 'all'",
                     "SELECT count(*), k FROM t GROUP BY 'x',k ORDER BY k")
        self.compare("SELECT v FROM t GROUP BY 'one'")

    def test_grouped_index_probe(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT, k INTEGER, priority INTEGER, s TEXT);
                     CREATE INDEX by_k ON t(k);
                     CREATE INDEX by_s ON t(s);""", 512,
                    [(i, f"label {i}", i % 100, -i, str(i % 100)) for i in range(1500)])
        cases = [
            ("SELECT k, count(*), count(DISTINCT id), sum(id), min(id), max(id) FROM t {} WHERE k=3 GROUP BY k", True),
            ("SELECT group_concat(id,k) FROM t {} WHERE k=3", True),
            ("SELECT k, count(id) FROM t {} WHERE k=3 GROUP BY k HAVING count(*)>=1 ORDER BY sum(id)", True),
            ("SELECT k, count(id) FROM t {} WHERE k=3 GROUP BY k ORDER BY max(priority)", False),
            ("SELECT min(v),max(v),group_concat(v) FROM t {} WHERE k=3", False),
            ("SELECT count(*),sum(id),max(v) FROM t {} WHERE k=99 GROUP BY 'x'", False),
            ("SELECT priority,count(1) FROM t {} WHERE k=3 GROUP BY priority ORDER BY priority LIMIT 3 OFFSET 2", False),
            ("SELECT group_concat(v),count(1) FROM t {} WHERE k=777", False),
            ("SELECT min(id),max(k) FROM t {} WHERE k=777 GROUP BY k", True),
        ]
        if sqlite3.sqlite_version_info >= (3, 44):
            cases.extend([
                ("SELECT group_concat(k,id ORDER BY id DESC) FROM t {} WHERE k=3", True),
                ("SELECT group_concat(id, k ORDER BY priority) FROM t {} WHERE k=3", False),
                ("SELECT group_concat(id, v ORDER BY id) FROM t {} WHERE k=3", False),
                ("SELECT group_concat(v,'|' ORDER BY priority, id) FROM t {} WHERE k=3 GROUP BY k", False),
            ])
        for template, covering in cases:
            with self.subTest(template=template):
                for hint in ("", "INDEXED BY by_k", "NOT INDEXED"):
                    sql = template.format(hint)
                    self.compare(sql)
                    run = subprocess.run([BINARY, self.file, "--stats", sql], check=True, timeout=10,
                                         capture_output=True, text=True)
                    stats = [dict(field.split("=") for field in row.split()) for row in run.stderr.splitlines()[1:]]
                    if hint == "NOT INDEXED":
                        self.assertEqual([int(s["records_decoded"]) for s in stats], [1500])
                    else:
                        self.assertEqual([s["root"] for s in stats], ["3"] if covering else ["3", "2"])
                        for source in stats:
                            self.assertEqual(int(source["records_decoded"]), 0 if "777" in sql else 15)
        self.compare("SELECT sum(id),group_concat(v) FROM t INDEXED BY by_s WHERE s='3'",
                     "SELECT group_concat(s,id) FROM t INDEXED BY by_s WHERE s='3' GROUP BY s",
                     "SELECT max(v) FROM t INDEXED BY by_k WHERE k=3 AND id>1",
                     "SELECT max(v) FROM t INDEXED BY by_k WHERE k=3 AND id>800",
                     "SELECT count(*),k FROM t WHERE k>=98 GROUP BY k ORDER BY k")
        for suffix in ("INDEXED BY by_s WHERE k=3", "INDEXED BY by_k WHERE k>2",
                       "INDEXED BY by_k WHERE k IN (1,2)", "INDEXED BY by_k WHERE k=3 OR id>1"):
            self.cli("SELECT max(v) FROM t " + suffix, error=True)

    def test_group_concat_limit(self):
        self.create("""CREATE TABLE t(s TEXT);
            WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<4097)
            INSERT INTO t SELECT '' FROM n;""")
        call = "group_concat(s,'" + "x"*4097 + "')"
        self.assertIn("payload limit", self.cli(f"SELECT {call} FROM t", error=True))
        hidden = f"SELECT count(*) FROM t GROUP BY 'all' ORDER BY length({call})"
        self.assertIn("payload limit", self.cli(hidden, error=True))
        # The 8 MiB + 4096 byte aggregate fits alone but a second copy does not.
        call = "group_concat(s,'" + "x"*2049 + "')"
        self.compare("SELECT length(" + call + ") FROM t")
        self.assertIn("computed text payload limit", self.cli("SELECT upper(" + call + ") FROM t", error=True))

    def test_group_empty(self):
        self.create("CREATE TABLE t(k, v INTEGER)", rows=[(None, None), (None, None), ("x", None)])
        self.compare("SELECT k,sum(v),count(v),count(*),min(v),max(v) FROM t GROUP BY k",
                     "SELECT sum(v),count(v),count(*),min(k),max(k) FROM t WHERE rowid>4",
                     "SELECT k,sum(v),count(*) FROM t WHERE rowid>4 GROUP BY k",
                     "SELECT sum(v) FROM t LIMIT 0", "SELECT count(*),sum(v) FROM t WHERE k=NULL")

    def test_storage_classes(self):
        self.create("CREATE TABLE t(k, v INTEGER)", rows=[(v, i) for i,v in enumerate(
            [None, -1, 1.0, 1, 1.25, 2**53, float(2**53), 2**53+1, "1", b"1", b"", "1", None])])
        self.compare("SELECT k, sum(v), count(k), count(1) FROM t GROUP BY k ORDER BY k",
                     "SELECT min(k), max(k), max(v) FROM t")
        self.create("CREATE TABLE t(n TEXT COLLATE NOCASE)", rows=[("a",), ("A",)])
        self.compare("SELECT n, count(*) FROM t GROUP BY n")
        self.cli("SELECT max(n) FROM t", error=True)

    def test_aggregate_ties(self):
        # Turso groupby/proper-sort-order. SQLite visits tied groups in reverse key order.
        self.create("CREATE TABLE t(k TEXT)", rows=[(n,) for n in "B CADDEEC"])
        self.compare("SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c DESC",
                     "SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c DESC LIMIT 2",
                     "SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c ASC",
                     "SELECT k, count(*) AS c FROM t GROUP BY k ORDER BY c DESC,k")

    def test_distinct_rows(self):
        self.create("CREATE TABLE t(x, y TEXT)", 512,
                    [(x, str(i%2)) for i, x in enumerate(
                        [3, 2, 3, 1.0, 1, 1, None, None, "1", b"1", b"1", 9007199254740993,
                         9007199254740992.0, 9007199254740992])])
        self.compare("SELECT DISTINCT x FROM t", "SELECT DISTINCT x FROM t LIMIT 3 OFFSET 1",
                     "SELECT DISTINCT x AS k FROM t ORDER BY k DESC",
                     "SELECT DISTINCT x,y,x FROM t ORDER BY x DESC,y LIMIT 7 OFFSET 2",
                     "SELECT DISTINCT * FROM t ORDER BY x,y",
                     "SELECT DISTINCT y,x,y FROM t ORDER BY 2 DESC, 3 LIMIT 4 OFFSET 1",
                     "SELECT x AS y, y AS x FROM t ORDER BY 1, 2 DESC LIMIT 5",
                     "SELECT count(*) FROM t ORDER BY 1",
                     "SELECT DISTINCT t.rowid,x FROM t ORDER BY rowid DESC LIMIT 3",
                     "SELECT DISTINCT x FROM t WHERE rowid<1", "SELECT DISTINCT x FROM t LIMIT 0",
                     "SELECT DISTINCT count(*) AS n FROM t GROUP BY x ORDER BY n",
                     "SELECT count(DISTINCT x),count(x),count(DISTINCT y),count(*) FROM t",
                     "SELECT y,count(DISTINCT x),min(DISTINCT x) FROM t GROUP BY y ORDER BY y")
        self.create("CREATE TABLE t(k TEXT, n INTEGER PRIMARY KEY) WITHOUT ROWID", rows=[("A",1),("A",2),("B",3)])
        self.compare("SELECT DISTINCT k FROM t ORDER BY k", "SELECT DISTINCT k,n FROM t ORDER BY n DESC",
                     "SELECT count(DISTINCT k), avg(n) FROM t")
        self.create("CREATE TABLE t(x TEXT COLLATE NOCASE, y INTEGER)", rows=[("a",1),("A",2)])
        self.compare("SELECT count(DISTINCT x) FROM t")
        for sql in ("SELECT DISTINCT x FROM t",
                    "SELECT count(DISTINCT *) FROM t", "SELECT sum(DISTINCT x) FROM t",
                    "SELECT y FROM t ORDER BY 2", "SELECT * FROM t ORDER BY 0", "SELECT count(1) FROM t ORDER BY 2",
                    "SELECT DISTINCT y FROM t ORDER BY x", "SELECT DISTINCT y FROM t INDEXED BY nonexistent"):
            self.cli(sql, error=True)

    def test_distinct_per_group_and_average(self):
        self.create("CREATE TABLE t(k INTEGER, v INTEGER)", rows=[(1,10),(1,10),(1,20),(2,None),(2,None),(3,-4)])
        self.compare("SELECT k,count(DISTINCT v),sum(DISTINCT v),avg(DISTINCT v),avg(v) FROM t GROUP BY k",
                     "SELECT sum(DISTINCT v),count(DISTINCT v),avg(DISTINCT v) FROM t",
                     "SELECT avg(v),avg(DISTINCT v),count(DISTINCT v) FROM t WHERE k=42",
                     "SELECT DISTINCT v FROM t ORDER BY v LIMIT 1,2", "SELECT avg(rowid) FROM t")
        self.create("CREATE TABLE t(v INTEGER)", rows=[(1.5,)])
        self.compare("SELECT avg(v) FROM t")
        self.create("CREATE TABLE t(v INTEGER)", rows=[(2**53,), (1,)])
        self.cli("SELECT avg(v) FROM t", error=True)

    def test_hidden_group_fields(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, n TEXT, v INTEGER)", 512,
                    [(1, 10, "B", 4), (2, 20, "A", None), (3, 10, "C", 2), (4, 30, "B", 4), (5, 20, "B", 9)])
        self.compare("SELECT count(*) AS c FROM t GROUP BY k ORDER BY c DESC, k",
                     "SELECT n, count(*) FROM t GROUP BY n,k ORDER BY k DESC, n",
                     "SELECT n AS k, sum(v) AS s FROM t GROUP BY n,k ORDER BY t.k, k",
                     "SELECT k FROM t GROUP BY k ORDER BY avg(n)",
                     "SELECT k FROM t GROUP BY k ORDER BY sum(v) DESC,k",
                     "SELECT k,sum(v) AS s FROM t GROUP BY k ORDER BY SUM(t.V) DESC,k",
                     "SELECT k FROM t GROUP BY k HAVING count(*)>=2 ORDER BY k",
                     "SELECT k FROM t GROUP BY k HAVING count(*)>0 AND count(*)<3 ORDER BY k",
                     "SELECT k FROM t GROUP BY k HAVING count(DISTINCT n)>1 ORDER BY count(*) DESC, 1",
                     "SELECT count(*) FROM t HAVING count(*)>5",
                     "SELECT count(*) FROM t WHERE id=0 HAVING count(*)=0",
                     "SELECT sum(v) FROM t WHERE id=0 HAVING sum(v)<>1",
                     "SELECT n, count(v) AS c FROM t GROUP BY n HAVING sum(v)>4 ORDER BY c DESC, n LIMIT 1 OFFSET 1",
                     "SELECT DISTINCT count(*) FROM t GROUP BY k HAVING count(v)>0 ORDER BY 1")
        self.assertEqual(self.cli("SELECT k FROM t GROUP BY k HAVING count(*)>=? ORDER BY k LIMIT ?", "2", "1"),
                         "[10]\n")
        for sql in ("SELECT k FROM t HAVING count(*)>1", "SELECT k FROM t GROUP BY k HAVING n=1",
                    "SELECT k FROM t GROUP BY k HAVING count(*)>0 AND missing<3",
                    "SELECT k FROM t GROUP BY k HAVING count(*)>1 ORDER BY 2",
                    "SELECT k FROM t GROUP BY k ORDER BY v",
                    "SELECT k FROM t GROUP BY k HAVING count(*)>=?", "SELECT k FROM t GROUP BY k ORDER BY k AS n"):
            self.cli(sql, error=True)

    def test_hidden_primary_key_order(self):
        self.create("CREATE TABLE t(n TEXT, k INTEGER PRIMARY KEY, v INTEGER) WITHOUT ROWID", 512,
                    [("a", 5, 7), ("b", 1, 4), ("c", 3, None)])
        self.compare("SELECT n FROM t GROUP BY n,k ORDER BY k", "SELECT n FROM t GROUP BY n HAVING sum(v)>1 ORDER BY sum(v)",
                     "SELECT count(*) FROM t GROUP BY n,k ORDER BY k LIMIT 1 OFFSET 1")

    def test_checked_sum(self):
        for pair in ((2**63 - 1, 1), (-(2**63), -1)):
            self.create("CREATE TABLE t(k INTEGER, v INTEGER)", rows=[(1, 9), (2, pair[0]), (2, pair[1])])
            query = "SELECT k,sum(v) FROM t GROUP BY k ORDER BY k"
            with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, "overflow"):
                db.execute(query).fetchall()
            self.assertIn("overflow", self.cli(query, error=True))
            self.compare("SELECT sum(v) FROM t WHERE rowid=2")
        self.create("CREATE TABLE t(v INTEGER)", rows=[(2,), (0.5,)])
        self.compare("SELECT sum(v),avg(v),total(v) FROM t")

    def test_compensated_totals(self):
        # A naive running sum loses the middle 1. Compact REAL values
        # still return floating point even when every value is integral.
        rows = [(1, 1e16, 1), (1, 1, 2), (1, -1e16, 3), (1, None, 4),
                (2, 2, 5), (2, 2, 6), (2, -1, 7), (3, None, 8),
                (4, -0.2, 9), (4, 0.1, 10), (4, 0.1, 11), (4, 0.2, 12)]
        for layout in ("", " WITHOUT ROWID"):
            self.create("CREATE TABLE t(g INTEGER,v REAL,id INTEGER PRIMARY KEY)" + layout, 512, rows)
            self.compare("SELECT sum(v),total(v),avg(v) FROM t WHERE g=1",
                         "SELECT g,typeof(sum(v)),sum(v),total(v),avg(v) FROM t GROUP BY g ORDER BY g",
                         "SELECT g,sum(DISTINCT v),avg(DISTINCT v),total(DISTINCT v) FROM t GROUP BY g ORDER BY g",
                         "SELECT g,sum(v) AS s FROM t GROUP BY g HAVING s>0 ORDER BY s,g",
                         "SELECT sum(v),avg(v),total(v) FROM t WHERE g=8")
        self.create("CREATE TABLE t(g INTEGER,v DOUBLE PRECISION,id INTEGER PRIMARY KEY);"
                    "CREATE INDEX by_g ON t(g)", 512, rows)
        self.compare("SELECT sum(v),avg(v),total(v) FROM t INDEXED BY by_g WHERE g=1",
                     "SELECT sum(v),avg(v),total(v) FROM t NOT INDEXED WHERE g=1")

    def test_key_storage_follows_extremum(self):
        # 1 = 1.0 for grouping. SQLite takes the representation from the
        # row that supplied MIN/MAX, even when the call is hidden in a window.
        self.create("CREATE TABLE t(a,b)", rows=[
            (1, 3), (1.0, 1), (2, None), (2.0, None), (3.0, 4), (3, 4)])
        self.compare(
            "SELECT a,min(b) FROM t GROUP BY a",
            "SELECT a,max(b) FROM t GROUP BY a",
            "SELECT a,max(b),min(b),max(b) FROM t GROUP BY a",
            "SELECT a,min(b),max(b),min(b) FROM t GROUP BY a",
            "SELECT a,lag(min(b)) OVER (ORDER BY a) FROM t GROUP BY a",
            "SELECT a,max(b),lag(min(b)) OVER (ORDER BY a) FROM t GROUP BY a",
            "SELECT a FROM t GROUP BY a ORDER BY dense_rank() OVER (ORDER BY min(b) DESC),a")

    def test_mixed_aggregate_storage(self):
        # Split large i64s on both sides of the first REAL. In NUMERIC
        # columns the first all-integer group still yields an integer SUM.
        for decl in ("NUMERIC(10,2)", "DECIMAL", "INTEGER", ""):
            rows = [(1, 1), (1, 3), (2, 2**63-1), (2, 0.25), (2, -(2**63)),
                    (3, 0.125), (3, -(2**63)), (3, 2**63-1), (3, 1), (4, None)]
            self.create(f"CREATE TABLE t(g INTEGER,v {decl})", rows=rows)
            self.compare("SELECT g,sum(v),typeof(sum(v)) FROM t GROUP BY g ORDER BY g",
                         "SELECT sum(v),total(v),avg(v) FROM t WHERE g=3",
                         "SELECT sum(x) FROM (SELECT g,v AS x FROM t WHERE g=2) GROUP BY g",
                     "SELECT sum(x) FROM (SELECT v AS x FROM t WHERE g=2)")
        rng = random.Random(82)
        rows = [(i % 64, rng.randint(-1234,1234) if i%5==0 else rng.uniform(-1e4,1e4))
                for i in range(4096)]
        self.create("CREATE TABLE t(g INTEGER,v NUMERIC)", 512, rows)
        self.compare("SELECT g,sum(v),total(v),avg(v) FROM t GROUP BY g ORDER BY g",
                     "SELECT sum(v),total(v),avg(v) FROM t",
                     "SELECT g,sum(DISTINCT v),avg(DISTINCT v) FROM t GROUP BY g ORDER BY g")

    def test_numeric_text(self):
        # Turso agg-functions.sqltest lines 11, 29 and 49. Verify storage
        # classes too. A partial integer prefix contributes a REAL.
        inputs = [None, "", "Ada", "  Ada", "+", "-", ".", "12", "-07", "0xF",
                  " \r\n+042\t\v\f", "１", "\u00a032", "-.5 kg", "+.3", "1.e2", "8.0", "2E2",
                  "23e", "23e-", "1.e+3s", "2.50 USD", "0.00001", "03-02", "1 2", "1.2.3",
                  b"", b"0", b"42", b"\t-03.25\xff", b"1e2\0", b"\x002", b"\xff23", b"hi", "7\u00a0"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)", 512, list(enumerate(inputs)))
        self.compare("SELECT id,sum(v),typeof(sum(v)),avg(v),total(v) FROM t GROUP BY id ORDER BY id",
                     "SELECT sum(v),avg(v),total(v) FROM t WHERE id<=3",
                     "SELECT sum(v),avg(v),total(v) FROM t WHERE id<0",
                     "SELECT sum(v),avg(v),total(v) FROM t",
                     "SELECT sum(DISTINCT v),avg(DISTINCT v),total(DISTINCT v) FROM t")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v BLOB)", 512, list(enumerate(inputs)))
        self.compare("SELECT id,sum(v),typeof(sum(v)),avg(v),total(v) FROM t GROUP BY id ORDER BY id")

    def test_numeric_prefixes(self):
        # Decimal and exponent spellings with arbitrary suffixes. Keep
        # the text and BLOB versions together but check each independently.
        rng = random.Random(3183)
        values = []
        for i in range(30000):
            sign = rng.choice(("", "+", "  -", "\v", " +", "-", "+ ", "+\t", "a", "_", "\x1c", "\u00a0"))
            digits = str(rng.randrange(10**rng.randint(1, 15)))
            power = rng.randint(-20, 19)
            suffix = rng.choice(("", " ", "⛄", "x", ".", " e+", "e", "e-", "_23", " kg", "\v", "\n",
                                 "...", "xy", "E-"))
            if i % 3 == 0:
                digits += "e" + str(power)
            elif i % 3 == 1:
                n = rng.randint(0, len(digits))
                digits = digits[:n] + "." + digits[n:]
            s = sign + digits + suffix
            values.extend((s, s.encode() + b"\xff"))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,v BLOB)", rows=list(enumerate(values)))
        self.compare("SELECT id,sum(v),typeof(sum(v)),avg(v),total(v) FROM t GROUP BY id ORDER BY id")

    def test_numeric_text_matrix(self):
        numbers = ("", "0", "0042", "0.", ".5", "3.025", "1e-3", "1e+3", "7E", "7e+", "1.2e-",
                   "12.34E+2", "0xff", "0.3.4", "€", "foo", "一", "8_4")
        values = [sign + x + tail for sign, x, tail in itertools.product(
            ("", " ", "+", "\t-", " \v+", "- "), numbers, ("", "x", "\n", " кг", "\v"))]
        # Conversion must never need to decode a BLOB's suffix as UTF-8.
        values += [s.encode() + b"\xff" for s in values]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,v)", 512,
                    [(i, i % 19, v) for i, v in enumerate(values)])
        self.compare("SELECT id,sum(v),avg(v),total(v) FROM t GROUP BY id ORDER BY id",
                     "SELECT g,sum(v),avg(v),total(v) FROM t GROUP BY g ORDER BY g",
                     "SELECT g,sum(DISTINCT v),avg(DISTINCT v),total(DISTINCT v) FROM t GROUP BY g ORDER BY g")

    def test_numeric_storage_before_conversion(self):
        rows = [(i, i % 2, v) for i, v in enumerate((None, "1", "01", 1, 1.0, b"1", "1", "one", "1.0", "-2%"))]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, g INTEGER,v); CREATE INDEX ix ON t(g)", 512, rows)
        self.compare("SELECT sum(DISTINCT v),avg(DISTINCT v),total(DISTINCT v),count(DISTINCT v) FROM t",
                     "SELECT g,sum(DISTINCT v) FILTER (WHERE id>=2),avg(v),total(v) FROM t GROUP BY g ORDER BY g",
                     "SELECT g,count(*) FROM t GROUP BY g HAVING sum(v)>=0 ORDER BY total(v),g",
                     "SELECT sum(v),avg(v),total(v) FROM t INDEXED BY ix WHERE g=1",
                     "SELECT sum(v),avg(v),total(v) FROM t NOT INDEXED WHERE g=1",
                     "SELECT sum(v),avg(v),total(v) FROM (SELECT v FROM t ORDER BY id DESC LIMIT 5)",
                     "WITH q(v) AS (VALUES ('5'),('5x'),(x'35'),(NULL)) SELECT sum(v),avg(v),total(v) FROM q",
                     "SELECT x.g,sum(y.v) FROM t x LEFT JOIN t y ON x.id=y.id GROUP BY x.g ORDER BY x.g")
        self.create("CREATE TABLE t(v TEXT COLLATE NOCASE)", rows=[("1a",), ("1A",)])
        self.compare("SELECT sum(v),avg(v),total(v) FROM t")
        self.cli("SELECT sum(DISTINCT v) FROM t", error=True)

    def test_numeric_text_limits(self):
        values = [str(2**63-1), str(-2**63), str(2**63), str(-2**63-1), str(2**53+1), "0"*150 + "4",
                  " 00000000-4", "-0009223372036854775808", "123456789012345", "1e22", "1e-22"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,v TEXT)", 512, list(enumerate(values)))
        self.compare("SELECT id,sum(v),typeof(sum(v)) FROM t GROUP BY id ORDER BY id")
        for fn in ("total", "avg"):
            self.cli(f"SELECT {fn}(v) FROM t WHERE id=0", error=True)
        self.create("CREATE TABLE t(v TEXT)", rows=[(str(2**63-1),), ("1",), ("skip",)])
        self.assertIn("overflow", self.cli("SELECT sum(v) FROM t WHERE rowid<=2", error=True))
        self.compare("SELECT sum(v) FILTER (WHERE rowid<>2) FROM t")
        self.create("CREATE TABLE t(v TEXT)", rows=[("1.0",), (str(-2**63),), (str(2**63-1),)])
        self.compare("SELECT sum(v),total(v),avg(v) FROM t")
        for invalid in ("42\0x", "12 \t\0", "1e309", "-1e309", "5e125", "1.23456789012345678901", b"1e999"):
            self.create("CREATE TABLE t(v TEXT)", rows=[("5",), (invalid,)])
            for op in ("sum", "avg", "total"):
                with self.subTest(invalid=invalid, op=op):
                    self.cli(f"SELECT {op}(v) FROM t", error=True)
                    self.compare(f"SELECT {op}(v) FILTER (WHERE rowid=1) FROM t")

    def test_invalid_aggregate_inputs(self):
        for value in ("unpriced", b"4.25"):
            self.create("CREATE TABLE t(v REAL)", rows=[(1e308,), (value,)])
            self.compare("SELECT sum(v),avg(v),total(v) FROM t")
        for value in ("1e999", b"4.25e999", float("inf"), -float("inf"), 1e308):
            self.create("CREATE TABLE t(v REAL)", rows=[(1e308,), (value,)])
            for op in ("sum", "avg", "total"):
                self.cli(f"SELECT {op}(v) FROM t", error=True)
        self.create("CREATE TABLE t(v NUMERIC)", rows=[(1,), ("free",)])
        self.compare("SELECT sum(v),avg(v),total(v) FROM t")
        self.compare("SELECT v FROM t WHERE v=1", "SELECT v FROM t WHERE v=1.0")
        self.cli("SELECT v FROM t WHERE v='1'", error=True)

    def test_group_primary_tree(self):
        self.create("CREATE TABLE t(v INTEGER, n TEXT, id INTEGER PRIMARY KEY DESC) WITHOUT ROWID",
                    rows=[(None, "a", 2), (30, "b", 7), (3, "b", 4), (-4, "a", 10)])
        self.compare("SELECT n,count(v),sum(v),min(id) FROM t WHERE id>2 GROUP BY n ORDER BY n",
                     "SELECT n, id, count(*) FROM t WHERE v IS NOT NULL GROUP BY 1,2 ORDER BY 2",
                     "SELECT sum(v) FROM t WHERE n='a'")

    def test_unindexed_integer_counts(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT i,nullif(i%8,0)-4 FROM s;""")
        self.compare(
            "SELECT k,count(*) FROM t GROUP BY k ORDER BY k",
            "SELECT k,count(k),count(*) FROM t GROUP BY k ORDER BY k DESC NULLS FIRST",
            "SELECT k,count(*) AS n FROM t GROUP BY k HAVING n>100000 ORDER BY n,k LIMIT 3 OFFSET 2",
            "SELECT count(*) FROM (SELECT k FROM t) q GROUP BY k ORDER BY 1",
            "SELECT k,count(*) FROM t WHERE id<0 GROUP BY k ORDER BY k",
            "SELECT k,count(*) FROM t WHERE id>10 GROUP BY k ORDER BY count(*) DESC,k",
        )

    def test_unindexed_count_budget(self):
        self.create("""CREATE TABLE t(k INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
            INSERT INTO t SELECT nullif(i,1) FROM s;
            INSERT INTO t VALUES(NULL),(2),(2),(65537);""")
        self.compare("SELECT k,count(*) FROM t WHERE rowid<=65539 GROUP BY k HAVING count(*)>1 ORDER BY k")
        self.assertIn("sort row or field limit", self.cli(
            "SELECT k,count(*) FROM t GROUP BY k ORDER BY k LIMIT 1", error=True))

    def test_unindexed_count_mixed_keys(self):
        self.create("""CREATE TABLE t(k,v INTEGER);
            INSERT INTO t VALUES(1.0,1),(1,2),(1,3),(2,4),(2.0,5),(2,6),(NULL,7),(NULL,8),
                (X'00',9),('1',10),(X'00',11),(1.5,12),(-9223372036854775808,13),(9223372036854775807,14);""")
        self.compare("SELECT k,count(*),count(k) FROM t GROUP BY k ORDER BY k",
                     "SELECT k,count(*) FROM t GROUP BY k ORDER BY count(*) DESC,k DESC",
                     "SELECT k,count(*),count(*) FILTER (WHERE v>2) FROM t GROUP BY k ORDER BY k",
                     "SELECT k,count(*),sum(v) FROM t GROUP BY k ORDER BY k")

    def test_unindexed_nullable_counts(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,a TEXT,b BLOB);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT i,nullif(i%8,0)-4,CASE WHEN i%16<4 THEN '' END,
                CASE WHEN i%32>=8 THEN X'' END FROM s;""")
        self.compare(
            "SELECT k,count(*),count(a),count(b),count(a),count(k),count(id) FROM t GROUP BY k ORDER BY k",
            "SELECT k,count(b) FROM t GROUP BY k HAVING count(a)=0 ORDER BY count(b),k LIMIT 2 OFFSET 1",
            "SELECT k,count(a) FROM (SELECT b,k,a FROM t) q GROUP BY k ORDER BY count(b) DESC,k",
            "SELECT k,count(a) FROM t WHERE id<0 GROUP BY k ORDER BY k",
        )
        self.compare(
            "SELECT k,count(a),count(a) FILTER (WHERE b IS NULL),count(a) FILTER (WHERE b IS NOT NULL),"
            "count(*) FILTER (WHERE id<0) FROM t GROUP BY k ORDER BY k",
            "SELECT k,count(*) FILTER (WHERE a IS NULL) AS n FROM t GROUP BY k "
            "HAVING count(b) FILTER (WHERE id<=500000)>0 ORDER BY n DESC,k LIMIT 4 OFFSET 1",
            "SELECT k,count(k) FILTER (WHERE a IS NOT NULL),count(id) FILTER (WHERE k<0) "
            "FROM t GROUP BY k ORDER BY k",
        )
        for expr in ("count(DISTINCT a)", "count(DISTINCT a) FILTER (WHERE id>0)"):
            self.compare(f"SELECT k,{expr} FROM t GROUP BY k ORDER BY k")

    def test_unindexed_nullable_ties(self):
        self.create("""CREATE TABLE t(k,a,b);
            INSERT INTO t VALUES (1.0,NULL,''),(1,0,NULL),(1,X'',NULL),(1.0,NULL,0),
                (NULL,NULL,NULL),(NULL,NULL,1),(2,NULL,NULL),(2.0,'',NULL),(2,NULL,X'00');""")
        self.compare("SELECT k,count(a) FILTER (WHERE b IS NULL),count(*) FILTER (WHERE a IS NOT NULL) "
                     "FROM t GROUP BY k ORDER BY k",
                     "SELECT k,count(a),count(b),count(*) FROM t GROUP BY k ORDER BY k",
                     "SELECT k,count(a),count(a) FROM t GROUP BY k HAVING count(b)>0 ORDER BY k DESC")

    def test_nullable_counts_discard_payloads(self):
        # Seventeen separate representatives would retain more than 16 MiB.
        self.create("""CREATE TABLE t(v BLOB,k INTEGER,id INTEGER PRIMARY KEY) WITHOUT ROWID;
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<17)
            INSERT INTO t SELECT zeroblob(1048576),i,i FROM s;
            INSERT INTO t VALUES(NULL,1,18),(X'',2,19);""")
        self.compare("SELECT k,count(v),count(id) FROM t GROUP BY k ORDER BY k",
                     "SELECT k FROM t GROUP BY k HAVING count(v)>1 ORDER BY k")

    def test_nullable_counts_left_join(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER);
            CREATE TABLE u(id INTEGER PRIMARY KEY,v TEXT);
            INSERT INTO t VALUES(1,0),(2,0),(3,1),(4,NULL);
            INSERT INTO u VALUES(1,''),(2,NULL),(4,'four');""")
        self.compare("SELECT t.k,count(*),count(u.id),count(u.v) FROM t LEFT JOIN u ON t.id=u.id "
                     "GROUP BY t.k ORDER BY t.k")

    def test_unindexed_filter_budget(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65537)
            INSERT INTO t SELECT i,i%3 FROM s;""")
        def query(size, where=""):
            counts = ",".join(f"count(*) FILTER (WHERE id<={n})" for n in range(size))
            return f"SELECT k,{counts} FROM t {where} GROUP BY k ORDER BY k"
        self.compare(query(16), query(17, "WHERE id<100"))
        self.assertIn("sort row or field limit", self.cli(query(17), error=True))

    def test_unindexed_distinct_group_key(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,v INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT i,nullif(i%8,0)-4,nullif(i%5,0) FROM s;""")
        self.compare(
            "SELECT k,count(DISTINCT k),count(k),count(*) FROM t GROUP BY k ORDER BY k",
            "SELECT k,count(DISTINCT k) FILTER (WHERE v IS NULL),count(DISTINCT k) FILTER (WHERE id<4),"
            "count(k) FILTER (WHERE id<4) FROM t GROUP BY k ORDER BY k",
            "SELECT k,count(*) FROM t GROUP BY k HAVING count(DISTINCT k) FILTER (WHERE id>999997)=0 "
            "ORDER BY count(DISTINCT k) DESC,k LIMIT 3 OFFSET 1",
            "SELECT k,count(DISTINCT k) FROM (SELECT k FROM t) q GROUP BY k ORDER BY k",
            "SELECT k,count(DISTINCT k) FROM t WHERE id<0 GROUP BY k ORDER BY k",
        )
        self.compare("SELECT k,count(DISTINCT k) FROM t GROUP BY k HAVING count(DISTINCT v)>0 ORDER BY k")

    def test_unindexed_distinct_key_ties(self):
        self.create("""CREATE TABLE t(k,v INTEGER);
            INSERT INTO t VALUES(1.0,0),(1,1),(1,1),(1.0,1),(2,0),(2.0,1),(NULL,1),(NULL,0),
                ('1',1),('1',1),(X'01',1),(X'01',0),(3,NULL);""")
        self.compare("SELECT k,count(DISTINCT k),count(DISTINCT k) FILTER (WHERE v=1),"
                     "count(k) FILTER (WHERE v=1) FROM t GROUP BY k ORDER BY k",
                     "SELECT k FROM t GROUP BY k HAVING count(DISTINCT k) FILTER (WHERE v=1)=1 ORDER BY k")

    def test_distinct_group_key_physical_order(self):
        # Primary key first on disk. The argument and filter use different slots.
        self.create("""CREATE TABLE t(v INTEGER,k INTEGER,id INTEGER PRIMARY KEY) WITHOUT ROWID;
            INSERT INTO t VALUES(0,1,1),(1,1,2),(NULL,2,3),(0,2,4),(1,NULL,5),(1,3,6);""")
        self.compare("SELECT k,count(DISTINCT k) FILTER (WHERE v=1),count(DISTINCT k) FILTER (WHERE v=0),"
                     "count(v) FROM t GROUP BY k ORDER BY k",
                     "SELECT k FROM t GROUP BY k HAVING count(DISTINCT k) FILTER (WHERE v=1)=1 ORDER BY k")

    def test_unindexed_pairs(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,a INTEGER,b INTEGER,v INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT i,nullif(i%8,0)-4,nullif((i/8)%4,0)-2,nullif(i%5,0) FROM s;""")
        self.compare(
            "SELECT b,a,count(*),count(b),count(a),count(v) FROM t GROUP BY a,b ORDER BY b DESC,a",
            "SELECT a,b,count(DISTINCT a),count(DISTINCT b) FILTER (WHERE id<20),"
            "count(v) FILTER (WHERE b IS NULL) FROM t GROUP BY a,b ORDER BY a,b",
            "SELECT a,count(*) FROM t GROUP BY b,a HAVING count(b)>0 ORDER BY count(v) DESC,a,b LIMIT 5 OFFSET 3",
            "SELECT b,a,count(*) FROM (SELECT v,b,a FROM t) q GROUP BY a,b ORDER BY b,a",
            "SELECT a,count(a),count(*) FROM t GROUP BY a,a ORDER BY a",
            "SELECT a,b,count(*) FROM t WHERE id<0 GROUP BY a,b ORDER BY a,b",
        )

    def test_unindexed_pair_budget(self):
        self.create("""CREATE TABLE t(a INTEGER,b INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM s WHERE i<65535)
            INSERT INTO t SELECT i/256,nullif(i%256,0) FROM s;
            INSERT INTO t VALUES(0,NULL),(255,255),(256,NULL);""")
        self.compare("SELECT a,b,count(*) FROM t WHERE rowid<=65538 GROUP BY a,b HAVING count(*)>1 ORDER BY a,b")
        self.assertIn("sort row or field limit", self.cli(
            "SELECT a,b,count(*) FROM t GROUP BY a,b ORDER BY a,b LIMIT 1", error=True))

    def test_unindexed_pair_ties(self):
        self.create("""CREATE TABLE t(a,b,v INTEGER);
            INSERT INTO t VALUES(1,2.0,0),(1,2,1),(1,2,2),(1.0,2,2),(1,'2',2),(1,X'02',1),
                (2.0,1,NULL),(2,1,1),(NULL,1,0),(1,NULL,1),(NULL,NULL,NULL),(NULL,NULL,2);""")
        self.compare("SELECT b,a,count(*),count(a),count(b),count(v) FROM t GROUP BY a,b ORDER BY a,b",
                     "SELECT a,b,count(DISTINCT b) FILTER (WHERE v=1),count(*) FILTER (WHERE v=2) "
                     "FROM t GROUP BY b,a ORDER BY b,a")

    def test_unindexed_pair_layout(self):
        self.create("""CREATE TABLE t(b INTEGER,v INTEGER,a INTEGER,id INTEGER PRIMARY KEY) WITHOUT ROWID;
            INSERT INTO t VALUES(2,1,1,1),(2,NULL,1,2),(1,0,2,3),(NULL,2,NULL,4),(NULL,1,2,5);""")
        self.compare("SELECT b,a,count(b),count(a),count(v) FROM t GROUP BY a,b ORDER BY b,a",
                     "SELECT a,b,count(DISTINCT b) FILTER (WHERE v=1) FROM t GROUP BY a,b "
                     "HAVING count(a)>0 ORDER BY b DESC,a")

    def test_unindexed_binary_labels(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v INTEGER);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<1000000)
            INSERT INTO t SELECT i,CASE i%10 WHEN 0 THEN NULL WHEN 1 THEN '' WHEN 2 THEN 'A'
                WHEN 3 THEN 'a' WHEN 4 THEN 'a'||char(0)||'b' WHEN 5 THEN 'a'||char(0)||'c'
                WHEN 6 THEN '雪' WHEN 7 THEN X'61' WHEN 8 THEN X'' ELSE X'FF00' END,nullif(i%7,0) FROM s;""")
        self.compare(
            "SELECT k,count(*),count(k),count(v) FROM t GROUP BY k ORDER BY k",
            "SELECT k,count(DISTINCT k) FILTER (WHERE id>999995),count(*) FILTER (WHERE v IS NULL) "
            "FROM t GROUP BY k ORDER BY k DESC NULLS FIRST",
            "SELECT k FROM t GROUP BY k HAVING count(v)>0 ORDER BY count(v),k LIMIT 4 OFFSET 2",
            "SELECT k,count(*) FROM (SELECT k FROM t) q GROUP BY k ORDER BY k",
        )

    def test_unindexed_label_budgets(self):
        self.create("""CREATE TABLE t(k TEXT);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<4096)
            INSERT INTO t SELECT printf('%04096d',i) FROM s;
            INSERT INTO t VALUES(printf('%04096d',1)),('x');""")
        self.compare("SELECT count(*) FROM t WHERE rowid<=4097 GROUP BY k HAVING count(*)>1")
        self.assertIn("sort payload limit", self.cli("SELECT count(*) FROM t GROUP BY k LIMIT 1", error=True))
        self.create("""CREATE TABLE t(k TEXT);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
            INSERT INTO t SELECT printf('label%d',i) FROM s;
            INSERT INTO t VALUES('label1'),('last');""")
        self.compare("SELECT k,count(*) FROM t WHERE rowid<=65537 GROUP BY k HAVING count(*)>1")
        self.assertIn("sort row or field limit", self.cli("SELECT k,count(*) FROM t GROUP BY k LIMIT 1", error=True))

    def test_label_storage_classes_and_filters(self):
        self.create("""CREATE TABLE t(k,v INTEGER);
            INSERT INTO t VALUES(1.0,0),('1',1),(X'31',0),(1,1),('1',0),(X'31',1),(NULL,NULL),
                ('1 ',1),('1 ',1),('',NULL),(X'',NULL),(NULL,1);""")
        self.compare("SELECT k,count(*),count(k),count(v) FROM t GROUP BY k ORDER BY k",
                     "SELECT k,count(*) FILTER (WHERE v=1),count(v) FILTER (WHERE k IS NULL) "
                     "FROM t GROUP BY k HAVING count(*)>1 ORDER BY k")
