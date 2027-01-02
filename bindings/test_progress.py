"""Interrupt page traversal even if a statement has produced no rows."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from fixture import batch_cases
import rattlesql


COUNT = "SELECT count(*) FROM samples"


class Progress(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "batch.db"
        batch_cases(self.path)
        self.image = self.path.read_bytes()

    def test_ordered_queue_index(self):
        # Count the pages added by the index on a fresh database. The
        # ticket suffix breaks ties, including the NULL run, in both walks.
        path = self.path.with_name("queue.db")
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""PRAGMA page_size=4096;
                CREATE TABLE jobs(ticket INTEGER PRIMARY KEY, priority INTEGER, body TEXT);""")
            db.executemany("INSERT INTO jobs VALUES(?,?,?)",
                           ((i, i%7 if i%5 else None, "雪"*500) for i in range(-600, 600)))
            db.commit()
            self.assertEqual(db.execute("PRAGMA freelist_count").fetchone(), (0,))
            before, = db.execute("PRAGMA page_count").fetchone()
            db.execute("CREATE INDEX pickup ON jobs(priority DESC)")
            after, = db.execute("PRAGMA page_count").fetchone()
            self.assertGreater(after-before, 2)
            expected = []
            for order in ("priority DESC,ticket", "priority,ticket DESC"):
                sql = "SELECT priority,ticket FROM jobs INDEXED BY pickup ORDER BY " + order
                expected.append((sql, db.execute(sql).fetchall()))
        image = path.read_bytes()
        for visit, source in [(rattlesql.visit, path), (rattlesql.visit_image, image)]:
            for sql, reference in expected:
                events = []
                self.assertFalse(visit(source, sql, self.fail, on_columns=events.append,
                                       on_progress=lambda n: events.append(n) or False, every=1))
                self.assertEqual(events, [("priority", "ticket"), 1])
                # The table occupies every original page except the schema.
                table = sql.replace("INDEXED BY pickup", "NOT INDEXED")
                for query, count in ((sql, after-before), (table, before-1)):
                    rows, pages = [], []
                    self.assertTrue(visit(source, query, rows.append, every=1,
                                          on_progress=lambda n: pages.append(n) or True))
                    self.assertEqual(rows, reference)
                    # Progress runs before the next visit, excluding schema reads.
                    self.assertEqual(pages, list(range(1, count)))
        self.assertEqual(path.read_bytes(), image)

    def test_recursive_graph_progress(self):
        sql = ("WITH q(n) AS (VALUES(?) UNION SELECT dst FROM links JOIN q ON links.src=q.n) "
               "SELECT n FROM q ORDER BY n LIMIT 5")
        with closing(sqlite3.connect(self.path)) as ref:
            ref.executescript("""CREATE TABLE links(id INTEGER PRIMARY KEY, dst INTEGER, b BLOB, src INTEGER);
                INSERT INTO links(dst,b,src) SELECT id+1,b,id FROM samples;""")
            expected = ref.execute(sql, [0]).fetchall()
        image = self.path.read_bytes()
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, image)]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, [0], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [("n",), 2, 4, 6])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, [0]))
            self.assertEqual(rows, expected)
        self.assertEqual(self.path.read_bytes(), image)

        # Reading the same walk twice must visit exactly the original pages.
        prefix = sql.partition("SELECT n FROM q ORDER")[0]
        visits = []
        for tail in ("SELECT n FROM q ORDER BY n",
                     "SELECT a.n FROM q a JOIN q b ON a.n=b.n ORDER BY a.n"):
            rows, pages = [], []
            self.assertTrue(rattlesql.visit_image(image, prefix + tail, rows.append, [0],
                                                  on_progress=lambda n: pages.append(n) or True, every=1))
            self.assertEqual(rows, [(n,) for n in range(514)])
            visits.append(pages)
        self.assertTrue(visits[0])
        self.assertEqual(*visits)

        chain = (prefix + ", summary(total) AS MATERIALIZED (SELECT count(*) FROM q) "
                 ", page AS NOT MATERIALIZED (SELECT total FROM summary WHERE total>0) SELECT total FROM page")
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, image)]:
            events = []
            self.assertFalse(visit(source, chain, self.fail, [0], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [("total",), 2, 4, 6])
            rows, pages = [], []
            self.assertTrue(visit(source, chain, rows.append, [0],
                                  on_progress=lambda n: pages.append(n) or True, every=1))
            self.assertEqual(rows, [(514,)])
            self.assertEqual(pages, visits[0])

    def test_materialized_progress(self):
        sql = "WITH q AS {} (SELECT id FROM samples) SELECT id FROM q LIMIT ?"
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            events = []
            self.assertFalse(visit(source, sql.format("MATERIALIZED"), self.fail, [1],
                                   on_columns=events.append, every=2,
                                   on_progress=lambda n: events.append(n) or n < 6))
            self.assertEqual(events, [("id",), 2, 4, 6])
            for hint in ("", "NOT MATERIALIZED", "MATERIALIZED"):
                pages, rows = [], []
                self.assertTrue(visit(source, sql.format(hint), rows.append, [1], every=1,
                                      on_progress=lambda n: pages.append(n) or True))
                self.assertEqual(rows, [(0,)])
                self.assertEqual(len(pages) >= 6, hint == "MATERIALIZED")

    def test_shared_cte_progress(self):
        base = "SELECT id,s,b FROM samples ORDER BY id LIMIT ? OFFSET ?"
        page = f"WITH q AS ({base}) "
        join = page + "SELECT a.id,b.b FROM q a JOIN q b ON a.id=b.id ORDER BY a.id"
        params = [400, 12]
        with closing(sqlite3.connect(self.path)) as db:
            expected = db.execute(join, params).fetchall()
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            self.assertFalse(visit(source, join, self.fail, params, on_progress=lambda n: n < 4, every=1))
            visits = []
            for sql in (page + "SELECT id,b FROM q ORDER BY id", join,
                        join.replace("AS (", "AS MATERIALIZED ("), join.replace("AS (", "AS NOT MATERIALIZED (")):
                rows, pages = [], []
                self.assertTrue(visit(source, sql, rows.append, params,
                                      on_progress=lambda n: pages.append(n) or True, every=1))
                self.assertEqual(rows, expected)
                visits.append(pages)
            self.assertGreater(len(visits[0]), 4)
            for pages in visits[1:]:
                self.assertEqual(pages, visits[0])

    def test_recursive_join_progress(self):
        sql = ("WITH seq(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM seq WHERE n<512) "
               "SELECT s.id FROM seq JOIN samples s ON seq.n=s.id ORDER BY s.id LIMIT 5")
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, [0], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [("id",), 2, 4, 6])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, [0]))
            self.assertEqual(rows, [(i,) for i in range(5)])

    def test_hidden_group_key_progress(self):
        # All five requested rows are known well before the last index page.
        # Cancellation must still interrupt validation before any row escapes.
        with closing(sqlite3.connect(self.path)) as ref:
            ref.executescript("CREATE TABLE events(ticket INTEGER); INSERT INTO events SELECT id FROM samples; "
                              "CREATE INDEX tickets ON events(ticket)")
            sql = ("SELECT min(rowid) AS event FROM events INDEXED BY tickets GROUP BY ticket "
                   "HAVING ticket>=? ORDER BY ticket LIMIT 5")
            expected = ref.execute(sql, [1]).fetchall()
        image = self.path.read_bytes()
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, image)]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, [1], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [("event",), 2, 4, 6])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, [1]))
            self.assertEqual(rows, expected)
        self.assertEqual(self.path.read_bytes(), image)

    def test_ordered_group_progress(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE INDEX words ON samples(s)")
            sql = "SELECT s,count(*) AS n FROM samples INDEXED BY words GROUP BY s HAVING n>=? ORDER BY s DESC LIMIT ?"
            expected = list(db.execute(sql, [1, 5]))
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, [1, 5], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [("s", "n"), 2, 4, 6])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, [1, 5]))
            self.assertEqual(rows, expected)

    def test_extremum_endpoint_progress(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("CREATE TABLE events(ticket INTEGER); INSERT INTO events SELECT id FROM samples; "
                             "CREATE INDEX tickets ON events(ticket DESC)")
            source = " FROM events INDEXED BY tickets WHERE ticket>=?"
            one = "SELECT rowid,max(ticket)" + source
            full = "SELECT count(*),max(ticket)" + source
            expected = db.execute(one, [1]).fetchall()
            totals = db.execute(full, [1]).fetchall()
        image = self.path.read_bytes()
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, image)]:
            rows = []
            # The endpoint fits within six visits. The count must keep going.
            self.assertTrue(visit(source, one, rows.append, [1], on_progress=lambda n: n < 6, every=2))
            self.assertEqual(rows, expected)
            events = []
            self.assertFalse(visit(source, full, self.fail, [1],
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [2, 4, 6])
            rows = []
            self.assertTrue(visit(source, full, rows.append, [1]))
            self.assertEqual(rows, totals)
        self.assertEqual(self.path.read_bytes(), image)

    def test_distinct_summary_progress(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE INDEX words ON samples(s)")
            sql = ("SELECT count(DISTINCT s) FILTER (WHERE id>?) AS words,count(*) AS n,avg(DISTINCT id>1) AS flag,"
                   "min(id) FILTER (WHERE id>2) AS lo,max(id) AS hi,count(DISTINCT id) AS ids "
                   "FROM samples INDEXED BY words LIMIT 1")
            expected = list(db.execute(sql, [512]))
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, [512], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [("words", "n", "flag", "lo", "hi", "ids"), 2, 4, 6])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, [512]))
            self.assertEqual(rows, expected)

    def test_sparse_distinct_progress(self):
        # Empty blobs recur every 39 rows. Only the last one passes.
        sql = ("SELECT b,count(s) AS n,count(DISTINCT s) FILTER (WHERE id>?) AS late "
               "FROM samples GROUP BY b ORDER BY b LIMIT 1")
        with closing(sqlite3.connect(self.path)) as db:
            expected = list(db.execute(sql, [500]))
        self.assertEqual(expected, [(b"", 14, 1)])
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, [500], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 8, every=2))
            self.assertEqual(events, [("b", "n", "late"), 2, 4, 6, 8])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, [500]))
            self.assertEqual(rows, expected)

    def test_filtered_group_progress(self):
        # All counts are zero. LIMIT can stop retaining groups but must
        # never hide an interruption in a later index page.
        sql = ("SELECT s,count(*) FILTER (WHERE id>?) AS n,count(DISTINCT s) FILTER (WHERE id>513) AS seen "
               "FROM samples INDEXED BY words "
               "GROUP BY s HAVING n=0 ORDER BY s LIMIT 1")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE INDEX words ON samples(s)")
            expected = list(db.execute(sql, [513]))
        self.assertEqual(expected, [("雪\0" + "0", 0, 0)])
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, [513], on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 6, every=2))
            self.assertEqual(events, [("s", "n", "seen"), 2, 4, 6])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, [513]))
            self.assertEqual(rows, expected)

    def test_text_probe_progress(self):
        # Neither boundary can be decided from the local prefix. Stop in
        # the first overflow chain, then repeat with both endpoints included.
        prefix = "雪" * 8192
        sql = "SELECT k,id FROM codes INDEXED BY by_k WHERE k BETWEEN ? AND ? ORDER BY k DESC,id DESC"
        params = [prefix + "B", prefix + "D"]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("CREATE TABLE codes(id INTEGER PRIMARY KEY,k TEXT); CREATE INDEX by_k ON codes(k)")
            db.executemany("INSERT INTO codes(k) VALUES(?)", [(prefix + x,) for x in "ABCDE"*4])
            expected = list(db.execute(sql, params))
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            events = []
            self.assertFalse(visit(source, sql, self.fail, params, on_columns=events.append,
                                   on_progress=lambda n: events.append(n) or n < 4, every=2))
            self.assertEqual(events, [("k", "id"), 2, 4])
            rows = []
            self.assertTrue(visit(source, sql, rows.append, params))
            self.assertEqual(rows, expected)

    def test_group_probe_progress(self):
        # One overflow key spans many pages. A subsequent probe must report
        # cumulative work after LIMIT and when WHERE suppresses every group.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE INDEX sizes ON samples(b)")
        for guard, args in [("", []), ("AND id>?", [512]), ("AND id BETWEEN ? AND ?", [256, 256])]:
            sql = ("SELECT b,count(*) AS n FROM samples INDEXED BY sizes WHERE b IN (?,?,?,?) "
                   f"{guard} GROUP BY b ORDER BY b LIMIT 1")
            params = [bytes(32769), b"", None, bytes(32769), *args]
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                expected = list(db.execute(sql, params))
            for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
                events = []
                self.assertFalse(visit(source, sql, self.fail, params, on_columns=events.append,
                                       on_progress=lambda n: events.append(n) or n < 16, every=4))
                self.assertEqual(events, [("b", "n"), 4, 8, 12, 16])
                rows = []
                self.assertTrue(visit(source, sql, rows.append, params))
                self.assertEqual(rows, expected)

    def test_interrupt_without_returning_a_row(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            for sql, params in [(COUNT, []), ("SELECT id FROM samples WHERE s=?", ["never"]),
                                ("SELECT ? AS name,count(*) FROM samples LIMIT ?", ["samples", 1]),
                                ("SELECT b FROM samples WHERE id=257", []),
                                ("SELECT id FROM samples WHERE id IN (SELECT id FROM samples)", []),
                                ("SELECT id FROM samples WHERE s IN (SELECT s FROM samples)", []),
                                ("SELECT id FROM samples WHERE b NOT IN (SELECT b FROM samples)", []),
                                ("SELECT x.id FROM samples x WHERE EXISTS (SELECT 1 FROM samples y "
                                 "WHERE y.id=x.id)", []),
                                ("WITH q AS (SELECT id FROM samples) SELECT count(*) FROM q", []),
                                ("SELECT typeof(count(*)) FROM (SELECT id FROM samples)", []),
                                ("SELECT avg(id) FROM (SELECT id FROM samples LIMIT ?) LIMIT 1", [513]),
                                ("SELECT count(*)-count(*) FILTER (WHERE id>?),sum(id),count(*) OVER () "
                                 "FROM samples", [260]),
                                ("SELECT count(*),sum(id) FILTER (WHERE id>?),count(*) OVER () "
                                 "FROM (SELECT id FROM samples)", [123]),
                                ("WITH q AS (SELECT id,s FROM samples) SELECT id FROM q WHERE s=? LIMIT 1", ["never"]),
                                ("SELECT id<=? AS early,count(*) FROM samples GROUP BY 1 ORDER BY 1", [125]),
                                ("SELECT id BETWEEN ? AND ? AS f,sum(id),count(s) FILTER (WHERE id<?) "
                                 "FROM samples GROUP BY f ORDER BY f LIMIT 1", [100, 300, 40]),
                                ("SELECT DISTINCT id IN (?,NULL),id>? FROM samples ORDER BY 1,2 LIMIT 1", [2, 3]),
                                ("SELECT id IN (?,NULL) AS picked,id>? AS late,sum(id) FROM samples "
                                 "GROUP BY 2,1 ORDER BY 1,2 LIMIT 1", [123, 20]),
                                ("SELECT s, count(*) FROM samples GROUP BY s LIMIT 1", []),
                                ("SELECT s, count(*) AS n FROM samples GROUP BY s HAVING n NOT IN (NULL,?)", [1]),
                                ("SELECT s, count(*) AS n FROM samples GROUP BY s HAVING n IS ?", [None]),
                                ("SELECT s, count(*) AS n FROM samples GROUP BY s "
                                 "HAVING n<count(*) FILTER (WHERE id>?)", [2]),
                                ("SELECT s FROM samples GROUP BY s HAVING count(*)>? OR count(*) IS ?", [2**63-1, None]),
                                ("SELECT min(id) FROM samples GROUP BY s HAVING s IN (?,NULL) ORDER BY s", ["absent"]),
                                ("SELECT s FROM samples GROUP BY s HAVING s BETWEEN ? AND ? ORDER BY s", ["z", "a"]),
                                ("SELECT s FROM samples GROUP BY s HAVING NOT min(id) FILTER (WHERE id>?)", [2**63-1]),
                                ("SELECT s FROM samples GROUP BY s HAVING NOT (count(*)=? OR "
                                 "(count(*)>? AND count(*) IS NOT ?))", [None, 0, None]),
                                ("SELECT s FROM samples GROUP BY s HAVING count(*) FILTER (WHERE id>?)>0 "
                                 "ORDER BY count(*) FILTER (WHERE id>?) DESC,s LIMIT 1", [2, 3]),
                                ("SELECT id FROM samples ORDER BY s DESC, id LIMIT 1", [])]:
                events = []

                def stop(pages):
                    events.append(pages)
                    return pages < 8

                self.assertFalse(visit(source, sql, self.fail, params, on_columns=lambda names: events.append("header"),
                                       on_progress=stop, every=2))
                self.assertEqual(events, ["header", 2, 4, 6, 8])
            rows = []
            self.assertTrue(visit(source, COUNT, rows.append, on_progress=self.fail, every=10000))
            self.assertEqual(rows, [(513,)])
            self.assertTrue(visit(source, COUNT + " LIMIT 0", self.fail, on_progress=self.fail))
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_values_and_join_probes(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            rows = []
            self.assertFalse(visit(source, "VALUES (?),(?),(?)", lambda r: rows.append(r) or False,
                                   [3, 7, 10], on_progress=self.fail, every=1))
            self.assertEqual(rows, [(3,)])
            batch = ("SELECT w.column1,s.id FROM (VALUES (?),(?),(?),(?)) w LEFT JOIN samples s "
                     "ON w.column1=s.id ORDER BY w.column1")
            expected = []
            self.assertTrue(visit(source, "SELECT id FROM samples WHERE id IN (3,512)", lambda r: None,
                                  on_progress=expected.append, every=1))
            actual = []
            page = []
            self.assertTrue(visit(source, batch, page.append, [512, None, 3, 3], on_progress=actual.append, every=1))
            self.assertEqual(page, [(None, None), (3, 3), (3, 3), (512, 512)])
            self.assertEqual(actual, expected)
            self.assertFalse(visit(source, batch, self.fail, [512, None, 3, 3], on_progress=lambda n: n < 2, every=1))

    def test_outer_page_window(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            inner = "SELECT id FROM samples ORDER BY id LIMIT 20 OFFSET 3"
            expected = []
            rows = []
            self.assertTrue(visit(source, "SELECT id FROM samples ORDER BY id LIMIT 2 OFFSET 5", rows.append,
                                  on_progress=expected.append, every=1))
            actual = []
            page = []
            self.assertTrue(visit(source, f"SELECT * FROM ({inner}) LIMIT 2 OFFSET 2", page.append,
                                  on_progress=actual.append, every=1))
            self.assertEqual((page, actual), (rows, expected))
            self.assertTrue(visit(source, f"SELECT * FROM ({inner}) LIMIT 0", self.fail,
                                  on_progress=self.fail, every=1))

    def test_aggregate_consumes_inner_window(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            inner = "SELECT id FROM samples ORDER BY id LIMIT ? OFFSET ?"
            rows, expected = [], []
            self.assertTrue(visit(source, inner, rows.append, [100, 3], on_progress=expected.append, every=1))
            answer, pages = [], []
            query = f"SELECT sum(id),count(*) FROM ({inner}) LIMIT ?"
            self.assertTrue(visit(source, query, answer.append, [100, 3, 1], on_progress=pages.append, every=1))
            self.assertEqual(answer, [(sum(r[0] for r in rows), len(rows))])
            self.assertEqual(pages, expected)
            self.assertTrue(visit(source, query, self.fail, [100, 3, 0], on_progress=self.fail, every=1))

    def test_filtered_limit_finishes_without_cancelling(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            sql = "SELECT id FROM (SELECT id FROM samples ORDER BY id) WHERE id>=2 LIMIT 2 OFFSET 1"
            expected = []
            rows = []
            self.assertTrue(visit(source, "SELECT id FROM samples WHERE id<=4", rows.append,
                                  on_progress=expected.append, every=1))
            events = []
            page = []
            self.assertTrue(visit(source, sql, page.append, on_progress=events.append, every=1))
            self.assertEqual((page, events), ([(3,), (4,)], expected))
            nested = ("WITH x AS (SELECT id FROM samples ORDER BY id LIMIT 100), "
                      "y AS (SELECT id AS k FROM x WHERE id>=2) SELECT k FROM y LIMIT 2 OFFSET 1")
            events.clear()
            page.clear()
            self.assertTrue(visit(source, nested, page.append, on_progress=events.append, every=1))
            self.assertEqual((page, events), ([(3,), (4,)], expected))
            self.assertFalse(visit(source, nested, lambda row: False))
            self.assertFalse(visit(source, sql, lambda row: False))
            def fail(row):
                if row == (4,):
                    raise ValueError("last match")
            with self.assertRaisesRegex(ValueError, "last match"):
                visit(source, sql, fail)

    def test_outer_join_cancellation(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            for mode, on in [("RIGHT", "0"), ("FULL", "x.id=y.id AND x.id<2")]:
                rows = []
                def stop(row):
                    rows.append(row)
                    return False
                sql = f"SELECT x.id,y.id FROM samples x {mode} JOIN samples y ON {on}"
                self.assertFalse(visit(source, sql, stop))
                self.assertEqual(rows, [(None if mode == "RIGHT" else 0, 0)])
                # Stop after the probe pass, inside the unmatched-right scan.
                rows.clear()
                self.assertFalse(visit(source, sql + " WHERE x.id IS NULL", stop))
                self.assertEqual(rows, [(None, 0 if mode == "RIGHT" else 2)])

    def test_join_progress_spans_both_trees(self):
        # The first side seeks one row. Visit numbering continues across the
        # root pages, although they belong to two scans of the same table.
        sql = "SELECT a.id FROM samples a JOIN samples b ON a.id=b.id WHERE a.id=1"
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            one = []
            self.assertTrue(visit(source, "SELECT id FROM samples WHERE id=1", lambda row: None,
                                  on_progress=one.append, every=1))
            boundary = len(one) + 1
            events = []

            def stop(pages):
                events.append(pages)
                return pages < boundary

            self.assertFalse(visit(source, sql, self.fail, on_progress=stop, every=1))
            self.assertEqual(events, [*one, boundary])
            rows = []
            self.assertTrue(visit(source, sql, rows.append))
            self.assertEqual(rows, [(1,)])
            # A text join cannot use the other side's rowid. Here each
            # equality in WHERE supplies one independent seek.
            narrow = ("SELECT a.id FROM samples a JOIN samples b ON a.s=b.s "
                      "WHERE a.id=1 AND (a.id=2 OR b.id=1) AND b.id=1")
            events.clear()
            self.assertFalse(visit(source, narrow, self.fail, on_progress=stop, every=1))
            self.assertEqual(events, [*one, boundary])
            events.clear()
            rows.clear()
            self.assertTrue(visit(source, narrow, rows.append, on_progress=events.append, every=1))
            self.assertEqual(rows, [(1,)])
            # Progress fires before the next visit. There is no final
            # callback after the last leaf of the second seek.
            self.assertEqual(events, list(range(1, 2 * boundary)))
            membership = "SELECT id FROM samples WHERE id IN (SELECT id FROM samples WHERE id=1)"
            exists = "SELECT x.id FROM samples x WHERE EXISTS(SELECT 1 FROM samples y WHERE y.id=x.id AND y.id=1)"
            correlated = "SELECT x.id FROM samples x WHERE x.id IN (SELECT y.id FROM samples y WHERE y.id=x.id AND y.id=1)"
            joined = ("WITH a AS (SELECT id FROM samples WHERE id=1), b AS (SELECT id FROM samples) "
                      "SELECT a.id FROM a JOIN b USING(id)")
            window = ("SELECT a.id,lag(b.s) OVER (ORDER BY a.id) FROM samples a "
                      "JOIN samples b ON a.id=b.id WHERE a.id=1")
            titles = "SELECT id FROM samples WHERE s IN (SELECT s FROM samples WHERE id=1)"
            offset = ("SELECT a.id,b.id FROM samples a JOIN samples b ON b.id=a.id-1 "
                      "WHERE a.id BETWEEN 1 AND 3 AND a.s IS DISTINCT FROM b.s ORDER BY a.id")
            for query in (membership, titles, exists, correlated, joined, window, offset):
                events.clear()
                self.assertFalse(visit(source, query, self.fail, on_progress=stop, every=1))
                self.assertEqual(events, [*one, boundary])

    def test_descending_membership_progress(self):
        prefix = "SELECT count(*) FROM jobs a INDEXED BY queue WHERE "
        queries = [prefix + "NOT EXISTS (SELECT 1 FROM jobs b INDEXED BY queue WHERE b.priority=a.id)",
                   prefix + "a.id IN (SELECT priority FROM jobs INDEXED BY queue)",
                   prefix + "a.id NOT IN (SELECT priority FROM jobs INDEXED BY queue WHERE priority IS NOT NULL)"]
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""CREATE TABLE jobs(id INTEGER PRIMARY KEY,priority INTEGER);
                INSERT INTO jobs SELECT id,CASE WHEN id%5<>0 THEN id%16 END FROM samples;""")
            before, = db.execute("PRAGMA page_count").fetchone()
            db.execute("CREATE INDEX queue ON jobs(priority DESC)")
            pages = db.execute("PRAGMA page_count").fetchone()[0] - before
            cases = [(sql, db.execute(sql).fetchall()) for sql in queries]
        self.assertGreater(pages, 1)
        for sql, expected in cases:
            for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
                # Callbacks precede the next page. Stop just before crossing the boundary and on either side.
                for stop in (pages - 1, pages, pages + 1):
                    seen = []
                    self.assertFalse(visit(source, sql, self.fail, every=1,
                                           on_progress=lambda n: seen.append(n) or n < stop))
                    self.assertEqual(seen, list(range(1, stop + 1)))
                rows, seen = [], []
                self.assertTrue(visit(source, sql, rows.append, every=1, on_progress=seen.append))
                self.assertEqual(seen, list(range(1, 2 * pages)))  # No final notification.
                self.assertEqual(rows, expected)

    def test_join_window_delivery(self):
        sql = ("SELECT a.id,lead(b.id) OVER w,count(*) OVER () FROM samples a LEFT JOIN samples b "
               "ON a.id=b.id WINDOW w AS (ORDER BY a.id) ORDER BY a.id")
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            rows = []
            self.assertFalse(visit(source, sql, lambda row: rows.append(row) or False))
            self.assertEqual(rows, [(0, 1, 513)])
            self.assertTrue(visit(source, sql + " LIMIT 0", self.fail, every=1, on_progress=self.fail))
            self.assertTrue(visit(source, sql + " LIMIT 1 OFFSET 512", rows.append))
            self.assertEqual(rows[-1], (512, None, 513))

    def test_join_progress_reaches_each_source(self):
        sql = ("SELECT a.id,c.id,d.id FROM samples a LEFT JOIN samples b USING(id) "
               "JOIN samples c ON c.id=b.id LEFT JOIN samples d ON d.id=c.id")
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            scan = []
            self.assertTrue(visit(source, "SELECT id FROM samples", lambda r: None,
                                  on_progress=scan.append, every=1))
            for step in (2, 3):
                events = []
                stop = len(scan) * step + 1
                self.assertFalse(visit(source, sql, self.fail, every=1,
                                       on_progress=lambda n: events.append(n) or n < stop))
                self.assertEqual(events, list(range(1, stop + 1)))
            rows = []
            self.assertFalse(visit(source, sql, lambda row: rows.append(row) or False))
            self.assertEqual(rows, [(0, 0, 0)])
            self.assertTrue(visit(source, sql + " LIMIT 0", self.fail, every=1, on_progress=self.fail))

    def test_nested_exists_join_progress(self):
        # Read the same tree four times. Only the omitted ID has no witness.
        sql = ("SELECT a.id FROM samples a JOIN samples b ON a.id=b.id WHERE NOT EXISTS "
               "(SELECT 1 FROM samples v WHERE (v.id IN (SELECT f.id FROM samples f WHERE f.id<>?) "
               "AND v.id=(b.id)) LIMIT 1) ORDER BY a.id")
        with closing(sqlite3.connect(self.path)) as db:
            expected = db.execute(sql, [257]).fetchall()
        self.assertEqual(expected, [(257,)])
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            scan = []
            self.assertTrue(visit(source, "SELECT id FROM samples", lambda row: None,
                                  on_progress=scan.append, every=1))
            pages = len(scan) + 1
            self.assertGreater(pages, 1)
            # Stop after the first page of the IN set, the witness scan and each joined input.
            for stage in range(4):
                stop = stage * pages + 1
                events = []
                self.assertFalse(visit(source, sql, self.fail, [257], every=1,
                                       on_progress=lambda n: events.append(n) or n < stop))
                self.assertEqual(events, list(range(1, stop + 1)))
            events, rows = [], []
            self.assertTrue(visit(source, sql, rows.append, [257], every=1, on_progress=events.append))
            self.assertEqual(events, list(range(1, 4 * pages)))
            self.assertEqual(rows, expected)
            self.assertTrue(visit(source, sql + " LIMIT 0", self.fail, [257], every=1, on_progress=self.fail))

    def test_join_subquery_progress(self):
        # The second input scans two roots. The next physical table must
        # start counting after both of them, even on a same-table join.
        sql = ("SELECT a.id,b.id FROM samples a JOIN "
               "(SELECT x.id AS k FROM samples x JOIN samples y USING(id)) q ON q.k=a.id "
               "JOIN samples b ON b.id=q.k ORDER BY a.id")
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            scan = []
            self.assertTrue(visit(source, "SELECT id FROM samples", lambda row: None,
                                  on_progress=scan.append, every=1))
            pages = len(scan) + 1
            for step in (1, 2, 3):
                stop = step * pages
                events = []
                self.assertFalse(visit(source, sql, self.fail, every=1,
                                       on_progress=lambda n: events.append(n) or n < stop))
                self.assertEqual(events, list(range(1, stop + 1)))
            events, rows = [], []
            self.assertTrue(visit(source, sql, rows.append, every=1, on_progress=events.append))
            self.assertEqual(events, list(range(1, 4 * pages)))
            self.assertEqual(rows, [(i, i) for i in range(513)])

    def test_indexed_join_progress(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""CREATE TABLE t(i INTEGER PRIMARY KEY, k INTEGER, v BLOB);
                CREATE INDEX ix ON t(k);
                INSERT INTO t SELECT id,id%2,b FROM samples;""")
        inner = "SELECT i,v FROM t INDEXED BY ix WHERE k=1"
        joined = (f"SELECT a.i,b.v FROM ({inner}) a JOIN ({inner}) b ON a.i=b.i "
                  "ORDER BY a.i LIMIT 1")
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            first = []
            self.assertTrue(visit(source, inner, lambda row: None, on_progress=first.append, every=1))
            visits = len(first)+1
            self.assertGreater(visits, 128)
            for stop in (1, visits-1, visits, visits+1, visits*2-1):
                events = []
                self.assertFalse(visit(source, joined, self.fail, every=1,
                                       on_progress=lambda n: events.append(n) or n < stop))
                self.assertEqual(events, list(range(1, stop+1)))
            events, rows = [], []
            self.assertTrue(visit(source, joined, rows.append, on_progress=events.append, every=1))
            self.assertEqual(events, list(range(1, visits*2)))
            self.assertEqual(rows, [(1, b"\x01")])
            uneven = []
            self.assertTrue(visit(source, joined, lambda row: None, on_progress=uneven.append, every=17))
            self.assertEqual(uneven, list(range(17, visits*2, 17)))

    def test_union_progress(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("CREATE INDEX words ON samples(s)")
        arms = [
            "SELECT id FROM samples WHERE id=1",
            "SELECT b FROM samples INDEXED BY words WHERE s=?",
            "SELECT a.id FROM samples a JOIN samples b ON a.id=b.id WHERE a.id=2",
            "SELECT id FROM samples WHERE id IN (SELECT id FROM samples WHERE id=3)",
            "SELECT count(*) FROM (SELECT id FROM samples WHERE id=4)",
        ]
        sql = " UNION ALL ".join(arms)
        params = ["雪\0" + "1"]
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            stops, rows, events = [], [], []
            visits = 0
            for arm in arms:
                trace = []
                self.assertTrue(visit(source, arm, rows.append, params if "?" in arm else [],
                                      on_progress=trace.append))
                visits += len(trace)+1
                stops.append(visits)
            self.assertEqual(rows, [(1,), (b"\x01",), (2,), (3,), (1,)])
            for i, stop in enumerate(stops[:-1]):
                seen = []
                events.clear()
                self.assertFalse(visit(source, sql, seen.append, params,
                                       on_progress=lambda n: events.append(n) or n < stop))
                self.assertEqual(events, list(range(1, stop+1)))
                self.assertEqual(seen, rows[:i+1])
            for interval in [1, 7, 31]:
                events.clear()
                result = []
                self.assertTrue(visit(source, sql, result.append, params, every=interval, on_progress=events.append))
                self.assertEqual(events, list(range(interval, visits, interval)))
                self.assertEqual(result, rows)
            self.assertTrue(visit(source, sql + " LIMIT 0", self.fail, params, on_progress=self.fail))
            count = f"SELECT count(*) FROM ({sql})"
            self.assertTrue(visit(source, count + " LIMIT 0", self.fail, params, on_progress=self.fail))
            for stop in stops[:-1]:
                self.assertFalse(visit(source, count, self.fail, params, on_progress=lambda n: n < stop))
            result, events = [], []
            self.assertTrue(visit(source, count, result.append, params, on_progress=events.append))
            self.assertEqual(events, list(range(1, visits)))
            self.assertEqual(result, [(len(rows),)])
            for op in (" UNION ", " EXCEPT ", " INTERSECT "):
                distinct = op.join(arms)
                self.assertTrue(visit(source, distinct + " LIMIT 0", self.fail, params, on_progress=self.fail))
                for stop in stops[:-1]:
                    events.clear()
                    self.assertFalse(visit(source, distinct + " LIMIT 1", self.fail, params,
                                           on_progress=lambda n: events.append(n) or n < stop))
                    self.assertEqual(events, list(range(1, stop+1)))
                result, events = [], []
                self.assertTrue(visit(source, distinct, result.append, params, on_progress=events.append))
                self.assertEqual(events, list(range(1, visits)))
                self.assertEqual(result, [(1,), (2,), (3,), (b"\x01",)] if op == " UNION " else [])
            ordered = sql + " ORDER BY 1 DESC"
            self.assertTrue(visit(source, ordered + " LIMIT 0", self.fail, params, on_progress=self.fail))
            for stop in stops[:-1]:
                events.clear()
                self.assertFalse(visit(source, ordered + " LIMIT 1", self.fail, params,
                                       on_progress=lambda n: events.append(n) or n < stop))
                self.assertEqual(events, list(range(1, stop+1)))
            result, events = [], []
            self.assertFalse(visit(source, ordered, lambda row: result.append(row) or False, params,
                                   on_progress=events.append))
            self.assertEqual(events, list(range(1, visits)))
            self.assertEqual(result, [(b"\x01",)])

    def test_progress_across_index_and_table(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""CREATE TABLE t(k INTEGER, v BLOB);
                CREATE INDEX ix ON t(k);
                INSERT INTO t SELECT CASE WHEN id%2=1 THEN 1 END, b FROM samples;""")
            expected = db.execute("SELECT v FROM t WHERE k=1 ORDER BY rowid").fetchall()
            page = db.execute("SELECT rowid FROM t WHERE k=1 ORDER BY v,rowid LIMIT 3 OFFSET 5").fetchall()
            filtered = db.execute("SELECT rowid FROM t WHERE k=1 AND (length(v)>0 OR rowid<1) "
                                  "ORDER BY v,rowid LIMIT 3 OFFSET 5").fetchall()
        query = "SELECT v FROM t INDEXED BY ix WHERE k=1 ORDER BY rowid"
        ordered = "SELECT rowid FROM t WHERE k=1 ORDER BY v,rowid LIMIT 3 OFFSET 5"
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            events, rows = [], []
            self.assertTrue(visit(source, query, rows.append, on_progress=events.append, every=1))
            self.assertEqual(rows, expected)
            self.assertGreater(len(events), 128)
            self.assertEqual(events, list(range(1, len(events)+1)))
            events.clear()
            self.assertFalse(visit(source, query, self.fail,
                                   on_progress=lambda n: events.append(n) or n < 2, every=1))
            self.assertEqual(events, [1, 2])
            # Even a late cancellation must not deliver a tentative candidate.
            events.clear()
            self.assertFalse(visit(source, ordered, self.fail,
                                   on_progress=lambda n: events.append(n) or n < 128, every=1))
            self.assertEqual(events, list(range(1, 129)))
            rows.clear()
            self.assertTrue(visit(source, ordered, rows.append))
            self.assertEqual(rows, page)
            events.clear()
            missing = "SELECT rowid FROM t INDEXED BY ix WHERE k IS ? ORDER BY v,rowid LIMIT 3 OFFSET 5"
            self.assertFalse(visit(source, missing, self.fail, [None],
                                   on_progress=lambda n: events.append(n) or n < 128, every=1))
            self.assertEqual(events, list(range(1, 129)))
            # A disjunction next to an indexed key still has to evaluate
            # the complete residual before skipping the first five hits.
            either = ("SELECT rowid FROM t INDEXED BY ix WHERE k=1 AND (length(v)>0 OR rowid<1) "
                      "ORDER BY v,rowid LIMIT 3 OFFSET 5")
            events.clear()
            self.assertFalse(visit(source, either, self.fail,
                                   on_progress=lambda n: events.append(n) or n < 128, every=1))
            self.assertEqual(events, list(range(1, 129)))
            rows.clear()
            self.assertTrue(visit(source, either, rows.append))
            self.assertEqual(rows, filtered)

    def test_progress_between_seeks(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""CREATE TABLE t(k INTEGER, v TEXT);
                CREATE INDEX ix ON t(k);
                INSERT INTO t VALUES (1,'a'),(2,'b'),(3,'c');""")
        query = "SELECT v FROM t WHERE k IN (3,NULL,1,3,2) ORDER BY k"
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.path.read_bytes())]:
            events = []
            self.assertTrue(visit(source, query, events.append, on_progress=events.append, every=1))
            self.assertEqual(events, [1, ("a",), 2, 3, ("b",), 4, 5, ("c",)])
            events.clear()
            self.assertFalse(visit(source, query, events.append,
                                   on_progress=lambda n: events.append(n) or n < 2, every=1))
            self.assertEqual(events, [1, ("a",), 2])
            for suffix in (" LIMIT 0", ""):
                empty = query.replace("(3,NULL,1,3,2)", "(NULL)") if not suffix else query + suffix
                self.assertTrue(visit(source, empty, self.fail, on_progress=self.fail, every=1))

    def test_error_and_reuse(self):
        error = ValueError("stop")

        def fail(_):
            raise error

        with self.assertRaises(ValueError) as caught:
            rattlesql.visit_image(self.image, COUNT, self.fail, on_progress=fail)
        self.assertIs(caught.exception, error)
        self.assertEqual(rattlesql.query(self.path, COUNT), [(513,)])
        for n in (-1, 0, 2**32, True, 1.25):
            with self.assertRaises(ValueError):
                rattlesql.visit(self.path, COUNT, self.fail, on_progress=self.fail, every=n)

    def test_interrupt_before_bad_child(self):
        bad = bytearray(self.image)
        self.assertEqual(bad[512], 5)
        bad[520:524] = (2).to_bytes(4, "big")  # root's rightmost child points back to itself
        bad = bytes(bad)
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.query_image(bad, COUNT)
        self.assertFalse(rattlesql.visit_image(bad, COUNT, self.fail, on_progress=lambda pages: pages < 2))
        compound = "SELECT 7 AS answer UNION ALL " + COUNT
        self.assertEqual(rattlesql.query_image(bad, compound + " LIMIT 1"), [(7,)])
        self.assertEqual(rattlesql.query_image(bad, f"SELECT count(*) FROM ({compound} LIMIT 1)"), [(1,)])
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.visit_image(bad, f"SELECT count(*) FROM ({compound})", self.fail)
        self.assertFalse(rattlesql.visit_image(bad, compound, lambda row: False, on_progress=self.fail))
        prefix = []
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.visit_image(bad, compound, prefix.append)
        self.assertEqual(prefix, [(7,)])
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.visit_image(bad, compound + " ORDER BY answer LIMIT 1", self.fail)
        # The last arm is prepared even when the first fifteen fill the page.
        wide = "SELECT 7 UNION ALL " * 15 + COUNT
        self.assertEqual(rattlesql.query_image(bad, f"SELECT count(*) FROM ({wide} LIMIT 15)"), [(15,)])
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.visit_image(bad, f"SELECT count(*) FROM ({wide})", self.fail)
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.visit_image(bad, wide + " ORDER BY 1 LIMIT 1", self.fail)
        mixed = "SELECT 7 UNION " + compound
        self.assertEqual(rattlesql.query_image(bad, mixed + " LIMIT 1"), [(7,)])
        with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
            rattlesql.visit_image(bad, mixed + " ORDER BY 1 LIMIT 1", self.fail)
        for op in ("UNION", "INTERSECT", "EXCEPT"):
            with self.assertRaisesRegex(rattlesql.OperationalError, "repeated page"):
                rattlesql.visit_image(bad, compound.replace("UNION ALL", op) + " LIMIT 1", self.fail)
