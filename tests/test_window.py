"""Number rows in window order, then sort and page the result."""
from contextlib import closing
import json
import sqlite3

from support import DatabaseCase


class WindowTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.create("""
            CREATE TABLE t(id INTEGER PRIMARY KEY, album, score REAL, title TEXT, alt TEXT COLLATE NOCASE);
            INSERT INTO t VALUES
              (-7, NULL, 2, 'é', 'A'), (3, 'B', 2, 'a', 'a'), (9, 'A', 3, 'c', NULL),
              (10, 'B', NULL, '', NULL), (13, NULL, NULL, 'd', NULL), (15, 'A', 3, 'b', NULL),
              (18, 'B', 4.5, 'f', NULL), (21, 'A', 1, 'g', NULL), (22, 1, 3, 'h', NULL),
              (23, 1.0, 4, 'j', NULL), (24, '1', 4, 'k', NULL), (26, x'31', 4, 'l', NULL);
            CREATE TABLE w(id INTEGER PRIMARY KEY) WITHOUT ROWID;
            CREATE TABLE names(row_number TEXT);
            INSERT INTO names VALUES ('x');
        """, 512)

    def compare(self, *queries):
        with closing(sqlite3.connect(self.file)) as db:
            for query in queries:
                with self.subTest(query=query):
                    expected = [list(row) for row in db.execute(query)]
                    actual = [[bytes.fromhex(v["hex"]) if isinstance(v, dict) and set(v) == {"hex"} else v
                               for v in json.loads(line)] for line in self.cli(query).splitlines()]
                    self.assertEqual(actual, expected)
                    for row, ref in zip(actual, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, ref)))

    def test_window_case(self):
        with closing(sqlite3.connect(self.file)) as db:
            db.executescript("""CREATE TABLE co(x);
                       INSERT INTO co VALUES(3),(1),(1),(2);
                       CREATE TABLE z(k INTEGER PRIMARY KEY, v);
                       INSERT INTO z VALUES(1,'skipped'),(2,9223372036854775807),(3,NULL),
                           (4,-9223372036854775808);""")
        # first-last-value-case-expression-argument in Turso. The two
        # calls traverse different orders, including ties.
        self.compare(
            "SELECT first_value(CASE WHEN x>1 THEN x*10 ELSE -x END) OVER (ORDER BY x DESC),"
            "last_value(CASE WHEN x>1 THEN x*10 ELSE -x END) OVER (ORDER BY x) FROM co",
            "SELECT k,lag(CASE WHEN k=1 THEN NULL ELSE v*2 END,0,42) OVER (ORDER BY k),"
            "lead(CASE WHEN k=1 THEN v ELSE -v END,0,7) OVER (ORDER BY k) FROM z ORDER BY k",
            "SELECT id,lag(CASE WHEN score>=3 THEN title END,1,'first') OVER w,"
            "lead(CASE WHEN score IS NULL THEN NULL ELSE score END,1,-1) OVER w "
            "FROM t WINDOW w AS (ORDER BY id) ORDER BY id DESC",
            "SELECT id,nth_value(CASE WHEN score>2 THEN score+id ELSE album END,2) OVER w FROM t "
            "WINDOW w AS (ORDER BY id ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) ORDER BY id",
            "SELECT last_value(CASE WHEN (score=2 OR id=13) AND title<>'THEN ?' THEN title ELSE 'else' END) "
            "OVER (ORDER BY id) AS x FROM t ORDER BY x,id",
            "SELECT a.id,lead(CASE WHEN b.score>2 THEN b.title ELSE a.album END) OVER w "
            "FROM t a LEFT JOIN t b ON a.id=b.id WINDOW w AS (ORDER BY a.id) ORDER BY a.id",
            "SELECT album,lag(CASE WHEN album IS NULL THEN 'none' ELSE album END) OVER (ORDER BY album) "
            "FROM t GROUP BY album ORDER BY album",
            "SELECT id FROM t ORDER BY first_value(CASE WHEN score>2 THEN title ELSE alt END) "
            "OVER (ORDER BY id ROWS CURRENT ROW),id",
            "SELECT id,last_value(CASE WHEN score IS NULL THEN id ELSE score END) OVER (ORDER BY id) "
            "FROM (SELECT id,score FROM t ORDER BY id DESC LIMIT 7) q ORDER BY id",
        )
        for arg in ["CASE id WHEN 1 THEN score END", "CASE WHEN id=1 THEN id WHEN id=2 THEN title END",
                    "CASE WHEN score>1 THEN missing END", "CASE WHEN missing=1 THEN title END",
                    "CASE WHEN id=1 THEN 1 ELSE missing END", "CASE WHEN id>1 THEN sum(id) END",
                    "CASE WHEN id=1 THEN id ELSE title+1 END", "CASE WHEN id THEN"]:
            self.cli(f"SELECT lag({arg}) OVER () FROM t LIMIT 0", error=True)

    def test_window_case_budget(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY);", rows=[(i,) for i in range(4096)])
        # FIRST_VALUE always selects id=0. Its branch applies to all
        # 4,096 rows. Only the selected text occupies the result buffer.
        sql = ("SELECT DISTINCT length(first_value(CASE WHEN id=0 THEN ? ELSE ? END) "
               "OVER (ORDER BY id)) FROM t")
        self.assertEqual(self.cli(sql, "text:" + "x"*4096, "text:" + "y"*8192), "[4096]\n")
        self.assertIn("payload limit", self.cli(sql, "text:" + "x"*4097, "text:", error=True))

    def test_window_arithmetic(self):
        # Turso window-nested-in-expression. The left operand must
        # survive projection even when no other expression uses it.
        self.create("""CREATE TABLE users(id INTEGER PRIMARY KEY,first_name TEXT,age INTEGER,zipcode INTEGER);
                       INSERT INTO users VALUES (1,'A',15,4),(2,'D',4,4),(3,'B',NULL,1),(4,'E',3,4),
                          (5,'C',20,1),(6,'F',9223372036854775807,2),(7,'G',NULL,3);""")
        self.compare(
            "SELECT first_name,(age + max(age) OVER (PARTITION BY zipcode)) FROM users "
            "ORDER BY zipcode,first_name LIMIT 5",
            "SELECT first_name,age - max(id) OVER (PARTITION BY zipcode) AS difference FROM users ORDER BY 2,id",
            "SELECT id,max(age) OVER w - age AS gap,max(age) OVER w FROM users "
            "WINDOW w AS (PARTITION BY zipcode) ORDER BY gap DESC,id",
            "SELECT id,9223372036854775807 + row_number() OVER (ORDER BY id) FROM users ORDER BY id",
            "SELECT id,NULL - sum(age) OVER (ORDER BY id ROWS CURRENT ROW) FROM users ORDER BY id",
            "SELECT first_name FROM users ORDER BY (age - max(id) OVER (PARTITION BY zipcode)),id",
            "SELECT DISTINCT rank() OVER (ORDER BY first_name) % 3 AS part FROM users ORDER BY part DESC",
            "SELECT zipcode,count(*) AS n,zipcode+sum(count(*)) OVER (ORDER BY zipcode) AS running "
            "FROM users GROUP BY zipcode HAVING n>0 ORDER BY running DESC,zipcode",
        )

    def test_window_math_columns(self):
        self.compare(
            "SELECT id,(score - lag(score) OVER w) AS change FROM t WINDOW w AS (ORDER BY id) ORDER BY change,id",
            "SELECT id,(sum(id>0) FILTER (WHERE score IS NOT NULL) OVER (ORDER BY id ROWS 2 PRECEDING) * 1.5) "
            "FROM t ORDER BY id",
            "SELECT id,rowid+rank() OVER (ORDER BY score),row_number() OVER (ORDER BY id DESC)-rowid "
            "FROM t ORDER BY id",
            "SELECT id,score/row_number() OVER (ORDER BY id),rank() OVER (ORDER BY id)/score FROM t ORDER BY id",
            "SELECT id,first_value(id) OVER (ORDER BY id) / 0 FROM t ORDER BY id LIMIT 3",
            "WITH q AS (SELECT id,score FROM t ORDER BY id LIMIT 6) "
            "SELECT id,(q.score + max(id) OVER ()) FROM q ORDER BY 2,id",
            "SELECT id,score+rank() OVER (ORDER BY album) AS v,row_number() OVER (ORDER BY id DESC) "
            "FROM t ORDER BY v,id",
        )

    def test_window_collation(self):
        self.create("""CREATE TABLE cc(k TEXT, v INTEGER PRIMARY KEY, x, folded TEXT COLLATE NOCASE);
                       INSERT INTO cc(k,v) VALUES ('a',1),('A',2),('b',3),('B',4);""")
        self.compare("SELECT k,lag(v) OVER (ORDER BY k COLLATE NOCASE,v),"
                     "lead(v) OVER (ORDER BY k COLLATE NOCASE,v) FROM cc")
        with closing(sqlite3.connect(self.file)) as db:
            values = ["A\0z", "a\0b", "a\0bc", "A\0", "a ", "a", "a\t", "a  ", "æ", "Æ",
                      "Ä", "ä", "", " ", None, 3, 3.0, "3", b"A", b"a", b"a ", "a\u00a0"]
            db.executemany("INSERT INTO cc(x) VALUES (?)", [(v,) for v in values])
            db.execute("UPDATE cc SET folded=x WHERE typeof(x)='text'")
            db.commit()
        self.compare(
            "SELECT v,x,rank() OVER w,count(*) OVER w,dense_rank() OVER w FROM cc "
            "WINDOW w AS (ORDER BY x COLLATE NOCASE DESC NULLS FIRST) ORDER BY v",
            "SELECT v,row_number() OVER (PARTITION BY x COLLATE RTRIM ORDER BY v),"
            "count(*) OVER (PARTITION BY x COLLATE nocase) FROM cc ORDER BY v",
            'SELECT v,lag(x) OVER (ORDER BY x COLLATE "nocase",v),lead(v) OVER (ORDER BY x COLLATE binary,v) '
            "FROM cc ORDER BY v",
            "SELECT v,row_number() OVER (ORDER BY folded COLLATE BINARY,v),"
            "row_number() OVER (ORDER BY folded COLLATE nOcAsE,v) FROM cc ORDER BY v",
            "SELECT v FROM cc ORDER BY row_number() OVER (ORDER BY x COLLATE [RTRIM],v)",
            "SELECT v,rank() OVER (ORDER BY x COLLATE NOCASE) - rank() OVER (ORDER BY x) AS delta "
            "FROM cc ORDER BY delta,v",
            "SELECT v,count(*) OVER (PARTITION BY x COLLATE NOCASE ORDER BY x COLLATE BINARY) FROM cc ORDER BY v",
        )
        for term in ["x COLLATE unknown", "x COLLATE NOCASE COLLATE BINARY", "x DESC COLLATE RTRIM"]:
            self.cli(f"SELECT lag(v) OVER (ORDER BY {term}) FROM cc LIMIT 0", error=True)

    def test_declared_partition_and_order(self):
        self.compare(
            "SELECT count(*) OVER (ORDER BY alt) FROM (SELECT alt FROM t)",
            "SELECT max(id) OVER w FROM t WINDOW w AS (PARTITION BY alt)",
            "SELECT count(*) OVER (PARTITION BY album, alt) FROM t",
            "SELECT row_number() OVER (ORDER BY alt) FROM t",
            "SELECT row_number() OVER (PARTITION BY alt ORDER BY id) FROM t",
            "SELECT max(id) OVER (ORDER BY score),count(*) OVER (PARTITION BY alt) FROM t",
        )

    def test_inherited_window_collation(self):
        # Turso first-last-value-column-declared-collation.
        self.create("""CREATE TABLE nc (x TEXT COLLATE NOCASE, y);
                       INSERT INTO nc VALUES ('a',1), ('A',2), ('b',3);
                       CREATE TABLE words(id INTEGER PRIMARY KEY,k TEXT COLLATE "NoCase",
                         r TEXT COLLATE [RTRIM],b TEXT COLLATE nocase COLLATE binary,t INTEGER);
                       INSERT INTO words VALUES (1,'a','x','a',3),(2,'A','x ','A',1),
                         (3,'b','x  ','b',2),(4,'B','x'||char(9),'B',0),
                         (5,'É','Y','É',5),(6,'é','Y ','é',4),(7,NULL,NULL,NULL,6);""")
        self.compare(
            "SELECT y,first_value(y) OVER (ORDER BY x,y),last_value(y) OVER (ORDER BY x,y) FROM nc",
            "SELECT y,first_value(y) OVER w,last_value(y) OVER w FROM nc WINDOW w AS (ORDER BY x) ORDER BY y",
            "SELECT id,rank() OVER (ORDER BY k),rank() OVER (ORDER BY k COLLATE binary),"
            "rank() OVER (ORDER BY b),dense_rank() OVER (ORDER BY r) FROM words ORDER BY id",
            "SELECT id,lag(k) OVER w,lead(t) OVER w FROM words AS s "
            "WINDOW w AS (PARTITION BY s.r ORDER BY s.k DESC NULLS FIRST,s.id) ORDER BY id",
            "SELECT id FROM words ORDER BY count(*) OVER (PARTITION BY k) DESC,id",
            "SELECT id,count(*) OVER (PARTITION BY k ORDER BY r COLLATE NOCASE) FROM words ORDER BY id",
            # The middle sort changes ties in the first call only. The last
            # expression has the same comparator but an explicit COLLATE.
            "SELECT id,row_number() OVER (ORDER BY k),row_number() OVER (ORDER BY t),"
            "row_number() OVER (ORDER BY k COLLATE NOCASE) FROM words ORDER BY id",
            "SELECT id,rank() OVER (ORDER BY name) FROM "
            "(SELECT id,k AS name FROM words ORDER BY id LIMIT 5) ORDER BY id",
            "WITH q(i,x,y) AS (SELECT id,k,r FROM words) SELECT i,rank() OVER (ORDER BY x),"
            "count(*) OVER (PARTITION BY y) FROM q ORDER BY i",
            "SELECT id,count(*) OVER (PARTITION BY other) FROM "
            "(SELECT id,lag(k) OVER (ORDER BY id) AS other FROM words) ORDER BY id",
        )

    def test_unknown_window_collation(self):
        with closing(sqlite3.connect(self.file)) as db:
            db.create_collation("private", lambda a, b: (a > b) - (a < b))
            db.executescript("CREATE TABLE u(k TEXT COLLATE private,v INTEGER);"
                             "INSERT INTO u VALUES ('a',1),('A',2);")
        self.compare("SELECT v,rank() OVER (ORDER BY k COLLATE NOCASE) FROM u ORDER BY v")
        for sql in (
            "SELECT rank() OVER (ORDER BY k) FROM u LIMIT 0",
            "SELECT count(*) OVER (PARTITION BY k) FROM u",
            "SELECT rank() OVER (ORDER BY x) FROM (SELECT k AS x FROM u)",
            "SELECT min(alt) OVER (ORDER BY alt) FROM t",
            "SELECT id FROM t WHERE alt='A' ORDER BY rank() OVER (ORDER BY alt)",
        ):
            self.cli(sql, error=True)

    def test_window_collation_limits(self):
        tails = ["A", "a", "A\0x", "a\0b", "A ", "a  ", "A\t", "A\u00a0",
                 "a\0bcd", "a\0bc", "Z", "z", "é", "É", "æ", "Æ"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT)",
                    rows=[(i, str(i % 53) + tails[i % len(tails)]) for i in range(1, 65538)])
        for mode in ("NOCASE", "RTRIM"):
            query = ("SELECT id,rank() OVER w,count(*) OVER w,lag(id) OVER w FROM t WHERE id<={} "
                     f"WINDOW w AS (ORDER BY k COLLATE {mode}) ORDER BY id")
            self.compare(query.format(65536))
            self.assertIn("sort row or field limit", self.cli(query.format(65537), error=True))

    def test_window_pairs(self):
        # Turso lag-lead-arithmetic. The two calls produce one result.
        self.create("CREATE TABLE v(x INTEGER); INSERT INTO v VALUES (1),(2),(3),(4),(5);")
        pair = "lag(x,1,0) OVER w + lead(x,1,0) OVER w"
        self.compare(
            "SELECT (lag(x,1,0) OVER (ORDER BY x)) + (lead(x,1,0) OVER (ORDER BY x)) FROM v",
            f"SELECT DISTINCT {pair} AS total FROM v WINDOW w AS (ORDER BY x) ORDER BY total",
            f"SELECT x FROM v WINDOW w AS (ORDER BY x) ORDER BY {pair} DESC,x",
            f"SELECT {pair},x,{pair},row_number() OVER w FROM v WINDOW w AS (ORDER BY x) ORDER BY 4,2",
            f"SELECT {','.join([pair] * 8)} FROM v WINDOW w AS (ORDER BY x) ORDER BY 8",
            f"SELECT sum(total) FROM (SELECT {pair} AS total FROM v WINDOW w AS (ORDER BY x))",
        )
        self.cli(f"SELECT {','.join([pair] * 9)} FROM v WINDOW w AS (ORDER BY x)", error=True)

    def test_window_pair_inputs(self):
        self.compare(
            "SELECT sum(id) OVER () - max(id) OVER () FROM t",
            "SELECT id,(lead(score) OVER w - lag(score) OVER w) AS span,rank() OVER w FROM t "
            "WINDOW w AS (PARTITION BY album ORDER BY id) ORDER BY span,id LIMIT 6 OFFSET 2",
            "SELECT id,first_value(id) OVER (ORDER BY id DESC) / (last_value(score) OVER (ORDER BY id)) "
            "FROM t ORDER BY 2,id",
            "SELECT id,sum(id>0) FILTER (WHERE score IS NOT NULL) OVER w - count(score) OVER w FROM t "
            "WINDOW w AS (ORDER BY id ROWS 2 PRECEDING) ORDER BY id",
            "SELECT album,lead(count(*)) OVER w - lag(count(*)) OVER w AS d,count(*) FROM t "
            "GROUP BY album HAVING count(*)>0 WINDOW w AS (ORDER BY album) ORDER BY d,album",
            "SELECT album FROM t GROUP BY album ORDER BY max(count(*)) OVER () - min(count(*)) OVER (),album",
        )

    def test_window_arithmetic_errors(self):
        for sql in (
            "SELECT missing+max(id) OVER () FROM t LIMIT 0",
            "SELECT (id+max(id) OVER () FROM t",
            "SELECT id+max(id) OVER ())+1 FROM t",
            "SELECT title+max(id) OVER () FROM t",
            "SELECT sum(id) OVER () + '1' FROM t LIMIT 0",
            "SELECT row_number() OVER (ORDER BY id) + 1 * 2 FROM t",
            "SELECT id+max(id) OVER ()+2 FROM t",
            "SELECT sum(id) OVER () - max(id) OVER () + min(id) OVER () FROM t",
            "SELECT lag(title) OVER (ORDER BY id) + max(id) OVER () FROM t",
            "SELECT sum(id) OVER () - max(missing) OVER () FROM t LIMIT 0",
            "SELECT sum(id) OVER () - max(id) OVER () FROM t ORDER BY 2",
            "SELECT sum(id) OVER () - (max(id) OVER () FROM t",
            "SELECT id AS n,n+max(score) OVER () FROM t",
            "SELECT score+sum(count(*)) OVER () FROM t GROUP BY album",
            "SELECT id FROM t WHERE id+max(id) OVER ()>0",
            "SELECT id FROM t ORDER BY max(id) OVER ()+unknown",
        ):
            self.cli(sql, error=True)

    def test_window_predicates(self):
        # Turso window-complex-argument. SUM adds zero for a miss and skips
        # NULL. A FILTER would discard both and change the first frame.
        self.create("""CREATE TABLE products(id INTEGER PRIMARY KEY,price REAL,g INTEGER);
                       INSERT INTO products VALUES
                       (-1,0,1),(2,NULL,1),(3,NULL,1),(4,1,2),(5,50,2),(6,50.25,2),(7,1,2);""")
        self.compare(
            "SELECT sum(price BETWEEN 1 AND 50) FROM products",
            "SELECT sum(price BETWEEN 1 AND 50) OVER () FROM products",
            "SELECT id,sum(price BETWEEN 1 AND 50) OVER w,sum(g) FILTER (WHERE price BETWEEN 1 AND 50) OVER w "
            "FROM products WINDOW w AS (ORDER BY id ROWS 1 PRECEDING) ORDER BY id",
            "SELECT id,sum(p.price NOT BETWEEN -1.5 AND 4) OVER w,count(price BETWEEN 3 AND 6) OVER w,"
            "avg(price BETWEEN 50 AND 1) OVER w,total(rowid BETWEEN -1 AND 4) OVER w "
            "FROM products AS p WINDOW w AS (PARTITION BY g ORDER BY id ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING) "
            "ORDER BY id",
            "SELECT id,min(price BETWEEN 1 AND 50) OVER w,max(price NOT BETWEEN 0 AND 1) OVER w "
            "FROM products WINDOW w AS (ORDER BY id DESC ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING) ORDER BY id",
            "SELECT id,sum(price BETWEEN 1 AND 50) FILTER (WHERE g=1) OVER w,"
            "avg(price BETWEEN 1 AND 50) FILTER (WHERE id<6) OVER w "
            "FROM products WINDOW w AS (ORDER BY id ROWS BETWEEN 2 PRECEDING AND 1 PRECEDING) ORDER BY id",
            "SELECT id,sum(price BETWEEN 1 AND 50) OVER (ORDER BY g),"
            "sum(price NOT BETWEEN 1 AND 50) OVER (ORDER BY g GROUPS UNBOUNDED PRECEDING) FROM products ORDER BY id",
            "SELECT id FROM products ORDER BY sum(price BETWEEN 1 AND 50) OVER (ORDER BY id),id",
            "SELECT DISTINCT sum(price BETWEEN 1 AND 50) OVER (PARTITION BY g) FROM products ORDER BY 1",
            "SELECT g,sum(g BETWEEN 1 AND 1) OVER (ORDER BY g),count(*) FROM products GROUP BY g ORDER BY g",
            "WITH q AS (SELECT id,price FROM products ORDER BY id LIMIT 5) "
            "SELECT id,sum(price BETWEEN 0 AND 1) OVER (ORDER BY id) FROM q WHERE id>=2 ORDER BY id",
            "SELECT sum(price BETWEEN 1 AND 50) OVER () FROM products WHERE id<-1",
        )
        for sql in (
            "SELECT sum(price BETWEEN 1 AND 50) OVER () FROM products GROUP BY g",
            "SELECT price AS cost,sum(cost BETWEEN 1 AND 50) OVER () FROM products",
            "SELECT sum(price BETWEEN 1 AND 50) OVER () FROM products LIMIT 0 OFFSET 1 junk",
            "SELECT sum(DISTINCT price BETWEEN 1 AND 50) OVER () FROM products",
            "SELECT sum(price BETWEEN 1 AND 50, id) FROM products",
            "SELECT sum(price BETWEEN 1 OR 50) OVER () FROM products",
            "SELECT sum(price BETWEEN 1 AND 50, id) OVER () FROM products",
            "SELECT sum(price BETWEEN 1 AND 50) OVER () FROM products AS p WHERE sum(id)>0",
            "SELECT sum(bad.price BETWEEN 1 AND 50) OVER () FROM products LIMIT 0",
        ):
            self.cli(sql, error=True)

    def test_window_predicate_truth(self):
        self.compare(
            "SELECT id,sum(score BETWEEN NULL AND 3) OVER w,sum(score NOT BETWEEN 3 AND NULL) OVER w,"
            "count(score BETWEEN NULL AND NULL) OVER w FROM t WINDOW w AS (ORDER BY id ROWS CURRENT ROW) ORDER BY id",
            "SELECT id,count(score NOT IN (1,3,NULL)) OVER w,sum(title IS NULL) OVER w,"
            "total(title LIKE 'a%') OVER w,avg(score >= 3 AND (id<10 OR score IS NULL)) OVER w "
            "FROM t WINDOW w AS (ORDER BY id ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) ORDER BY id",
            "SELECT id,count(score=3) OVER (ORDER BY id),sum(score<id) OVER (ORDER BY id DESC),"
            "sum(rowid!=id) OVER (PARTITION BY album) FROM t ORDER BY id",
            "SELECT id,sum(title GLOB '?') OVER w,sum(album=x'31') OVER w,count(score IS NOT NULL) OVER w "
            "FROM t WINDOW w AS (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) ORDER BY id",
            "SELECT id,sum(score BETWEEN 0 AND 2) OVER (ORDER BY album) AS c,rank() OVER (ORDER BY id DESC) "
            "FROM t ORDER BY c,id",
            "SELECT id,sum(score BETWEEN 0 AND 2) OVER (ORDER BY album),rank() OVER (ORDER BY id DESC) "
            "FROM t ORDER BY sum(score BETWEEN 0 AND 2) OVER (ORDER BY album),id",
            "SELECT id,sum(score BETWEEN 0 AND 2) OVER (ORDER BY album),rank() OVER (ORDER BY id DESC) "
            "FROM t ORDER BY sum(score BETWEEN 3 AND 5) OVER (ORDER BY album),id",
        )
        for sql in (
            "SELECT sum(title BETWEEN 1 AND 3) OVER () FROM t",
            "SELECT sum(alt LIKE 'x') OVER () FROM t",
            "SELECT sum(score BETWEEN 0 AND 5) FILTER (WHERE wrong=1) OVER () FROM t LIMIT 0",
            "SELECT sum(score BETWEEN NULL AND '5') OVER () FROM t",
            "SELECT sum(score+1) OVER () FROM t",
        ):
            self.cli(sql, error=True)

    def test_window_predicate_limits(self):
        # Two source columns, rowid, seven window results and six
        # predicate inputs occupy exactly 16 fields per sorted row.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,v INTEGER);
                       WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
                       INSERT INTO t SELECT i,i%3 FROM s;""")
        expressions = [f"sum(v BETWEEN {i} AND 2) OVER ()" for i in range(7)]
        def query(calls):
            return "SELECT " + ",".join(calls) + " FROM t ORDER BY id LIMIT 1"

        self.compare(query(expressions[:6] + ["count(*) OVER ()"]))
        self.assertIn("field limit", self.cli(query(expressions), error=True))

    def test_filter_departure(self):
        # Turso's rows-filter regressions. At id 4, the skipped 20 leaves
        # the frame. Removing it would give 50 instead of 70.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v); "
                    "INSERT INTO t VALUES (1,10),(2,20),(3,30),(4,40),(5,50);")
        self.compare(
            "SELECT id,sum(v) FILTER (WHERE v<>20) OVER w,count(v) FILTER (WHERE v<>20) OVER w, "
            "count(*) FILTER (WHERE id>=3) OVER w,count(*) OVER w FROM t "
            "WINDOW w AS (ORDER BY id ROWS 1 PRECEDING)",
            "SELECT id,sum(v) FILTER (WHERE v<>20) OVER w,count(*) FILTER (WHERE v<20) OVER w "
            "FROM t WINDOW w AS (ORDER BY id ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING)",
        )

    def test_filter_scope(self):
        self.compare(
            "SELECT id,count(*) FILTER (WHERE title LIKE 'a%' OR score IS NULL) OVER w AS n,"
            "count(score) FILTER (WHERE id IN (9,10,15,NULL)) OVER w,count(*) OVER w "
            "FROM t WINDOW w AS (PARTITION BY album ORDER BY score) ORDER BY n,id",
            "SELECT x.id AS score,count(*) FILTER (WHERE score>2 AND x.title GLOB '?') OVER () "
            "FROM t x WHERE x.id>=10 ORDER BY x.id",
            "SELECT id FROM t ORDER BY sum(score) FILTER (WHERE id<>3) OVER (PARTITION BY album) DESC,id",
            "SELECT id,min(title) FILTER (WHERE score>=3) OVER w,max(title) FILTER (WHERE score<3) OVER w "
            "FROM t WINDOW w AS (ORDER BY id ROWS UNBOUNDED PRECEDING) ORDER BY id",
            "SELECT id,avg(score) FILTER (WHERE NULL) OVER w,total(score) FILTER (WHERE 0) OVER w,"
            "count(*) FILTER (WHERE NOT (score>3 OR title='?)')) OVER w FROM t "
            "WINDOW w AS (ORDER BY id ROWS UNBOUNDED PRECEDING) ORDER BY id",
            "SELECT id,count(*) FILTER (WHERE id>10) OVER (ORDER BY id ROWS 1 PRECEDING) "
            "FROM t GROUP BY id ORDER BY id",
            "SELECT count(*),sum(count(*)) FILTER (WHERE score IS NOT NULL) OVER (ORDER BY score) "
            "FROM t GROUP BY score HAVING count(*)>0 ORDER BY score",
            "SELECT count(*) FILTER (WHERE title GLOB title) OVER (ORDER BY title) FROM t GROUP BY title",
            "SELECT id,count(*) FILTER (WHERE a.id<>a.score) OVER () FROM "
            "(SELECT id,id AS score FROM t) AS a ORDER BY id",
            "WITH q AS (SELECT id,score FROM t ORDER BY id LIMIT 6) SELECT id,"
            "max(score) FILTER (WHERE score<3) OVER (ORDER BY id DESC) FROM q ORDER BY id",
        )

    def test_filter_sliding_extrema(self):
        # Older SQLite builds ignore the guard on moving MIN and MAX.
        # Use CASE to check the same frame on every supported version.
        tail = " FROM t WINDOW w AS (ORDER BY id ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) ORDER BY id"
        sql = "SELECT min(title) FILTER (WHERE score>=3) OVER w,max(title) FILTER (WHERE score<3) OVER w"
        oracle = "SELECT min(CASE WHEN score>=3 THEN title END) OVER w,max(CASE WHEN score<3 THEN title END) OVER w"
        with closing(sqlite3.connect(self.file)) as db:
            expected = [list(row) for row in db.execute(oracle + tail)]
        self.assertEqual([json.loads(row) for row in self.cli(sql + tail).splitlines()], expected)

    def test_filter_errors(self):
        for sql in [
            "SELECT id AS x,count(*) FILTER (WHERE x=1) OVER () FROM t",
            "SELECT count(*) FILTER (WHERE t.id>0) OVER () FROM t AS x",
            "SELECT count(*) FILTER (WHERE title='a') OVER () FROM t GROUP BY score",
            "SELECT sum(count(*)) FILTER (WHERE count(*)>1) OVER () FROM t GROUP BY score",
            "SELECT count(*) FILTER (WHERE missing IS NULL) OVER () FROM t WHERE 0",
            "SELECT count(*) FILTER (WHERE rowid>0) OVER () FROM (SELECT id FROM t)",
            "SELECT count(*) FILTER (id=1) OVER () FROM t",
            "SELECT count(*) FILTER (WHERE id=1;) OVER () FROM t",
            "SELECT count(*) FILTER (WHERE id=1 ORDER BY id) OVER () FROM t",
            "SELECT count(*) FILTER (WHERE id=1) FILTER (WHERE id=2) OVER () FROM t",
            "SELECT sum(DISTINCT score) FILTER (WHERE id>0) OVER () FROM t",
            "SELECT rank() FILTER (WHERE id=1) OVER (ORDER BY id) FROM t",
            "SELECT lag(id) FILTER (WHERE id=1) OVER (ORDER BY id) FROM t",
            "SELECT first_value(id) FILTER (WHERE id=1) OVER (ORDER BY id) FROM t",
        ]:
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_window_and_output_order(self):
        # The pinned Turso window-row-number-order-by case uses VALUES (3),(1),(2).
        self.create("CREATE TABLE t(v); INSERT INTO t VALUES (3),(1),(2);")
        self.compare("SELECT v, row_number() OVER (ORDER BY v) FROM t ORDER BY v",
                     "SELECT row_number() OVER (ORDER BY v) AS n, v FROM t ORDER BY rowid",
                     "SELECT *, row_number() OVER (ORDER BY v DESC) FROM t ORDER BY 2 LIMIT 1 OFFSET 1")

    def test_hidden_keys_and_aliases(self):
        expr = "row_number() OVER (PARTITION BY album ORDER BY score DESC NULLS FIRST, id)"
        self.compare(f"SELECT title, {expr} AS n FROM t ORDER BY id DESC",
                     f"SELECT id, {expr} AS n, score FROM t WHERE id>3 ORDER BY n, id LIMIT 5 OFFSET 2",
                     f"SELECT id, {expr} AS id FROM t ORDER BY id DESC, t.id",
                     f"SELECT {expr} AS title, t.title FROM t ORDER BY title, t.title",
                     f"SELECT id, {expr} FROM t WHERE id< -7 ORDER BY 2",
                     f"SELECT {expr} FROM t LIMIT 4 OFFSET 2",
                     "SELECT x.oid, row_number() OVER (PARTITION BY x.album ORDER BY "
                     "x.score NULLS LAST, x._rowid_ DESC) AS num FROM t x ORDER BY num, x.id",
                     "SELECT row_number FROM names")

    def test_order_by_window(self):
        self.compare(
            "SELECT title,id FROM t ORDER BY sum(score) OVER (PARTITION BY album) DESC,id LIMIT 7",
            "SELECT title FROM t AS x WHERE x.id>0 WINDOW w AS (PARTITION BY album) "
            "ORDER BY max(score) OVER w NULLS LAST, count(*) OVER w DESC, id LIMIT 6 OFFSET 1",
            "SELECT score AS title, id FROM t ORDER BY rank() OVER (ORDER BY title) DESC, 2",
            "SELECT title,rank() OVER w FROM t WINDOW w AS (ORDER BY score DESC) "
            "ORDER BY count(*) OVER w DESC, id",
            "SELECT id FROM t WHERE id>26 ORDER BY count(*) OVER ()",
            "SELECT id,title FROM t ORDER BY row_number() OVER (ORDER BY score,id) DESC",
        )

    def test_order_by_window_on_result(self):
        self.compare(
            "SELECT title FROM (SELECT id,title,score FROM t ORDER BY id LIMIT 9) "
            "WHERE id>0 ORDER BY rank() OVER (ORDER BY score) DESC,id",
            "WITH clip(i,k,v) AS (SELECT id,album,score FROM t ORDER BY id DESC LIMIT 8) "
            "SELECT i FROM clip WINDOW w AS (PARTITION BY k) ORDER BY sum(v) OVER w DESC,i LIMIT 4",
            "WITH x(k) AS (VALUES (3),(1),(2)) SELECT k FROM x ORDER BY row_number() OVER () DESC",
        )

    def test_distinct_after_window(self):
        self.compare(
            "SELECT DISTINCT row_number() OVER (ORDER BY id) FROM t",
            "SELECT DISTINCT max(score) OVER (PARTITION BY album) FROM t",
            "SELECT DISTINCT score,rank() OVER w AS n,count(*) OVER w AS c FROM t "
            "WINDOW w AS (ORDER BY score) ORDER BY n DESC LIMIT 3 OFFSET 1",
            "SELECT DISTINCT album,max(id) OVER (ORDER BY id DESC) FROM t WHERE id<26",
            "SELECT DISTINCT k,max(v) OVER (PARTITION BY k) AS hi FROM "
            "(SELECT album AS k,score AS v FROM t WHERE id<26) ORDER BY hi DESC,k",
        )

    def test_distinct_window_representation(self):
        # In descending traversal, REAL 1.0 precedes the equal INTEGER 1.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k); INSERT INTO t VALUES(1,1),(2,1.0),(3,2);")
        self.compare("SELECT DISTINCT k,max(id) OVER (ORDER BY id DESC) FROM t",
                     "SELECT DISTINCT k,max(id) OVER (ORDER BY id DESC) FROM t ORDER BY 1 LIMIT 1")

    def test_hidden_window_errors(self):
        for sql in ["id FROM t ORDER BY max(score) OVER (),2",
                    "id FROM t ORDER BY max(score) OVER () AS x",
                    "id FROM t ORDER BY max(score) OVER missing",
                    "id AS s FROM t ORDER BY max(s) OVER ()",
                    "id FROM t ORDER BY max(alt) OVER ()",
                    "id FROM t ORDER BY count(*) OVER (PARTITION BY missing)",
                    "DISTINCT id FROM t ORDER BY sum(score) OVER ()",
                    "DISTINCT alt,max(id) OVER () FROM t",
                    "count(*) FROM t ORDER BY sum(id) OVER ()",
                    "id FROM t GROUP BY id ORDER BY count(*) OVER (ORDER BY title)",
                    "id FROM w ORDER BY count(*) OVER ()",
                    "id FROM (SELECT id FROM t) ORDER BY max(rowid) OVER ()",
                    ",".join(["count(*) OVER ()"] * 16) + " FROM t ORDER BY max(id) OVER ()"]:
            with self.subTest(sql=sql):
                self.cli("SELECT " + sql, error=True)

    def test_top_two(self):
        self.compare("SELECT title, n FROM (SELECT id, title, row_number() OVER "
                     "(PARTITION BY album ORDER BY score DESC, id) AS n FROM t) "
                     "WHERE n <= 2 ORDER BY id")

    def test_cte_window(self):
        # Pin the three Turso row-number queries, including ties and VALUES order.
        cte = "WITH q(v) AS (VALUES (3),(1),(2)) "
        self.compare(cte + "SELECT v, row_number() OVER (ORDER BY v) FROM q ORDER BY v",
                     cte + "SELECT v, row_number() OVER () FROM q ORDER BY 2",
                     """WITH q(p, o, val) AS (
                          VALUES ('x',1,'a'),('x',1,'b'),('x',2,'c'),('y',1,'d'),('y',1,'e'))
                        SELECT p,o,row_number(*) OVER (PARTITION BY p ORDER BY o),
                          count(*) OVER (PARTITION BY p ORDER BY o)
                        FROM q ORDER BY p,3""",
                     cte + "SELECT v,sum(v) OVER w AS s FROM q WHERE v>1 WINDOW w AS (ORDER BY v) ORDER BY s",
                     cte + "SELECT * FROM q ORDER BY v",
                     cte + "SELECT v,count(*) AS n FROM q GROUP BY v ORDER BY v",
                     "WITH q(\"First Name\",v) AS (VALUES ('a',2),('b',3)) "
                     "SELECT [First Name], max(v) OVER () FROM q ORDER BY v")

    def test_derived_window_order(self):
        self.compare(
            "SELECT title,row_number() OVER (ORDER BY id) AS n FROM "
            "(SELECT id,title FROM t ORDER BY id DESC LIMIT 5 OFFSET 1) "
            "WHERE id<23 ORDER BY n DESC LIMIT 2 OFFSET 1",
            "WITH q(k,v,track) AS (SELECT album,score,id FROM t WHERE id>3 ORDER BY id LIMIT 6) "
            "SELECT x.track,max(x.v) OVER w,row_number() OVER w FROM q AS x "
            "WINDOW w AS (PARTITION BY x.k ORDER BY x.track) ORDER BY x.track",
            "WITH q(k,n) AS (SELECT title,id FROM t ORDER BY id DESC LIMIT 6), "
            "r(label,pos) AS (SELECT k,row_number() OVER (ORDER BY n) FROM q) "
            "SELECT label,pos FROM r WHERE pos<=3 ORDER BY pos",
            "SELECT title,rank() OVER (ORDER BY n DESC) FROM "
            "(SELECT title,count(*) AS n FROM t GROUP BY title) ORDER BY title",
            "SELECT id,score,avg(score) OVER (ORDER BY id) FROM (SELECT id,score FROM t) ORDER BY id",
            "SELECT k,row_number() OVER (ORDER BY k) FROM (SELECT id AS k FROM t WHERE id>100)",
            "SELECT rowid, count(*) OVER (ORDER BY rowid) FROM (SELECT id AS rowid FROM t) ORDER BY rowid",
            "SELECT * FROM (SELECT id,row_number() OVER (ORDER BY id DESC) AS pos FROM "
            "(SELECT id FROM t ORDER BY id LIMIT 4) ORDER BY id LIMIT 2) ORDER BY pos",
        )

    def test_cte_names(self):
        self.compare(
            "WITH q(k,v) AS (VALUES (3,'b'),(9,'a')) "
            "SELECT q.v,t.title FROM t JOIN q ON t.id=q.k ORDER BY t.id",
            "WITH q(k) AS (VALUES (3)), r(n) AS (VALUES (9),(10)) SELECT n FROM r ORDER BY n",
            "WITH q(k,v) AS (SELECT id,title FROM t), r(s,n) AS (SELECT v,count(*) FROM q GROUP BY v) "
            "SELECT s,n FROM r ORDER BY s")

    def test_derived_window_refusals(self):
        for sql in [
            "WITH q(a,b) AS (VALUES (1)) SELECT a FROM q",
            "WITH q(a) AS (VALUES (1,2)) SELECT a FROM q",
            "WITH q(a,A) AS (VALUES (1,2)) SELECT a FROM q",
            "WITH q(v) AS (VALUES (1)) SELECT column1 FROM q",
            "WITH q(v) AS (VALUES (1)) SELECT rank() OVER (ORDER BY rowid) FROM q",
            "WITH q(v) AS (VALUES (1)) SELECT max(rowid) OVER () FROM q",
            "SELECT count(*) OVER () AS c FROM (SELECT id FROM t) WHERE c>0",
            "SELECT sum(id) OVER (),count(*) FROM (SELECT id FROM t)",
            "SELECT count(*) OVER () FROM (SELECT id FROM t) GROUP BY missing",
            "WITH q(v) AS (VALUES (1)) SELECT rank() OVER (ORDER BY t.id) FROM q",
            "SELECT lag(id) OVER (ORDER BY t.id) FROM t JOIN (SELECT id FROM t) AS q ON t.id=q.id",
        ]:
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_joined_windows(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,x INTEGER,v REAL,s TEXT COLLATE NOCASE);
                       INSERT INTO t VALUES (1,2,3,'a'),(2,2,2.5,'A'),(3,5,4,'b'),(4,5,NULL,'c'),(7,NULL,9,'D');
                       CREATE TABLE u(id INTEGER PRIMARY KEY,x INTEGER,s TEXT);
                       INSERT INTO u VALUES (10,2,'b'),(11,2,'x'),(12,5,'a'),(13,6,NULL);""")
        self.compare(
            "SELECT a.id,lag(a.id) OVER (ORDER BY a.id) FROM t a JOIN t b ON a.id=b.id",
            "SELECT a.id,b.id,lag(a.v) OVER w,lead(b.s) OVER w,typeof(last_value(a.v) OVER w) FROM t a "
            "FULL JOIN u b ON a.x=b.x WINDOW w AS (ORDER BY a.id,b.id) ORDER BY a.id,b.id",
            "SELECT u.id,lag(t.v,1,t.v) OVER (PARTITION BY u.x ORDER BY u.id,t.id) FROM t "
            "RIGHT JOIN u ON t.x=u.x ORDER BY u.id,t.id",
            "SELECT t.id,u.id,rank() OVER (ORDER BY t.s),count(u.id) OVER (PARTITION BY t.s) "
            "FROM t LEFT JOIN u USING(x) ORDER BY t.id,u.id",
            "SELECT DISTINCT x,nth_value(u.s,2) OVER (PARTITION BY x ORDER BY t.id,u.id ROWS BETWEEN "
            "UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS second FROM t JOIN u USING(x) ORDER BY x,second",
            "SELECT a.id FROM t a LEFT JOIN u b ON a.x=b.x WHERE b.id IS NOT NULL "
            "ORDER BY lag(b.s) OVER (ORDER BY a.id,b.id) DESC,a.id,b.id LIMIT 3 OFFSET 1",
            "SELECT t.id,u.id,lag(t.v+u.id) OVER w,lead(u.id,1,t.id) OVER w "
            "FROM t JOIN u ON t.x=u.x WINDOW w AS (ORDER BY t.rowid,u.rowid) ORDER BY t.id,u.id",
            "SELECT t.id,u.id,count(*) FILTER (WHERE u.id>10) OVER w,sum(t.id<u.id) OVER w "
            "FROM t LEFT JOIN u ON t.x=u.x WINDOW w AS (ORDER BY t.id,u.id ROWS 1 PRECEDING) ORDER BY t.id,u.id",
            "SELECT t.x,count(u.id) AS n,lag(count(u.id)) OVER (ORDER BY t.x) FROM t LEFT JOIN u "
            "ON t.x=u.x GROUP BY t.x HAVING count(*)>0 ORDER BY t.x",
            "SELECT t.id,u.id,b.id,lead(b.v) OVER (ORDER BY t.id,u.id,b.id) FROM t "
            "LEFT JOIN u ON t.x=u.x JOIN t b ON b.id=t.id ORDER BY t.id,u.id,b.id",
            "SELECT count(*) OVER () FROM t JOIN (SELECT id FROM t) AS q ON t.id=q.id",
            "WITH q(i) AS (VALUES(2),(7),(5)) SELECT i,t.id,lag(t.v) OVER (ORDER BY i,t.id) "
            "FROM q LEFT JOIN t ON q.i=t.x ORDER BY i,t.id",
        )
        for expr in ("lag(id) OVER (ORDER BY t.id)", "lag(t.v) OVER (ORDER BY id)",
                     "count(*) OVER (PARTITION BY x)", "rank() OVER (ORDER BY rowid)",
                     "lag(bad.s) OVER (ORDER BY t.id)", "lead(u.s,1,id) OVER (ORDER BY u.id)"):
            self.cli(f"SELECT {expr} FROM t JOIN u ON t.x=u.x LIMIT 0", error=True)

    def test_join_window_limits(self):
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,k INTEGER);"
                    "CREATE TABLE u(j INTEGER PRIMARY KEY,k INTEGER);"
                    "INSERT INTO u VALUES(1,1),(2,1);", rows=[(i, 1) for i in range(32769)])
        sql = ("SELECT count(*) OVER (),lead(u.j) OVER (ORDER BY t.i,u.j) "
               "FROM t JOIN u ON t.k=u.k")
        # LIMIT cannot truncate the inputs to the moving lookup or the whole-partition count.
        self.compare(sql + " WHERE t.i<32768 ORDER BY t.i,u.j LIMIT 1")
        self.assertIn("JOIN pair limit", self.cli(sql + " LIMIT 1", error=True))
        self.assertEqual(self.cli(sql + " LIMIT 0"), "")

    def test_named_window(self):
        self.compare(
            "SELECT title, row_number() OVER w AS pos, sum(score) OVER w AS total "
            "FROM t WHERE id>0 WINDOW w AS (PARTITION BY album ORDER BY id) ORDER BY 2, id LIMIT 7",
            'SELECT id, rank() OVER "two words", dense_rank() OVER "TWO WORDS", count(*) OVER "two words" '
            'FROM t AS x WINDOW "two words" AS (ORDER BY x.score DESC NULLS FIRST) ORDER BY id',
            "SELECT id, count(*) OVER [W],max(score) OVER `X` FROM t "
            "WINDOW [w] AS (), `x` AS () ORDER BY id",
            "SELECT id, min(title) OVER w, max(score) OVER (PARTITION BY album) FROM t "
            "WINDOW w AS (PARTITION BY t.album) ORDER BY id",
            "SELECT id, max(score) OVER w, min(score) OVER v FROM t "
            "WINDOW v AS (ORDER BY oid), w AS (ORDER BY t.id) ORDER BY id",
            "WITH q AS (SELECT t.*,max(score) OVER w AS best FROM t WINDOW w AS (PARTITION BY album)) "
            "SELECT title,best FROM q WHERE best>2 ORDER BY id",
            # SQLite resolves duplicate names from the end and ignores unused definitions.
            "SELECT id,count(*) OVER w FROM t WINDOW w AS (ORDER BY id), W AS (PARTITION BY album) ORDER BY id",
            "SELECT id,rank() OVER w FROM t WINDOW v AS (ORDER BY missing),w AS (ORDER BY id) ORDER BY 2",
            "SELECT score AS title, id, max(id) OVER w FROM t WINDOW w AS (ORDER BY title) ORDER BY id",
        )

    def test_named_errors(self):
        for sql in ["max(id) OVER [w] FROM t WINDOW w AS ()",
                    'max(id) OVER w FROM t WINDOW "w" AS ()',
                    "max(id) OVER missing FROM t WINDOW w AS (ORDER BY id)",
                    "count(*) OVER w FROM t WINDOW w AS (ORDER BY missing)",
                    "id AS k, max(id) OVER w FROM t WINDOW w AS (ORDER BY k)",
                    "max(id) OVER w FROM t AS x WINDOW w AS (ORDER BY t.id)",
                    "rank() OVER w FROM t WINDOW w AS ()",
                    "rank() OVER w FROM t WINDOW w AS (ORDER BY id ROWS CURRENT GROUP)",
                    "rank() OVER w FROM t WINDOW w AS (base ORDER BY id)",
                    "max(id) OVER w FROM t WINDOW w AS (ORDER BY id) WHERE id=1",
                    "max(id) OVER w FROM t WINDOW " + ",".join(["w AS ()"] * 17)]:
            with self.subTest(sql=sql):
                self.cli("SELECT " + sql, error=True)

    def test_shared_results(self):
        spec = "OVER (PARTITION BY album ORDER BY score DESC, id)"
        self.compare(
            f"SELECT id, row_number() {spec} AS n, title, sum(score) {spec} AS s, "
            f"count(score) {spec} AS c FROM t ORDER BY c, n, s, id",
            f"SELECT *, min(score) {spec} AS lo, max(score) {spec} AS hi FROM t "
            "WHERE id<22 ORDER BY hi,lo,id LIMIT 3 OFFSET 2",
            f"SELECT row_number() {spec}, id, row_number() {spec} FROM t ORDER BY 3,id",
            "SELECT max(id) OVER (), min(id) OVER (), count(*) OVER () FROM t ORDER BY id",
            "SELECT id, sum(score) OVER (PARTITION BY album, title) AS a, "
            "count(*) OVER (PARTITION BY t.album, t.title) AS b FROM t ORDER BY a,b,id",
            "SELECT id, count(*) OVER (PARTITION BY album, album) FROM t ORDER BY id",
            "SELECT n, hi, lo FROM (SELECT id, row_number() OVER (ORDER BY oid) AS n, "
            "max(score) OVER (ORDER BY id) AS hi, min(score) OVER (ORDER BY t.id ASC) AS lo "
            "FROM t) WHERE n>1 ORDER BY hi,n LIMIT 4",
            f"SELECT avg(score) {spec} AS id, total(score) {spec} AS id, t.id FROM t ORDER BY id, t.id",
        )

    def test_shared_peers(self):
        # Adapt the pinned Turso window-row-number-with-peers fixture to a rowid table.
        self.create("""CREATE TABLE t(p TEXT, o INTEGER, val TEXT);
            INSERT INTO t VALUES ('x',1,'a'),('x',1,'b'),('x',2,'c'),('y',1,'d'),('y',1,'e');""")
        spec = "OVER (PARTITION BY p ORDER BY o)"
        self.compare(f"SELECT p,o,row_number() {spec},count(*) {spec} FROM t ORDER BY p,3",
                     f"SELECT p,min(val) {spec},count(o) {spec},row_number() {spec},max(val) {spec} "
                     "FROM t ORDER BY p,4 LIMIT 1 OFFSET 3")

    def test_rank_gaps(self):
        for order in ["score DESC", "score NULLS LAST", "score DESC NULLS FIRST", "album"]:
            for partition in ["", "PARTITION BY album", "PARTITION BY album, score"]:
                spec = f"OVER ({partition} ORDER BY {order})"
                self.compare(f"SELECT id,rank() {spec} AS r,dense_rank() {spec} AS d,"
                             f"count(*) {spec} AS c FROM t ORDER BY d DESC,r,id")
        self.compare("SELECT id, rank() OVER (ORDER BY score), dense_rank() OVER (ORDER BY score) "
                     "FROM t WHERE score IS NULL ORDER BY id")

    def test_independent_windows(self):
        self.compare(
            "SELECT id,rank() OVER (ORDER BY id) FROM t ORDER BY sum(id) OVER ()",
            "SELECT max(id) OVER w,min(id) OVER v FROM t WINDOW w AS (ORDER BY id),v AS (ORDER BY score)",
            "SELECT max(id) OVER w,min(id) OVER (ORDER BY id) FROM t WINDOW w AS (PARTITION BY id)",
            "SELECT max(id) OVER (),min(id) OVER (ORDER BY id) FROM t",
            "SELECT min(id) OVER (PARTITION BY album),max(id) OVER (ORDER BY album) FROM t",
            "SELECT sum(id) OVER (ORDER BY score),avg(id) OVER (ORDER BY score NULLS LAST) FROM t",
            "SELECT min(id) OVER (PARTITION BY album, score),max(id) OVER (PARTITION BY score, album) FROM t",
            "SELECT row_number() OVER (ORDER BY id),row_number() OVER (ORDER BY id DESC) FROM t",
            "SELECT DISTINCT rank() OVER (ORDER BY score),rank() OVER (ORDER BY album) FROM t ORDER BY 2,1",
            "WITH q(k,v,i) AS (SELECT album,score,id FROM t WHERE id>0) SELECT i,ntile(3) OVER w,"
            "sum(v) OVER z,cume_dist() OVER w FROM q WINDOW w AS (ORDER BY i),"
            "z AS (PARTITION BY k ORDER BY v DESC) ORDER BY 3,i LIMIT 4 OFFSET 1",
        )

    def test_interleaved_windows(self):
        # Repeating a window shares its earlier traversal. Changing the
        # frame can require another pass even with identical key columns.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,a,b,c);
            INSERT INTO t VALUES(1,2,2,1),(2,1,2,1),(3,1,1,2),(4,2,1,2);""")
        for last in ["rank() OVER (ORDER BY a)", "sum(id) OVER (ORDER BY a)",
                     "row_number() OVER (ORDER BY a)", "count(*) OVER (ORDER BY a ROWS UNBOUNDED PRECEDING)",
                     "rank() OVER (ORDER BY a DESC)", "count(*) OVER (ORDER BY a GROUPS UNBOUNDED PRECEDING)"]:
            self.compare(f"SELECT id,rank() OVER (ORDER BY a),row_number() OVER (ORDER BY b),{last} FROM t")
        self.compare("SELECT id,row_number() OVER w,row_number() OVER z,row_number() OVER w FROM t "
                     "WINDOW w AS (ORDER BY a),z AS (ORDER BY b)",
                     "SELECT id,row_number() OVER (ORDER BY a) FROM t ORDER BY rank() OVER (ORDER BY b)")

    def test_order_by_reused_window(self):
        # An ordinal, an alias and an explicit repeat can all move
        # the numbered column inside an intervening sort by b.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,a,b,c);
            INSERT INTO t VALUES(1,2,2,1),(2,1,2,1),(3,1,1,2),(4,2,1,2);""")
        number = "row_number() OVER (ORDER BY a)"
        for key in ["2", "n", number, "row_number() OVER (ORDER BY a GROUPS UNBOUNDED PRECEDING)"]:
            self.compare(f"SELECT id,{number} AS n,row_number() OVER (ORDER BY b) FROM t ORDER BY {key}",
                         f"SELECT id,{number} AS n,row_number() OVER (ORDER BY b) FROM t "
                         f"ORDER BY {key},cume_dist() OVER (ORDER BY c)",
                         f"SELECT id,{number} AS n,row_number() OVER (ORDER BY b) FROM t "
                         f"ORDER BY cume_dist() OVER (ORDER BY c),{key}")
        # DISTINCT retains the projected result in the outer pass. SQLite
        # still uses the inner ordering to break ties in the other window.
        self.compare(f"SELECT DISTINCT id,{number} AS n,row_number() OVER (ORDER BY b) FROM t ORDER BY n",
                     f"SELECT DISTINCT id,{number},row_number() OVER (ORDER BY b) FROM t ORDER BY 3 DESC,2")
        self.compare(f"SELECT id,{number},row_number() OVER (ORDER BY b),{number} FROM t ORDER BY 2",
                     f"SELECT id,{number},row_number() OVER (ORDER BY b),{number} FROM t ORDER BY 4")

    def test_independent_limits(self):
        calls = [f"count(*) OVER (ORDER BY {','.join(['score'] * n)} {direction})"
                 for n in range(1, 9) for direction in ("ASC", "DESC")]
        self.compare("SELECT " + ",".join(calls) + " FROM t ORDER BY id")
        self.cli("SELECT " + ",".join(calls) + ",max(id) OVER () FROM t", error=True)
        self.cli("SELECT min(id) OVER (ORDER BY title),sum(score) OVER (ORDER BY missing) FROM t", error=True)

    def test_shared_limits(self):
        keys = ",".join(["album"] * 8)
        self.compare("SELECT " + ",".join([f"count(*) OVER (PARTITION BY {keys})"] * 16)
                     + " FROM t ORDER BY id")
        self.cli("SELECT " + ",".join(["count(*) OVER ()"] * 17) + " FROM t", error=True)
        self.cli(f"SELECT count(*) OVER (PARTITION BY {keys},id) FROM t", error=True)
        self.create("""CREATE TABLE t(k INTEGER, b BLOB);
            INSERT INTO t VALUES(1,zeroblob(1048576));
            WITH RECURSIVE c(v) AS (VALUES(2) UNION ALL SELECT v+1 FROM c WHERE v<8)
            INSERT INTO t SELECT v,NULL FROM c;""")
        self.assertIn("payload limit", self.cli("SELECT max(b) OVER (),min(b) OVER () FROM t LIMIT 1", error=True))
        # Each sort must charge copies against the same byte limit.
        self.assertIn("payload limit", self.cli(
            "SELECT max(b) OVER (),max(b) OVER (ORDER BY k) FROM t LIMIT 1", error=True))
        self.create("""CREATE TABLE t(a,b,c,d,e,f,g,h,i,j,k,l,m,n);
            WITH RECURSIVE c(v) AS (VALUES(1) UNION ALL SELECT v+1 FROM c WHERE v<65536)
            INSERT INTO t(a) SELECT v FROM c;""")
        self.compare("SELECT count(*) OVER () FROM t ORDER BY rowid LIMIT 1")
        self.assertIn("sort row or field limit",
                      self.cli("SELECT count(*) OVER (), max(a) OVER () FROM t LIMIT 1", error=True))

    def test_default_frame(self):
        self.compare(
            "SELECT id, count(*) OVER () AS n FROM t WHERE id>=9 ORDER BY id",
            "SELECT id, count(score) OVER (PARTITION BY album) AS n FROM t ORDER BY n,id",
            "SELECT id, count() OVER (ORDER BY score DESC NULLS FIRST) AS n FROM t ORDER BY id",
            "SELECT id, count(1) OVER (PARTITION BY album ORDER BY score) AS n FROM t ORDER BY n,id",
            "SELECT id, max(title) OVER (ORDER BY score NULLS LAST) AS m FROM t ORDER BY m,id",
            "SELECT id, min(oid) OVER (PARTITION BY album ORDER BY score DESC) FROM t ORDER BY id",
            "SELECT id, max(score) OVER (PARTITION BY album) AS best FROM t ORDER BY best,id",
            "SELECT id, sum(id) OVER (ORDER BY score DESC) FROM t ORDER BY score DESC,id LIMIT 1 OFFSET 1",
            "SELECT id, total(score) OVER (ORDER BY album,score) FROM t ORDER BY id",
            "SELECT id, avg(score) OVER (PARTITION BY album ORDER BY title) FROM t ORDER BY id",
            "SELECT id, min(score) OVER () FROM t WHERE score IS NULL ORDER BY id",
            "SELECT id, sum(score) OVER () AS s FROM t WHERE id>100 ORDER BY id",
            "SELECT title, high FROM (SELECT title, max(score) OVER (PARTITION BY album) AS high "
            "FROM t) WHERE high>3 ORDER BY title",
        )

    def test_peer_values_and_hidden_keys(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k, x, amount INTEGER);
            INSERT INTO t VALUES(1,1,1.0,2),(2,1.0,1,3),(3,1.0,'t',5),
            (4,2,2,NULL),(5,NULL,NULL,NULL),(6,NULL,NULL,NULL);""")
        self.compare("SELECT id, sum(amount) OVER (ORDER BY k) AS n FROM t ORDER BY id",
                     "SELECT id, max(x) OVER (PARTITION BY k) AS m FROM t ORDER BY m,id",
                     "SELECT id, min(x) OVER (ORDER BY k) FROM t ORDER BY id",
                     "SELECT id, sum(amount) OVER (ORDER BY k,id) AS n FROM t ORDER BY n,id",
                     "SELECT id, total(amount) OVER (PARTITION BY k) AS s FROM t ORDER BY id")

    def test_window_field_limit(self):
        # Fifteen stored slots, the materialized rowid and one result use
        # exactly 17 fields per row, even when most columns are skipped.
        columns = ",".join(f"v{i}" for i in range(15))
        fit = 1048576 // 17
        self.create(f"""CREATE TABLE t({columns});
            WITH RECURSIVE c(v) AS (VALUES(1) UNION ALL SELECT v+1 FROM c WHERE v<{fit+1})
            INSERT INTO t(v0) SELECT v FROM c;""")
        query = "SELECT max(v0) OVER () FROM t"
        self.compare(query + f" WHERE rowid <= {fit} ORDER BY rowid LIMIT 1")
        self.assertIn("sort row or field limit", self.cli(query + " LIMIT 1", error=True))

    def test_aggregate_bounds(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, a INTEGER, b BLOB);
            INSERT INTO t VALUES(1,9223372036854775807,zeroblob(1048576));
            INSERT INTO t VALUES(2,1,NULL);
            WITH RECURSIVE c(v) AS (VALUES(3) UNION ALL SELECT v+1 FROM c WHERE v<16)
            INSERT INTO t SELECT v,NULL,NULL FROM c;""")
        self.assertIn("overflow", self.cli("SELECT sum(a) OVER (ORDER BY id) FROM t", error=True))
        self.assertIn("payload limit", self.cli("SELECT max(b) OVER () FROM t LIMIT 1", error=True))
        self.assertIn("overflow", self.cli("SELECT id FROM t ORDER BY sum(a) OVER () LIMIT 1", error=True))
        self.assertIn("payload limit", self.cli("SELECT id FROM t ORDER BY max(b) OVER () LIMIT 1", error=True))
        self.compare("SELECT count(b) OVER () FROM t LIMIT 1")

    def test_frame_values(self):
        for frame in ("", "ROWS UNBOUNDED PRECEDING", "GROUPS UNBOUNDED PRECEDING",
                      "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW",
                      "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING",
                      "GROUPS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING",
                      "RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"):
            self.compare("SELECT id,first_value(title) OVER w,last_value(title) OVER w,"
                         "nth_value(title,2) OVER w,nth_value(score,1) OVER w,rank() OVER w,"
                         f"count(*) OVER w FROM t WINDOW w AS (PARTITION BY album ORDER BY score {frame}) "
                         "ORDER BY id",
                         "SELECT first_value(x.rowid) OVER w,last_value(x.score) OVER w,"
                         "nth_value(x.title,2.0) OVER w AS n FROM t x "
                         f"WINDOW w AS (ORDER BY score DESC NULLS LAST {frame}) ORDER BY n,id LIMIT 4 OFFSET 1")
        self.compare(
            "SELECT id,first_value(score) OVER (),last_value(title) OVER () FROM t ORDER BY id",
            "SELECT id FROM t ORDER BY nth_value(score,2) OVER (PARTITION BY album ORDER BY id),id",
            "SELECT DISTINCT first_value(score) OVER (PARTITION BY album ORDER BY id) AS f FROM t ORDER BY f",
            "WITH q(i,v) AS (SELECT id,title FROM t WHERE id>0 ORDER BY id DESC LIMIT 8) "
            "SELECT i,last_value(v) OVER (),first_value(v) OVER (ORDER BY i),"
            "nth_value(i,2) OVER (ORDER BY v) FROM q ORDER BY i",
            "SELECT id,first_value(id) OVER (ORDER BY score),last_value(id) OVER (ORDER BY title),"
            "nth_value(id,3) OVER (ORDER BY score) FROM t ORDER BY 2,3,id")

    def test_window_inspection(self):
        # A captured empty value still has a type. A missing row is SQL NULL.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,v,r REAL);", rows=[
            (1, "", 1), (2, None, None), (3, b"", 3.5), (4, "雪🌿\0z", 4),
            (5, b"\0\xff", 5), (6, -(2**63), 0), (7, 7.5, -1)])
        self.compare(
            "SELECT typeof(first_value(v) OVER w),length(first_value(v) OVER w),"
            "typeof(last_value(v) OVER w),typeof(last_value(r) OVER w) FROM t WINDOW w AS (ORDER BY id)",
            "SELECT id, length(last_value(v) OVER w) AS n,typeof(lead(v) OVER w) AS k "
            "FROM t WHERE id<7 WINDOW w AS (ORDER BY id) ORDER BY n DESC,k,id LIMIT 4 OFFSET 1",
            "SELECT DISTINCT length(lag(v,1,'') OVER (ORDER BY id)) AS n FROM t ORDER BY n",
            "SELECT typeof(nth_value(v,2) OVER w),typeof(row_number() OVER w),"
            "typeof(sum(r) FILTER (WHERE id>2) OVER w) FROM t WINDOW w AS (ORDER BY id) ORDER BY 1,id",
            "SELECT id FROM t ORDER BY typeof(first_value(v) OVER (ORDER BY id ROWS CURRENT ROW)),id",
            "SELECT id,length(lag(v) OVER w),rank() OVER (ORDER BY r) FROM t "
            "WINDOW w AS (ORDER BY id) ORDER BY length(lag(v) OVER w),id",
            "WITH q AS (SELECT id,v FROM t) SELECT id,(typeof(lag(v) OVER (ORDER BY id))) FROM q ORDER BY id",
            "SELECT id,typeof(lag(count(*)) OVER (ORDER BY id)) FROM t GROUP BY id ORDER BY id",
            "SELECT typeof(max(v)),length(min(id)) FROM t",
            "SELECT round(avg(r) OVER w),time(first_value('12:34') OVER w) FROM t WINDOW w AS (ORDER BY id)",
            "SELECT lower(lag(v,1,'X') OVER w),upper(lead(v,1,'xy') OVER w) FROM t "
            "WHERE id<3 WINDOW w AS (ORDER BY id)",
            "WITH q(length,typeof) AS (VALUES(1,2)) SELECT length+row_number() OVER (ORDER BY typeof) FROM q",
        )
        self.assertIn("clock reads", self.cli("SELECT time(lag('now',0) OVER ()) FROM t", error=True))
        self.assertIn("length of a real", self.cli("SELECT length(last_value(v) OVER (ORDER BY id)) FROM t",
                                                    error=True))
        for expr in ("length(lag(v) OVER (),id)", "typeof(lag(v) OVER ()", "typeof(length(lag(v) OVER ()))"):
            self.cli(f"SELECT {expr} FROM t", error=True)

    def test_implicit_window_alias(self):
        self.compare(
            "SELECT first_value(rn) OVER (ORDER BY rn DESC),last_value(rn) OVER (ORDER BY rn DESC) "
            "FROM (SELECT row_number() OVER (ORDER BY id) rn FROM t)",
            "SELECT id,length(lag(title) OVER w) size,typeof(lead(album) OVER w) kind FROM t "
            "WINDOW w AS (ORDER BY id) ORDER BY size,kind,id",
            "SELECT id,lag(title) OVER (ORDER BY id) [order] FROM t ORDER BY [order],id",
            "SELECT id FROM t ORDER BY row_number() OVER (ORDER BY id) DESC LIMIT 5",
        )
        self.cli("SELECT id FROM t ORDER BY lag(title) OVER (ORDER BY id) bad", error=True)

    def test_window_null_tests(self):
        for op in ("IS NULL", "ISNULL", "NOT NULL", "IS NOT NULL", "NOTNULL"):
            self.compare(
                f"SELECT id,lag(score) OVER w {op} missing,(lead(score) OVER w {op}) "
                "FROM t WINDOW w AS (ORDER BY id) ORDER BY missing,id",
                f"SELECT DISTINCT nth_value(title,2) OVER (ORDER BY id) {op} FROM t ORDER BY 1",
                f"SELECT id FROM t ORDER BY (lag(album) OVER (ORDER BY id)) {op} DESC,id",
            )
        for expr in ("length(lag(title) OVER ()) ISNULL", "row_number() OVER (ORDER BY id)+1 NOTNULL"):
            self.cli(f"SELECT {expr} FROM t", error=True)

    def test_window_literals(self):
        # Turso's lag-lead-value-type-fidelity adds a BLOB default. Preserve a real NULL too.
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,v,r REAL)", rows=[
            (1, None, None), (2, b"\xca\xfe", 1), (3, 3.5, 4.5), (4, "hi", 4),
            (5, "", -1.5), (6, "a'\0b", 7), (7, b"", 0), (8, 7, 7)])
        self.compare(
            "SELECT quote(lag(v) OVER w),quote(lead(v,1,x'00') OVER w) FROM t WINDOW w AS (ORDER BY i)",
            "SELECT quote(first_value(v) OVER w),hex(last_value(v) OVER w) FROM t WINDOW w AS (ORDER BY i DESC)",
            "SELECT DISTINCT quote(nth_value(v,2) OVER w) AS q FROM t WINDOW w AS (ORDER BY i ROWS 1 PRECEDING) "
            "ORDER BY q",
            "SELECT i,hex(lag(r) OVER w) AS h,quote(lag(r) OVER w) AS q FROM t WINDOW w AS (ORDER BY i) "
            "ORDER BY quote(lag(r) OVER w),h,i",
            "SELECT i FROM t ORDER BY hex(lag(v,1,'a') OVER (ORDER BY i)),i",
        )

    def test_window_inspection_budget(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY);", rows=[(i,) for i in range(4096)])
        # Both copies count. 4,092 input bytes and the four bytes of 'text' per row fill 16 MiB.
        sql = "SELECT DISTINCT typeof(first_value(?) OVER (ORDER BY id)) FROM t"
        self.assertEqual(self.cli(sql, "text:" + "z"*4092), '["text"]\n')
        self.assertIn("payload limit", self.cli(sql, "text:" + "z"*4093, error=True))

    def test_frame_expressions(self):
        # Turso first-value-expression-argument and nth-value-expression-argument.
        self.create("""CREATE TABLE f(id INTEGER PRIMARY KEY,v INTEGER,n INTEGER,r REAL);
                       INSERT INTO f VALUES (1,10,1,10),(2,20,2,1.5),(3,30,3,NULL),
                        (4,5,2,4),(5,15,1,-2),(6,15,6,8),(7,NULL,2,6);""")
        self.compare(
            "SELECT id,first_value(v*10) OVER w,nth_value(v*10,2) OVER w FROM f "
            "WINDOW w AS (ORDER BY v,id) ORDER BY id",
            # The offset is a field on the current row. Both terms of
            # the requested value must come from the selected frame row.
            "SELECT id,nth_value(v+n,n) OVER w,first_value(r-id) OVER w,last_value(id+r) OVER w "
            "FROM f WINDOW w AS (ORDER BY id ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING) ORDER BY id",
            "SELECT first_value(10-v) OVER w,last_value((r/2)) OVER w,nth_value(v/0,1) OVER w "
            "FROM f WINDOW w AS (ORDER BY id ROWS BETWEEN 2 FOLLOWING AND 3 FOLLOWING) ORDER BY id",
            "SELECT first_value(9223372036854775807+id) OVER w,nth_value(0.25,2) OVER w,"
            "last_value(NULL) OVER w FROM f WINDOW w AS (ORDER BY id) ORDER BY id",
            "SELECT id FROM f ORDER BY nth_value(v*r,n) OVER (ORDER BY id),id",
            "SELECT id,first_value(rowid+v) OVER (ORDER BY id),last_value(v*id) OVER (ORDER BY id) "
            "FROM f ORDER BY id LIMIT 3 OFFSET 2",
            "WITH q(i,x,y) AS (SELECT id,v,r FROM f) SELECT i,last_value(x-y) OVER (ORDER BY i) "
            "FROM q ORDER BY i",
            "SELECT v,first_value(count(*)+2) OVER w,last_value(sum(n)*10) OVER w "
            "FROM f GROUP BY v WINDOW w AS (ORDER BY v) ORDER BY v",
            "SELECT id,first_value('abc') OVER w,nth_value(x'00ff',n) OVER w FROM f "
            "WINDOW w AS (ORDER BY id) ORDER BY id",
        )

    def test_frame_positions(self):
        # Adapted from Turso's nth-value-varying-n-replaces-earlier-match.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k,v,n);
            INSERT INTO t VALUES(1,1,'one',1),(2,1,'two',2),(3,2,NULL,3),
                (4,2,4.0,4),(5,3,'five',99),(6,3,9,' 2e0 ');""")
        for n in ("n", "id", "1", "2.0", "'+02'", "' 2e0 '", "9223372036854775807",
                  "9223372036854774784.0"):
            self.compare(f"SELECT id,nth_value(v,{n}) OVER (ORDER BY k) FROM t ORDER BY id",
                         f"SELECT id,nth_value(v,{n}) OVER (ORDER BY k,id ROWS UNBOUNDED PRECEDING) FROM t")
        self.compare("SELECT nth_value(v,0) OVER () FROM t WHERE id>9",
                     "SELECT nth_value(v,NULL) OVER () FROM t LIMIT 0")
        for n in ("0", "-1", "NULL", "1.5", "x'32'", "'2abc'", "' 2 '", "9223372036854775808.0", "v"):
            with self.subTest(n=n):
                self.assertIn("positive integer", self.cli(
                    f"SELECT nth_value(v,{n}) OVER (ORDER BY id) FROM t", error=True))

    def test_frame_position_limit(self):
        # Turso nth-value-limit-stops-before-late-invalid-n. OFFSET
        # still visits skipped rows. An outer sort must evaluate every row.
        self.create("""CREATE TABLE t(i INTEGER PRIMARY KEY,v,n);
            INSERT INTO t VALUES(1,'a',1),(2,'b',2),(3,'c',0);""")
        call = "nth_value(v,n) OVER (ORDER BY i)"
        self.compare(f"SELECT i,{call} FROM t ORDER BY i LIMIT 2",
                     f"SELECT i,{call} FROM t LIMIT 1 OFFSET 1",
                     "SELECT nth_value(v,n) OVER (ORDER BY i ROWS BETWEEN UNBOUNDED PRECEDING "
                     "AND UNBOUNDED FOLLOWING) FROM t LIMIT 2",
                     "SELECT last_value(v) OVER (ORDER BY i ROWS BETWEEN UNBOUNDED PRECEDING "
                     "AND UNBOUNDED FOLLOWING) FROM t ORDER BY i LIMIT 1",
                     "SELECT last_value(v) OVER (ORDER BY n) FROM t ORDER BY n LIMIT 2")
        for suffix in ("ORDER BY i DESC LIMIT 1", "ORDER BY v LIMIT 2", "ORDER BY i LIMIT 1 OFFSET 2"):
            self.assertIn("positive integer", self.cli(f"SELECT i,{call} FROM t {suffix}", error=True))
        self.assertIn("positive integer", self.cli(
            "SELECT nth_value(v,n) OVER (ORDER BY i DESC) FROM t ORDER BY i DESC LIMIT 1 OFFSET 1", error=True))

    def test_frame_limits_and_errors(self):
        for call in ("first_value()", "last_value(*)", "first_value(score,1)", "last_value(bad.id)",
                     "nth_value(title)", "nth_value(title,missing)", "nth_value(title,other.id)",
                     "nth_value(title,1,2)", "nth_value(DISTINCT title,1)", "last_value(NULL,1)",
                     "first_value(title+1)", "last_value(id*2+1)", "nth_value(id,1+1)",
                     "first_value(id+bad.id)", "nth_value(1+title,1)"):
            with self.subTest(call=call):
                self.cli(f"SELECT {call} OVER (ORDER BY id) FROM t", error=True)
        self.cli("SELECT nth_value(id,rowid) OVER () FROM (SELECT id FROM t)", error=True)
        self.create("""CREATE TABLE t(i INTEGER PRIMARY KEY, b BLOB,n);
            INSERT INTO t VALUES(1,zeroblob(1048576),1);
            WITH RECURSIVE c(i) AS (VALUES(2) UNION ALL SELECT i+1 FROM c WHERE i<16)
            INSERT INTO t SELECT i,NULL,1 FROM c;""")
        for expr in ("first_value(b) OVER (ORDER BY i)", "nth_value(b,n) OVER ()",
                     "last_value(b) OVER (ORDER BY i DESC ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)"):
            self.assertIn("payload limit", self.cli(f"SELECT {expr} FROM t", error=True))

    def test_neighbors(self):
        self.compare(
            "SELECT id,lag(title) OVER w,lead(title) OVER w FROM t WINDOW w AS "
            "(PARTITION BY album ORDER BY id) ORDER BY id",
            "SELECT id,lag(score,1,-1) OVER w,lead(score,1,'end') OVER w FROM t "
            "WINDOW w AS (ORDER BY id ROWS UNBOUNDED PRECEDING) ORDER BY id LIMIT 6 OFFSET 2",
            "SELECT title,lag(x._rowid_) OVER (ORDER BY x.score DESC NULLS FIRST,x.id),"
            "lead(x.oid) OVER (ORDER BY x.id DESC) FROM t x WHERE x.id>0 ORDER BY title",
            "SELECT id,lead(score,2,score) OVER w FROM t WHERE id>26 WINDOW w AS (ORDER BY id)",
            "SELECT id FROM t ORDER BY lead(score) OVER (PARTITION BY album ORDER BY id) DESC,id",
            "WITH q(i,v) AS (SELECT id,title FROM t ORDER BY id DESC LIMIT 8) "
            "SELECT i,lag(v) OVER (),lead(v,2,v) OVER () FROM q WHERE i>10 ORDER BY i",
            "SELECT DISTINCT lead(score,1,score) OVER (PARTITION BY album ORDER BY id) FROM t ORDER BY 1",
        )

    def test_neighbor_expressions(self):
        # The three lag_lead.sqltest regressions exercise different rows
        # for the value, the offset and the missing-row fallback.
        self.create("""CREATE TABLE v(x INTEGER PRIMARY KEY,b INTEGER,r REAL,k INTEGER);
            INSERT INTO v VALUES(1,10,2,1),(2,20,3,1),(3,NULL,NULL,1),(4,40,7.5,2),(5,50,8,2);
            CREATE TABLE extremes(i INTEGER PRIMARY KEY,v INTEGER);
            INSERT INTO extremes VALUES(1,-9223372036854775808),(2,9223372036854775807),(3,0);""")
        self.compare(
            "SELECT x,lag(x,1,x*10) OVER (ORDER BY x) FROM v",
            "SELECT x,lead(x,x-1) OVER (ORDER BY x) FROM v",
            "SELECT x,lag(b,2,-99) OVER (ORDER BY x),lead(b*2) OVER (ORDER BY x DESC) FROM v",
            "SELECT x,lead(b*2,x-1,x*100) OVER w,lag(r/2,1,x+b) OVER w FROM v "
            "WINDOW w AS (PARTITION BY k ORDER BY x) ORDER BY x",
            "SELECT x,lag((r+x),x%2,b-r) OVER w,lead(10-b,3-x,2*r) OVER w FROM v "
            "WINDOW w AS (ORDER BY x) ORDER BY x",
            "SELECT x,lead(v.b-v.x,x/2,100-x) OVER (ORDER BY x) FROM v ORDER BY x",
            "SELECT x,lag(b*2,1,x/0) OVER w,lead(3*r,1,x+1) OVER w FROM v "
            "WINDOW w AS (ORDER BY x) ORDER BY x",
            "SELECT x,lag(b,1-x,90+x) OVER w,lead(b,1-x,90-x) OVER w FROM v "
            "WINDOW w AS (ORDER BY x DESC) ORDER BY x",
            "SELECT x,lag(b,b/10,b+x) OVER (ORDER BY x) AS prev FROM v ORDER BY prev,x",
            "SELECT x,lag(x*3,rowid%2,rowid+1) OVER (ORDER BY x) - x AS d FROM v ORDER BY d,x",
            "SELECT x FROM v ORDER BY lead(r*2,1,b+1) OVER (ORDER BY x) DESC,x",
            "SELECT k,lag(count(*)*2,k-1,k+100) OVER (ORDER BY k) FROM v GROUP BY k ORDER BY k",
            "WITH q AS (SELECT x,r,b FROM v ORDER BY x DESC LIMIT 4) SELECT x,lead(r/2,1,b+7) OVER w "
            "FROM q WINDOW w AS (ORDER BY x) ORDER BY x",
            "SELECT i,lag(v-1,0,i) OVER w,lead(v+1,0,i) OVER w,lead(i,v+1,v-1) OVER w "
            "FROM extremes WINDOW w AS (ORDER BY i) ORDER BY i",
            "SELECT x,lead(1,2-1,0) OVER w,lag(NULL,1,x+1) OVER w,lead('x',2,x'ff') OVER w "
            "FROM v WINDOW w AS (ORDER BY x) ORDER BY x",
        )

    def test_neighbor_calculations_rejected(self):
        for call in ["lag(id+bad)", "lead(title*2)", "lead(id,1,alt*2)", "lag(id,bad.x+1)",
                     "lag(id,1,x'00'+id)", "lead(id*2+1)", "lag(1+)", "lead(id,3.0/2)",
                     "lag(id,1,id+missing)", "lead(id,1,lead(id) OVER (ORDER BY id)+1)"]:
            with self.subTest(call=call):
                self.cli(f"SELECT {call} OVER (ORDER BY id) FROM t LIMIT 0", error=True)
        for sql in ("SELECT id AS n,lag(id,n-1) OVER (ORDER BY id) FROM t",
                    "SELECT album,lead(count(*),1,score+1) OVER (ORDER BY album) FROM t GROUP BY album",
                    "SELECT lag(id,score-1) OVER (ORDER BY id) FROM t"):
            self.cli(sql, error=True)

    def test_neighbor_offsets(self):
        # Turso window/lag_lead.sqltest checks the one-row lookahead in SQLite LAG.
        self.create("""CREATE TABLE t(i INTEGER PRIMARY KEY,v REAL,n);
            INSERT INTO t VALUES(1,10,-1),(2,NULL,2),(3,30,-2),(4,40,NULL),(5,50,0);""")
        for offset in ["1", "-1", "-2", "-3", "0", "2", "100", "1.0", "NULL", "n", "i",
                       "-9223372036854775808", "9223372036854775807"]:
            self.compare(f"SELECT i,lag(v,{offset},i) OVER w,lead(v,{offset},-1) OVER w "
                         "FROM t WINDOW w AS (ORDER BY i) ORDER BY i")
        self.compare("SELECT lag(v,1,99) OVER (ORDER BY i),lead(v,1,'end') OVER (ORDER BY i) FROM t",
                     "SELECT lag(i,0,7) OVER (ORDER BY i),lead(i,0,7) OVER (ORDER BY i) FROM t",
                     "SELECT lag(v) OVER (),lead(v) OVER () FROM t")

    def test_neighbor_limits(self):
        self.create("""CREATE TABLE t(k INTEGER PRIMARY KEY,b BLOB);
            INSERT INTO t VALUES(1,zeroblob(1048576));
            WITH RECURSIVE c(i) AS (VALUES(2) UNION ALL SELECT i+1 FROM c WHERE i<16)
            INSERT INTO t SELECT i,NULL FROM c;""")
        self.assertIn("payload limit", self.cli(
            "SELECT lag(k,99,b) OVER (ORDER BY k)," + ",".join(
                ["lead(b,0) OVER (ORDER BY k)"] * 15) + " FROM t LIMIT 1", error=True))
        self.assertIn("payload limit", self.cli("SELECT " + ",".join(
            ["lag(b,0) OVER (ORDER BY k)"] * 16) + " FROM t LIMIT 1", error=True))

    def test_neighbor_errors(self):
        for call in ("lag()", "lead(*)", "lag(title,1,0,1)", "lead(id,missing)", "lag(bad.id)",
                     "lag(title,1,missing)", "lead(id,1,other.title)", "lag(id,'2')", "lead(id,1.25)",
                     "lead(id,title)", "lag(DISTINCT id)", "lag(lead(title) OVER (ORDER BY id))"):
            with self.subTest(call=call):
                self.cli(f"SELECT {call} OVER (ORDER BY id) FROM t", error=True)
        self.cli("SELECT title AS x,lag(x) OVER (ORDER BY id) FROM t", error=True)
        self.cli("SELECT lag(rowid) OVER (ORDER BY id) FROM (SELECT id FROM t)", error=True)
        self.create("CREATE TABLE t(lag,lead); INSERT INTO t VALUES (1,2);")
        self.compare("SELECT lag,lead FROM t")

    def test_distribution(self):
        self.compare(
            "SELECT id,rank() OVER w,percent_rank() OVER w,cume_dist() OVER w FROM t "
            "WINDOW w AS (PARTITION BY album ORDER BY score DESC NULLS FIRST) ORDER BY id",
            "SELECT id,percent_rank() OVER w,cume_dist() OVER w FROM t "
            "WINDOW w AS (ORDER BY album ROWS UNBOUNDED PRECEDING) ORDER BY 3 DESC,id",
            "SELECT DISTINCT percent_rank() OVER w,cume_dist() OVER w FROM t "
            "WINDOW w AS (ORDER BY score NULLS LAST) ORDER BY 1",
            "SELECT title FROM t ORDER BY percent_rank() OVER (PARTITION BY album ORDER BY score) DESC,id",
            "WITH q(k) AS (VALUES (1),(2),(3)) SELECT k,percent_rank() OVER (),cume_dist() OVER () FROM q",
            "SELECT id,percent_rank() OVER w,cume_dist() OVER w FROM t WHERE id>100 WINDOW w AS (ORDER BY id)",
        )

    def test_bucket_sizes(self):
        for n in (1, 2, 3, 4, 5, 7, 11, 12, 13, 2**63 - 1):
            self.compare(
                f"SELECT id,ntile({n}) OVER (ORDER BY score DESC,id) AS bucket FROM t ORDER BY id",
                f"SELECT id,ntile({n}) OVER w,row_number() OVER w FROM t "
                "WINDOW w AS (PARTITION BY album ORDER BY id) ORDER BY 2,id",
                f"SELECT title FROM t ORDER BY ntile({n}) OVER (ORDER BY id) DESC,id LIMIT 5 OFFSET 1",
            )
        self.compare(
            "WITH q(i,v) AS (SELECT id,score FROM t ORDER BY id LIMIT 7) "
            "SELECT i,ntile(3) OVER w,cume_dist() OVER w FROM q WHERE i>0 WINDOW w AS (ORDER BY v,i) ORDER BY i",
            "WITH q(k) AS (VALUES (3),(1),(2)) SELECT k,ntile(2) OVER () FROM q ORDER BY k",
        )

    def test_distribution_errors(self):
        for call in ("ntile()", "ntile(-1)", "ntile(0)", "ntile(1.5)", "ntile(9223372036854775808)",
                     "ntile(id)", "ntile(NULL)", "ntile(1,2)", "percent_rank(id)", "cume_dist(score)"):
            with self.subTest(call=call):
                self.cli(f"SELECT {call} OVER (ORDER BY id) FROM t", error=True)
        for call in ("ntile(3)", "percent_rank()", "cume_dist()"):
            self.cli(f"SELECT {call} OVER () FROM t", error=True)
        self.create("CREATE TABLE t(ntile,percent_rank,cume_dist); INSERT INTO t VALUES (1,2,3);")
        self.compare("SELECT ntile,percent_rank,cume_dist FROM t")

    def test_frame_boundaries(self):
        self.create("""CREATE TABLE t(i INTEGER PRIMARY KEY,p TEXT,k,v INTEGER);
            INSERT INTO t VALUES (1,'x',1,1),(2,'x',1.0,2),(3,'x',2,4),
                                 (4,'y',NULL,8),(5,'y',NULL,16),(6,'z',3,NULL);""")
        self.compare(
            "SELECT i,count(*) OVER r,count(*) OVER g,count(*) OVER w,sum(v) OVER r, "
            "sum(v) OVER g,sum(v) OVER w FROM t WINDOW "
            "r AS (PARTITION BY p ORDER BY k ROWS UNBOUNDED PRECEDING),"
            "g AS (PARTITION BY p ORDER BY k GROUPS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),"
            "w AS (PARTITION BY p ORDER BY k RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) "
            "ORDER BY i",
            "SELECT i,sum(v) OVER (ROWS UNBOUNDED PRECEDING),sum(v) OVER (RANGE UNBOUNDED PRECEDING) "
            "FROM t ORDER BY i",
            "SELECT i,rank() OVER w,dense_rank() OVER w,count(*) OVER w FROM t WINDOW "
            "w AS (ORDER BY k ROWS UNBOUNDED PRECEDING) ORDER BY i",
            "SELECT i FROM t ORDER BY sum(v) OVER (PARTITION BY p ORDER BY k "
            "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) DESC,i LIMIT 3 OFFSET 1",
            "SELECT i,max(v) OVER (ORDER BY i ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) "
            "FROM t LIMIT 1",
        )

    def test_frame_inputs(self):
        for unit in ("ROWS", "RANGE", "GROUPS"):
            short = f"{unit} UNBOUNDED PRECEDING"
            current = f"{unit} BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW"
            full = f"{unit} BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"
            self.compare(
                f"SELECT id,min(title) OVER (ORDER BY id DESC {short}),"
                f"avg(score) OVER (ORDER BY id DESC {current}),"
                f"max(score) OVER (ORDER BY id DESC {full}) FROM t ORDER BY 2,id LIMIT 4 OFFSET 3",
                f"WITH q(i,k,v) AS (SELECT id,album,score FROM t ORDER BY id LIMIT 8) "
                f"SELECT i,sum(v) OVER w,total(v) OVER w FROM q WHERE i>0 "
                f"WINDOW w AS (PARTITION BY k ORDER BY i {current}) ORDER BY i",
                f"SELECT DISTINCT count(*) OVER (PARTITION BY album ORDER BY score {full}) "
                "AS n FROM t ORDER BY n",
            )

    def test_scalar_window(self):
        # Turso window/default.sqltest:233. A scalar aggregate produces a
        # group even on empty input. HAVING may discard it before OVER.
        for table in ("t", "(SELECT id,score FROM t ORDER BY id LIMIT 5) q"):
            for where in ("", " WHERE id=10", " WHERE id>100"):
                source = table + where
                self.compare(
                    f"SELECT max(score),count(*) OVER () FROM {source}",
                    f"SELECT count(*) OVER (),count(*),row_number() OVER (),min(id) FROM {source}",
                    f"SELECT count(*) AS n,rank() OVER () AS r FROM {source} HAVING n=0 ORDER BY r",
                    f"SELECT row_number() OVER () AS rn,avg(score) FROM {source} HAVING count(*)>0 ORDER BY rn",
                    f"SELECT count(*) OVER w,sum(id),first_value(avg(score)) OVER w FROM {source} "
                    "WINDOW w AS (ORDER BY count(*)) ORDER BY 1 LIMIT 1",
                    f"SELECT count(*) OVER (),max(score) FROM {source} LIMIT 1 OFFSET 1",
                    f"SELECT DISTINCT sum(sum(id)) OVER (),count(count(*)) OVER () FROM {source}",
                    f"SELECT lag(count(*),0,-1) OVER (),lead(sum(id),1,-7) OVER () FROM {source}",
                    f"SELECT max(sum(id)) OVER (ORDER BY max(score)),nth_value(count(*),1) OVER () FROM {source}",
                    f"SELECT count(*) OVER (PARTITION BY max(score)),rank() OVER (ORDER BY count(*)) FROM {source}",
                    f"SELECT count(*) OVER w FROM {source} WINDOW w AS (ORDER BY max(score))",
                    f"SELECT count(*) OVER (ROWS BETWEEN 1 FOLLOWING AND 2 FOLLOWING),count(*) FROM {source}",
                    f"SELECT sum(id) FROM {source} ORDER BY row_number() OVER ()",
                )
        self.compare(
            "SELECT rank() OVER (ORDER BY count(*)) FROM t",
            "SELECT count(*) OVER w FROM t WINDOW w AS (ORDER BY max(id)), W AS ()",
            "SELECT count(*) OVER () FROM t WINDOW w AS (ORDER BY max(id))",
            "SELECT count(*) OVER w FROM t WINDOW w AS (), W AS (ORDER BY sum(id))",
            "WITH q AS (SELECT id FROM t WHERE id>100) SELECT sum(id),count(*) OVER () FROM q",
            "SELECT count(*),count(*) OVER () FROM t WHERE id>100 GROUP BY 'all'",
            "SELECT count(*) OVER () AS w, sum(id) FROM t HAVING sum(id)>1 ORDER BY w",
            "SELECT count(*) OVER () AS w, sum(id) FROM t HAVING sum(id)>1 ORDER BY count(*) OVER ()")

    def test_scalar_window_scope(self):
        for query in (
            "SELECT score,count(*),row_number() OVER () FROM t",
            "SELECT max(id),sum(score) OVER () FROM t",
            "SELECT rank() OVER (ORDER BY score),sum(id) FROM t",
            "SELECT max(id),rank() OVER (PARTITION BY score ORDER BY count(*)) FROM t",
            "SELECT max(id),count(*) FILTER (WHERE score>0) OVER () FROM t",
            "SELECT max(id),row_number() OVER () AS rn FROM t HAVING rn=1",
            "SELECT max(id),row_number() OVER (ORDER BY missing) FROM t LIMIT 0",
            "SELECT lag(sum(id)) OVER () FROM t HAVING count(*)>0",
            "SELECT count(*) OVER w FROM t HAVING count(*)>0 WINDOW w AS (ORDER BY max(id))",
            "SELECT count(*) OVER () FROM t ORDER BY rank() OVER (ORDER BY count(*))",
            "SELECT sum(id),count(*) OVER () FROM t ORDER BY score",
            "SELECT max(sum(id)) OVER (ORDER BY title) FROM t",
        ):
            with self.subTest(query=query):
                self.cli(query, error=True)

    def test_grouped_counts(self):
        # Turso lag-on-grouped-aggregate, then compare both spellings on the same groups.
        self.create("""CREATE TABLE g(x INTEGER);
            INSERT INTO g VALUES (1),(1),(2),(2),(3),(4),(4),(4);""")
        self.compare(
            "SELECT x,count(*),lag(count(*)) OVER (ORDER BY x) FROM g GROUP BY x",
            "SELECT x,count(*) AS n,lag(count(*),1,-1) OVER w AS prev,lead(count(*)) OVER w "
            "FROM g WHERE x>0 GROUP BY x HAVING n>1 WINDOW w AS (ORDER BY x) ORDER BY x DESC LIMIT 2",
            "SELECT lag(count(*)) OVER (ORDER BY x) FROM g GROUP BY x ORDER BY x LIMIT 1 OFFSET 3",
            "SELECT x,count(*),rank() OVER (ORDER BY count(*) DESC) AS place FROM g GROUP BY x "
            "ORDER BY place,x",
            "SELECT x,count(*) OVER (),count(*) FROM g GROUP BY 1 ORDER BY x",
            "SELECT x,lag(count(*)) OVER (ORDER BY x) FROM g GROUP BY x HAVING count(*)>9",
            "SELECT row_number() OVER (ORDER BY x) FROM g GROUP BY x ORDER BY x",
            "SELECT x,lag(x) OVER (ORDER BY x),count(*) FROM g GROUP BY x ORDER BY 2 DESC,x",
            "SELECT count(*) OVER () FROM (SELECT x FROM g) GROUP BY x",
            "SELECT x FROM g GROUP BY x ORDER BY count(*) OVER (),x")
        for having in ("", " HAVING count(*)>1", " HAVING count(*)>10"):
            inner = "SELECT x,count(*) AS n FROM g GROUP BY x" + having
            direct = "SELECT x,count(*),lag(count(*)) OVER (ORDER BY x) FROM g GROUP BY x" + having
            staged = f"WITH q AS ({inner}) SELECT x,n,lag(n) OVER (ORDER BY x) FROM q"
            self.compare(direct, staged)
            self.assertEqual(self.cli(direct), self.cli(staged))

    def test_indexed_group_windows(self):
        # Turso's lag-on-grouped-aggregate with an index. The innermost
        # window can reverse numeric ties independently of the final ORDER BY.
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("CREATE INDEX albums ON t(album)")
        for hint in ("", "INDEXED BY albums"):
            for where in ("", "WHERE album>=0", "WHERE album BETWEEN 1 AND 1", "WHERE album=1",
                          "WHERE album IN (1,'A','B',1,NULL)", "WHERE album IS NULL"):
                source = f" FROM t {hint} {where} GROUP BY album "
                self.compare(
                    "SELECT album,count(*),lag(count(*)) OVER (ORDER BY album)" + source,
                    "SELECT album,count(album),lead(album) OVER (ORDER BY album DESC)" + source + "ORDER BY album",
                    "SELECT album,lag(album) OVER (ORDER BY album)" + source + "ORDER BY album DESC",
                    "SELECT album,count(*) OVER (),sum(count(*)) OVER (ORDER BY album)" + source +
                    "HAVING count(*)>=1 ORDER BY album DESC LIMIT 2 OFFSET 1",
                    "SELECT album,rank() OVER (ORDER BY count(*) DESC) AS place" + source + "ORDER BY place,album",
                    "SELECT count(*),lag(count(*)) OVER (ORDER BY album DESC)" + source + "LIMIT 2",
                    "SELECT album,count(*) OVER ()" + source + "HAVING count(*)>500",
                    "SELECT album,count(*),lag(album) OVER (ORDER BY album DESC NULLS FIRST)" + source,
                    "SELECT album,lag(album) OVER (ORDER BY album),lead(album) OVER (ORDER BY album DESC)" + source +
                    "ORDER BY album")
        for shape in ("lag(sum(score)) OVER (ORDER BY album)", "lag(count(*)) OVER (ORDER BY sum(score))",
                      "count(*) FILTER (WHERE score>0),lag(album) OVER (ORDER BY album)"):
            self.cli("SELECT album," + shape + " FROM t INDEXED BY albums GROUP BY album", error=True)

    def test_indexed_window_limits(self):
        self.create("""CREATE TABLE t(k INTEGER);
            WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<65537)
            INSERT INTO t SELECT n FROM seq UNION ALL SELECT n FROM seq WHERE n<=5;
            CREATE INDEX ix ON t(k);""")
        query = ("SELECT k,count(*) OVER (),lag(count(*)) OVER (ORDER BY k),"
                 "sum(count(*)) OVER (ORDER BY k) FROM t {} WHERE k>=1 GROUP BY k ")
        # LIMIT must not hide the full partition, or bypass the group limit.
        for hint in ("", "INDEXED BY ix"):
            base = query.format(hint)
            self.compare(base + "HAVING count(*)>1 LIMIT 1 OFFSET 3",
                         base + "HAVING count(*)>1 ORDER BY k DESC LIMIT 2 OFFSET 1")
            self.assertIn("sort row or field limit", self.cli(base + "LIMIT 1", error=True))
        self.assertIn("sort row or field limit",
                      self.cli(query.format("NOT INDEXED") + "HAVING count(*)>1 LIMIT 1", error=True))

    def test_grouped_aggregates(self):
        # Turso first-last-value-over-group-by-aggregates uses hidden sums and a second sort.
        self.create("""CREATE TABLE ga(k,x);
            INSERT INTO ga VALUES('a',1),('a',2),('b',30),('c',5);""")
        self.compare(
            "SELECT k,first_value(sum(x)) OVER (ORDER BY k),last_value(sum(x)) OVER (ORDER BY k),"
            "last_value(count(*)) OVER (ORDER BY sum(x) DESC) FROM ga GROUP BY k",
            "SELECT k,sum(x),sum(sum(x)) OVER (ORDER BY k ROWS UNBOUNDED PRECEDING) FROM ga GROUP BY k",
            "SELECT k,x,max(x) OVER (PARTITION BY k) FROM ga GROUP BY k,x ORDER BY k,x",
            "SELECT k,count(*),max(x) OVER (PARTITION BY k) FROM ga GROUP BY k,x ORDER BY k,x",
            "SELECT k,avg(x),lag(avg(x)) OVER (ORDER BY k),nth_value(total(x),2) OVER (ORDER BY k) "
            "FROM ga GROUP BY k ORDER BY k",
            "SELECT k,lag(count(DISTINCT x)) OVER (ORDER BY k) FROM ga GROUP BY k ORDER BY count(*) DESC,k",
            "SELECT DISTINCT count(*) OVER (PARTITION BY k) FROM ga GROUP BY k,x ORDER BY 1",
            "SELECT k AS label,rank() OVER (ORDER BY sum(x) DESC) AS r FROM ga GROUP BY label ORDER BY r,label")

    def test_summary_filters(self):
        self.create("""CREATE TABLE t(k INTEGER, v INTEGER, id INTEGER PRIMARY KEY);
                       CREATE INDEX ix ON t(k);
                       INSERT INTO t VALUES (1,5,-2),(1,-1,3),(1,6,4),(2,NULL,5),(3,9,7),(3,8,9);""")
        self.compare(
            "SELECT k,count(*) FILTER (WHERE v>0),rank() OVER (ORDER BY k) FROM t GROUP BY k",
            "SELECT k,rank() OVER w,count(*) FILTER (WHERE id<0),lag(count(*)) OVER w,"
            "sum(count(*)) OVER w FROM t GROUP BY k WINDOW w AS (ORDER BY k) ORDER BY k",
            "SELECT count(*) OVER (),count(*) FILTER (WHERE v>5),first_value(count(*)) OVER () FROM t",
            "SELECT count(*) FILTER (WHERE id>0),count(*) OVER (),max(v) FILTER (WHERE v<3) "
            "FROM t WHERE id>10 HAVING count(*)=0",
            "SELECT count(*) FILTER (WHERE v>0) AS n,count(*) OVER () AS visible,k,avg(v) FILTER (WHERE v<5),"
            "rank() OVER (ORDER BY count(*) DESC,k) AS pos FROM t GROUP BY k HAVING n>0 ORDER BY pos,k",
            "SELECT k,count(*) FILTER (WHERE v>0) AS n,lag(count(*)) OVER (ORDER BY k) AS prior "
            "FROM t GROUP BY k HAVING count(*)>0 ORDER BY n,k",
            "SELECT k,min(v) FILTER (WHERE v<6),first_value(min(v)) OVER (ORDER BY k) FROM t GROUP BY k ORDER BY k",
            "SELECT count(*) FILTER (WHERE v>0),k,sum(count(*)) FILTER (WHERE k<3) OVER (ORDER BY k) "
            "FROM t GROUP BY k ORDER BY k",
            "SELECT count(*) FILTER (WHERE v<0),sum(count(*)) OVER () FROM (SELECT v FROM t LIMIT 0)",
            "WITH q AS (SELECT k,v FROM t ORDER BY id LIMIT 5) SELECT k,count(*) OVER (),"
            "count(*) FILTER (WHERE v>0) AS n FROM q GROUP BY k HAVING n>0 ORDER BY k",
        )
        for access in ("", "NOT INDEXED"):
            self.compare(
                f"SELECT count(*) OVER (),count(*) FILTER (WHERE rowid>0),sum(count(*)) OVER () FROM t {access} WHERE k=1",
                f"SELECT count(*) OVER (),count(*) FILTER (WHERE v>0),sum(sum(v)) OVER () FROM t {access} WHERE k=1")
        for cutoff in (0, 5, 20):
            direct = (f"SELECT k,count(*) FILTER (WHERE v>={cutoff}) AS n,lag(count(*)) OVER (ORDER BY k) AS prev,"
                      "sum(count(*)) OVER (ORDER BY k) AS total FROM t GROUP BY k HAVING n>0 ORDER BY k")
            staged = (f"WITH q AS (SELECT k,count(*) AS c,count(*) FILTER (WHERE v>={cutoff}) AS n "
                      "FROM t GROUP BY k HAVING n>0) SELECT k,n,lag(c) OVER (ORDER BY k) AS prev,"
                      "sum(c) OVER (ORDER BY k) AS total FROM q ORDER BY k")
            self.compare(direct, staged)
            self.assertEqual(self.cli(direct), self.cli(staged))

    def test_summary_formulas(self):
        self.create("""CREATE TABLE t(k TEXT,v INTEGER,id INTEGER PRIMARY KEY);
                       INSERT INTO t VALUES ('a',5,1),('a',6,2),('b',NULL,3),('c',-9,4);""")
        self.compare(
            "SELECT row_number() OVER (),count(*)*10,first_value(count(*)) OVER () FROM t",
            "SELECT count(*) OVER (),sum(v)+count(*),max(sum(v)) OVER () FROM t",
            "SELECT count(*) OVER (),mod(sum(v),count(*) FILTER (WHERE v>0)),sum(count(*)) OVER () FROM t",
            "SELECT k,count(*) OVER (),k || ':' || count(*) AS label,lag(count(*)) OVER (ORDER BY k) "
            "FROM t GROUP BY k HAVING label LIKE '_:1' ORDER BY k",
            "SELECT k,lag(sum(v)) OVER (ORDER BY k),CASE WHEN count(*)>1 THEN sum(v) ELSE 0 END AS part,"
            "sum(sum(v)) OVER () FROM t GROUP BY k ORDER BY part,k",
            "SELECT k,-sum(v),rank() OVER (ORDER BY sum(v) DESC,k) AS pos,sum(v)-count(*) AS gap "
            "FROM t GROUP BY k ORDER BY pos",
            "SELECT k,count(*) OVER (),typeof(sum(v)),sum(sum(v)) OVER () FROM t GROUP BY k ORDER BY -sum(v),k",
            "SELECT k,rank() OVER (ORDER BY count(*),k),1+count(*) AS n,sum(count(*)) OVER (ORDER BY k) "
            "FROM t GROUP BY k HAVING n>1 ORDER BY k",
            "SELECT DISTINCT count(*) OVER (),count(*)*10 FROM t GROUP BY k ORDER BY 2",
            "SELECT k,mod(count(*),2),count(*) OVER (),max(count(*)) OVER () FROM t GROUP BY k ORDER BY k",
            "SELECT k,count(*) FILTER (WHERE v>5) AS n FROM t GROUP BY k ORDER BY lag(count(*)) OVER (ORDER BY k),k",
        )
        for sql in (
            "SELECT k,count(*) OVER (),sum(v)+count(*) FROM t",
            "SELECT k,lag(count(*)) OVER (ORDER BY n),count(*)+1 AS n FROM t GROUP BY k",
            "SELECT k,rank() OVER (ORDER BY v),count(*) FILTER (WHERE v>0) FROM t GROUP BY k",
            "SELECT k,rank() OVER (ORDER BY k) AS r,count(*)*10 FROM t GROUP BY k HAVING r>0",
            "SELECT k,count(*) FILTER (WHERE v>0),count(*) FILTER (WHERE v<0) OVER () FROM t GROUP BY k",
        ):
            self.cli(sql, error=True)

    def test_grouped_limits(self):
        self.create("""CREATE TABLE t(k INTEGER PRIMARY KEY,b BLOB);
            INSERT INTO t VALUES(1,zeroblob(1048576));
            WITH RECURSIVE c(i) AS (VALUES(2) UNION ALL SELECT i+1 FROM c WHERE i<16)
            INSERT INTO t SELECT i,NULL FROM c;""")
        query = "SELECT first_value(max(b)) OVER (ORDER BY k) FROM t GROUP BY k"
        self.assertIn("payload limit", self.cli(query, error=True))
        self.compare(query + " HAVING count(b)=0")

    def test_grouped_text_sum(self):
        self.compare("SELECT lag(sum(title)) OVER (ORDER BY album) FROM t GROUP BY album")

    def test_grouped_refusals(self):
        for sql in (
            "SELECT title,count(*),lag(count(*)) OVER (ORDER BY album) FROM t GROUP BY album",
            "SELECT album,lag(title) OVER (ORDER BY album) FROM t GROUP BY album",
            "SELECT album,lag(count(*)) OVER (ORDER BY title) FROM t GROUP BY album",
            "SELECT album,count(*) AS n,rank() OVER (ORDER BY n) FROM t GROUP BY album",
            "SELECT album,lag(count(*),1,title) OVER (ORDER BY album) FROM t GROUP BY album",
            "SELECT album,lag(count(*)) OVER (ORDER BY album) AS p FROM t GROUP BY album HAVING p>0",
            "SELECT album,lag(count(*)) OVER (ORDER BY album) AS p FROM t GROUP BY p",
            "SELECT album,lag(count(*)) OVER (ORDER BY album) FROM t GROUP BY 2",
            "SELECT album,lag(count(*)) OVER (ORDER BY album) FROM t GROUP BY album ORDER BY 3",
            "SELECT lag(count(*)) OVER (ORDER BY id) FROM t",
            "SELECT lag(sum(other.id)) OVER (ORDER BY album) FROM t GROUP BY album",
            "SELECT rank() OVER (ORDER BY count(*)) FROM t GROUP BY alt",
        ):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_moving_rows(self):
        # Turso rows_frame.sqltest covers trailing counts, empty ranges,
        # inverse steps across NULLs and restarting per partition.
        for bounds in ("2 PRECEDING", "CURRENT ROW", "0 PRECEDING",
                       "BETWEEN 2 PRECEDING AND 1 PRECEDING",
                       "BETWEEN 1 PRECEDING AND 2 PRECEDING",
                       "BETWEEN 1 PRECEDING AND 1 FOLLOWING",
                       "BETWEEN 1 PRECEDING AND UNBOUNDED FOLLOWING",
                       "BETWEEN 0 FOLLOWING AND 1 FOLLOWING",
                       "BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING",
                       "BETWEEN 1 FOLLOWING AND 2 FOLLOWING",
                       "BETWEEN 2 FOLLOWING AND 1 FOLLOWING",
                       "BETWEEN 2 FOLLOWING AND UNBOUNDED FOLLOWING",
                       "BETWEEN UNBOUNDED PRECEDING AND 2 PRECEDING",
                       "BETWEEN UNBOUNDED PRECEDING AND 2 FOLLOWING",
                       "BETWEEN 9223372036854775807 PRECEDING AND 9223372036854775807 FOLLOWING",
                       "BETWEEN 9223372036854775807 FOLLOWING AND UNBOUNDED FOLLOWING"):
            for keys in ("ORDER BY id", "PARTITION BY album ORDER BY score DESC NULLS FIRST,id", ""):
                self.compare("SELECT id,count(*) OVER w,count(score) OVER w,first_value(title) OVER w,"
                             "last_value(score) OVER w,nth_value(id,2) OVER w,lag(id) OVER w,lead(id) OVER w "
                             f"FROM t WINDOW w AS ({keys} ROWS {bounds}) ORDER BY id")
        self.compare("WITH q(i,v) AS (SELECT id,score FROM t ORDER BY id LIMIT 7) "
                     "SELECT i,count(v) OVER (ORDER BY i ROWS 1 PRECEDING),"
                     "nth_value(i,2) OVER (ORDER BY i ROWS BETWEEN CURRENT ROW AND 1 FOLLOWING) FROM q",
                     "SELECT id FROM t ORDER BY count(score) OVER (ORDER BY id ROWS 3 PRECEDING),id",
                     "SELECT row_number() OVER (ORDER BY id ROWS CURRENT ROW) FROM t",
                     "SELECT id,rank() OVER w FROM t WINDOW w AS (ORDER BY id ROWS CURRENT ROW)",
                     "SELECT id,first_value(title) OVER (ORDER BY id ROWS 2 PRECEDING) AS f,"
                     "last_value(title) OVER (ORDER BY id ROWS BETWEEN 2 FOLLOWING AND 4 FOLLOWING) AS l "
                     "FROM t ORDER BY f,l,id LIMIT 5 OFFSET 2")

    def test_wide_moving_count(self):
        # A rescan per output would make over three billion visits.
        self.create("""CREATE TABLE t(i INTEGER PRIMARY KEY,v);
            WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<65536)
            INSERT INTO t SELECT i,CASE WHEN i%3 THEN i END FROM s;""")
        self.compare("SELECT i,count(v) OVER w AS n,count(*) OVER w,sum(v) OVER w,avg(v) OVER w,"
                     "min(v) OVER w,max(v) OVER w FROM t WINDOW w AS "
                     "(ORDER BY i ROWS BETWEEN 32768 PRECEDING AND 32768 FOLLOWING) "
                     "ORDER BY n DESC,i LIMIT 4")
        self.compare("SELECT i,count(*) FILTER (WHERE v IS NULL) OVER w AS n,"
                     "sum(i) FILTER (WHERE v IS NOT NULL) OVER w,avg(v) FILTER (WHERE i>=32768) OVER w "
                     "FROM t WINDOW w AS (ORDER BY i ROWS BETWEEN 32768 PRECEDING AND 32768 FOLLOWING) "
                     "ORDER BY n DESC,i LIMIT 4")

    def test_moving_extrema(self):
        # Turso rows-min-moving-frame, then ties across numeric storage classes.
        # SQLite chooses the last equal candidate when the start can move,
        # and the first one when the start is UNBOUNDED PRECEDING.
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,k,v)", rows=[
            (1, 0, 1), (2, 0, 1.0), (3, 0, 1), (4, 0, None), (5, 0, 1.0), (6, 0, 1.0),
            (7, 1, None), (8, 1, None), (9, 2, "A"), (10, 2, "A\0z"), (11, 2, "a"),
            (12, 2, -5), (13, 2, 8), (14, 2, -10), (15, 2, -10.0)])
        for bounds in ("CURRENT ROW", "1 PRECEDING", "10 PRECEDING", "BETWEEN 2 PRECEDING AND 1 PRECEDING",
                       "BETWEEN 1 PRECEDING AND 3 PRECEDING", "BETWEEN 1 PRECEDING AND 2 FOLLOWING",
                       "BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING", "BETWEEN 2 FOLLOWING AND 4 FOLLOWING",
                       "BETWEEN 3 FOLLOWING AND 2 FOLLOWING", "BETWEEN UNBOUNDED PRECEDING AND 2 PRECEDING",
                       "BETWEEN UNBOUNDED PRECEDING AND 1 FOLLOWING"):
            for keys in ("ORDER BY i", "PARTITION BY k ORDER BY i", "PARTITION BY k ORDER BY i DESC"):
                self.compare("SELECT i,min(v) OVER w AS lo,max(v) OVER w AS hi FROM t "
                             f"WINDOW w AS ({keys} ROWS {bounds}) ORDER BY lo,hi,i")
        self.compare("SELECT i FROM t ORDER BY max(v) OVER (ORDER BY i ROWS 2 PRECEDING),i",
                     "SELECT k,min(count(*)) OVER (ORDER BY k ROWS 1 PRECEDING) FROM t GROUP BY k ORDER BY k")

    def test_moving_extreme_payload(self):
        self.create("""CREATE TABLE t(i INTEGER PRIMARY KEY,b BLOB);
            INSERT INTO t VALUES(1,zeroblob(1048576));
            WITH RECURSIVE c(i) AS (VALUES(2) UNION ALL SELECT i+1 FROM c WHERE i<16)
            INSERT INTO t SELECT i,NULL FROM c;""")
        for function in ("min", "max"):
            self.assertIn("payload limit", self.cli(
                f"SELECT {function}(b) OVER (ORDER BY i ROWS 16 PRECEDING) FROM t LIMIT 1", error=True))

    def test_moving_numbers(self):
        # REAL promotion persists after the REAL leaves the frame. With two
        # FOLLOWING bounds SQLite even processes rows before the first frame.
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,k,v)", rows=[
            (1, 0, 1.5), (2, 0, 2), (3, 0, None), (4, 0, 4), (5, 0, 5),
            (6, 1, 7), (7, 1, None), (8, 1, -5), (9, 1, 1e16), (10, 1, 1),
            (11, 1, -1e16), (12, 2, None)])
        for bounds in ("CURRENT ROW", "1 PRECEDING", "BETWEEN 1 PRECEDING AND 1 PRECEDING",
                       "BETWEEN 2 PRECEDING AND 1 PRECEDING", "BETWEEN 1 PRECEDING AND 2 PRECEDING",
                       "BETWEEN 1 PRECEDING AND 1 FOLLOWING", "BETWEEN 1 FOLLOWING AND 1 FOLLOWING",
                       "BETWEEN 2 FOLLOWING AND 4 FOLLOWING", "BETWEEN 4 FOLLOWING AND 2 FOLLOWING",
                       "BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING",
                       "BETWEEN UNBOUNDED PRECEDING AND 1 FOLLOWING",
                       "BETWEEN 0 FOLLOWING AND 12 FOLLOWING"):
            for keys in ("ORDER BY i", "PARTITION BY k ORDER BY i", "PARTITION BY k ORDER BY i DESC"):
                self.compare("SELECT i,sum(v) OVER w AS s,avg(v) OVER w,total(v) OVER w,count(v) OVER w "
                             f"FROM t WINDOW w AS ({keys} ROWS {bounds}) ORDER BY i")
        # SQLite 3.45.1 can loop through every offset when both bounds
        # are FOLLOWING. The partition ends before either upper bound.
        exact = "SELECT i,sum(v) OVER (ORDER BY i ROWS BETWEEN 0 FOLLOWING AND 12 FOLLOWING) FROM t ORDER BY i"
        self.compare(exact)
        self.assertEqual(self.cli(exact), self.cli(exact.replace("12 FOLLOWING", "9223372036854775807 FOLLOWING")))
        self.compare("SELECT k,sum(count(*)) OVER w,avg(sum(i)) OVER w FROM t GROUP BY k "
                     "WINDOW w AS (ORDER BY k ROWS 1 PRECEDING) ORDER BY k",
                     "WITH q AS (SELECT i,v FROM t WHERE i>2 ORDER BY i LIMIT 7) "
                     "SELECT i,avg(v) OVER (ORDER BY i ROWS 2 PRECEDING) AS a FROM q ORDER BY a,i",
                     "SELECT i FROM t ORDER BY sum(v) OVER (ORDER BY i ROWS 1 PRECEDING),i LIMIT 4")

    def test_moving_text(self):
        # Turso rows_frame.sqltest lines 11, 24, 37 and 63 with stored
        # text and BLOBs. The REAL path must survive even an empty frame.
        values = ["1", "02", "2.0", None, "5", "", None, "13", "3x", "12.50", b"17", b"-1.25\xff",
                  "2", None, "-0", "1e2", "NaN", None, "\t-42 ", ".125", "10"]
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,k INTEGER,v TEXT)", 512,
                    [(i, i//7, v) for i, v in enumerate(values)])
        for frame in ("CURRENT ROW", "2 PRECEDING", "UNBOUNDED PRECEDING",
                      "BETWEEN 1 PRECEDING AND 1 PRECEDING", "BETWEEN 1 PRECEDING AND 2 FOLLOWING",
                      "BETWEEN 1 FOLLOWING AND 2 FOLLOWING", "BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING"):
            for keys in ("ORDER BY i", "PARTITION BY k ORDER BY i", "PARTITION BY k ORDER BY i DESC"):
                for guard in ("", " FILTER (WHERE i<>2)", " FILTER (WHERE v IS NOT NULL AND i<15)"):
                    self.compare(f"SELECT i,sum(v){guard} OVER w,avg(v){guard} OVER w,total(v){guard} OVER w,"
                                 f"count(v){guard} OVER w FROM t WINDOW w AS ({keys} ROWS {frame}) ORDER BY i")
        self.compare("SELECT i,sum(v) OVER (),avg(v) OVER (PARTITION BY k) FROM t ORDER BY i",
                     "SELECT i,sum(v) OVER (ORDER BY k),total(v) OVER (ORDER BY k) FROM t ORDER BY i",
                     "SELECT i FROM t ORDER BY sum(v) OVER (ORDER BY i ROWS 1 PRECEDING),i",
                     "WITH q AS (SELECT i,v FROM t ORDER BY i DESC LIMIT 8) "
                     "SELECT i,sum(v) OVER (ORDER BY i ROWS CURRENT ROW) FROM q ORDER BY i")
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,v)", rows=list(enumerate(
            ["1", 12, "02", "1.5", None, "3", b"4", "-5", 0.125, "3e-2", "1.2.3"])))
        self.compare("SELECT i,sum(v) OVER w,avg(v) OVER w,total(v) OVER w FROM t "
                     "WINDOW w AS (ORDER BY i ROWS 2 PRECEDING) ORDER BY i")

    def test_moving_text_limits(self):
        low, high = str(-(2**63)), str(2**63-1)
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,v TEXT)", rows=list(enumerate(
            [low, high, "1", "0.5", low, high, "1", None])))
        self.compare("SELECT i,sum(v) OVER (ORDER BY i ROWS CURRENT ROW) FROM t ORDER BY i",
                     "SELECT i,sum(v) OVER w,avg(v) OVER w,total(v) OVER w FROM t WHERE i>=3 "
                     "WINDOW w AS (ORDER BY i ROWS 2 PRECEDING) ORDER BY i")
        # Removing the first value would overflow the exact accumulator.
        self.assertIn("overflow", self.cli("SELECT sum(v) OVER (ORDER BY i ROWS 2 PRECEDING) FROM t", error=True))
        for value in ("1e999", "42\0x", b"1e999"):
            self.create("CREATE TABLE t(i INTEGER PRIMARY KEY, v TEXT)", rows=[(1, "1"), (2, value), (3, "2")])
            for fn in ("sum", "avg", "total"):
                self.cli(f"SELECT {fn}(v) OVER (ORDER BY i ROWS 1 PRECEDING) FROM t", error=True)
                self.compare(f"SELECT {fn}(v) FILTER (WHERE i<>2) OVER (ORDER BY i ROWS 1 PRECEDING) FROM t")

    def test_inverse_integer_limits(self):
        low, high = -(2**63), 2**63 - 1
        self.create("CREATE TABLE t(i INTEGER PRIMARY KEY,v)", rows=[
            (1, low), (2, high), (3, 1), (4, 0.5), (5, low), (6, high), (7, 1), (8, None)])
        self.compare("SELECT i,sum(v) OVER (ORDER BY i ROWS CURRENT ROW) FROM t",
                     "SELECT i,sum(v) OVER (ORDER BY i ROWS BETWEEN 1 FOLLOWING AND 1 FOLLOWING) FROM t",
                     "SELECT i,sum(v) OVER w,avg(v) OVER w,total(v) OVER w FROM t WHERE i>=4 "
                     "WINDOW w AS (ORDER BY i ROWS 2 PRECEDING)")
        # Removing LOW from a frame with total zero exceeds the signed range.
        for clause in ("WHERE i BETWEEN 2 AND 3 WINDOW w AS (ORDER BY i ROWS 1 PRECEDING)",
                       "WHERE i<=4 WINDOW w AS (ORDER BY i ROWS 2 PRECEDING)"):
            self.assertIn("overflow", self.cli("SELECT sum(v) OVER w FROM t " + clause, error=True))
        for kind in ("avg", "total"):
            self.assertIn("bound", self.cli(f"SELECT {kind}(v) OVER (ORDER BY i ROWS CURRENT ROW) FROM t",
                                             error=True))

    def test_moving_bounds_errors(self):
        for spec in ("-1 PRECEDING", "1.5 PRECEDING", "id PRECEDING", "UNBOUNDED FOLLOWING",
                     "1 FOLLOWING", "BETWEEN CURRENT ROW AND 0 PRECEDING",
                     "BETWEEN 0 FOLLOWING AND CURRENT ROW", "BETWEEN 1 FOLLOWING AND 2 PRECEDING",
                     "BETWEEN 1 PRECEDING AND UNBOUNDED PRECEDING",
                     "BETWEEN UNBOUNDED FOLLOWING AND UNBOUNDED FOLLOWING",
                     "BETWEEN 1 PRECEDING AND 2 FOLLOWING EXCLUDE CURRENT ROW"):
            with self.subTest(spec=spec):
                self.cli(f"SELECT count(*) OVER (ORDER BY id ROWS {spec}) FROM t", error=True)
        self.compare("SELECT sum(title) OVER () FROM t")
        for call in ("sum(title)", "total(title)", "avg(title)"):
            self.compare(f"SELECT {call} OVER (ORDER BY id ROWS 1 PRECEDING) FROM t")
        for call in ("min(alt)", "max(alt)"):
            self.cli(f"SELECT {call} OVER (ORDER BY id ROWS 1 PRECEDING) FROM t", error=True)
        self.assertIn("positive integer", self.cli(
            "SELECT nth_value(score,0) OVER (ORDER BY id ROWS BETWEEN 2 PRECEDING AND 3 PRECEDING) FROM t",
            error=True))

    def test_constant_frame_offsets(self):
        # The frame amount is a constant expression. Preserve both the
        # bound category and the distinction between integer and REAL /.
        for offset in ["(1+1)", "1+2*2", "3/2", "6.0/3", "(3-3)", "2e0", "2.0", "'2'", "'  +02 '",
                       "'-0'", "('1')", "9223372036854775807", "'9223372036854775807'", "1<<2"]:
            self.compare(
                f"SELECT id,sum(id) OVER w,count(*) OVER w FROM t WINDOW w AS (PARTITION BY album ORDER BY id "
                f"ROWS BETWEEN {offset} PRECEDING AND CURRENT ROW) ORDER BY id",
                f"SELECT id,first_value(id) OVER w,last_value(id) OVER w FROM t WINDOW w AS (ORDER BY id "
                f"ROWS BETWEEN CURRENT ROW AND {offset} FOLLOWING) ORDER BY id",
            )
        for bad in ["1.5", "3.0/2", "1/0", "(-1)", "1-2", "9223372036854775807+1",
                    "9223372036854775808.0", "'9223372036854775808'", "1e999", "NULL", "x'32'",
                    "'2ms'", "''", "'-2'", "id", "(score+1)", "(1+)", "(mod(3,2))", "('2' ->> '$')"]:
            with self.subTest(offset=bad):
                self.cli(f"SELECT sum(id) OVER (ORDER BY id ROWS {bad} PRECEDING) FROM t", error=True)
                self.cli(f"SELECT count(*) OVER (ORDER BY id ROWS BETWEEN CURRENT ROW AND {bad} FOLLOWING) "
                         "FROM t", error=True)
        # SQLite excludes function calls even if the whole expression
        # is constant or the branch containing the call is unreachable.
        with closing(sqlite3.connect(self.file)) as db:
            for call in ["coalesce(2,0)", "1+coalesce(2,0)", "('x' LIKE 'x')",
                         "CASE WHEN 1 THEN 2 ELSE ifnull(1,0) END"]:
                for bound in [f"{call} PRECEDING", f"BETWEEN CURRENT ROW AND {call} FOLLOWING"]:
                    sql = f"SELECT sum(id) OVER (ORDER BY id ROWS {bound}) FROM t"
                    with self.subTest(sql=sql):
                        with self.assertRaisesRegex(sqlite3.OperationalError, "offset must be"):
                            db.execute(sql).fetchall()
                        self.cli(sql, error=True)
        self.cli("SELECT sum(id) OVER (ORDER BY id ROWS BETWEEN CURRENT ROW AND (1-1) PRECEDING) FROM t",
                 error=True)

    def test_frame_refusals(self):
        for expr in ["count(DISTINCT album) OVER ()", "min(DISTINCT album) OVER ()",
                     "sum(score) OVER (ORDER BY id ROWS UNBOUNDED FOLLOWING)",
                     "max(score) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND -1 FOLLOWING)",
                     "max(id) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED PRECEDING)",
                     "sum(score) OVER (ORDER BY id RANGE UNBOUNDED PRECEDING EXCLUDE CURRENT ROW)",
                     "min(id) OVER (GROUPS BETWEEN UNBOUNDED PRECEDING AND CURRENT GROUP)",
                     "sum(score) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING)",
                     "sum(score) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING AND CURRENT ROW)",
                     "max(alt) OVER ()", "max(bad.id) OVER ()",
                     "group_concat(title) OVER ()", "count(*) OVER (ORDER BY score RANGE CURRENT ROW)"]:
            with self.subTest(expr=expr):
                self.cli(f"SELECT {expr} FROM t", error=True)

    def test_limits(self):
        self.create("""CREATE TABLE t(x);
            WITH RECURSIVE c(v) AS (VALUES(1) UNION ALL SELECT v+1 FROM c WHERE v<65537)
            INSERT INTO t SELECT v FROM c;""")
        query = "SELECT row_number() OVER (ORDER BY x DESC) FROM t"
        self.assertIn("sort row or field limit", self.cli(query + " LIMIT 1", error=True))
        self.compare(query + " WHERE rowid<=65536 ORDER BY rowid LIMIT 1", query + " LIMIT 0")

    def test_refusals(self):
        expr = "row_number() OVER (ORDER BY id)"
        for sql in ["row_number() FROM t", "row_number(1) OVER (ORDER BY id) FROM t",
                    "row_number() OVER () FROM t", "row_number() OVER (ORDER BY 1) FROM t",
                    "row_number() OVER (ORDER BY id ROWS CURRENT ROW EXCLUDE TIES) FROM t",
                    "row_number() OVER (ORDER BY bad.id) FROM t",
                    "row_number() OVER (ORDER BY id) FROM t a JOIN t b ON a.id=b.id",
                    f"{expr} AS n FROM t WHERE n>2", f"{expr} FROM w",
                    f"{expr}, count(*) FROM t",
                    f"{expr} FROM t GROUP BY album",
                    "id AS k, row_number() OVER (ORDER BY k) FROM t"]:
            with self.subTest(sql=sql):
                self.cli("SELECT " + sql, error=True)
