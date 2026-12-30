"""Joins and subqueries on closed snapshots."""
from contextlib import closing
import json
import sqlite3
import subprocess

from support import BINARY, DatabaseCase, ROOT


class JoinTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, title TEXT, num REAL);
                       CREATE TABLE b(name TEXT, k INTEGER, id INTEGER PRIMARY KEY);
                       INSERT INTO a VALUES(-9223372036854775808, 'min', 1.0), (1, 'α', 2.0),
                           (5, 'b', 3.5), (6, 'orphan', NULL), (9223372036854775807, 'max', 0);
                       INSERT INTO b VALUES ('min', -9223372036854775808, 1), ('one', 1, 5),
                           ('two', 1, 2), ('three', 5, 7), ('absent', 0, 9),
                           ('nil', NULL, 10), ('max', 9223372036854775807, 11);""", 512)

    def compare(self, *queries, params=()):
        # Python 3.12 warns on a sequence for numbered SQLite parameters.
        values = [params[str(i+1)] for i in range(len(params))] if isinstance(params, dict) else params
        args = ["null" if p is None else "text:" + p if isinstance(p, str) else str(p) for p in values]
        with closing(sqlite3.connect(self.file)) as db:
            for sql in queries:
                with self.subTest(sql=sql, params=params):
                    expected = [list(row) for row in db.execute(sql, params)]
                    rows = [json.loads(line) for line in self.cli(sql, *args).splitlines()]
                    self.assertEqual(rows, expected)
                    for row, reference in zip(rows, expected):
                        self.assertEqual(list(map(type, row)), list(map(type, reference)))

    def test_django_prefetch_key(self):
        # Django's many-to-many prefetch groups by this extra output.
        # A shared article must survive once for each matching tag.
        self.create("""
            CREATE TABLE article(id INTEGER PRIMARY KEY, headline TEXT, pub_date TEXT);
            CREATE TABLE tag_articles(id INTEGER PRIMARY KEY, tag_id INTEGER, article_id INTEGER);
            INSERT INTO article VALUES(1,'Late','2026-06-02'),(3,'Bravo','2026-06-01'),
                (4,'Alpha','2026-06-01'),(5,'Untagged','2026-06-03');
            INSERT INTO tag_articles VALUES(1,1,3),(2,1,4),(3,2,1),(4,2,3),(5,5,1);
        """)
        sql = """SELECT ("tag_articles"."tag_id") AS "_prefetch_related_val_tag_id",
                        "article"."id", "article"."headline", "article"."pub_date"
                 FROM "article" INNER JOIN "tag_articles" ON ("article"."id" = "tag_articles"."article_id")
                 WHERE "tag_articles"."tag_id" IN (?, ?, ?, ?)"""
        self.compare(sql + ' ORDER BY "article"."pub_date" DESC, "article"."headline" ASC, 1',
                     sql + ' ORDER BY "_prefetch_related_val_tag_id" DESC, "article"."id"', params=(1, 2, 3, 4))

    def test_parenthesized_columns(self):
        # First query adapted from Turso's parenthesized-column-reference-name.sqltest.
        # Copyright 2024 the Turso authors. MIT, see third_party/turso/LICENSE.md.
        self.compare("SELECT title FROM (SELECT ((a.title)) FROM a) ORDER BY title",
                     'SELECT ("t.x"."title") AS "label""x", (b.name), (([t.x].num))'
                     ' FROM a AS "t.x" LEFT JOIN b ON "t.x".id=b.k ORDER BY "label""x", b.id',
                     "SELECT (a.id) AS title, (a.title), (a.num+1) FROM a ORDER BY title DESC",
                     "SELECT (a.id) AS title, (a.title) FROM a ORDER BY a.title DESC")
        for item in ("(id)", "(a.id AS k)", "(a.id k)", "((a.id) AS k)", "(a.id) AS k AS x",
                     "(a.id) AS", "(a.id", "(a.id))", "(a.*)", "(*)", "(a.id,b.id)", "(c.id)"):
            with self.subTest(item=item):
                sql = f"SELECT {item} FROM a JOIN b ON a.id=b.k LIMIT 0"
                with closing(sqlite3.connect(self.file)) as db, self.assertRaises(sqlite3.OperationalError):
                    db.execute(sql)
                self.cli(sql, error=True)

    def test_derived_column_has_no_schema(self):
        self.compare('SELECT (main.x.id) FROM a AS x ORDER BY id',
                     'SELECT (x.id) FROM (SELECT id FROM a) AS x ORDER BY id',
                     'SELECT ("main.x".id) FROM (SELECT id FROM a) AS "main.x" ORDER BY id',
                     'SELECT (main.a.id) FROM a JOIN (SELECT k FROM b) AS x ON a.id=x.k ORDER BY a.id')
        for sql in ('SELECT main.x.id FROM (SELECT id FROM a) AS x',
                    'SELECT ((main.x.id)) FROM (SELECT id FROM a) AS x',
                    'WITH x AS (SELECT id FROM a) SELECT ("main".x.id) FROM x',
                    'SELECT (main.x.k) FROM a JOIN (SELECT k FROM b) AS x ON a.id=x.k',
                    'SELECT (main.x.k) FROM (SELECT k FROM b) AS x JOIN a ON a.id=x.k'):
            with self.subTest(sql=sql):
                with closing(sqlite3.connect(self.file)) as db, self.assertRaises(sqlite3.OperationalError):
                    db.execute(sql)
                self.cli(sql, error=True)

    def test_derived_boolean_names(self):
        self.create('CREATE TABLE flags("true" INTEGER, "False" INTEGER); INSERT INTO flags VALUES(42, 43);')
        self.compare('SELECT (true), (false) FROM flags',
                     'SELECT column1, column2 FROM (SELECT * FROM flags)',
                     'WITH x("TrUe", "false") AS (SELECT * FROM flags) SELECT column1, column2 FROM x',
                     'SELECT column1 FROM (SELECT 42 AS true UNION ALL SELECT 43)')
        # A refusal is safe when an outer boolean literal is unsupported.
        # Returning a stored 42 for SQLite's 1 is not.
        for sql, value in (('SELECT (true) FROM (SELECT * FROM flags)', 1),
                           ('SELECT false FROM (SELECT 43 AS "false")', 0)):
            with closing(sqlite3.connect(self.file)) as db:
                self.assertEqual(db.execute(sql).fetchall(), [(value,)])
            self.cli(sql, error=True)

    def test_best_trial(self):
        # Optuna 5.1.0 through SQLAlchemy 2.1.10. Neither ordering field
        # is projected. Both infinities have a NULL score on disk.
        self.create("""
            CREATE TABLE trials(trial_id INTEGER PRIMARY KEY, study_id INTEGER, state VARCHAR(8));
            CREATE TABLE trial_values(trial_id INTEGER, objective INTEGER, value_type VARCHAR(7), value REAL);
            INSERT INTO trials VALUES (1,1,'COMPLETE'), (2,1,'COMPLETE'), (3,1,'COMPLETE'),
                (4,1,'COMPLETE'), (5,1,'COMPLETE'), (6,1,'RUNNING'), (7,2,'COMPLETE');
            INSERT INTO trial_values VALUES (1,0,'FINITE',0.8), (2,0,'INF_POS',NULL),
                (3,0,'FINITE',0.1), (4,0,'INF_NEG',NULL), (5,0,'FINITE',0.4),
                (6,0,'INF_NEG',NULL), (7,0,'INF_POS',NULL), (1,1,'FINITE',-1);
        """)
        for direction in ("ASC", "DESC"):
            sql = f"""SELECT trials.trial_id AS trials_trial_id
                FROM trials JOIN trial_values ON trials.trial_id = trial_values.trial_id
                WHERE trials.study_id = ? AND trials.state = ? AND trial_values.objective = ?
                ORDER BY CASE WHEN (trial_values.value_type = ?) THEN ?
                              WHEN (trial_values.value_type = ?) THEN ?
                              WHEN (trial_values.value_type = ?) THEN ? END {direction},
                         trial_values.value {direction} LIMIT ? OFFSET ?"""
            for count, offset in ((1, 0), (1, 1), (5, 0), (2, 4), (0, 0)):
                self.compare(sql, params=(1, "COMPLETE", 0, "INF_NEG", -1, "FINITE", 0,
                                          "INF_POS", 1, count, offset))

    def test_rowid_probe_order(self):
        # Consecutive runs in a relationship can be interrupted by holes,
        # NULL, unrelated keys or a reference back to an earlier parent.
        self.create("""
            CREATE TABLE parent(id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE child(id INTEGER PRIMARY KEY, owner INTEGER, value REAL);
            INSERT INTO parent VALUES(-3,'one'),(2,'two'),(6,'three'),(9,'four');
            INSERT INTO child VALUES(1,-3,1),(2,2,2),(3,2,3),(4,NULL,4),(5,3,5),
                (6,6,6),(7,9,7),(8,10,8),(9,-3,9),(10,9,10),(11,2,11);
        """)
        for source in ("parent JOIN child", "child JOIN parent", "child LEFT JOIN parent"):
            query = f"SELECT child.id,parent.name,child.value FROM {source} ON parent.id=child.owner"
            self.compare(query + " ORDER BY child.id",
                         query + " AND child.value>2 ORDER BY CASE WHEN name='two' THEN 0 ELSE 1 END,"
                                 " child.value DESC LIMIT 5 OFFSET 1")
        self.compare("SELECT c.id,p.name,a.name FROM child c JOIN parent p ON c.owner=p.id"
                     " LEFT JOIN parent a ON c.id=a.id ORDER BY c.id")
        self.create("CREATE TABLE p(id INTEGER PRIMARY KEY); CREATE TABLE c(owner INTEGER);"
                    "INSERT INTO c VALUES(1),(2),(1),(NULL)")
        self.compare("SELECT c.owner,p.id FROM c LEFT JOIN p ON c.owner=p.id ORDER BY c.owner")

    def test_case_sort_key(self):
        # Adapted from Turso left-join-case-iif-null-masking.sqltest.
        # Copyright 2024 the Turso authors. MIT, see third_party/turso/LICENSE.md.
        self.create("""CREATE TABLE t1(id INT); CREATE TABLE t2(id INT, val INT);
                       INSERT INTO t1 VALUES (1), (2), (3); INSERT INTO t2 VALUES (1,10), (3,30)""")
        sort = "SELECT t1.id FROM t1 LEFT JOIN t2 ON t1.id=t2.id ORDER BY CASE "
        self.compare(sort + "WHEN t2.val IS NULL THEN 1 ELSE 0 END, t1.id",
                     sort + "WHEN t2.val=10 THEN NULL WHEN t2.val=10 THEN -1 ELSE 2 END NULLS LAST, t1.id",
                     sort + "WHEN t2.val=30 THEN 1 END DESC, t1.id")
        self.compare(sort + "WHEN t2.val=? THEN ? WHEN (t2.val=?) THEN ? ELSE ? END, t1.id LIMIT ?",
                     params=(None, 3, 30, -1, 1, 2))
        term = "WHEN t2.val=30 THEN 1 "
        self.compare(sort + term * 64 + "END, t1.id")
        for invalid in (term * 65 + "END", term + "WHEN t1.id=1 THEN 2 END",
                        "WHEN id=1 THEN 1 END", "WHEN x.val=10 THEN 1 END",
                        "WHEN t2.val=10 THEN 'bad' END", term + "ELSE t2.val END", term):
            with self.subTest(invalid=invalid):
                self.cli(sort + invalid + " LIMIT 0", error=True)

    def test_case_sort_inputs(self):
        # A rowid ordering key must still sort by rank first.
        self.compare("SELECT title FROM a ORDER BY CASE WHEN id=5 THEN -1 ELSE 0 END, id",
                     "SELECT title FROM a ORDER BY CASE WHEN num=2.0 THEN -1 ELSE 0 END, id",
                     "SELECT id AS title FROM a ORDER BY CASE WHEN a.title='b' THEN 0 ELSE 1 END, id")
        self.create("""CREATE TABLE t(kind TEXT, k INT PRIMARY KEY) WITHOUT ROWID;
                       INSERT INTO t VALUES ('B',1),('A',2),('C',3)""")
        self.compare("SELECT k FROM t ORDER BY CASE WHEN kind='B' THEN NULL ELSE 0 END NULLS LAST, k")

    def test_right_and_full(self):
        for mode in ("RIGHT", "RIGHT OUTER", "FULL", "FULL OUTER"):
            for key in ("a.id=b.k", "a.id=b.k AND b.id<>2", "a.id=b.k AND a.id IS NULL",
                        "a.id=b.id", "a.id=b.id+1", "a.id=b.id OR b.k IS NULL",
                        "substr(a.title,1,2)=substr(b.name,1,2)", "0", "1", "NULL"):
                source = f" FROM a {mode} JOIN b ON {key}"
                self.compare("SELECT a.*,b.*" + source + " ORDER BY a.id,b.id",
                             "SELECT a.id,b.id" + source + " WHERE a.id IS NULL ORDER BY b.id",
                             "SELECT count(*),count(a.id),count(b.id)" + source + " WHERE b.id IS NULL",
                             "SELECT a.id,b.id" + source + " ORDER BY b.id,a.id LIMIT 3 OFFSET 1")
        # Pushing a WHERE condition into an input could turn a match into
        # a missing row, including a real NULL foreign key on the left.
        self.compare("SELECT b.id,a.id FROM b RIGHT JOIN a ON b.k=a.id WHERE b.k IS NULL ORDER BY a.id,b.id",
                     "SELECT a.id,b.id FROM a FULL JOIN b ON a.id=b.k WHERE b.k IS NULL ORDER BY a.id,b.id",
                     "SELECT count(*) FROM b RIGHT JOIN a ON b.k=a.id WHERE a.id IN (1,5)",
                     "SELECT a.id,b.id FROM a FULL JOIN b ON a.id=b.k LIMIT 1",
                     "SELECT a.id,b.id FROM a RIGHT JOIN b ON a.id=b.k LIMIT 2 OFFSET 5",
                     "SELECT a.id,b.id FROM a RIGHT JOIN b ON 0 LIMIT 3 OFFSET 2",
                     "SELECT count(*),count(a.id),count(b.id) FROM a FULL JOIN b")

    def test_right_join_empty_prefix(self):
        self.compare("SELECT a.id,b.id,c.id FROM a JOIN b ON 0 RIGHT JOIN a c ON b.k=c.id ORDER BY c.id",
                     "SELECT a.id,b.id,c.id FROM a JOIN b ON 0 FULL JOIN b c ON 1 ORDER BY c.id",
                     "SELECT count(*) FROM a FULL JOIN b ON a.id=b.k RIGHT JOIN b c",
                     "SELECT count(*) FROM a FULL JOIN b ON a.id=b.k JOIN b c ON 0",
                     "SELECT count(*) FROM a FULL JOIN b ON a.id=b.k RIGHT JOIN b c WHERE NULL",
                     "SELECT a.id,b.id,c.id,d.id FROM a FULL JOIN b ON a.id=b.k "
                     "RIGHT JOIN a c ON a.id=c.id FULL JOIN b d ON d.k=c.id "
                     "WHERE b.id IS NULL ORDER BY 1,2,3,4")
        self.create("CREATE TABLE t(k INTEGER); CREATE TABLE x(k INTEGER); INSERT INTO x VALUES(1),(1),(NULL)")
        for left, right in (("t", "x"), ("x", "t"), ("t", "t")):
            for mode in ("RIGHT", "FULL"):
                self.compare(f"SELECT a.k,b.k FROM {left} a {mode} JOIN {right} b ON a.k=b.k ORDER BY 1,2")

    def test_right_join_time(self):
        # The pinned WHERE read, with controls that require real joined
        # rows and a missing prefix. Time text uses its numeric hour in WHERE.
        for clause in ("", " ON 0", " ON x.id=y.k", " ON x.k=y.k AND x.id<>2"):
            source = " FROM a FULL JOIN b x ON a.id=x.k RIGHT JOIN b y" + clause
            for expr in ("time('not a time')", "time('00:35')", "time('01:30')", "NOT time('invalid')",
                         "time('no') OR a.id IS NULL", "time('01:00') AND x.id IS NULL", "time(y.id)"):
                self.compare("SELECT count(*),count(x.id),count(y.id)" + source + " WHERE " + expr)

    def test_right_join_results(self):
        self.compare("SELECT a.id,x.id FROM a RIGHT JOIN (SELECT k,id FROM b ORDER BY id LIMIT 6) x "
                     "ON a.id=x.k AND x.id<>2 ORDER BY x.id",
                     "SELECT x.id,b.id FROM (SELECT id FROM a LIMIT 0) x FULL JOIN b ON x.id=b.k ORDER BY b.id",
                     "WITH x AS (SELECT id,k FROM b), y AS (SELECT id,k FROM b) "
                     "SELECT x.id,y.id FROM x FULL OUTER JOIN y ON x.k=y.k AND y.id<5 ORDER BY 1,2",
                     "WITH y(k) AS (VALUES(1),(1),(6),(0),(0),(NULL)) "
                     "SELECT a.id,y.k FROM a FULL JOIN y ON a.id=y.k ORDER BY a.id,y.k")

    def test_unmatched_budget(self):
        # No probes. Every row has to be charged to its own extension.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY)", rows=[(i,) for i in range(32769)])
        source = " FROM t x FULL JOIN t y ON 0"
        self.assertIn("pair limit", self.cli("SELECT count(*)" + source, error=True))
        # SQLite can walk a billion candidates for a constant false ON.
        # Check the last affordable pair directly after comparing small inputs.
        last = self.cli("SELECT x.id,y.id" + source + " LIMIT 1 OFFSET 65535")
        self.assertEqual(json.loads(last), [None, 32766])
        self.assertEqual(json.loads(self.cli("SELECT count(*) FROM t x RIGHT JOIN t y ON 0")), [32769])
        # A missing prefix must also pay for a copied right-hand value.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, s TEXT)", rows=[(i, "x"*65536) for i in range(129)])
        sql = "SELECT count(a.s),count(b.s) FROM t a FULL JOIN t b ON 0"
        self.assertIn("payload limit", self.cli(sql, error=True))

    def test_text_slice_join(self):
        rows = [(1, "Abλ"), (2, "aBβ"), (3, "A"), (4, "A\0B"), (5, None), (6, ""),
                (7, "é字🪐"), (8, "é字Ω"), (9, "ab"), (10, "Äß"), (11, "äß")]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", 512, rows)
        for expr in ("substr(s,1,2)", "lower(substring(s,1,2))", "upper(substr(s,1,2))",
                     "upper(substring(s,2))", "substr(s,2,1)", "substr(s,3)", "substr(s,2,0)"):
            self.compare(f"SELECT id,{expr} AS part FROM t ORDER BY id",
                         f"SELECT {expr} AS x,count(*) FROM t GROUP BY {expr} ORDER BY x",
                         f"SELECT {expr} AS x,count(*) FROM t GROUP BY 1 ORDER BY x")
        self.compare("SELECT upper(substr(s,1,3)),count(1) FROM t GROUP BY upper(substr(s,1,3)) "
                     "ORDER BY -1 * count(1),1 LIMIT 5",
                     "SELECT upper(substr(s,1,1)),lower(substr(s,1,1)),count(*) FROM t GROUP BY 1,2 ORDER BY 1,2")
        for left in ("substr(a.s,1,2)", "lower(substr(a.s,1,2))", "upper(substr(a.s,1,2))",
                     "substr(a.s,2,1)", "substr(a.s,1,0)"):
            for right in ("substr(b.s,1,2)", "lower(substr(b.s,1,2))", "upper(substring(b.s,1,2))",
                          "substring(b.s,2)", "substr(b.s,2,0)"):
                for join in ("JOIN", "LEFT JOIN"):
                    for clause in (f"{left}={right}", f"{right}=={left}"):
                        source = f" FROM t a {join} t b ON {clause}"
                        self.compare("SELECT a.id,b.id" + source + " ORDER BY a.id,b.id",
                                     "SELECT count(*),count(b.id)" + source + " WHERE a.id>=3",
                                     "SELECT a.id" + source + " WHERE b.id IS NULL ORDER BY a.id")
        self.compare("SELECT a.id,b.id,c.id FROM t a LEFT JOIN t b ON substr(a.s,1,2)=substr(b.s,2,2) "
                     "LEFT JOIN t c ON lower(substr(b.s,1,1))=substr(c.s,1,1) ORDER BY 1,2,3",
                     "SELECT a.id,b.id FROM t a LEFT JOIN t b ON substr(a.s,1,1)=substr(b.s,1,1) LIMIT 8 OFFSET 2",
                     "SELECT substr(x.s,1,1) FROM (SELECT s FROM t ORDER BY id LIMIT 4) AS x")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", 512,
                    [(i, f'{i:05}⚡') for i in range(1100)])
        self.compare("SELECT count(*) FROM t a JOIN t b ON substr(a.s,1,5)=substr(b.s,1,5)")
        self.assertIn("pair limit", self.cli("SELECT count(*) FROM t a JOIN t b ON "
                                            "substr(a.s,1,1)=substr(b.s,1,1)", error=True))

    def test_join_slice_budget(self):
        # Nine MiB fits either input. Retaining both full keys exceeds
        # the shared 16 MiB join budget before even one pair can escape.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT)", 4096,
                    [(i, "a"*65536) for i in range(144)])
        query = "SELECT a.id FROM t a JOIN t b ON substr(a.s,1,{0})=substr(b.s,1,{0}) LIMIT 1"
        self.compare(query.format(2))
        self.assertIn("payload limit", self.cli(query.format(65536), error=True))

    def test_text_slice_errors(self):
        for on in ("substr(a.title,1,1)=substr(a.title,1,1)", "substr(b.name,1)=substr(b.name,1)",
                   "substr(a.title,1,1)=substr(c.name,1,1)", "substr(a.id,1,1)=substr(b.name,1,1)",
                   "substr(a.title,1,1)=substr(b.name,1,1) OR a.id=b.id",
                   "substr(a.title,1,1)=substr(b.name,1,1) AND b.id>1",
                   "substr(a.title,1,1) IS substr(b.name,1,1)", "substr(a.title,1,1)=b.name"):
            self.cli("SELECT count(*) FROM a JOIN b ON " + on, error=True)
        for expr in ("upper(substr(title,0,1))", "upper(substr(id,1,1))", "upper(substr(title,1,1),2)",
                     "substr(title,0,2)", "substr(title,-1)", "substr(title,1,-1)",
                     "substr(title,2,4294967297)", "substr(num,1)", "substr(title,1.5,2)",
                     "substr(title,1,id)", "substr(title,2) COLLATE NOCASE"):
            self.cli(f"SELECT {expr} FROM a", error=True)
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT); INSERT INTO t VALUES (1,'ok'),(2,x'4142');")
        # Validate both inputs before returning the first pair, even with LIMIT.
        for source in ("t x JOIN t y", "t y LEFT JOIN t x"):
            self.cli(f"SELECT x.id FROM {source} ON substr(x.s,1,1)=substr(y.s,1,1) LIMIT 1", error=True)

    def test_aggregate_filter_after_join(self):
        for join in ("JOIN", "LEFT JOIN"):
            source = f" FROM a {join} b ON b.k=a.id"
            self.compare(
                "SELECT a.id,count(*) FILTER (WHERE b.id IS NULL),count(b.name) FILTER (WHERE b.name GLOB 't*'),"
                "sum(b.id) FILTER (WHERE a.num>1 AND b.k=a.id)" + source + " GROUP BY a.id ORDER BY a.id",
                "SELECT count(*) FILTER (WHERE b.id IS NULL),count(*) FILTER (WHERE b.id IS NOT NULL)" +
                source + " AND b.name='one' WHERE a.id>=1",
                "SELECT count(*) FILTER (WHERE b.name IS NULL)" + source + " WHERE b.id IS NOT NULL",
                "SELECT a.id,count(*) FILTER (WHERE b.rowid IS NULL) AS empty,"
                "count(*) FILTER (WHERE b.id>a.id) AS higher" + source + " GROUP BY a.id ORDER BY empty,a.id",
                "SELECT a.id,count(DISTINCT b.id) FILTER (WHERE c.name='two' OR c.k IS NULL)" +
                source + " LEFT JOIN b c ON b.k=c.k GROUP BY a.id ORDER BY a.id",
                "SELECT count(*) FILTER (WHERE id=1),count(*) FILTER (WHERE b.id IS NULL) "
                f"FROM a {join} b USING(id)",
            )
        for guard in ("id=1", "unknown.id=1", "n>1", "rowid IS NULL"):
            self.cli(f"SELECT count(*) AS n,count(*) FILTER (WHERE {guard}) FROM a LEFT JOIN b ON a.id=b.k",
                     error=True)

    def test_chained_joins(self):
        for first in ("JOIN", "LEFT JOIN"):
            for second in ("JOIN", "LEFT JOIN"):
                source = f" FROM a {first} b ON a.id=b.k {second} b c ON c.k=a.id"
                self.compare("SELECT a.id,b.name,c.name" + source + " ORDER BY a.id,b.id,c.id",
                             "SELECT b.*,c.*,a.*" + source + " AND b.id<c.id ORDER BY a.id,b.id,c.id",
                             "SELECT count(*)" + source + " AND b.name<>c.name WHERE c.id IS NULL",
                             "SELECT a.title,count(b.name),count(c.id)" + source +
                             " GROUP BY a.title ORDER BY 2,1 LIMIT 4 OFFSET 1",
                             "SELECT DISTINCT a.id,c.k" + source + " WHERE b.id IS NULL ORDER BY 1,2",
                             "SELECT a.id FROM a " + first + " b ON a.id=b.k " + second +
                             " a c ON c.id=b.k AND c.num=a.num WHERE c.id IS NULL ORDER BY a.id")
        self.compare("SELECT a.id FROM a JOIN b ON a.id=b.k JOIN a x ON x.id=b.id ORDER BY a.id",
                     "SELECT * FROM b x LEFT JOIN a USING(id) LEFT JOIN b y USING(id) ORDER BY id",
                     "SELECT x.rowid,a._rowid_,y.oid FROM b x LEFT JOIN a USING(id) JOIN b y USING(id) ORDER BY id",
                     "SELECT a.id,b.id,c.id FROM a JOIN b ON 1 JOIN a c ON 0 LIMIT 1",
                     "SELECT a.id,b.id,c.id FROM a LEFT JOIN b ON 0 JOIN a c ON 1 ORDER BY a.id,c.id LIMIT 3",
                     "SELECT count(*) FROM a JOIN b ON a.id=b.k JOIN a c ON c.id=b.id LIMIT 0",
                     "SELECT a.id,b.id,c.id FROM a LEFT JOIN b ON b.k=a.id LEFT JOIN a c ON c.id=b.id-1 "
                     "ORDER BY a.id,b.id,c.id",
                     "SELECT x.id,y.id,z.id,w.id FROM b x JOIN b y USING(id) JOIN b z ON z.id=y.id+1 "
                     "LEFT JOIN b w ON w.id=z.id-1 ORDER BY x.id")
        query = "SELECT x.name,a.title,y.id FROM b x LEFT JOIN a ON a.id=x.k JOIN b y ON y.id=x.id WHERE x.id=?"
        run = subprocess.run([BINARY, self.file, "--stats", query, "9"], text=True, capture_output=True, check=True)
        self.assertEqual(run.stdout, '["absent",null,9]\n')
        self.assertEqual(run.stderr.splitlines()[1:], [
            "root=3 pages_visited=1 records_decoded=1",
            "root=2 pages_visited=1 records_decoded=0",
            "root=3 pages_visited=1 records_decoded=1",
        ])

    def test_distinct_probes(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, label TEXT);
                       WITH RECURSIVE s(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM s WHERE x<500)
                       INSERT INTO t SELECT x,printf('%08d',x) FROM s;""", 512)
        for ids, decoded in [
            ([None]*129, 0),
            ([1, None, 501, 500]*256, 2),
            (list(range(64, 0, -1))*4 + [None]*65, 64),
            (list(range(64, 0, -1))*4 + [501], 500),
            (list(range(170, 105, -1)) + [103, 177, 177, None], 75),
            ([None, 501]*200, 0),
        ]:
            keys = json.dumps(ids)
            for mode in ("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"):
                sql = (f"SELECT w.key,w.value,t.label FROM (SELECT key,value FROM json_each('{keys}')) w "
                       f"{mode} t ON t.id=w.value ORDER BY w.key,t.id")
                self.compare(sql)
                run = subprocess.run([BINARY, self.file, "--stats", sql], text=True, capture_output=True, check=True)
                work = run.stderr.splitlines()[1:]
                self.assertEqual(len(work), 1)
                expected = 500 if mode in ("RIGHT JOIN", "FULL JOIN") else decoded
                self.assertTrue(work[0].endswith(f"records_decoded={expected}"), (mode, expected, work))
                if mode in ("JOIN", "LEFT JOIN") and all(k is None for k in ids):
                    self.assertIn("pages_visited=0 ", work[0])

    def test_required_input_equality(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, label TEXT);
                       WITH RECURSIVE s(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM s WHERE x<500)
                       INSERT INTO t SELECT x,x,CASE WHEN x IN (8,9,10) THEN 'pick' ELSE 'other' END FROM s;""", 512)

        def reads(mode, predicate, expected, on="b.id=a.k"):
            sql = (f"SELECT a.id,b.id FROM t a {mode} JOIN t b ON {on} "
                   f"WHERE {predicate} ORDER BY a.id,b.id")
            self.compare(sql)
            run = subprocess.run([BINARY, self.file, "--stats", sql], check=True, capture_output=True, text=True)
            work = [dict(field.split("=") for field in row.split()) for row in run.stderr.splitlines()[1:]]
            self.assertEqual([int(row["records_decoded"]) for row in work], expected, sql)

        for mode in ("INNER", "LEFT"):
            reads(mode, "a.label='pick' AND a.id%2=0", [500, 3])
            reads(mode, "a.id%2=0 AND a.label='pick'", [500, 3])
            reads(mode, "a.label='pick' AND a.id=8 AND b.k>0", [1, 1])
            reads(mode, "a.label='missing' AND a.id>0", [500, 0])
            # Neither arm of OR is required. The enclosing AND still
            # fixes the ID, even when it appears after a nested expression.
            reads(mode, "a.id=8 AND (a.id=9 OR b.k=8)", [1, 1])
            reads(mode, "((a.id=8 AND b.k=8) OR a.id=9) AND a.id=9", [1, 1])
            reads(mode, "a.id=8 AND (a.k=9 OR b.id=9)", [1, 1])
            reads(mode, "NOT (a.id=9 OR b.k=9) AND a.id=8", [1, 1])
            reads(mode, "(NOT a.id=9 AND b.k=8) OR a.id=9", [500, 500])
            reads(mode, "a.label='pick' AND (a.id=8 OR b.k=10)", [500, 3])
            reads(mode, "a.id=8 AND CASE WHEN a.id=9 THEN 0 ELSE 1 END", [500, 500])
            reads(mode, "a.label='pick' OR a.id=499", [500, 500])
            reads(mode, "NOT (a.label='pick' AND a.id=8)", [500, 500])
            reads(mode, "CASE WHEN a.label='pick' THEN 0 ELSE 1 END AND b.id>0", [500, 500])
        reads("INNER", "a.id=8 AND b.id=10", [1, 1], "a.label=b.label")
        reads("INNER", "a.id=8 AND b.id=11", [1, 1], "a.label=b.label")
        reads("INNER", "a.id=8 AND (b.k=10 OR a.id=9) AND b.id=10", [1, 1], "a.label=b.label")
        reads("LEFT", "a.id=8 AND (b.id=9 OR b.k IS NULL)", [1, 1], "b.id=a.k AND b.id<>8")
        reads("LEFT", "a.label='pick' AND b.k IS NULL", [500, 3], "b.id=a.k AND b.id<>8")
        for mode in ("RIGHT", "FULL"):
            reads(mode, "a.label='pick' AND b.id=8", [500, 500])
            reads(mode, "b.id=8 AND (a.id=9 OR a.k IS NULL)", [500, 500])
        self.compare(
            "SELECT q.id,b.id FROM (SELECT id,k,label FROM t ORDER BY id LIMIT 2) q "
            "JOIN t b ON b.id=q.k WHERE q.label='pick' AND b.id>0",
            "SELECT a.id,b.id,c.id FROM t a LEFT JOIN t b ON b.id=a.k RIGHT JOIN t c ON c.id=b.k "
            "WHERE a.label='pick' AND c.id>0 ORDER BY c.id",
        )

    def test_sparse_join(self):
        # Reuse the same right key, ask for a gap, and then cross a
        # missing key on the way to another primary key.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, ref INTEGER, label TEXT);
                       WITH RECURSIVE s(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM s WHERE x<5000)
                       INSERT INTO t SELECT x*2,
                         CASE x WHEN 1 THEN NULL WHEN 2 THEN 3 ELSE 10000 END,
                         printf('%08d',x) FROM s;""", 512)
        base = ("SELECT a.id,b.label,c.id FROM t a LEFT JOIN t b ON b.id=a.ref "
                "LEFT JOIN t c ON c.id=b.ref")
        for extra in ("", " AND a.id<c.id", " AND c.label='unknown'"):
            for clause in ("WHERE a.id<=10", "WHERE a.id IN (2,4,6,6,8,10,NULL)", "WHERE a.id=3"):
                sql = f"{base}{extra} {clause} ORDER BY a.id"
                self.compare(sql)
                run = subprocess.run([BINARY, self.file, "--stats", sql], text=True, capture_output=True, check=True)
                counters = [tuple(int(item.split("=")[1]) for item in line.split()[1:])
                            for line in run.stderr.splitlines()[1:]]
                self.assertEqual([d for _, d in counters], [0, 0, 0] if clause.endswith("=3") else [5, 1, 1])
                self.assertLessEqual(sum(p for p, _ in counters), 12)
        # An equality below OR cannot justify dropping the other candidates.
        self.compare("SELECT a.id,b.id FROM t a LEFT JOIN t b ON b.id=a.ref OR b.id=4 "
                     "WHERE a.id IN (2,4,6,8) ORDER BY a.id,b.id")

    def test_join_chain_boundaries(self):
        for sql in ("SELECT * FROM a JOIN b ON a.id=c.k JOIN b c ON c.id=b.id",
                    "SELECT * FROM a JOIN b ON a.id=k JOIN b c ON c.id=b.id",
                    "SELECT * FROM a JOIN b ON a.id=b.k JOIN b A ON A.id=b.id",
                    "SELECT * FROM a JOIN b USING(id) JOIN b c ON id=c.id",
                    "SELECT * FROM a JOIN b USING(id) JOIN b c USING(id) JOIN a d USING(id) JOIN a e USING(id)"):
            self.cli(sql, error=True)
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY);
                       CREATE TABLE u("true" INTEGER);
                       INSERT INTO u VALUES(0);
                       WITH RECURSIVE s(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM s WHERE x<256)
                       INSERT INTO t SELECT x FROM s;""")
        self.cli("SELECT * FROM t a JOIN t b ON TRUE JOIN u", error=True)
        for select in ("x.id", "count(*)", "sum(y.id), count(z.id)"):
            sql = f"SELECT {select} FROM t x LEFT JOIN t y ON 1 JOIN t z ON 0"
            self.compare(sql)
            run = subprocess.run([BINARY, self.file, "--stats", sql], text=True, capture_output=True, check=True)
            self.assertEqual(run.stderr.count("pages_visited=0 records_decoded=0"), 3)
        # The first step alone consumes the candidate budget. An outer
        # LIMIT must not truncate it or reset the budget for the next step.
        self.assertIn("pair limit", self.cli("SELECT x.id FROM t x CROSS JOIN t y JOIN t z ON z.id=x.id LIMIT 1",
                                              error=True))

    def test_relationship_order_ties(self):
        # SQLAlchemy orders by item alone. SQLite starts with the link
        # table here, so the shared item's order IDs appear as 1,2,3.
        # Driving from users instead would visit them as 1,3,2.
        self.create("""CREATE TABLE users(id INTEGER PRIMARY KEY);
                       CREATE TABLE orders(id INTEGER PRIMARY KEY, owner INTEGER);
                       CREATE TABLE links(item INTEGER, purchase INTEGER);
                       CREATE TABLE picks(id INTEGER);
                       INSERT INTO picks VALUES(1),(1),(2),(99);
                       CREATE TABLE items(id INTEGER PRIMARY KEY, label TEXT);
                       INSERT INTO users VALUES(7),(9);
                       INSERT INTO orders VALUES(1,7),(2,9),(3,7);
                       INSERT INTO links VALUES(1,1),(1,2),(1,3),(2,1),(2,1),(2,NULL);
                       INSERT INTO items VALUES(1,'shared'),(2,'other');""")
        start = ("SELECT i.id,i.label,o.id FROM (SELECT id FROM users) q "
                 "JOIN orders o ON q.id=o.owner ")
        end = "links l ON o.id=l.purchase JOIN items i ON i.id=l.item ORDER BY i.id"
        sql = start + "JOIN " + end
        self.compare(sql, sql + ",o.id", sql + " LIMIT 2 OFFSET 1",
                     start + "INNER JOIN " + end.replace("l.purchase", "l.purchase AND q.id=7"))
        # Explicit CROSS keeps the left input first even if it is smaller.
        cross = start + "CROSS JOIN " + end
        self.assertEqual([json.loads(s)[2] for s in self.cli(cross).splitlines()], [1, 3, 2, 1, 1])
        # The prefix can repeat an order or carry a NULL from a previous
        # outer join. Keep all positions, including those matching IS NULL.
        nullable = ("SELECT a.id,o.id,l.item FROM picks a LEFT JOIN orders o ON a.id=o.id "
                    "JOIN links l ON o.id IS l.purchase ORDER BY 1,2,3")
        self.compare(nullable, nullable.replace(" IS ", "="))

    def test_relationship_subquery(self):
        # SQLAlchemy's subquery loader fetches keywords for the items in
        # one order. Both link tables can repeat a key or contain a NULL.
        self.create("""CREATE TABLE items(id INTEGER PRIMARY KEY);
                       CREATE TABLE orders(owner INTEGER,item INTEGER);
                       CREATE TABLE links(item INTEGER,tag INTEGER);
                       CREATE TABLE tags(id INTEGER PRIMARY KEY,name TEXT);
                       INSERT INTO items VALUES(10),(20),(30);
                       INSERT INTO orders VALUES(7,10),(7,10),(7,20),(7,NULL),(8,30),(7,99);
                       INSERT INTO links VALUES(10,2),(10,2),(10,1),(20,3),(20,NULL),(30,1),(NULL,1);
                       INSERT INTO tags VALUES(1,'a'),(2,'b'),(3,'c');""")
        inner = "SELECT i.id AS k FROM items i,orders o WHERE ?=o.owner AND i.id=o.item"
        sql = ("SELECT t.id AS tag,t.name AS label,q.k AS item FROM (" + inner + ") AS q "
               "JOIN links AS l ON q.k=l.item JOIN tags t ON t.id=l.tag ORDER BY t.id")
        for owner in (7, 8, 9, None):
            self.compare(sql, params=(owner,))
        self.compare(sql.replace("ORDER BY t.id", "WHERE t.id>? ORDER BY t.id LIMIT ?"), params=(7, 1, 2))
        self.cli(sql, error=True)
        self.cli(sql, "7", "8", error=True)
        self.cli(sql.replace("q.k AS item", "i.id AS item"), "7", error=True)
        self.cli(sql.replace("q.k AS item", "q.rowid AS item"), "7", error=True)
        with closing(sqlite3.connect(self.file)) as db:
            roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        run = subprocess.run([BINARY, self.file, "--stats", sql, "7"], capture_output=True,
                             text=True, check=True, timeout=10)
        scans = [dict(x.split("=") for x in line.split()) for line in run.stderr.splitlines()[1:]]
        self.assertEqual([int(s["root"]) for s in scans], [roots[t] for t in ("items", "orders", "links", "tags")])
        self.assertEqual([int(s["pages_visited"]) for s in scans], [1, 1, 1, 1])

    def test_relationship_parameter(self):
        # SQLAlchemy loads a collection through a link table with the
        # parent's key on the left. Repeated links must survive the lookup.
        self.create("""CREATE TABLE tags(id INTEGER PRIMARY KEY, name TEXT);
                       CREATE TABLE links(owner INTEGER, tag INTEGER);
                       CREATE INDEX owners ON links(owner);
                       INSERT INTO tags VALUES(1,'a'),(2,'b'),(3,'c');""")
        sql = "SELECT t.id,t.name FROM tags t,links l WHERE ? = l.owner AND t.id = l.tag ORDER BY t.id"
        self.compare(sql, params=(7,))
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("INSERT INTO links VALUES(7,2),(8,3),(7,1),(7,2),(NULL,3),(7,NULL)")
            db.commit()
        for owner in (7, 8, 9, None):
            self.compare(sql, "SELECT tag FROM links WHERE NOT (? == owner) ORDER BY tag", params=(owner,))
        self.compare("SELECT ?2,t.id FROM tags t,links l WHERE ?1=l.owner AND t.id=l.tag "
                     "AND ?2=t.name ORDER BY t.id LIMIT ?3", params={"1": 7, "2": 'b', "3": 1})
        self.compare("SELECT ?,t.id FROM tags t,links l WHERE ?=l.owner AND t.id=l.tag "
                     "AND ?=t.name ORDER BY t.id LIMIT ?", params=('label', 7, 'b', 1))
        self.compare("SELECT id FROM tags WHERE ?=rowid OR id=3 ORDER BY id", params=(1,))
        self.compare("SELECT id FROM tags WHERE ?=? AND ?=name", params=(1, 1, 'a'))
        self.cli(sql, error=True)
        self.cli(sql, "7", "8", error=True)
        self.cli(sql, "text:7", error=True)
        self.cli("SELECT x.id FROM tags x,tags y WHERE ?=id", "1", error=True)

    def test_lookup_and_group(self):
        self.compare("SELECT title,name FROM a JOIN b ON a.id=b.k ORDER BY b.id",
                     "SELECT y.name, x.num FROM b y INNER JOIN a x ON y.k=x.id ORDER BY x.id, y.id",
                     "SELECT b.id, a.id, b.k FROM b JOIN a ON a.id=b.k ORDER BY b.id LIMIT 2 OFFSET 1",
                     "SELECT x.title,y.name FROM a AS x JOIN b AS y ON y.k=x.id WHERE x.id=1 ORDER BY y.name",
                     "SELECT b.name FROM a JOIN b ON a.id=b.k WHERE a.id=99",
                     "SELECT count(*) FROM a JOIN b ON b.k=a.id",
                     "SELECT count(1) FROM b JOIN a ON a.id=b.k WHERE k>=1 AND b.name LIKE 't%'",
                     "SELECT a.id, title, count(*) AS n FROM a JOIN b ON b.k=a.id GROUP BY a.id,title "
                     "ORDER BY n DESC, a.id LIMIT 4",
                     "SELECT a.id, sum(b.id), max(b.name) FROM a JOIN b ON a.id=b.k GROUP BY a.id ORDER BY a.id",
                     "SELECT count(*) FROM a JOIN b ON a.id=b.id WHERE b.id IS NULL",
                     "SELECT a.id, b.id FROM a JOIN b ON a.id=b.id ORDER BY a.id",
                     "SELECT x.id, y.title FROM a x JOIN a y ON x.id=y.id ORDER BY x.id",
                     "SELECT a.id FROM a JOIN b ON a.id=b.k LIMIT 0")
        sql = "SELECT y.name FROM b y JOIN a x ON x.id=y.k WHERE x.id=? ORDER BY y.id LIMIT ?"
        self.assertEqual(self.cli(sql, "1", "1"), '["two"]\n')
        run = subprocess.run([BINARY, self.file, "--stats", sql, "1", "1"],
                             capture_output=True, text=True, check=True)
        schema, left, right = run.stderr.splitlines()
        for root, stats in zip((1, 3, 2), (schema, left, right)):
            self.assertTrue(stats.startswith(f"root={root} "))
        self.assertIn("records_decoded=1", right)

    def test_offset_join(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, k INTEGER);
                       INSERT INTO a VALUES(-4,1),(-3,1),(1,2),(2,1),(4,0),(5,NULL),
                         (9007199254740992,2),(9007199254740993,2),
                         (9223372036854775806,3),(9223372036854775807,3);""")
        for expr in ("x.id=y.id+1", "y.id=x.id+1", "x.id+1=y.id", "y.rowid+1==x._rowid_",
                     "x.id-1=y.id", "x.id=y.id-1", "y.id=x.id + -1", "y.id=x.id+9223372036854775807"):
            for kind in ("JOIN", "LEFT JOIN"):
                source = f" FROM a x {kind} a y ON {expr}"
                self.compare("SELECT x.*,y.*" + source + " ORDER BY x.id",
                             "SELECT x.id,y.k" + source + " WHERE y.id IS NULL ORDER BY x.id",
                             "SELECT count(*)" + source + " WHERE x.id>0",
                             "SELECT x.id,y.id" + source + " ORDER BY x.id DESC LIMIT 3 OFFSET 1")
        self.assertEqual(self.cli("SELECT x.id,y.id FROM a x LEFT JOIN a y ON x.id=y.id+? "
                                  "WHERE x.id=? LIMIT ?", "3", "4", "1"), "[4,1]\n")
        for expr in ("x.id+1=x.id", "x.k=y.id+1", "x.id=y.k+1", "x.id=y.id+1+1",
                     "y.id+1=x.id+1", "x.id=1+y.id", "x.id=y.id+1.5", "x.id=y.id+x.id"):
            self.cli("SELECT x.id FROM a x JOIN a y ON " + expr, error=True)

    def test_offset_probes(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER);
                       WITH RECURSIVE s(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM s WHERE x<500)
                       INSERT INTO t SELECT x,x%5 FROM s;""", 512)

        def reads(expr, where, decoded, mode="LEFT"):
            sql = (f"SELECT a.id,b.id FROM t a {mode} JOIN t b ON {expr} "
                   f"WHERE {where} ORDER BY a.id,b.id")
            self.compare(sql)
            run = subprocess.run([BINARY, self.file, "--stats", sql], check=True, capture_output=True, text=True)
            visits = run.stderr.splitlines()[1:]
            self.assertEqual([int(s.split("records_decoded=")[1]) for s in visits], decoded, sql)

        for mode in ("INNER", "LEFT"):
            for expr in ("b.id=a.id-1", "a.id=b.id+1", "a.id+ -1=b.id", "b.id- -1=a.id"):
                reads(expr, "a.id BETWEEN 10 AND 20 AND a.k IS DISTINCT FROM b.k", [11, 11], mode)
                reads(expr, "a.id BETWEEN 1 AND 64", [64, 63], mode)
                reads(expr, "a.id BETWEEN 1 AND 65", [65, 64], mode)
                reads(expr, "a.id BETWEEN 120.25 AND 289.5 AND (b.id=140 OR a.k>1)", [169, 169], mode)
                reads(expr, "a.id=5 OR a.id=12", [500, 499], mode)
                reads(expr, "a.id BETWEEN 5 AND 3", [0, 0], mode)
            for where, decoded in (
                ("a.id>=10 AND a.id<=20", [11, 11]),
                ("a.id<=20.5 AND (a.k=1 OR b.k=2) AND a.id>9.5", [11, 11]),
                ("a.id>=10 AND a.id<=20 AND a.id>12 AND a.id<16", [3, 3]),
                ("a.id>=10 AND a.k=1 AND a.id<=20", [11, 2]),
                ("a.id>=10 AND a.id<10", [0, 0]),
                ("a.id>498 AND a.id>499 AND a.id<9223372036854775807", [1, 1]),
                ("a.id BETWEEN 10 AND 20 AND a.id IN (1,10,11,12,12,NULL,30)", [3, 3]),
                ("a.id IN (3,4,5,NULL) AND a.id IN (5,4,2,NULL) AND a.id>4", [1, 1]),
                ("a.id<=3 AND a.id IN (1.0,2.5,3,NULL)", [3, 2]),
                ("a.id<=3 AND a.id IN (NULL)", [0, 0]),
                ("a.id>497 AND a.id NOT IN (499,NULL)", [3, 3]),
                ("a.id>495 AND NOT (a.id>497 OR b.id=497)", [5, 5]),
                ("a.id>495 AND (a.id<497 OR b.k=4)", [5, 5]),
            ):
                reads("b.id=a.id-1", where, decoded, mode)
            reads("a.id+1=b.id", "a.id BETWEEN 499 AND 500", [2, 1], mode)
            reads("a.id=b.id-1", "a.id=2", [1, 500], mode)
        # WHERE cannot discard a true ON match on the nullable side
        # and accidentally replace it with a synthetic NULL.
        both = "a.id>30 AND a.id<=40 AND b.id IN (9,33,39,NULL)"
        reads("b.id=a.id+1", both, [10, 2], "INNER")
        reads("b.id=a.id+1", both, [10, 10], "LEFT")
        reads("b.id=a.id+1", "a.id>30 AND a.id<=40 AND b.id IS NULL", [10, 10])
        reads("b.id=a.id+1", "a.id<=10 AND b.id>=4 AND b.id<6", [10, 2], "INNER")
        for mode in ("RIGHT", "FULL"):
            reads("a.id=b.id+1", "a.id BETWEEN 2 AND 5 OR a.id IS NULL", [500, 500], mode)

    def test_join_range_boundaries(self):
        ids = [-2**63, -2**63 + 1, 2**63 - 2, 2**63 - 1]
        ids += [base + delta for base in (-2**53, 0, 2**53) for delta in (-1, 0, 1)]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY)", rows=[(i,) for i in ids])
        for pred in ("a.id>=-9223372036854775808 AND a.id<-9223372036854775806",
                     "a.id>9223372036854775805 AND a.id<9223372036854775808.0",
                     "a.id>9007199254740992.0 AND a.id<=9007199254740993",
                     "a.id>=-9007199254740993 AND a.id<-9007199254740992.0",
                     "a.id<=9223372036854775807 AND a.id>9223372036854775807",
                     "a.id>=-9223372036854775808 AND a.id<-9223372036854775808",
                     "a.id IN (-1,0,1,NULL) AND a.id>-0.5 AND a.id<0.5"):
            self.compare(f"SELECT a.id,b.id FROM t a LEFT JOIN t b ON b.id=a.id+1 WHERE {pred} ORDER BY a.id")

    def test_offset_join_boundaries(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY);
                       INSERT INTO a VALUES(-9223372036854775808),(-9223372036854775807),
                           (-1),(0),(1),(9223372036854775807);""")
        for expr in ("x.id=y.id+1", "x.id+1=y.id", "x.id=y.id+9223372036854775807",
                     "x.id- -9223372036854775808=y.id", "x.id=y.id- -9223372036854775808"):
            self.compare("SELECT x.id,y.id FROM a x LEFT JOIN a y ON " + expr + " ORDER BY x.id")
        # SQLite can round an underflowing difference back to INT64_MIN.
        # Do not silently turn that into an absent neighbor.
        for expr in ("x.id=y.id-1", "x.id-1=y.id", "x.id=y.id + -1"):
            self.assertIn("underflow", self.cli("SELECT x.id FROM a x LEFT JOIN a y ON " + expr, error=True))
        # The smaller right rowid would be discarded by an inverse seek.
        self.assertIn("underflow", self.cli("SELECT x.id FROM a x LEFT JOIN a y ON x.id=y.id-1 "
                                           "WHERE x.id=1", error=True))
        self.compare("SELECT x.id,y.id FROM a x LEFT JOIN a y ON y.id=x.id+1 "
                     "WHERE x.id=9223372036854775807",
                     "SELECT x.id,y.id FROM a x LEFT JOIN a y ON y.id=x.id- -9223372036854775808 "
                     "WHERE x.id=-9223372036854775808")

    def test_left_join(self):
        self.compare("SELECT * FROM a LEFT JOIN b ON a.id=b.k ORDER BY 1,6",
                     "SELECT b.*, a.title FROM a JOIN b ON a.id=b.k ORDER BY 3",
                     "SELECT a.*, b.* FROM a LEFT JOIN b ON a.id=b.k ORDER BY a.id, b.id",
                     "SELECT DISTINCT a.id, title FROM a LEFT JOIN b ON a.id=b.k ORDER BY 1",
                     "SELECT DISTINCT b.name FROM a LEFT JOIN b ON a.id=b.k ORDER BY 1 DESC LIMIT 3",
                     "SELECT a.id, count(DISTINCT b.k) FROM a LEFT JOIN b ON a.id=b.k GROUP BY 1 ORDER BY 1",
                     "SELECT a.id,b.id,name FROM a LEFT JOIN b ON a.id=b.k ORDER BY a.id,b.id",
                     "SELECT name,num FROM b LEFT OUTER JOIN a ON a.id=b.k ORDER BY b.id DESC",
                     "SELECT a.id, count(*), count(b.id), sum(b.id) FROM a LEFT JOIN b ON b.k=a.id "
                     "GROUP BY a.id ORDER BY a.id",
                     "SELECT b.id,a.title FROM b LEFT JOIN a ON a.id=b.k WHERE a.id IS NULL ORDER BY b.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k WHERE b.k IS NULL ORDER BY a.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k WHERE b.name IS NOT NULL ORDER BY a.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k WHERE b.id=7 OR a.id=6 ORDER BY a.id",
                     "SELECT a.id,b.name FROM a LEFT JOIN b ON a.id=b.k WHERE a.id>=1 ORDER BY b.id DESC LIMIT 3 OFFSET 1",
                     "SELECT b.id, a.num FROM b LEFT JOIN a ON b.k=a.id WHERE a.id=1 ORDER BY b.id",
                     "SELECT a.id, b.name FROM a LEFT JOIN b ON a.id=b.id ORDER BY a.id DESC LIMIT 4",
                     "SELECT x.id, y.id FROM b x LEFT JOIN b y ON y.id=x.k ORDER BY x.id",
                     "SELECT count(1) FROM a LEFT JOIN b ON a.id=b.k",
                     "SELECT count(*) FROM b LEFT JOIN a ON a.id=b.k WHERE a.id IS NULL",
                     "SELECT a.title FROM a LEFT JOIN b ON a.id=b.k LIMIT 0",
                     "SELECT a.rowid,b._rowid_ FROM a LEFT JOIN b ON b.oid=a.rowid ORDER BY a.rowid")
        # A right-hand WHERE test must not create an unmatched row by
        # removing a real match before evaluating ON.
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY);
                       CREATE TABLE b(k INTEGER, rowid TEXT);
                       INSERT INTO a VALUES(1),(2),(3);
                       INSERT INTO b VALUES (1, 'a'),(2, NULL);""")
        self.compare("SELECT a.id,b.rowid FROM a LEFT JOIN b ON b.k=a.id WHERE b.rowid IS NULL ORDER BY a.id",
                     "SELECT a.id,b.rowid FROM a LEFT JOIN b ON b.k=a.id WHERE b.rowid LIKE 'a%' ORDER BY a.id")
        self.cli("SELECT b.oid FROM a LEFT JOIN b ON b.k=a.id", error=True)

    def test_empty_and_invalid_references(self):
        self.create("CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER); INSERT INTO a VALUES (1)")
        self.compare("SELECT a.id,b.k FROM a LEFT JOIN b ON a.id=b.k",
                     "SELECT a.id,b.k FROM b LEFT JOIN a ON a.id=b.k")
        self.create("CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);"
                    "INSERT INTO a VALUES (1); INSERT INTO b VALUES(1.5)")
        for sql in ("SELECT a.id FROM a LEFT JOIN b ON b.k=a.id", "SELECT a.id FROM b LEFT JOIN a ON b.k=a.id"):
            self.assertIn("integer", self.cli(sql, error=True))

    def test_exists_filters(self):
        for negative in ("", "NOT "):
            for condition in ("b.k=a.id", "a.id==b.k AND b.name LIKE 't%'",
                              "b.id BETWEEN 2 AND 10 AND k=a.id", "b.k=a.rowid AND (b.id=5 OR b.id=7)",
                              "a.id=b.k AND b.k IS NULL", "b.k=a.id AND 0", "b.id=1", "b.id>100"):
                query = f"SELECT a.id,title,num FROM a WHERE {negative}EXISTS (SELECT 1 FROM b WHERE {condition})"
                self.compare(query + " ORDER BY a.id", query + " ORDER BY title DESC LIMIT 2 OFFSET 1")
            self.compare(f"SELECT count(*) FROM a WHERE {negative}EXISTS(SELECT * FROM b)",
                         f"SELECT count(*) FROM a WHERE {negative}EXISTS(SELECT NULL FROM b WHERE b.k=a.id)",
                         f"SELECT DISTINCT b.k FROM b WHERE {negative}EXISTS(SELECT a.title FROM a WHERE a.id=b.k) ORDER BY 1",
                         f"SELECT b.k,count(*) FROM b WHERE {negative}EXISTS(SELECT 1 FROM a WHERE b.k=a.id) GROUP BY b.k ORDER BY 1",
                         f"SELECT x.id FROM b x WHERE {negative}EXISTS(SELECT 1 FROM b y WHERE x.k=y.k) ORDER BY x.id",
                         f"SELECT x.id FROM b x WHERE {negative}EXISTS(SELECT 1 FROM b y WHERE y.k=x.id) ORDER BY x.id LIMIT 0")
        self.assertEqual(self.cli("SELECT x.id FROM a x WHERE EXISTS (SELECT 1 FROM b y "
                                  "WHERE y.name LIKE ? AND x.id=y.k) ORDER BY x.id LIMIT ? OFFSET ?",
                                  "text:t%", "1", "1"), "[5]\n")

    def test_django_exists(self):
        # LIMIT 1 asks for one witness per outer row, including on a covering
        # index. NULLs, duplicates and keys at both signed limits precede it.
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("CREATE INDEX bk ON b(k DESC)")
        for hint in ("NOT INDEXED", "INDEXED BY bk"):
            for negative in ("", "NOT "):
                prefix = f"SELECT a.id FROM a WHERE {negative}EXISTS ("
                suffix = f" FROM b u {hint} WHERE u.k=(a.id) LIMIT 1) ORDER BY a.id"
                self.compare(prefix + 'SELECT 1 AS "a"' + suffix, prefix + "SELECT NULL AS flag" + suffix)
                sql = prefix + 'SELECT ? AS "a"' + suffix
                with closing(sqlite3.connect(self.file)) as db:
                    expected = [list(r) for r in db.execute(sql, (None,))]
                self.assertEqual([json.loads(r) for r in self.cli(sql, "null").splitlines()], expected)
        for projection, inner, args in (("?", "?", ("text:unused", "4", "2")),
                                        ("?2", "?1", ("4", "text:unused", "2"))):
            sql = (f"SELECT a.id FROM a WHERE EXISTS (SELECT {projection} AS flag FROM b u "
                   f"WHERE u.id>{inner} AND (a.id)=u.k LIMIT 1) ORDER BY a.id LIMIT ?")
            self.assertEqual(self.cli(sql, *args), "[1]\n[5]\n")
            self.cli(sql, *args[:-1], error=True)
        self.compare("SELECT a.id FROM a WHERE EXISTS (SELECT 1 AS flag FROM b LIMIT 1) ORDER BY a.id",
                     "SELECT a.id FROM a WHERE a.id IN (SELECT k FROM b u WHERE u.k=(a.id)) ORDER BY a.id")

    def test_django_exists_rejections(self):
        sql = "SELECT a.id FROM a WHERE EXISTS (SELECT {} FROM b u WHERE {}{})"
        self.cli(sql.format("? AS flag", "u.k=(a.id)", " LIMIT 1"), error=True)
        for suffix in (" LIMIT 0", " LIMIT 1 OFFSET 1", " LIMIT 1,1", " LIMIT 1-1", " LIMIT 1.5"):
            self.cli(sql.format("1 AS flag", "u.k=(a.id)", suffix), error=True)
        for projection, condition in (("* AS flag", "u.k=a.id"), ("1 AS false", "false"),
                                      ("1", "u.k=(a.id+1)"), ("1", "u.k=(a.id) OR u.id=1"),
                                      ("1", "u.k=(a.nope)"), ("1", "u.k=(a.id) AND u.id=(a.id)")):
            self.cli(sql.format(projection, condition, " LIMIT 1"), error=True)

    def test_exists_nulls_and_rejections(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, k INTEGER);
                       CREATE TABLE b(id INTEGER PRIMARY KEY, k INTEGER);
                       INSERT INTO a VALUES(1,NULL),(2,0),(3,-1),(4,9223372036854775807);
                       INSERT INTO b VALUES(1,NULL),(2,0),(3,0),(4,9223372036854775807);""")
        for where in ("NOT EXISTS(SELECT 1 FROM b WHERE b.k=a.k)", "k NOT IN (SELECT k FROM b)",
                      "EXISTS(SELECT 1 FROM b WHERE b.k=a.k)", "k IN (SELECT k FROM b)",
                      "NOT EXISTS(SELECT 1 FROM b WHERE b.k IS NULL AND b.k=a.k)",
                      "EXISTS(SELECT 1 FROM b WHERE b.k IS NULL)"):
            self.compare(f"SELECT id,k FROM a WHERE {where} ORDER BY id")
        self.assertEqual(self.cli("SELECT id FROM a WHERE NOT EXISTS(SELECT 1 FROM b WHERE b.k=a.k) ORDER BY id"),
                         "[1]\n[3]\n")
        for inner in ("SELECT nope FROM b", "SELECT COUNT(*) FROM b", "SELECT 1 FROM b WHERE b.k=nope.k",
                      "SELECT 1 FROM b WHERE b.k=a.nope", "SELECT 1 FROM b WHERE b.k=a.id OR b.id=1",
                      "SELECT 1 FROM b WHERE b.k=a.id AND b.id=a.k", "SELECT 1 FROM b WHERE a.id=b.k LIMIT 0",
                      "SELECT 1 FROM b a WHERE a.k=a.id", "SELECT 1 FROM b WHERE b.id>a.id"):
            self.cli(f"SELECT id FROM a WHERE EXISTS({inner})", error=True)
        self.create("CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);"
                    "INSERT INTO a VALUES(1); INSERT INTO b VALUES(1.5)")
        self.assertIn("integer", self.cli("SELECT id FROM a WHERE EXISTS(SELECT 1 FROM b WHERE b.k=a.id)", error=True))

        self.create('CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b("null" INTEGER);'
                    'INSERT INTO a VALUES(1); INSERT INTO b VALUES(1)')
        base = "SELECT id FROM a WHERE EXISTS(SELECT 1 FROM b WHERE {})"
        for condition in ("a.id=NULL", "NULL=a.id", "a.id=(NULL)", "(NULL)=a.id"):
            self.cli(base.format(condition), error=True)
        self.compare(base.format('a.id=b."null"'), base.format('"null"=a.id'), base.format('a.id=(b."null")'))

    def test_exists_indexes(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, k INTEGER, payload TEXT);
                       CREATE TABLE b(id INTEGER PRIMARY KEY, k INTEGER, payload TEXT);
                       CREATE INDEX ai ON a(k);
                       CREATE INDEX bi ON b(k);
                       CREATE INDEX partial ON b(k) WHERE k>0;
                       WITH RECURSIVE n(i) AS (SELECT -100 UNION ALL SELECT i+1 FROM n WHERE i<500)
                       INSERT INTO a SELECT i, i%3, printf('%0300d',i) FROM n;
                       INSERT INTO b SELECT id,CASE WHEN id%7!=0 THEN id/2 END,payload FROM a;""", 512)
        for left, right in (("", ""), ("NOT INDEXED", "NOT INDEXED"), ("INDEXED BY ai", "INDEXED BY bi"),
                            ("INDEXED BY ai", "NOT INDEXED"), ("NOT INDEXED", "INDEXED BY bi")):
            for neg in ("", "NOT "):
                query = f"SELECT count(*) FROM a {left} WHERE {neg}EXISTS(SELECT NULL FROM b {right} WHERE a.id=b.k)"
                self.compare(query, query + " LIMIT 0", query + " LIMIT 1 OFFSET 1")
        self.compare("SELECT id FROM a WHERE NOT EXISTS(SELECT 1 FROM b INDEXED BY bi WHERE k=a.id) ORDER BY id",
                     "SELECT count(*) FROM a WHERE EXISTS(SELECT 1 FROM b WHERE b.k=a.id AND b.id!=0)",
                     "SELECT count(*) FROM a WHERE EXISTS(SELECT 1 FROM b WHERE b.k=a.id AND 0)",
                     "SELECT count(*) FROM a WHERE EXISTS(SELECT 1 FROM b WHERE b.k=a.k)")
        for query in ("SELECT count(*) FROM a WHERE EXISTS(SELECT 1 FROM b INDEXED BY partial WHERE b.k=a.id)",
                      "SELECT id FROM a INDEXED BY ai WHERE EXISTS(SELECT 1 FROM b WHERE b.k=a.id)",
                      "SELECT count(*) FROM a WHERE EXISTS(SELECT 1 FROM b INDEXED BY bi WHERE b.k=a.id AND b.id>3)",
                      "SELECT count(*) FROM a WHERE EXISTS(SELECT 1 FROM b INDEXED BY bi)",
                      "SELECT count(*) FROM a INDEXED BY ai WHERE EXISTS(SELECT 1 FROM b WHERE b.k=a.k)"):
            self.cli(query, error=True)

    def test_descending_exists(self):
        self.create("""CREATE TABLE jobs(pk INTEGER PRIMARY KEY, priority INTEGER, title TEXT);
                       CREATE INDEX queue ON jobs(priority DESC);
                       CREATE INDEX hot ON jobs(priority DESC) WHERE priority>0;
                       INSERT INTO jobs VALUES(-9223372036854775808,NULL,'x'),(9223372036854775807,2,'y');
                       WITH RECURSIVE n(i) AS (VALUES(-500) UNION ALL SELECT i+1 FROM n WHERE i<500)
                       INSERT INTO jobs SELECT i,CASE WHEN i%7<>0 THEN i%23 END,printf('%0300d',i) FROM n;""", 512)
        for neg in ("", "NOT "):
            for outer in ("", "NOT INDEXED", "INDEXED BY queue"):
                for inner in ("", "NOT INDEXED", "INDEXED BY queue"):
                    sql = (f"SELECT count(*) FROM jobs a {outer} WHERE {neg}EXISTS "
                           f"(SELECT b.title FROM jobs b {inner} WHERE b.priority=a.pk)")
                    self.compare(sql, sql + " LIMIT 1 OFFSET 1")
            for key in ("pk", "priority"):
                page = (f"SELECT a.pk,a.priority FROM jobs a WHERE {neg}EXISTS "
                        f"(SELECT NULL FROM jobs b INDEXED BY queue WHERE a.{key}=b.priority) "
                        "ORDER BY a.pk LIMIT 17 OFFSET 2")
                self.compare(page, page.replace("INDEXED BY queue", "NOT INDEXED"))
        sql = "SELECT count(*) FROM jobs a WHERE EXISTS (SELECT 1 FROM jobs b {} WHERE b.priority=a.pk{})"
        self.compare(sql.format("", " AND b.title='y'"))
        for hint, extra in (("hot", ""), ("queue", " AND b.title='y'"), ("queue", " AND b.pk>0")):
            self.assertIn("cannot cover EXISTS", self.cli(sql.format("INDEXED BY " + hint, extra), error=True))

        # INTEGER affinity can still store a fractional value. Even a match on the first
        # descending key must not hide an unsupported key later in the same scan.
        self.create("""CREATE TABLE jobs(pk INTEGER PRIMARY KEY, priority INTEGER);
                       CREATE INDEX queue ON jobs(priority DESC);
                       INSERT INTO jobs VALUES(2,2),(3,1.5);""")
        for hint in ("", "INDEXED BY queue", "NOT INDEXED"):
            self.assertIn("stored integer keys", self.cli(sql.format(hint, ""), error=True))

    def test_column_filters(self):
        self.compare("SELECT a.id,b.id FROM a LEFT JOIN b WHERE a.id=b.id OR a.title=b.name ORDER BY a.id,b.id",
                     "SELECT a.id,b.name FROM a LEFT JOIN b ON a.id=b.k WHERE NOT (b.id=a.rowid) ORDER BY a.id,b.id",
                     "SELECT x.title FROM a AS x JOIN b y ON x.id=y.k WHERE x.num<y.id ORDER BY y.id",
                     "SELECT a.title FROM a JOIN b USING(id) WHERE b.k<>id ORDER BY id",
                     "SELECT a.id FROM a WHERE id IN (SELECT k FROM b WHERE b.id>k) ORDER BY id",
                     "SELECT id FROM a WHERE EXISTS(SELECT 1 FROM b WHERE b.k=a.id AND b.id<>k) ORDER BY id",
                     "SELECT count(*) FROM a JOIN b ON a.id=b.k WHERE a.title>=b.name")
        for expr in ("a.id=id", "a.num=b.name", "a.title=a.num", "b.k=z.id", "a.id=missing", "a.id=b.*"):
            self.cli("SELECT a.id FROM a JOIN b WHERE " + expr, error=True)

    def test_negative_filters(self):
        self.compare("SELECT a.id,b.k FROM a LEFT JOIN b ON a.id=b.k WHERE NOT (b.k=1) ORDER BY a.id,b.id",
                     "SELECT a.id,b.k FROM a LEFT JOIN b ON a.id=b.k WHERE NOT b.k IS NULL ORDER BY a.id,b.id",
                     "SELECT id FROM a WHERE id IN (SELECT k FROM b WHERE NOT (id>5 OR k IS NULL)) ORDER BY id",
                     "SELECT id FROM a WHERE NOT EXISTS(SELECT 1 FROM b WHERE b.k=a.id AND NOT id=1) ORDER BY id",
                     "SELECT id FROM a WHERE EXISTS(SELECT 1 FROM b WHERE NOT (k IN (1,NULL))) ORDER BY id")

    def test_membership_collation(self):
        # Turso in-nocase-subquery and in-subquery-collation-mismatch-falls-back.
        self.create("""CREATE TABLE t6(id INTEGER PRIMARY KEY,val TEXT COLLATE NOCASE);
                       INSERT INTO t6 VALUES(1,'hello'),(2,'HELLO'),(3,'world'),(4,'WORLD'),(5,NULL);
                       CREATE TABLE search_vals(v TEXT);
                       INSERT INTO search_vals VALUES('hello'),('world');
                       CREATE TABLE t7(id INTEGER PRIMARY KEY,val TEXT);
                       CREATE INDEX idx_val_nocase_only ON t7(val COLLATE NOCASE);
                       INSERT INTO t7 VALUES(1,'hello'),(2,'HELLO');
                       CREATE TABLE search_vals2(v TEXT);
                       INSERT INTO search_vals2 VALUES('hello');
                       CREATE TABLE words(id INTEGER PRIMARY KEY,v TEXT,n TEXT COLLATE NOCASE,
                                          r TEXT COLLATE RTRIM,b BLOB,u);
                       CREATE INDEX binary_keys ON words(v);
                       CREATE INDEX nocase_keys ON words(n);""")
        values = [None, "", b"", "a", "A", "A ", "a  ", "A\0b", "a\0c", "a\0cd", "É", "é", "雪", "雪",
                  b"\xff", b"a", b"A", 1, 1.0, "1", b"1", 2**63-1, -(2**63), 2**53, 2**53+1, float(2**53)]
        with closing(sqlite3.connect(self.file)) as db:
            db.executemany("INSERT INTO words VALUES(?,?,?,?,?,?)",
                           [(i, v, v, v, v, v) for i, v in enumerate(values)])
            db.commit()
        self.compare(
            "SELECT id, val FROM t6 WHERE val IN (SELECT v FROM search_vals) ORDER BY id",
            "SELECT id FROM t7 WHERE val IN (SELECT v FROM search_vals2) ORDER BY id",
            "SELECT id FROM t7 WHERE val IN (SELECT val FROM t6 WHERE id=1) ORDER BY id",
            "SELECT id FROM t6 WHERE val IN (SELECT val FROM t7 WHERE id=1) ORDER BY id",
            "SELECT id FROM t6 WHERE val NOT IN (SELECT val FROM t7 WHERE id<0) ORDER BY id",
            "SELECT 'tag',count(*) FROM t7 WHERE val IN (SELECT v FROM search_vals)",
            "SELECT DISTINCT val FROM t7 WHERE val IN (SELECT v FROM search_vals) ORDER BY val",
            "SELECT val,count(*) FROM t7 WHERE val IN (SELECT v FROM search_vals) GROUP BY val",
        )
        for lhs, rhs in (("v","n"), ("n","v"), ("r","n"), ("b","u"), ("u","b")):
            for op in ("IN", "NOT IN"):
                for where in ("id<0", "id=0", "id<=3", "id=3", "id=7", "id>=10", "id>=15",
                              "id>=17 AND id<22", "id IN (13,14,21,22,23)", "id=25"):
                    clause = f"FROM words a WHERE a.{lhs} {op} (SELECT b.{rhs} FROM words b WHERE {where})"
                    self.compare(f"SELECT a.id {clause} ORDER BY a.id DESC",
                                 f"SELECT count(*) {clause}",
                                 f"SELECT a.id {clause} ORDER BY a.id LIMIT 3 OFFSET 1")
        for where in ("v IN (SELECT b FROM words)", "b IN (SELECT v FROM words)",
                      "n IN (SELECT id FROM words)", "v IN (SELECT v FROM words q WHERE q.id=words.id)",
                      "v IN (SELECT v FROM words) OR id=1", "v IN (SELECT v FROM words LIMIT 1)"):
            self.cli(f"SELECT id FROM words WHERE {where} LIMIT 0", error=True)

    def test_membership_payload(self):
        # Charge duplicates before dropping them. The NULL stays outside the set.
        self.create("""CREATE TABLE picks(id INTEGER PRIMARY KEY,k BLOB);
                       WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<17)
                       INSERT INTO picks SELECT i,zeroblob(1048576) FROM s;
                       CREATE TABLE items(k BLOB);
                       INSERT INTO items VALUES(zeroblob(1048576)),(NULL),(x'00');""", 65536)
        sql = "SELECT count(*) FROM items WHERE k IN (SELECT k FROM picks WHERE id<=17)"
        self.compare(sql.replace("<=17", "<=16"), sql + " LIMIT 0")
        self.assertIn("subquery payload limit", self.cli(sql, error=True))

    def test_integer_membership(self):
        self.compare("SELECT a.id FROM a WHERE a.id IN (SELECT b.k FROM b) ORDER BY a.id",
                     "SELECT title FROM a WHERE id NOT IN (SELECT k FROM b) ORDER BY id",
                     "SELECT title FROM a WHERE id NOT IN (SELECT k FROM b WHERE k IS NOT NULL) ORDER BY id",
                     "SELECT title FROM a WHERE id IN (SELECT k FROM b WHERE id=10) ORDER BY id",
                     "SELECT id FROM b WHERE k NOT IN (SELECT id FROM a WHERE id IS NULL) ORDER BY id",
                     "SELECT b.k,b.name FROM b WHERE b.k IN (SELECT id FROM a WHERE id>=1) ORDER BY b.id DESC",
                     "SELECT count(*) FROM b WHERE k NOT IN (SELECT id FROM a)",
                     "SELECT count(*) FROM b WHERE k IN (SELECT id FROM a WHERE title LIKE 'a%')",
                     "SELECT DISTINCT k FROM b WHERE k IN (SELECT id FROM a) ORDER BY 1 DESC",
                     "SELECT k,count(*) FROM b WHERE k IN (SELECT id FROM a) GROUP BY k ORDER BY k",
                     "SELECT name FROM b WHERE k IN (SELECT id FROM b) ORDER BY id DESC LIMIT 2 OFFSET 1",
                     "SELECT b.id FROM b WHERE rowid IN (SELECT rowid FROM a) ORDER BY b.id",
                     "SELECT id FROM a WHERE id IN (SELECT k FROM b) LIMIT 0")
        sql = "SELECT id FROM a WHERE id IN (SELECT k FROM b WHERE id>?) ORDER BY id LIMIT ? OFFSET ?"
        self.assertEqual(self.cli(sql, "1", "1", "1"), "[5]\n")
        run = subprocess.run([BINARY, self.file, "--stats", sql, "1", "1", "1"], text=True,
                             capture_output=True, check=True)
        self.assertEqual([line.split()[0] for line in run.stderr.splitlines()], ["root=1", "root=3", "root=2"])
        for bad in ("SELECT id FROM a WHERE id IN (SELECT title FROM a)",
                    "SELECT id FROM a WHERE title IN (SELECT k FROM b)",
                    "SELECT id FROM a WHERE id IN (SELECT k,id FROM b)",
                    "SELECT id FROM a WHERE id IN (SELECT k FROM b WHERE k>a.id)",
                    "SELECT id FROM a WHERE id IN (SELECT a.id FROM b)",
                    "SELECT id FROM a WHERE id IN (SELECT k FROM b LIMIT 1)",
                    "SELECT id FROM a WHERE id IN (SELECT k FROM b) OR id=1"):
            self.cli(bad, error=True)

    def test_sqlalchemy_joined_exists(self):
        # Three SQLAlchemy shapes. A witness qualifies every joined row
        # with that key. A missing right row cannot supply an equality.
        select = "SELECT a.id AS parent, x.name AS child FROM a "
        inner = "JOIN b AS x ON a.id=x.k WHERE "
        outer = "LEFT OUTER " + inner
        order = " ORDER BY a.id,x.id"
        self.compare(select + inner + "NOT (EXISTS (SELECT ? FROM b WHERE a.id=b.k AND b.name=?))" + order,
                     params=[None, "two"])
        self.compare(select + outer + "NOT (EXISTS (SELECT ? FROM b WHERE x.k=b.k))" + order,
                     params=[1])
        self.compare("SELECT a.id AS parent, x.id AS item, x.name AS child FROM a " + inner +
                     "EXISTS (SELECT ? FROM b WHERE a.id=b.k AND b.name LIKE ? AND b.id=?)" + order,
                     params=[1, "t%", 2])

    def test_wagtail_nested_exists(self):
        # On Turso's parent/child fixture, parent 2 has children but
        # none in the requested subset. Parent 3 has no children at all.
        self.create((ROOT / "third_party/turso/in-correlated-subquery.sql").read_text())
        inner = "v.id IN (SELECT f.id FROM tc f WHERE (f.val=10 AND (f.id=1 OR f.id=2)))"
        self.compare(f"SELECT v.parent_id FROM sc v WHERE {inner} ORDER BY v.id",
                     "SELECT x.id FROM tc x WHERE NOT EXISTS (SELECT 1 AS flag FROM sc v "
                     "WHERE v.parent_id=(x.id) LIMIT 1) ORDER BY x.id")
        nested = ("SELECT x.id FROM tc x WHERE NOT EXISTS (SELECT 1 AS flag FROM sc v "
                  f"WHERE ({inner} AND v.parent_id=(x.id)) LIMIT 1) ORDER BY x.id")
        self.compare(nested, nested.replace("NOT EXISTS", "EXISTS"))
        self.assertEqual(self.cli(nested), "[2]\n[3]\n")

        # Wagtail selects the next active task without an approved or
        # skipped state for this workflow. Include states from other runs.
        self.create("""CREATE TABLE task(id INTEGER PRIMARY KEY,name VARCHAR(255),kind INTEGER,active BOOL);
            CREATE TABLE link(id INTEGER PRIMARY KEY,sort_order INTEGER,workflow_id INTEGER,task_id INTEGER);
            CREATE TABLE state(id INTEGER PRIMARY KEY,task_id INTEGER,run_id INTEGER,status VARCHAR(50));
            INSERT INTO task VALUES(1,'review',7,1),(2,'check',7,1),(3,'sign',7,0),(4,'vote',7,1),
                                   (5,'publish',8,1),(6,'hold',7,NULL),(7,'reject',8,1);
            INSERT INTO link VALUES(1,1,4,1),(2,2,4,2),(3,3,4,3),(4,4,4,4),(5,6,4,5),(6,0,5,4),
                                   (7,0,4,6),(8,5,4,7);
            INSERT INTO state VALUES(1,1,8,'approved'),(2,2,8,'skipped'),(3,4,8,'rejected'),
                                    (4,4,9,'approved'),(5,1,8,'approved'),(6,NULL,8,'approved'),
                                    (7,7,8,NULL);
            CREATE INDEX status_tasks ON state(task_id);
            CREATE INDEX active_tasks ON task(active);""")
        where = ("(t.active AND w.workflow_id=? AND NOT (EXISTS (SELECT ? AS flag FROM state v "
                 "WHERE (v.id IN (SELECT f.id FROM state f WHERE (f.run_id=? AND "
                 "(f.status=? OR f.status=?))) AND v.task_id=(t.id)) LIMIT 1)))")
        source = " FROM task t INNER JOIN link w ON (t.id=w.task_id) WHERE "
        query = "SELECT t.id,t.name,t.kind,t.active" + source + where + " ORDER BY w.sort_order ASC LIMIT ?"
        for run in (8, 9, 10):
            for limit in (0, 1, 10):
                args = [4, None, run, "approved", "skipped", limit]
                self.compare(query, query.replace("NOT (EXISTS", "(EXISTS"), params=args)
            self.compare("SELECT count(*)" + source + where, params=args[:-1])
        run = subprocess.run([BINARY, self.file, "--stats", query, "4", "1", "8",
                              "text:approved", "text:skipped", "1"], text=True, capture_output=True, check=True)
        self.assertEqual(run.stdout, '[4,"vote",7,1]\n')
        # One independent set scan, then one scan for witnesses, then the join.
        self.assertEqual([line.split()[0] for line in run.stderr.splitlines()],
                         ["root=1", "root=4", "root=4", "root=2", "root=3"])

    def test_nested_exists_limits_and_nulls(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, k INTEGER);
            CREATE TABLE b(id INTEGER PRIMARY KEY, v INTEGER, k INTEGER);
            CREATE TABLE c(v INTEGER);
            INSERT INTO a VALUES(1,1),(2,2),(3,3),(4,NULL),(5,4),(6,6);
            INSERT INTO b VALUES(1,20,1),(2,30,1),(3,20,2),(4,NULL,3),(5,10,NULL);
            CREATE INDEX cv ON c(v DESC);""", 512)
        for state in ("empty", "duplicates", "nulls"):
            with closing(sqlite3.connect(self.file)) as db:
                if state == "duplicates":
                    db.execute("INSERT INTO c VALUES(10),(20),(20)")
                if state == "nulls":
                    # SQLite 3.53 can miss a NULL in a descending NOT IN
                    # index, even when the subquery says NOT INDEXED.
                    db.execute("DROP INDEX cv")
                    db.execute("INSERT INTO c VALUES(NULL)")
                db.commit()
            for exists in ("EXISTS", "NOT EXISTS"):
                for member in ("IN", "NOT IN"):
                    cond = f"{exists} (SELECT 1 FROM b WHERE b.k=a.k AND b.v {member} (SELECT v FROM c))"
                    self.compare(f"SELECT a.id FROM a WHERE {cond} ORDER BY a.id",
                                 f"SELECT count(*) FROM a WHERE {cond}",
                                 f"SELECT a.id FROM a WHERE {cond} ORDER BY a.id DESC LIMIT 2 OFFSET 1",
                                 f"SELECT a.id FROM a WHERE {cond.replace('FROM c', 'FROM c NOT INDEXED')} "
                                 "ORDER BY a.id")
        # The correlation slot on the right is neither projected nor the
        # join key. Missing right rows and stored NULLs cannot witness equality.
        cond = "EXISTS (SELECT 1 FROM b x WHERE (x.v IN (SELECT v FROM c) AND x.k=r.k) LIMIT ?)"
        join = " FROM a l LEFT JOIN b r ON l.id=r.id WHERE "
        self.compare("SELECT l.id" + join + cond + " ORDER BY 1",
                     "SELECT l.id" + join + "NOT (" + cond + ") ORDER BY 1",
                     "SELECT count(*)" + join + "NOT (" + cond + ")", params=[1])
        self.compare("SELECT l.id" + join + cond.replace("r.k", "r.rowid") + " ORDER BY 1",
                     "SELECT l.id" + join + cond + " AND r.v ORDER BY 1",
                     "SELECT l.id" + join + "r.v AND " + cond + " ORDER BY 1", params=[1])
        # A literal or alias with the same spelling must not send ordinary
        # comparisons and disjunctions through the EXISTS parser.
        self.compare("SELECT l.id" + join + "(l.id=? OR r.k IS NULL) AND 'EXISTS ('='EXISTS (' ORDER BY 1",
                     'SELECT l.id FROM a l JOIN b "exists" ON l.id="exists".id '
                     'WHERE ("exists".id=? OR "exists".v IS NULL) ORDER BY 1', params=[1])
        for limit in (0, 2, "null", "text:1"):
            self.cli("SELECT l.id" + join + cond, str(limit), error=True)
        for bad in ("x.v IN (SELECT v FROM c) OR x.k=r.k",
                    "x.v IN (SELECT v FROM c WHERE c.v=x.v) AND x.k=r.k",
                    "x.v IN (SELECT v FROM c WHERE c.v=l.k) AND x.k=r.k",
                    "x.v IN (SELECT v FROM c) AND x.k=r.k AND x.id=l.id",
                    "x.v IN (SELECT v FROM c) AND x.v IN (SELECT v FROM c) AND x.k=r.k"):
            self.cli("SELECT l.id" + join + f"EXISTS (SELECT 1 FROM b x WHERE ({bad}))", error=True)
        self.cli("SELECT l.id" + join + cond + " OR r.id=1", "1", error=True)
        self.cli("SELECT l.id" + join + "(l.id=1 AND " + cond + ") OR r.id=1", "1", error=True)
        self.cli("SELECT l.id" + join + cond.replace("r.k", "r.missing"), "1", error=True)
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("DELETE FROM c")
            db.execute("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<65537)"
                       " INSERT INTO c SELECT 20 FROM n")
            db.commit()
        sql = "SELECT l.id" + join + cond
        self.assertIn("row limit", self.cli(sql, "1", error=True))
        self.assertEqual(self.cli(sql + " LIMIT 0", "1"), "")
        self.assertEqual(self.cli("SELECT r.id FROM a r WHERE " + cond + " LIMIT 0", "1"), "")

    def test_long_in_parameters(self):
        self.create((ROOT / "third_party/turso/in-correlated-subquery.sql").read_text())
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("CREATE INDEX parent ON sc(parent_id)")
        for size in (64, 65, 164, 256, 257, 500):
            marks = ",".join("?" * size)
            keys = [7] * (size-4) + [2, None, 1, 2]
            self.compare(f"SELECT sc.id,sc.parent_id,sc.val FROM sc WHERE (sc.val=? AND sc.parent_id IN ({marks}))",
                         params=[20, *keys])
            self.compare("SELECT tc.id AS p,sc.id AS child FROM tc INNER JOIN sc ON (tc.id=sc.parent_id) "
                         f"WHERE sc.id IN ({marks}) ORDER BY tc.id ASC,sc.id ASC,1 ASC",
                         f"SELECT id FROM tc WHERE id IN ({marks}) ORDER BY id DESC",
                         f"SELECT count(*) FROM tc WHERE NOT (id NOT IN ({marks}))",
                         f"SELECT count(*) FROM tc WHERE id NOT IN ({marks})",
                         f"SELECT parent_id FROM sc INDEXED BY parent WHERE parent_id IN ({marks}) "
                         "ORDER BY parent_id DESC LIMIT 2 OFFSET 1", params=keys)
            self.compare(f"SELECT id FROM tc WHERE id NOT IN ({marks}) AND val>? ORDER BY id",
                         params=[1] * size + [20])
        self.compare("SELECT id FROM tc WHERE id IN (" + ",".join(["?1"]*500) + ")", params=[3])
        for terms in (["?"]*501, ["?"]*64+["?+0"], ["1"]+["?"]*64, ["?"]*65+["NULL"]):
            sql = "SELECT id FROM tc WHERE id IN (" + ",".join(terms) + ")"
            self.cli(sql, *(["1"]*sql.count("?")), error=True)
        for sql in ("SELECT id IN ({}) FROM tc", "SELECT count(*) FROM tc HAVING count(*) IN ({})"):
            self.cli(sql.format(",".join("?"*65)), *(["1"]*65), error=True)

    def test_correlated_integer_membership(self):
        self.create((ROOT / "third_party/turso/in-correlated-subquery.sql").read_text())
        self.compare("SELECT tc.id FROM tc WHERE tc.val IN (SELECT sc.val FROM sc WHERE sc.parent_id = tc.id) ORDER BY tc.id;",
                     "SELECT tc.id FROM tc WHERE val NOT IN (SELECT val FROM sc WHERE tc.id=parent_id) ORDER BY tc.id",
                     "SELECT count(*) FROM tc x WHERE x.id IN (SELECT y.rowid FROM sc y WHERE x.val=y.val)",
                     "SELECT val FROM tc WHERE id IN (SELECT parent_id FROM sc WHERE sc.id=1 OR sc.id=3) ORDER BY id")
        self.assertEqual(self.cli("SELECT x.id FROM tc x WHERE x.val IN (SELECT y.val FROM sc y "
                                  "WHERE y.id>=? AND x.id=y.parent_id) ORDER BY x.id LIMIT ?", "1", "2"), "[1]\n")
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, g INTEGER, v INTEGER);
                       CREATE TABLE b(id INTEGER PRIMARY KEY, g INTEGER, v INTEGER);
                       INSERT INTO a VALUES(1,1,3),(2,1,NULL),(3,1,2),(4,2,3),(5,2,NULL),
                           (6,3,NULL),(7,4,3),(8,NULL,NULL),(9,NULL,3),(10,2,2);
                       INSERT INTO b VALUES(1,1,2),(2,1,NULL),(3,1,2),(4,2,2),(5,4,NULL),(6,NULL,3);""")
        for neg in ("", "NOT "):
            for term in ("y.g=x.g", "x.g=y.g AND y.v NOT NULL", "y.id>1 AND y.g=x.g",
                         "x.g=y.g AND (y.id=2 OR y.id=6)", "x.id=y.id", "x.rowid=y.g", "x.g=y.rowid"):
                source = f" FROM a x WHERE x.v {neg}IN (SELECT y.v FROM b y WHERE {term})"
                self.compare("SELECT x.id" + source + " ORDER BY 1",
                             "SELECT count(*)" + source, "SELECT DISTINCT g" + source + " ORDER BY g",
                             "SELECT g,count(*)" + source + " GROUP BY g ORDER BY 1",
                             "SELECT *" + source + " ORDER BY id DESC LIMIT 3 OFFSET 1")
            self.compare(f"SELECT id FROM a WHERE id {neg}IN (SELECT g FROM b WHERE g=a.id) ORDER BY id")
        self.assertEqual(self.cli("SELECT id FROM a WHERE v NOT IN (SELECT v FROM b WHERE g=a.g) ORDER BY id"),
                         "[4]\n[6]\n[8]\n[9]\n")
        for term in ("g=a.g OR id=1", "id=1 OR g=a.g", "g=a.g AND v=a.v", "g=a.unknown", "a.g=NULL"):
            self.cli(f"SELECT id FROM a WHERE v IN (SELECT v FROM b WHERE {term})", error=True)

    def test_correlated_rejections(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, v INTEGER, "null" INTEGER);
                       CREATE TABLE b(id INTEGER PRIMARY KEY, v INTEGER, "null" INTEGER);
                       INSERT INTO a VALUES(1,1,1);
                       INSERT INTO b VALUES(1,1.5,1);""")
        for test in ('NULL IN (SELECT "null" FROM b)', 'id IN (SELECT NULL FROM b)',
                     'id IN (SELECT id FROM b WHERE a.v=NULL)', 'id IN (SELECT v FROM b WHERE a.id=b.id)',
                     'id IN (SELECT id FROM b WHERE a.v=b.v)'):
            self.cli(f"SELECT id FROM a WHERE {test}", error=True)
        self.compare('SELECT id FROM a WHERE "null" IN (SELECT "null" FROM b WHERE a.id=b.id)')

    def test_integer_membership_indexes(self):
        for order in ("ASC", "DESC"):
            self.create(f"""CREATE TABLE a(id INTEGER PRIMARY KEY,k INTEGER);
                CREATE TABLE b(id INTEGER PRIMARY KEY,unused TEXT,k INTEGER);
                INSERT INTO a VALUES(-9223372036854775808,NULL),(0,3),(1,0),(2,7),(9223372036854775807,1);
                CREATE INDEX outer_keys ON a(k DESC);
                CREATE INDEX ix ON b(k {order});
                CREATE INDEX partial ON b(k) WHERE k>0;
                CREATE INDEX composite ON b(k,unused);""", 512)
            for state in ("empty", "duplicates", "nulls"):
                with closing(sqlite3.connect(self.file)) as db:
                    if state == "duplicates":
                        db.executescript("""WITH RECURSIVE n(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM n WHERE i<1200)
                            INSERT INTO b SELECT i,'job',i%4 FROM n;
                            INSERT INTO b(k) VALUES(-9223372036854775808),(9223372036854775807);""")
                    if state == "nulls":
                        db.executescript("DELETE FROM b; INSERT INTO b(k) VALUES(NULL),(NULL);")
                for op in ("IN", "NOT IN"):
                    for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                        rhs = f"{op} (SELECT x.k FROM b AS x {hint})"
                        self.compare(f"SELECT id,k FROM a WHERE k {rhs} ORDER BY id",
                                     f"SELECT id FROM a WHERE id {rhs} ORDER BY id DESC LIMIT 3 OFFSET 1",
                                     f"SELECT count(*) FROM a INDEXED BY outer_keys WHERE id {rhs}")
            for body in ("k FROM b INDEXED BY partial", "k FROM b INDEXED BY composite",
                         "k FROM b INDEXED BY absent", "id FROM b INDEXED BY ix",
                         "k FROM b INDEXED BY ix WHERE id>0", "k FROM b INDEXED BY ix WHERE id=a.id"):
                self.assertIn("cannot cover IN", self.cli(f"SELECT id FROM a WHERE id IN (SELECT {body})", error=True))

    def test_membership_null_filters(self):
        for order in ("ASC", "DESC"):
            self.create(f"""CREATE TABLE a(id INTEGER PRIMARY KEY,k INTEGER);
                INSERT INTO a VALUES(1,NULL),(2,0),(3,1),(4,2),(5,8);
                CREATE TABLE b(id INTEGER PRIMARY KEY,label TEXT,k INTEGER);
                CREATE INDEX ix ON b(k {order});
                WITH RECURSIVE n(i) AS (VALUES(0) UNION ALL SELECT i+1 FROM n WHERE i<2048)
                INSERT INTO b SELECT i,'job',CASE WHEN i%5<>0 THEN i%4 END FROM n;""", 512)
            for op in ("IN", "NOT IN"):
                for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                    for guard in ("x.k IS NULL", "x.k IS NOT NULL"):
                        rhs = f"{op} (SELECT x.k FROM b x {hint} WHERE {guard})"
                        sql = f"SELECT id,k FROM a WHERE k {rhs} ORDER BY id"
                        self.compare(sql, f"SELECT count(*) FROM a WHERE id {rhs}")
            for guard in ("label IS NOT NULL", "id IS NULL", "k IS NULL OR id=0", "k IS NOT NULL AND k=a.k"):
                sql = f"SELECT id FROM a WHERE k IN (SELECT k FROM b INDEXED BY ix WHERE {guard})"
                self.assertIn("cannot cover IN", self.cli(sql, error=True))

    def test_not_in_null_index_direction(self):
        # SQLite 3.46.1 and 3.53.1 can return id 1 for the DESC plan alone.
        # Compare with the unindexed database and report any plan difference separately.
        sql = "SELECT id FROM a WHERE k NOT IN (SELECT k FROM b) ORDER BY id"
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY,k INTEGER);
                       INSERT INTO a VALUES(1,1),(2,2),(3,NULL);
                       CREATE TABLE b(k INTEGER); INSERT INTO b VALUES(NULL),(2),(2);""")
        for order in ("", "ASC", "DESC"):
            with closing(sqlite3.connect(self.file)) as db:
                db.execute("DROP INDEX IF EXISTS ix")
                if order:
                    db.execute(f"CREATE INDEX ix ON b(k {order})")
                rows = db.execute(sql).fetchall()
                if not order:
                    self.assertEqual(rows, [])
                elif rows:
                    print(f"NOT IN with NULL: SQLite {sqlite3.sqlite_version} {order} returned {rows}, "
                          "unindexed reference []")
            self.assertEqual(self.cli(sql), "")
            self.assertEqual(self.cli(sql.replace("FROM b", "FROM b NOT INDEXED")), "")
            if order:
                self.assertEqual(self.cli(sql.replace("FROM b", "FROM b INDEXED BY ix")), "")
            self.compare(sql.replace("SELECT k FROM b", "SELECT k FROM b WHERE k IS NOT NULL"),
                         sql.replace("NOT IN", "IN"))

    def test_membership_limits(self):
        self.create("CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);"
                    "INSERT INTO a VALUES(1); INSERT INTO b VALUES(1.25)")
        sql = "SELECT id FROM a WHERE id IN (SELECT k FROM b)"
        self.assertIn("integer", self.cli(sql, error=True))
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("CREATE INDEX ix ON b(k DESC)")
        self.assertIn("stored integer keys", self.cli(sql.replace("FROM b", "FROM b INDEXED BY ix"), error=True))
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);
                       INSERT INTO a VALUES(1);
                       WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<=65536)
                       INSERT INTO b SELECT i FROM n;""")
        for query in (sql, "SELECT id FROM a WHERE id IN (SELECT k FROM b WHERE b.k=a.id)"):
            self.assertIn("limit", self.cli(query, error=True))
            self.compare(query + " LIMIT 0")

        # Charge every entry before discarding NULLs or deduplicating keys.
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY); CREATE TABLE b(k INTEGER);
                       INSERT INTO a VALUES(1);
                       WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<=65536)
                       INSERT INTO b SELECT CASE WHEN i%2=0 THEN 1 END FROM n;
                       CREATE INDEX ix ON b(k DESC);""")
        for neg in ("", "NOT "):
            query = f"SELECT id FROM a WHERE {neg}EXISTS (SELECT 1 FROM b INDEXED BY ix WHERE b.k=a.id)"
            self.assertIn("subquery row limit", self.cli(query, error=True))
            query = f"SELECT id FROM a WHERE id {neg}IN (SELECT k FROM b INDEXED BY ix)"
            self.assertIn("subquery row limit", self.cli(query, error=True))
            # Each subset fits even though the underlying tree exceeds the budget.
            for guard in ("k IS NULL", "k IS NOT NULL"):
                self.compare(query[:-1] + f" WHERE {guard})")

    def test_derived_projection_and_count(self):
        for inner, outer in [
            ("SELECT * FROM a ORDER BY id DESC LIMIT 2", "q.num, q.title AS n, id, q.num"),
            ("SELECT a.id AS n, a.title, num*1.5 AS scale FROM a ORDER BY id", "q.*"),
            ("SELECT title FROM a WHERE id=0", "title"),
            ("SELECT name AS [from)], k FROM b WHERE k IS NULL", "q.[from)], q.k"),
            ("SELECT title, id FROM a WHERE title IN ('(?)','b')", "title, q.id"),
            ("SELECT id FROM a WHERE id IN (SELECT k FROM b)", "count(1)"),
            ("SELECT DISTINCT k FROM b", "count(*) AS total"),
            ("SELECT name FROM b WHERE id=0", "count(*)"),
            ("SELECT count(*) FROM a", "count(1)"),
            ("SELECT k,count(*) AS n FROM b GROUP BY k ORDER BY n,k", "q.n, k"),
            ("SELECT a.title,b.name FROM a LEFT JOIN b ON a.id=b.k ORDER BY a.id,b.id", "*"),
            ("SELECT 1 AS x, 'text' AS y, NULL AS z", "q.z, q.y, q.x"),
        ]:
            self.compare(f"SELECT {outer} FROM ({inner}) AS q", f"WITH q AS ({inner}) SELECT {outer} FROM q")
        self.compare("SELECT id FROM (SELECT * FROM a WHERE num IS NULL)",
                     "WITH s AS (SELECT rowid FROM a) SELECT q.rowid FROM s q")
        sql = "WITH owners AS (SELECT k FROM b WHERE id>? ORDER BY id LIMIT ?) SELECT count(*) FROM owners"
        self.assertEqual(self.cli(sql, "1", "2"), "[2]\n")
        self.cli(sql, "1", error=True)
        self.cli(sql, "1", "2", "3", error=True)

    def test_outer_filter_and_limits(self):
        for inner, test in (
            ("SELECT id,title FROM a ORDER BY id DESC LIMIT 3", "q.title='b'"),
            ("SELECT id,title FROM a ORDER BY id LIMIT 2", "q.title='b'"),
            ("SELECT id,title FROM a ORDER BY title LIMIT 4", "title LIKE 'm%'"),
            ("SELECT id,num FROM a ORDER BY num,id", "num>=2"),
            ("SELECT id,num FROM a ORDER BY id", "num IS NULL"),
            ("SELECT k,count(*) AS n FROM b GROUP BY k ORDER BY n,k", "n>1"),
            ("SELECT count(*) AS n FROM a WHERE id=0", "n=0"),
            ("SELECT DISTINCT k FROM b ORDER BY k", "q.k IN (1,5,NULL)"),
            ("SELECT name,id FROM b ORDER BY id DESC", "id BETWEEN 1 AND 9"),
            ("SELECT concat(title, '!!!') AS loud FROM a ORDER BY id", "q.loud='b!!!'"),
            ("SELECT a.title,b.name FROM a LEFT JOIN b ON a.id=b.k ORDER BY a.id,b.id", "name IS NOT NULL"),
            ("SELECT 'x' AS tag, 4 AS n", "q.tag='x'"),
        ):
            for projection in ("q.*", "count(*)"):
                for tail in ("", " LIMIT 0", " LIMIT 1", " LIMIT 2 OFFSET 1", " LIMIT 1,2"):
                    self.compare(f"SELECT {projection} FROM ({inner}) q WHERE {test}{tail}",
                                 f"WITH q AS ({inner}) SELECT {projection} FROM q WHERE {test}{tail}")
        sql = ("WITH q AS (SELECT id,title AS [why?] FROM a WHERE id>=? ORDER BY id LIMIT ?) "
               "SELECT id FROM q WHERE q.[why?]<>? LIMIT ? OFFSET ?")
        self.assertEqual(self.cli(sql, "1", "3", "text:b", "2", "1"), "[6]\n")
        self.cli(sql, "1", "3", "text:b", "2", error=True)
        self.cli(sql, "1", "3", "text:b", "2", "1", "3", error=True)
        self.create("""CREATE TABLE t(k INTEGER, s TEXT COLLATE NOCASE);
                       INSERT INTO t VALUES(1,'x'),(2,'X');""")
        self.cli("SELECT k FROM (SELECT * FROM t) WHERE s='X'", error=True)
        self.compare("SELECT k FROM (SELECT k,upper(s) AS label FROM t ORDER BY k) WHERE label='X'")

    def test_outer_pagination(self):
        for inner in ("SELECT * FROM a ORDER BY id DESC LIMIT 3 OFFSET 1", "SELECT id FROM a ORDER BY title",
                      "SELECT DISTINCT k FROM b ORDER BY k", "SELECT count(*) AS n FROM b",
                      "SELECT k,count(*) AS n FROM b GROUP BY k ORDER BY k",
                      "SELECT a.id,b.name FROM a JOIN b ON a.id=b.k ORDER BY b.id",
                      "SELECT 1 AS n", "SELECT 1 AS n WHERE 0"):
            for tail in ("LIMIT 0", "LIMIT 2", "LIMIT 1 OFFSET 1", "LIMIT 2,3", "LIMIT 9 OFFSET 9223372036854775807"):
                self.compare(f"SELECT * FROM ({inner}) {tail}", f"WITH q AS ({inner}) SELECT count(*) FROM q {tail}")

    def test_filtered_page_stops_after_last_match(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,pad TEXT);
                       CREATE INDEX by_k ON t(k);
                       CREATE TABLE w(id INTEGER PRIMARY KEY,k INTEGER) WITHOUT ROWID;
                       WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<1200)
                       INSERT INTO t SELECT i,i,printf('%0150d',i) FROM n;
                       INSERT INTO w SELECT id,k FROM t;""", 512)
        for source, expected in (
            ("t ORDER BY id", [5]),
            ("w ORDER BY id", [5]),
            ("t WHERE id IN (1,2,3,4,5,6,7,8,9,10) ORDER BY id", [5]),
            ("t INDEXED BY by_k WHERE k>=1 ORDER BY k", [5]),
            ("t INDEXED BY by_k WHERE k IN (1,2,3,4,5,6,7,8,9,10) ORDER BY k", [5]),
            ("t WHERE id IN (SELECT k FROM t) ORDER BY id", [1200, 5]),
        ):
            for predicate in ("q.k>=3", "q.k=3 OR q.k>3 AND q.id<10", "(q.k=3 OR q.k>3) AND q.id<10",
                              "NOT (q.k<3 OR q.id>=10)", "q.id=q.k AND q.k>=3", "q.k BETWEEN 3 AND q.id",
                              "q.k IN (q.id, NULL) AND q.id>=3", "length(q.k)=1 AND q.id>=3",
                              "octet_length(q.k)=1 AND q.id>=3", "typeof(q.k)='integer' AND q.id>=3",
                              "time(q.k)='12:00:00' AND q.id>=3"):
                sql = f"SELECT q.id FROM (SELECT id,k FROM {source}) q WHERE {predicate} LIMIT 2 OFFSET 1"
                self.compare(sql)
                run = subprocess.run([BINARY, self.file, "--stats", sql], capture_output=True,
                                     text=True, check=True, timeout=10)
                self.assertEqual(run.stdout, "[4]\n[5]\n")
                self.assertEqual([int(line.split("records_decoded=")[1])
                                  for line in run.stderr.splitlines()[1:]], expected)
        # The join would exceed the candidate pair budget if it kept
        # producing rows after satisfying the outer page.
        self.compare("SELECT * FROM (SELECT a.id AS i,b.id AS j FROM t a CROSS JOIN t b) q "
                     "WHERE q.i=1 LIMIT 2 OFFSET 1")

    def test_indexed_join_inputs(self):
        with closing(sqlite3.connect(self.file)) as db:
            db.executescript("CREATE INDEX by_k ON b(k); CREATE INDEX by_title ON a(title);")
            roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema"))
        # Keep a non-index column in each projection. Both lookups
        # must fetch rows even when an outer query hides some columns.
        left = "SELECT id,title,num FROM a INDEXED BY by_title WHERE title='α'"
        right = "SELECT id,k,name FROM b INDEXED BY by_k WHERE k=1"
        query = (f"WITH l AS ({left}),r AS ({right}) SELECT l.num,r.id,lag(r.name) OVER (ORDER BY r.id) "
                 "FROM l JOIN r ON l.id=r.k ORDER BY r.id")
        self.compare(query,
                     f"SELECT l.num,r.name FROM ({right}) r LEFT JOIN ({left}) l ON l.id=r.k ORDER BY r.id",
                     f"SELECT l.num,r.name FROM a l RIGHT JOIN ({right}) r ON l.id=r.k ORDER BY r.id",
                     f"SELECT r.name,l.title FROM ({right}) r JOIN a l ON l.id=r.k ORDER BY r.id",
                     f"SELECT l.num,r.name FROM ({left}) l FULL JOIN ({right} ORDER BY id DESC LIMIT 1) r "
                     "ON l.id=r.k ORDER BY r.id",
                     f"SELECT r.name FROM (VALUES(1)) l JOIN ({right}) r ON l.column1=r.k ORDER BY r.id",
                     f"SELECT count(*) FROM ({left}) l JOIN ({right}) r ON l.id=r.k",
                     "SELECT count(*),sum(q.n) FROM a LEFT JOIN "
                     "(SELECT k,count(name) AS n FROM b INDEXED BY by_k WHERE k=1 GROUP BY k) q ON q.k=a.id",
                     query.replace("k=1", "k=100"), query + " LIMIT 0")
        for sql, order in [(query, ["by_title", "a", "by_k", "b"]),
                           (query.replace("FROM l JOIN r", "FROM r JOIN l"), ["by_k", "b", "by_title", "a"])]:
            run = subprocess.run([BINARY, self.file, "--stats", sql], capture_output=True, text=True,
                                 check=True, timeout=10)
            traces = [dict(x.split("=") for x in line.split()) for line in run.stderr.splitlines()[1:]]
            self.assertEqual([int(s["root"]) for s in traces], [roots[name] for name in order])
            self.assertEqual([int(s["pages_visited"]) for s in traces], [1]*4)
            self.assertEqual([int(s["records_decoded"]) for s in traces],
                             [2 if name in ("b", "by_k") else 1 for name in order])
        for source in ("SELECT id FROM b INDEXED BY by_k WHERE name='missing'",
                       "SELECT id FROM b WHERE k IN (SELECT id FROM a)"):
            self.cli(f"SELECT a.id FROM a JOIN ({source}) q ON q.id=a.id", error=True)

    def test_join_subquery_chain(self):
        # Turso join/comma.sqltest, then put a projected result in place
        # of a. The last ON still sees x through its qualifier.
        self.create((ROOT / "third_party/turso/join-comma.sql").read_text())
        self.compare("select * from a, b join c on a.x = c.z order by 1;",
                     "select * from a, b join c using (x) order by 1;",
                     "select * from a, b natural join c order by 1;")
        self.compare("SELECT * FROM (SELECT x FROM a) q, b JOIN c ON q.x=c.z ORDER BY 1",
                     "SELECT * FROM (SELECT x FROM a) q, b JOIN c USING(x) ORDER BY 1",
                     "SELECT * FROM (SELECT x FROM a) q, b NATURAL JOIN c ORDER BY 1")
        self.cli("SELECT * FROM (SELECT x FROM a) q JOIN b ON x=1 JOIN c ON q.x=c.z", error=True)
        self.cli("SELECT * FROM (SELECT x FROM a) q JOIN b JOIN c JOIN a d JOIN b e", error=True)
        # A trailing table lookup cannot bypass a same-name CTE or treat
        # a third source as another alias of the second derived input.
        self.cli("WITH C AS (SELECT x FROM a) SELECT * FROM c q JOIN b JOIN c r", error=True)
        self.cli("WITH q AS (SELECT x FROM a) SELECT * FROM b JOIN q JOIN q r", error=True)

    def test_join_subquery_right(self):
        # A derived right side must not be replayed in place of the next
        # physical table. Repeat a key before a subsequent rowid lookup.
        self.compare("SELECT * FROM a JOIN (SELECT id FROM b) x USING(id) JOIN b USING(id) ORDER BY id",
                     "SELECT a.id FROM a JOIN (SELECT b.id FROM b JOIN a ON a.id=b.k) q "
                     "ON q.id=a.id ORDER BY a.id",
                     "SELECT a.id,q.k,y.name FROM a LEFT JOIN (SELECT k FROM b JOIN a ON a.id=b.k) q "
                     "ON a.id=q.k LEFT JOIN b y ON y.id=q.k ORDER BY a.id",
                     "SELECT q.k,b.name,y.title FROM (SELECT id AS k FROM a) q JOIN "
                     "(SELECT k,name,id FROM b ORDER BY id LIMIT 3) b ON q.k=b.k "
                     "RIGHT JOIN a y ON y.id=b.id ORDER BY y.id",
                     "WITH q(k) AS (SELECT a.id FROM a,b WHERE b.k=a.id) "
                     "SELECT q.k,x.name,y.title FROM q JOIN b x ON x.k=q.k "
                     "JOIN a y ON y.id=x.k ORDER BY q.k,x.id")

    def test_join_results(self):
        for src in ("SELECT k AS id,name,id AS seq FROM b ORDER BY id LIMIT 5",
                    "SELECT k AS id,name,id AS seq FROM b ORDER BY seq DESC LIMIT 5 OFFSET 1",
                    "SELECT k AS id,name,id AS seq FROM b WHERE id<8",
                    "SELECT k AS id,name,id AS seq FROM b WHERE id<0"):
            for join in ("JOIN", "LEFT JOIN"):
                for cond in ("USING(id)", "ON x.id=q.id", "ON x.id=q.id AND q.seq>2"):
                    for tail in ("ORDER BY x.id,q.seq", "WHERE q.name IS NULL ORDER BY x.id",
                                 "ORDER BY x.id DESC,q.seq LIMIT 3 OFFSET 1"):
                        sql = f"SELECT x.title,q.name,q.id FROM a x {join} {{}} {cond} {tail}"
                        self.compare(sql.format(f"({src}) q"), f"WITH q AS ({src}) " + sql.format("q"))
            self.compare(f"SELECT q.name,x.title FROM ({src}) q LEFT JOIN a x ON q.id=x.id ORDER BY q.seq",
                         f"WITH q AS ({src}) SELECT * FROM q JOIN a USING(id) ORDER BY q.seq",
                         f"SELECT x.id,count(q.name) AS n FROM a x LEFT JOIN ({src}) q USING(id) "
                         "GROUP BY x.id ORDER BY n,x.id")
        self.compare("SELECT * FROM a JOIN (SELECT id,name FROM b WHERE name='one') q USING(id)",
                     "SELECT * FROM (SELECT id,name FROM b WHERE name='one') q JOIN a USING(id)",
                     "SELECT a.id,b.name FROM (SELECT id FROM a ORDER BY id LIMIT 2) a "
                     "CROSS JOIN (SELECT name FROM b ORDER BY id LIMIT 2) b ORDER BY a.id,b.name",
                     "WITH x AS (SELECT num AS value,title FROM a), y AS (SELECT num AS value,title FROM a) "
                     "SELECT x.title,y.title FROM x LEFT JOIN y ON x.value=y.value ORDER BY x.title",
                     "SELECT * FROM (SELECT k,name FROM b) x JOIN (SELECT k,name FROM b) y ON x.k=y.k "
                     "ORDER BY x.name,y.name",
                     "SELECT x.title,q.name FROM a x JOIN (SELECT name FROM b) q ON x.title=q.name ORDER BY 1",
                     "SELECT q.name FROM a JOIN (SELECT id,name FROM b ORDER BY id LIMIT 1) q USING(id) WHERE q.name='one'")
        for sql in ("SELECT * FROM a JOIN (SELECT id,id FROM b) q USING(id)",
                    "SELECT * FROM a JOIN (SELECT id FROM b) q ON q.rowid=a.id",
                    "SELECT * FROM a JOIN (SELECT name FROM b) q USING(id)",
                    "SELECT a.title FROM (SELECT title FROM a) q JOIN b ON q.title=b.name",
                    "SELECT * FROM a JOIN (SELECT name FROM b) q ON a.id=q.name",
                    "SELECT id FROM a JOIN (SELECT id FROM b) q ON a.id=q.id",
                    "SELECT * FROM a JOIN (SELECT id FROM b) a USING(id)",
                    "WITH q AS (SELECT id FROM b) SELECT * FROM q x JOIN q y ON x.id<y.id"):
            self.cli(sql, error=True)

    def test_shared_cte(self):
        self.compare("WITH q AS (SELECT id FROM b) SELECT * FROM q x JOIN q y USING(id)",
                     "WITH q(k) AS (VALUES(1),(1),(2),(NULL)) SELECT count(*) FROM q a JOIN q b USING(k)")
        for page in ("", " ORDER BY id DESC LIMIT 5 OFFSET 1", " LIMIT 0"):
            prefix = f"WITH q(seq,tag,v) AS (SELECT id,name,k FROM b{page}) "
            for join in ("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"):
                source = f" FROM q x {join} Q y ON "
                for key in ("x.v=y.v", "x.tag=y.tag", "x.v IS y.v"):
                    tail = source + key
                    self.compare(prefix + "SELECT x.seq,y.seq" + tail + " ORDER BY x.seq,y.seq",
                                 prefix + "SELECT count(*)" + tail,
                                 prefix + "SELECT x.tag,y.tag" + tail + " AND y.seq>2 ORDER BY x.seq,y.seq",
                                 prefix + "SELECT y.tag" + tail + " WHERE x.seq=2 ORDER BY y.seq")
        for bad in ("SELECT x.rowid FROM q x JOIN q y USING(seq)",
                    "SELECT x.seq FROM q x JOIN q x USING(seq)",
                    "SELECT x.seq FROM q x CROSS JOIN q y",
                    "SELECT x.seq FROM q x JOIN q y ON x.v=y.tag"):
            self.cli(prefix + bad, error=True)

    def test_join_materialization(self):
        for hint in ("MATERIALIZED", "nOt MaTeRiAliZed"):
            page = f"WITH q(seq,v) AS {hint} (SELECT id,k FROM b ORDER BY id DESC LIMIT 5 OFFSET 1) "
            for mode in ("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"):
                self.compare(page + f"SELECT x.seq,y.seq FROM q x {mode} q y ON x.v=y.v AND y.seq>2 "
                             "WHERE x.seq=2 ORDER BY y.seq",
                             page + f"SELECT a.title,q.seq FROM a {mode} q ON a.id=q.v "
                             "WHERE q.seq>1 ORDER BY a.id,q.seq",
                             page + f"SELECT q.seq,a.title FROM q {mode} a ON a.id=q.v ORDER BY q.seq,a.id")
            self.compare(f"WITH RECURSIVE q(n) AS {hint} (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<5) "
                         "SELECT q.n,b.name FROM q JOIN b ON q.n=b.k ORDER BY q.n,b.id",
                         f"WITH q(k) AS {hint} (VALUES(1),(1),(NULL)) SELECT count(*) FROM q x JOIN q y USING(k)")
        for hint in ("NOT", "MATERIALIZED NOT", "MATERIALIZED MATERIALIZED", "NOT NOT MATERIALIZED",
                     '"MATERIALIZED"', "NOT MATERIALIZED MATERIALIZED"):
            self.cli(f"WITH q AS {hint} (SELECT id FROM b) SELECT * FROM a JOIN q USING(id)", error=True)
            self.cli(f"WITH q AS {hint} (SELECT id FROM b) SELECT * FROM q", error=True)
        self.cli("SELECT * FROM a JOIN MATERIALIZED (SELECT id FROM b) q USING(id)", error=True)

    def test_standalone_materialization(self):
        for hint in ("MATERIALIZED", "NOT MATERIALIZED"):
            page = f"WITH q(seq,v) AS {hint} (SELECT id,k FROM b ORDER BY id DESC LIMIT 5 OFFSET 1) "
            self.compare(page + "SELECT seq FROM q WHERE v=1 LIMIT 1 OFFSET 1",
                         page + "SELECT v,count(*) FROM q GROUP BY v ORDER BY v",
                         page + "SELECT seq,row_number() OVER (ORDER BY seq) AS n FROM q ORDER BY seq",
                         page + "SELECT count(*) FROM q WHERE seq<0",
                         f"WITH q AS {hint} (SELECT 1 AS x,2 AS y) SELECT x,y FROM q",
                         f"WITH q(n) AS {hint} (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<5) "
                         "SELECT sum(n) FROM q")
            for other in ("MATERIALIZED", "NOT MATERIALIZED"):
                self.compare(page + f", p AS {other} (SELECT seq FROM q WHERE v=1 LIMIT 2) "
                             "SELECT seq FROM p ORDER BY seq",
                             page + f", p AS {other} (SELECT title FROM a WHERE id=1) SELECT * FROM p")

    def test_standalone_materialized_limit(self):
        self.create("""CREATE TABLE items(id INTEGER PRIMARY KEY);
            WITH RECURSIVE ids(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM ids WHERE n<65537)
            INSERT INTO items SELECT n FROM ids;""")
        for source in ("SELECT id FROM items", "VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<65537"):
            page = f"WITH q(n) AS {{}} ({source}) "
            for tail in ("SELECT n FROM q LIMIT 1", "SELECT n FROM q WHERE n=1", "SELECT count(*) FROM q"):
                self.compare(page.format("NOT MATERIALIZED") + tail,
                             f"WITH q(n) AS MATERIALIZED ({source} LIMIT 65536) " + tail)
                self.cli(page.format("MATERIALIZED") + tail, error=True)
            self.compare(page.format("MATERIALIZED") + "SELECT n FROM q LIMIT 0")
        # The first page must fit even if its consumer only reads one row.
        chain = ("WITH q AS {} (SELECT id FROM items), p AS {} (SELECT id FROM q LIMIT 1) SELECT id FROM p")
        self.compare(chain.format("NOT MATERIALIZED", "MATERIALIZED"))
        self.cli(chain.format("MATERIALIZED", "NOT MATERIALIZED"), error=True)

    def test_materialized_input_limit(self):
        for sides in ("q JOIN a", "a JOIN q"):
            query = ("WITH q(n) AS {} (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<65537) "
                     f"SELECT q.n FROM {sides} ON q.n=a.id WHERE q.n=1")
            self.compare(query.format("NOT MATERIALIZED"), query.format("MATERIALIZED").replace("65537", "65536"))
            self.cli(query.format("MATERIALIZED"), error=True)

    def test_shared_cte_payload(self):
        # The 257th blob crosses 16 MiB. Keep the buffer bounded even
        # when only the right alias needs payload and the output is tiny.
        self.create("""CREATE TABLE items(id INTEGER PRIMARY KEY, payload BLOB);
            WITH RECURSIVE ids(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM ids WHERE n<257)
            INSERT INTO items SELECT n,zeroblob(65536) FROM ids;""")
        page = "WITH q AS (SELECT id,payload FROM items) SELECT {} FROM q x JOIN q y ON x.id=y.id"
        self.compare(page.format("count(*)"))
        self.cli(page.format("y.payload") + " LIMIT 1", error=True)
        query = "WITH q AS {} (SELECT id,payload FROM items LIMIT {}) SELECT id FROM q LIMIT 1"
        self.compare(query.format("MATERIALIZED", 256), query.format("NOT MATERIALIZED", 257))
        self.assertIn("payload limit", self.cli(query.format("MATERIALIZED", 257), error=True))

    def test_nested_results(self):
        self.compare("SELECT * FROM (SELECT * FROM (SELECT * FROM a))",
                     "WITH q AS (SELECT id FROM a), s AS (SELECT * FROM q) SELECT * FROM s",
                     "WITH unused AS (SELECT sum(id) FROM a WHERE id>0), s AS (SELECT name FROM b WHERE id=1) SELECT * FROM s",
                     "WITH q AS (SELECT * FROM a), unused AS (SELECT name FROM b) SELECT * FROM q ORDER BY id",
                     "SELECT count(*) FROM (SELECT count(*) AS n FROM (SELECT name FROM b WHERE id<0))",
                     "SELECT count(*) FROM (SELECT name FROM (SELECT name FROM b) LIMIT 0)",
                     "SELECT up FROM (SELECT upper(q.s) AS up FROM (SELECT concat(name,'!') AS s FROM b) q) "
                     "WHERE up LIKE 'M%' ORDER BY up",
                     "SELECT k,n FROM (SELECT k,count(*) AS n FROM (SELECT id,k FROM b) GROUP BY k) "
                     "WHERE n>1 ORDER BY n,k",
                     "SELECT n,count(*) FROM (SELECT k,count(*) AS n FROM (SELECT k FROM b) GROUP BY k) "
                     "GROUP BY n ORDER BY n",
                     "SELECT * FROM (SELECT k,count(*) AS n FROM (SELECT k FROM b) "
                     "GROUP BY k ORDER BY n DESC,k LIMIT 2 OFFSET 1) ORDER BY n,k",
                     "SELECT v FROM (SELECT num AS v FROM (SELECT num FROM a)) ORDER BY v")
        for inner in ("SELECT name,k,id FROM b ORDER BY id LIMIT 6 OFFSET 1",
                      "SELECT name,k,id FROM b WHERE k<0", "SELECT name,k,id FROM b WHERE k>99"):
            for middle in ("SELECT name AS v FROM {} WHERE id>1 LIMIT 3 OFFSET 1",
                           "SELECT DISTINCT k AS v FROM {} ORDER BY v DESC LIMIT 3",
                           "SELECT upper(name) AS v FROM {} ORDER BY id DESC LIMIT 2",
                           "SELECT count(*) AS v FROM {}", "SELECT k AS v FROM {} LIMIT 0"):
                for final in ("SELECT v FROM {} LIMIT 1", "SELECT * FROM {} WHERE v IS NOT NULL ORDER BY v",
                              "SELECT count(1) FROM {}", "SELECT count(*) FROM {} GROUP BY v ORDER BY v"):
                    nested = middle.format(f"({inner}) q")
                    self.compare(final.format(f"({nested}) s"),
                                 f"WITH q AS ({inner}), s AS ({middle.format('q')}) " + final.format("s"))
        for sql in ("WITH q AS (SELECT * FROM a), Q AS (SELECT * FROM b) SELECT * FROM Q",
                    "WITH q AS (SELECT * FROM a), b AS (SELECT * FROM q) SELECT * FROM b",
                    "WITH q AS (SELECT * FROM a), s AS (SELECT * FROM s) SELECT * FROM s",
                    "WITH q AS (SELECT * FROM a), s AS (SELECT * FROM q) SELECT q.id FROM s",
                    "SELECT * FROM (SELECT id,id FROM (SELECT * FROM b))",
                    "SELECT name FROM (SELECT k FROM (SELECT * FROM b))",
                    "SELECT rowid FROM (SELECT * FROM (SELECT * FROM a))"):
            self.cli(sql, error=True)

    def test_outer_grouping(self):
        self.compare("SELECT flag,count(1) AS n FROM (SELECT name='one' AS flag FROM b) "
                     "GROUP BY flag ORDER BY count(1),flag",
                     "WITH q AS (SELECT name='one' AS flag FROM b) SELECT flag,count(*) FROM q GROUP BY flag ORDER BY 1",
                     "SELECT k AS category,count(*) AS n FROM (SELECT k FROM b) "
                     "GROUP BY category ORDER BY n DESC,1",
                     "SELECT count(1) FROM (SELECT * FROM b) q GROUP BY q.k ORDER BY q.k",
                     "SELECT count(*) FROM (SELECT k FROM b WHERE id=0) q GROUP BY k",
                     "SELECT DISTINCT count(*) FROM (SELECT * FROM b) q GROUP BY q.k ORDER BY 1",
                     "SELECT k,count(id),sum(id),avg(id),max(name) FROM (SELECT * FROM b) q "
                     "GROUP BY k HAVING count(*)>0 AND sum(id)>=2 ORDER BY count(*) DESC,k",
                     "SELECT title,count(*) FROM (SELECT title FROM a ORDER BY id LIMIT 4 OFFSET 1) q "
                     "WHERE title IS NOT NULL GROUP BY q.title ORDER BY title DESC LIMIT 2 OFFSET 1",
                     "WITH q AS (SELECT k,count(*) AS n FROM b GROUP BY k ORDER BY k DESC LIMIT 5) "
                     "SELECT n,count(*),total(n) FROM q GROUP BY n ORDER BY n",
                     "SELECT length(name),count(*) FROM (SELECT name FROM b) q GROUP BY 1 ORDER BY 1",
                     "SELECT n,count(*) FROM (SELECT 1 AS n WHERE 0) GROUP BY n",
                     "SELECT q.num,min(title),max(num) FROM (SELECT * FROM a) q GROUP BY q.num ORDER BY num",
                     "SELECT k,count(DISTINCT name) FROM (SELECT k,name FROM b ORDER BY id LIMIT 4) GROUP BY 1 ORDER BY 1")
        if sqlite3.sqlite_version_info >= (3,44):
            self.compare("SELECT k,group_concat(name,'/' ORDER BY id DESC) FROM (SELECT * FROM b) GROUP BY k ORDER BY k")
        for body in ("SELECT k,id FROM b ORDER BY id LIMIT 6 OFFSET 1",
                     "SELECT b.k,a.id FROM b LEFT JOIN a ON a.id=b.k ORDER BY b.id LIMIT 6"):
            for having in ("", "HAVING count(*)>1", "HAVING count(id)=0"):
                for order in ("k", "count(*) DESC,k", "n,k DESC", "2,1"):
                    for page in ("", "LIMIT 0", "LIMIT 2 OFFSET 1"):
                        tail = f"GROUP BY q.k {having} ORDER BY {order} {page}"
                        self.compare(f"SELECT k,count(*) AS n FROM ({body}) q {tail}",
                                     f"WITH q AS ({body}) SELECT k,count(*) AS n FROM q {tail}")
        self.compare("SELECT name FROM (SELECT * FROM b) q GROUP BY k",
                     "SELECT k FROM (SELECT * FROM b) q GROUP BY q.name")
        for select, clause in (("count(*)", "1"), ("rowid", "rowid"),
                               ("id", "b.id"), ("missing", "1"),
                               ("count(*)", "k ORDER BY 2"), ("k,count(*)", "1 ORDER BY b.id")):
            self.cli(f"SELECT {select} FROM (SELECT * FROM b) q GROUP BY {clause}", error=True)

    def test_outer_scalar_aggregates(self):
        for source in ("SELECT id,name FROM b ORDER BY id LIMIT 4 OFFSET 1",
                       "SELECT id,name FROM b WHERE id<0",
                       "SELECT id,name FROM b ORDER BY id LIMIT 0",
                       "SELECT b.id,b.name FROM b LEFT JOIN a ON a.id=b.k ORDER BY b.id LIMIT 5"):
            for expr in ("min(id),max(id),avg(id),sum(id),total(id),count(*),count(name)",
                         "count(DISTINCT name),sum(DISTINCT id)", "length(count(*))",
                         "group_concat(name,',')", "typeof(sum(id)),round(avg(id))",
                         "id,name,count(*)", "name,min(id)", "name,max(id)"):
                for clause in ("", "WHERE id>6", "HAVING count(*)=0", "LIMIT 1 OFFSET 1", "LIMIT 0"):
                    self.compare(f"SELECT {expr} FROM ({source}) AS q {clause}",
                                 f"WITH q AS ({source}) SELECT {expr} FROM q {clause}")
        self.compare("SELECT min(num),max(num),sum(num),total(num),avg(num) FROM (SELECT * FROM a)",
                     "SELECT count(*) FROM (SELECT id FROM b WHERE id<0) HAVING count(*)=0",
                     "SELECT count(*) FROM (SELECT id FROM b) HAVING count(*)=0",
                     "SELECT avg(n) AS mean FROM (SELECT k,count(*) AS n FROM b GROUP BY k) HAVING mean>1",
                     "SELECT * FROM (SELECT sum(id) AS s FROM (SELECT id FROM b WHERE id<0))",
                     "SELECT sum(m) FROM (SELECT min(id) AS m FROM (SELECT id FROM b))",
                     "SELECT c FROM (SELECT typeof(count(*)) AS c FROM (SELECT id FROM b))",
                     "SELECT DISTINCT count(q.name),max(q.id) FROM (SELECT * FROM b) q ORDER BY 2")
        self.compare("SELECT k,sum(id) FROM (SELECT id,k FROM b) q",
                     "SELECT count(*), id FROM (SELECT id FROM a)")
        for expr in ("sum(rowid)", "avg(b.id)", "min(missing)", "count(*),*", "max(q.nonexistent)"):
            self.cli(f"SELECT {expr} FROM (SELECT id,k FROM b) q", error=True)

    def test_outer_group_bounds(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT COLLATE NOCASE);
                       WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<65537)
                       INSERT INTO t SELECT x, 'text' FROM n;""")
        self.cli("SELECT s,count(*) FROM (SELECT * FROM t) GROUP BY s", error=True)
        self.compare("SELECT length(count(*)) FROM (SELECT * FROM t)",
                     "SELECT sum(id) FROM (SELECT id FROM t LIMIT 65536)",
                     "SELECT sum(id) FROM (SELECT * FROM t) WHERE id<2",
                     "SELECT sum(id) FROM (SELECT id FROM t) LIMIT 0")
        self.cli("SELECT max(id) FROM (SELECT id FROM t) LIMIT 1", error=True)
        self.cli("SELECT min(s) FROM (SELECT * FROM t LIMIT 2)", error=True)
        self.cli("SELECT min(s) FROM (SELECT * FROM t LIMIT 2) GROUP BY id", error=True)
        self.compare("SELECT count(*) FROM (SELECT * FROM t) GROUP BY id LIMIT 0",
                     "SELECT count(*) FROM (SELECT * FROM t LIMIT 65536) GROUP BY id ORDER BY id LIMIT 1",
                     "SELECT count(*) FROM (SELECT * FROM t) WHERE id<4 GROUP BY id ORDER BY id")
        self.assertIn("sort row or field limit", self.cli(
            "SELECT count(*) FROM (SELECT * FROM t) GROUP BY id LIMIT 1", error=True))

    def test_outer_order(self):
        self.compare("SELECT * FROM (SELECT id FROM a) q WHERE id=1 ORDER BY id",
                     "SELECT * FROM (SELECT id FROM a) ORDER BY id",
                     "SELECT * FROM (SELECT * FROM a ORDER BY id LIMIT 3 OFFSET 1) ORDER BY id DESC",
                     "SELECT q.name AS k FROM (SELECT name,k FROM b) q ORDER BY k",
                     "SELECT q.name AS k FROM (SELECT name,k FROM b) q ORDER BY q.k DESC,1",
                     "SELECT name AS x,k AS x FROM (SELECT * FROM b) ORDER BY x",
                     "SELECT upper(name) AS s FROM (SELECT * FROM b) q ORDER BY s DESC",
                     "SELECT length(name) FROM (SELECT * FROM b) q ORDER BY 1,q.name",
                     "SELECT * FROM (SELECT title,num FROM a) ORDER BY num",
                     "SELECT DISTINCT k FROM (SELECT * FROM b) ORDER BY k DESC LIMIT 4 OFFSET 1",
                     "SELECT DISTINCT k FROM (SELECT k FROM b ORDER BY id LIMIT 5) LIMIT 3 OFFSET 1",
                     "SELECT DISTINCT length(name) AS n FROM (SELECT name FROM b) q ORDER BY n",
                     "SELECT name FROM (SELECT * FROM b) q WHERE k IS NOT NULL ORDER BY k DESC,name",
                     "SELECT * FROM (SELECT 1 AS n WHERE 0) ORDER BY n",
                     "SELECT * FROM (SELECT count(*) AS size FROM b WHERE id=-1) ORDER BY size")
        for inner in ("SELECT * FROM b ORDER BY id LIMIT 5 OFFSET 2",
                      "SELECT name,k FROM b ORDER BY k,name LIMIT 6",
                      "SELECT k,count(*) AS name FROM b GROUP BY k ORDER BY k LIMIT 5"):
            for order in ("k,name", "2 DESC,1", "q.name DESC,k DESC"):
                for tail in ("", "LIMIT 0", "LIMIT 1 OFFSET 1", "LIMIT 2,3"):
                    outer = f"WHERE k IS NOT NULL ORDER BY {order} {tail}"
                    self.compare(f"SELECT k,name FROM ({inner}) q {outer}",
                                 f"WITH q AS ({inner}) SELECT k,name FROM q {outer}")

    def test_outer_order_limits(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,n TEXT COLLATE NOCASE);
                       WITH RECURSIVE seq(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM seq WHERE x<65537)
                       INSERT INTO t SELECT x, 'xyz' FROM seq;""")
        self.cli("SELECT id FROM (SELECT id,n FROM t) ORDER BY n", error=True)
        self.cli("SELECT DISTINCT n FROM (SELECT n FROM t)", error=True)
        self.compare("SELECT DISTINCT upper(n) FROM (SELECT n FROM t LIMIT 2)",
                     "SELECT id FROM (SELECT id FROM t LIMIT 65536) ORDER BY id DESC LIMIT 1",
                     "SELECT id FROM (SELECT id FROM t) ORDER BY id LIMIT 0")
        sql = "SELECT id FROM (SELECT id FROM t) ORDER BY id DESC LIMIT 1"
        self.assertIn("sort row or field limit", self.cli(sql, error=True))
        self.create("CREATE TABLE t(v BLOB); INSERT INTO t VALUES(zeroblob(1048576));")
        # Refuse a wide repeated blob before emitting rows.
        sql = "SELECT " + "v,"*16 + "v FROM (SELECT v FROM t) ORDER BY 1"
        self.assertIn("sort payload limit", self.cli(sql, error=True))

    def test_three_ctes(self):
        self.compare("WITH q AS (SELECT id FROM a), s AS (SELECT * FROM q), t AS (SELECT * FROM s) "
                     "SELECT * FROM t ORDER BY id",
                     "WITH q AS (SELECT id,title FROM a ORDER BY id LIMIT 4), "
                     "s(seq,label) AS MATERIALIZED (SELECT id,upper(title) FROM q WHERE id>0), "
                     "t AS (SELECT label,row_number() OVER (ORDER BY seq) AS pos FROM s) "
                     "SELECT label,pos FROM t ORDER BY pos DESC")

    def test_derived_text_disjunction(self):
        self.compare("SELECT * FROM (SELECT title FROM a) q WHERE title='b' OR title='max' ORDER BY title")

    def test_derived_rejections(self):
        for sql in ("SELECT * FROM (SELECT id FROM a;)",
                    "SELECT * FROM (SELECT title FROM a) q WHERE a.title='b'",
                    "SELECT * FROM (SELECT title FROM a) q WHERE q.missing='b'",
                    "SELECT * FROM (SELECT title FROM a) q WHERE q.title=1",
                    "SELECT * FROM (SELECT title FROM a) q WHERE title='b' OR q.missing='max'",
                    "SELECT * FROM (SELECT id FROM a) q LIMIT NULL",
                    "SELECT * FROM (SELECT id FROM a) ORDER BY 0",
                    "SELECT * FROM (SELECT id FROM a) ORDER BY 2",
                    "SELECT id FROM (SELECT id,title FROM a) ORDER BY title,2",
                    "SELECT id FROM (SELECT id FROM a) q ORDER BY a.id",
                    "SELECT id FROM (SELECT id FROM a) q ORDER BY q.missing",
                    "SELECT id FROM (SELECT id FROM a) q ORDER BY title",
                    "SELECT id FROM (SELECT id FROM a) q ORDER BY id NULLS FIRST LAST",
                    "SELECT * FROM (SELECT id FROM a) ORDER BY " + "id,"*8 + "1",
                    "SELECT count(*) FROM (SELECT id FROM a) ORDER BY 1",
                    "SELECT q.id FROM (SELECT id FROM a)",
                    "SELECT q.title FROM (SELECT id FROM a) q",
                    "SELECT a.id FROM (SELECT id FROM a) q",
                    "SELECT rowid FROM (SELECT * FROM a)",
                    "SELECT * FROM (SELECT id, ID FROM a)",
                    "SELECT * FROM (SELECT * FROM (SELECT * FROM (SELECT * FROM a)))",
                    "WITH q AS (SELECT id FROM a) SELECT * FROM b",
                    "WITH q AS (SELECT id FROM a) SELECT q.id FROM q AS t",
                    "WITH a AS (SELECT id FROM a) SELECT * FROM a",
                    "WITH q AS (SELECT id FROM q) SELECT * FROM q",
                    "WITH q AS (SELECT id FROM a), s AS (SELECT * FROM q), t AS (SELECT * FROM s), "
                    "u AS (SELECT * FROM t) SELECT * FROM u"):
            self.cli(sql, error=True)

    def test_repeated_keys(self):
        self.compare("SELECT x.k,y.k,x.id,y.id FROM b x JOIN b y ON x.k=y.k ORDER BY x.id,y.id",
                     "SELECT x.id,y.id FROM b x LEFT JOIN b y ON y.k=x.k WHERE y.id IS NULL ORDER BY x.id",
                     "SELECT x.id,count(y.id) FROM b x LEFT JOIN b y ON x.k=y.k GROUP BY x.id ORDER BY x.id",
                     "SELECT count(*) FROM b x JOIN b y ON x.k=y.k",
                     "SELECT x.id,y.id FROM b x JOIN b y ON y.k=x.k ORDER BY y.id,x.id LIMIT 3 OFFSET 2")
        self.create("""CREATE TABLE l(i INTEGER PRIMARY KEY, "Label-id" TEXT);
                     CREATE TABLE r(j INTEGER PRIMARY KEY, "LABEL-id" VARCHAR(100));
                     INSERT INTO l VALUES(1,'a'), (2,'a'), (3,NULL), (4,''), (5,'é'), (6,'A'), (7,'z');
                     INSERT INTO r VALUES(1,'a'), (2,NULL), (3,'a'), (4,'é'), (5,'a'), (6,'');""")
        self.compare('SELECT i,j FROM l JOIN r ON l."Label-id"=r."LABEL-id" ORDER BY i,j',
                     'SELECT * FROM l LEFT JOIN r USING("label-ID") ORDER BY i,j',
                     'SELECT l.*, r.* FROM l NATURAL LEFT JOIN r ORDER BY i,j',
                     'SELECT i,j,upper("Label-id") FROM l NATURAL JOIN r ORDER BY i,j',
                     'SELECT i, "Label-id", r."Label-id" FROM l LEFT JOIN r USING("Label-id") '
                     'WHERE r."Label-id" IS NULL ORDER BY i',
                     'SELECT i,j FROM l LEFT JOIN r USING("label-id") WHERE j=3 ORDER BY i,j',
                     'SELECT count(*) FROM l JOIN r USING("label-id")')
        self.create("""CREATE TABLE t(i INTEGER PRIMARY KEY, k BLOB);
                     INSERT INTO t VALUES (1,NULL),(2,1),(3,1.0),(4,'1'),(5,X'31'),(6,X'31'),
                                          (7,9007199254740993),(8,9007199254740992.0);""")
        self.compare("SELECT x.i,y.i FROM t x JOIN t y USING(k) ORDER BY x.i,y.i",
                     "SELECT x.i,y.i FROM t x LEFT JOIN t y ON x.k=y.k ORDER BY x.i,y.i")

    def test_merged_columns_and_products(self):
        self.compare("SELECT * FROM a JOIN b USING(ID) ORDER BY id",
                     "SELECT id,b.id FROM a LEFT JOIN b USING(id) ORDER BY a.id",
                     "SELECT * FROM a NATURAL LEFT OUTER JOIN b WHERE id>1 ORDER BY id",
                     "SELECT a.*,b.* FROM a NATURAL JOIN b ORDER BY a.id",
                     "SELECT count(*) FROM a,b",
                     "SELECT a.id,b.id FROM a CROSS JOIN b ORDER BY a.id,b.id LIMIT 5 OFFSET 2",
                     "SELECT a.id,b.id FROM a JOIN b WHERE b.id=2 ORDER BY a.id",
                     "SELECT a.id,b.id FROM a LEFT JOIN b ON FALSE ORDER BY a.id",
                     "SELECT count(*) FROM a LEFT JOIN b ON 1 WHERE b.k IS NULL",
                     "SELECT count(*) FROM a LEFT JOIN b WHERE 0")
        self.create("CREATE TABLE l(i INTEGER); CREATE TABLE r(j TEXT); INSERT INTO l VALUES (1),(2);")
        self.compare("SELECT * FROM l NATURAL JOIN r", "SELECT * FROM l NATURAL LEFT JOIN r ORDER BY i",
                     "SELECT count(*) FROM l LEFT JOIN r ON true")
        self.create("""CREATE TABLE l(i INTEGER, k TEXT COLLATE NOCASE);
                       CREATE TABLE r(j TEXT,k TEXT); CREATE TABLE b(k BLOB);""")
        for sql in ("SELECT * FROM l JOIN r USING(k)", "SELECT * FROM r JOIN b USING(k)",
                    "SELECT * FROM l NATURAL JOIN r", "SELECT * FROM l JOIN r ON l.i=r.j",
                    "SELECT * FROM r x JOIN r y USING(k,K)", "SELECT * FROM l JOIN r USING(rowid)",
                    "SELECT * FROM l JOIN r USING(i,j)", "SELECT * FROM r NATURAL JOIN b ON true"):
            self.cli(sql, error=True)

    def test_multiple_shared_keys(self):
        self.create("""CREATE TABLE x(id INTEGER PRIMARY KEY, a INTEGER, b TEXT);
                       CREATE TABLE y(k INTEGER PRIMARY KEY, A INTEGER, B TEXT);
                       CREATE TABLE z(c INTEGER PRIMARY KEY, a INTEGER);
                       INSERT INTO x VALUES(1,1,'x'),(2,2,'X'),(3,2,'y'),(4,NULL,'x'),(5,2,NULL);
                       INSERT INTO y VALUES(11,1,'x'),(12,1,'x'),(13,2,'x'),(14,NULL,'x'),(15,2,NULL);
                       INSERT INTO z VALUES(21,2),(22,1);""")
        for join in ("NATURAL LEFT JOIN y", "LEFT JOIN y USING(a,b)", 'LEFT JOIN y USING("B",A)'):
            self.compare(f"SELECT * FROM x {join} ORDER BY id,k",
                         f"SELECT y.*,a,b FROM x {join} JOIN z USING(a) ORDER BY id,k",
                         f"SELECT count(*) FROM x {join} WHERE y.b IS NULL",
                         f"SELECT a,b,y.a,y.b,z.a FROM x {join} LEFT JOIN z USING(a) ORDER BY id,k")
        self.compare("SELECT * FROM x NATURAL JOIN y NATURAL LEFT JOIN z ORDER BY id,k,c",
                     "SELECT * FROM x NATURAL LEFT JOIN y JOIN z ON z.a=y.a ORDER BY id,k,c")
        for keys in ("a,b,c", "B,b", "missing", "", "a,"):
            self.cli(f"SELECT * FROM x JOIN y USING({keys})", error=True)

    def test_compound_on(self):
        for predicate in ("a.id=b.k AND b.id=1", "a.id=b.k AND b.id>2", "a.id=a.id", "a.id>b.k",
                          "a.id=b.id AND b.name=a.title", "b.name=a.title OR b.id=a.id", "a.id<2",
                          "b.k IS NULL", "a.title=b.name AND a.id=b.k", "a.id=b.k AND b.id=NULL",
                          "a.id=b.k OR b.id=5 AND a.num>2", "NOT (a.id=b.k OR b.name LIKE 't%')",
                          "a.id=b.k AND (b.id IS NULL OR b.id<4)", "NULL", "a.id=b.k AND 0"):
            for join in ("JOIN", "LEFT JOIN"):
                source = f" FROM a {join} b ON {predicate}"
                self.compare("SELECT a.id,b.id" + source + " ORDER BY a.id,b.id",
                             "SELECT a.id" + source + " WHERE b.id IS NULL ORDER BY a.id",
                             "SELECT count(*)" + source + " WHERE b.id=2 OR a.id=1",
                             "SELECT a.id,count(b.id)" + source + " GROUP BY a.id ORDER BY a.id")
        # The sole right match can be discarded by WHERE. It must not
        # reappear as a fabricated NULL row. Also check the reverse probe.
        self.compare("SELECT b.id FROM b LEFT JOIN a ON a.id=b.k AND a.num>1 WHERE a.id IS NULL ORDER BY b.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k AND b.id=2 WHERE b.id IS NULL ORDER BY a.id",
                     "SELECT a.id FROM a LEFT JOIN b ON a.id=b.k AND b.id=2 WHERE b.id IS NULL OR b.id=5 ORDER BY a.id")
        query = "SELECT a.id,b.id FROM a LEFT JOIN b ON a.id=b.k AND b.id>=? WHERE a.id>=? ORDER BY a.id LIMIT ?"
        self.assertEqual(self.cli(query, "4", "1", "3"), "[1,5]\n[5,7]\n[6,null]\n")
        for expr in ("a.id=b.k AND", "a.id=b.k OR id=3", "a.num=b.name", "missing=b.id", "a.id=b.id OR a.id=1+2"):
            self.cli("SELECT a.id FROM a LEFT JOIN b ON " + expr, error=True)

    def test_null_matching(self):
        self.create("""CREATE TABLE l(i INTEGER PRIMARY KEY, k INTEGER);
                       CREATE TABLE r(j INTEGER PRIMARY KEY, k INTEGER);
                       INSERT INTO l VALUES(1,NULL),(2,NULL),(3,7),(5,9),(6,NULL);
                       INSERT INTO r VALUES(1,NULL),(2,5),(3,7),(4,NULL),(7,7);""")
        for kind in ("JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"):
            pair = f"SELECT i,j FROM l {kind} r ON "
            for on in ("l.k IS r.k", "r.k IS NOT DISTINCT FROM l.k", "l.k IS r.k AND i<j",
                       "l.k IS DISTINCT FROM r.k", "l.k IS r.k OR i=j", "NOT (l.k IS r.k)",
                       "l.k IS j", "r.k IS i", "l.k IS r.k AND j=i"):
                self.compare(pair + on + " ORDER BY i,j")
            self.compare(pair + "i=j WHERE l.k IS r.k ORDER BY i,j",
                         pair + "i=j WHERE l.k IS NOT r.k ORDER BY i,j",
                         f"SELECT count(*) FILTER(WHERE l.k IS r.k),count(*) FILTER(WHERE l.k=r.k) "
                         f"FROM l {kind} r ON i=j")
        # A rowid from the left join is nullable in the following probe.
        self.compare("SELECT i,r.j,s.j FROM l LEFT JOIN r ON i=r.j JOIN r s ON r.j IS s.k ORDER BY i,r.j,s.j")

    def test_null_probe_budget(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER)",
                    rows=[(i, None if i % 100 == 0 else i) for i in range(1024)])
        for term in ("x.k IS y.k", "y.k IS NOT DISTINCT FROM x.k", "x.id IS y.k", "y.id IS x.k"):
            self.compare(f"SELECT count(*) FROM t x JOIN t y ON {term}")
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER)", rows=[(i, None) for i in range(257)])
        self.compare("SELECT count(*) FROM t x JOIN t y ON x.k=y.k",
                     "SELECT x.id,y.id FROM t x JOIN t y ON x.k IS y.k LIMIT 1")
        for term in ("x.k IS y.k", "x.k IS y.k AND x.id>500", "x.id IS y.id OR x.k IS y.k"):
            self.assertIn("pair limit", self.cli(f"SELECT count(*) FROM t x JOIN t y ON {term}", error=True))

    def test_join_work_limit(self):
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER);
                     WITH RECURSIVE s(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM s WHERE i<257)
                     INSERT INTO t SELECT i,1 FROM s;""")
        for condition in ("x.k<>y.k", "x.k=y.k AND y.id>500", "x.id=y.id OR x.k=y.id"):
            for kind in ("JOIN", "LEFT JOIN"):
                query = f"SELECT count(*) FROM t x {kind} t y ON {condition}"
                self.assertIn("pair limit", self.cli(query, error=True))
        # A conjunctive key must avoid evaluating the entire product.
        self.compare("SELECT count(*) FROM t x LEFT JOIN t y ON x.id=y.id AND y.k=2",
                     "SELECT count(*) FROM t x JOIN t y ON y.k=1 AND x.id=y.id",
                     "SELECT count(*) FROM t x LEFT JOIN t y ON (x.k=y.k OR y.k IS NULL) AND y.id=x.id",
                     "SELECT count(*) FROM t x JOIN t y ON x.id=y.id AND NOT (x.k=y.k AND y.k=1)",
                     "SELECT count(*) FROM t x JOIN t y ON x.k=y.k AND x.id=y.id")
        for join in ("JOIN t y ON x.k=y.k", "CROSS JOIN t y"):
            self.assertIn("pair limit", self.cli("SELECT count(*) FROM t x " + join, error=True))
            self.compare("SELECT x.id,y.id FROM t x " + join + " LIMIT 2",
                         "SELECT count(*) FROM t x " + join + " WHERE x.id=1")

        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER)",
                    rows=[(i, 1) for i in range(256)])
        self.compare("SELECT count(*) FROM t x CROSS JOIN t y",
                     "SELECT count(*) FROM t x JOIN t y USING(k)")

    def test_rejections(self):
        for sql in ("SELECT id FROM a JOIN b ON a.id=b.k",
                    "SELECT a.id FROM a a1 JOIN b ON a1.id=b.k",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k WHERE id=1",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k ORDER BY id",
                    "SELECT a.id FROM a NATURAL RIGHT JOIN b",
                    "SELECT a.id FROM a NATURAL FULL OUTER JOIN b",
                    "SELECT a.id FROM a RIGHT JOIN b USING(id)",
                    "SELECT a.id FROM a FULL JOIN b USING(id)",
                    "SELECT a.id FROM a LEFT RIGHT JOIN b ON a.id=b.k",
                    "SELECT rowid FROM a LEFT JOIN b ON a.id=b.k",
                    "SELECT a.id FROM a JOIN b ON a.id=b.name",
                    "SELECT a.id FROM a JOIN b USING(unknown)",
                    "SELECT a.id FROM a JOIN a ON a.id=a.id",
                    "SELECT k FROM b x JOIN b y ON x.k=y.k",
                    "SELECT z.* FROM a JOIN b ON a.id=b.id",
                    "SELECT a.id FROM a JOIN b ON a.id=b.k JOIN a x ON x.id=b.bad"):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)

    def test_projection_skips_unneeded_overflow(self):
        self.create("""CREATE TABLE a(id INTEGER PRIMARY KEY, pad BLOB);
                       CREATE TABLE b(k INTEGER, pad BLOB);
                       INSERT INTO a VALUES(1, zeroblob(100000));
                       INSERT INTO b VALUES(1, zeroblob(100000))""", 512)
        run = subprocess.run([BINARY, self.file, "--stats", "SELECT a.id FROM b JOIN a ON a.id=b.k"],
                             text=True, capture_output=True, check=True)
        self.assertEqual(run.stdout, "[1]\n")
        for stats in run.stderr.splitlines()[1:]:
            self.assertIn("pages_visited=1 ", stats)
