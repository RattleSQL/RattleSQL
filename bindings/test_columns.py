"""SQLite names belong to the projection, independent of the access path."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import rattlesql


class Columns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "names.db"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE t(MoonID INTEGER PRIMARY KEY, "Moon Name" TEXT, FooBar INTEGER);
                CREATE INDEX by_key ON t(FooBar);
                INSERT INTO t VALUES(128,'Titan',2);
                CREATE TABLE shadow(rowid TEXT, k INTEGER PRIMARY KEY DESC);
                CREATE TABLE wr(Name TEXT, k INTEGER PRIMARY KEY) WITHOUT ROWID;
                INSERT INTO wr VALUES('Io',1);
            """)
        self.image = self.path.read_bytes()

    def test_sqlite_column_names(self):
        for sql in (
            "SELECT * FROM t", "SELECT foobar,FooBar FROM t WHERE MoonID=0",
            'SELECT "MOON NAME",moonid,oid,rowid,_rowid_ FROM t',
            'SELECT ("MOON NAME"), ((t.moonid)), (rowid), (t.FooBar) AS "sort key" FROM t',
            'SELECT ("b"."FooBar") AS "_prefetch_related_val_tag_id", (a.MoonID)'
            ' FROM t a JOIN t b ON a.MoonID=b.MoonID WHERE a.MoonID=0',
            "SELECT rowid, foobar,oid FROM t INDEXED BY by_key WHERE foobar=2",
            "SELECT   CoUNT ( * )  FROM t LIMIT 0", "SELECT count(*) FROM t WHERE MoonID=3",
            "SELECT * FROM (SELECT rowid, t.fOObAr FROM t)",
            "SELECT * FROM (SELECT (q.foOBAr) FROM (SELECT * FROM t) q)",
            "SELECT * FROM (SELECT MoonID AS TrUe, FooBar AS false FROM t)",
            "SELECT * FROM (SELECT rowid, t.fOObAr FROM t) q WHERE q.FooBar<0",
            "WITH c AS (SELECT MoonID AS id FROM t) SELECT id AS moon FROM c LIMIT 0",
            "SELECT c.* FROM (SELECT MoonID,FooBar FROM t INDEXED BY by_key WHERE FooBar=2) c WHERE c.MoonID>1",
            "SELECT name FROM (SELECT * FROM wr) q WHERE q.k=1 LIMIT 1",
            "WITH q AS (SELECT rowid, t.FooBar FROM t WHERE rowid=0) SELECT q.* FROM q",
            "SELECT c.moonid,c.FOOBar FROM (SELECT MoonId, foobar FROM t) c",
            "SELECT * FROM (SELECT a.moonid, b.oid FROM t a JOIN t b ON a.MoonID=b.MoonID)",
            "WITH c AS (SELECT * FROM t) SELECT c.moonid, c.* FROM c",
            'SELECT m.MoonID AS "Track ID", m.* FROM t AS m WHERE m.MoonID = 0',
            'SELECT z.FooBar AS k, z.rowid AS id FROM t z INDEXED BY by_key WHERE z.FooBar=2 ORDER BY k,id',
            'SELECT count(1) AS "Number of rows" FROM main.t q',
            "SELECT   couNt ( 1 ) FROM t LIMIT 1 OFFSET 1", "SELECT count(1) FROM t LIMIT 0,2",
            'SELECT t.FooBar, SuM ( t.MoonID ), count(*) AS n FROM t WHERE MoonID=0 GROUP BY 1',
            'SELECT Count (FooBar), min("Moon Name"), max(t.MoonID) AS last FROM t',
            'SELECT a.MoonID, b."Moon Name" AS name FROM t a JOIN t b ON a.MoonID=b.MoonID',
            'SELECT a.MoonID, b."Moon Name" AS name FROM t a JOIN t b ON a.MoonID=b.MoonID WHERE a.MoonID=3',
            "SELECT a.MoonID FROM t a WHERE a.MoonID IN (SELECT b.FooBar FROM t b)",
            "SELECT (MoonID + 1), t.FooBar*0.25 AS quarter FROM t",
            "SELECT MoonID*2 FROM t WHERE MoonID=0",
            "SELECT 1 + 2, -1.5, 0xDEAF AS x, 'a''b', x'00ff', (2 * 3), true, FALSE, NULL",
            "SELECT NULL AS n, 1/0 AS ratio WHERE false",
            "SELECT sum(MoonID) AS s FROM t GROUP BY FooBar HAVING count(*)>=1 ORDER BY FooBar",
            "SELECT count(*) FROM t HAVING sum(FooBar)>99",
            "SELECT DISTINCT FooBar AS k, MoonID FROM t ORDER BY 2, 1",
            "SELECT Count (DISTINCT FooBar), avg(distinct MoonID), MAX(DISTINCT FooBar) FROM t",
            "SELECT a.*, b.* FROM t a LEFT JOIN t b ON b._rowid_=a.FooBar",
            "SELECT a.rowid, b.oid FROM t a LEFT JOIN t b ON b._rowid_=a.FooBar",
            "SELECT b.MoonID, count(*) AS n FROM t a LEFT JOIN t b ON a.FooBar=b.MoonID GROUP BY b.MoonID",
            "SELECT ROWID, _rowid_, oid, K FROM shadow", "SELECT * FROM wr",
            "SELECT K, NAME FROM wr", "SELECT oid,type,name FROM sqlite_schema ORDER BY rowid",
        ):
            with closing(sqlite3.connect(self.path)) as db:
                cursor = db.execute(sql)
                expected = [tuple(d[0] for d in cursor.description), *cursor.fetchall()]
            for visit, source in ((rattlesql.visit, self.path), (rattlesql.visit_image, self.image)):
                with self.subTest(sql=sql, api=visit.__name__):
                    events = []
                    self.assertTrue(visit(source, sql, events.append, on_columns=events.append))
                    self.assertEqual(events, expected)

    def test_cancel_before_rows_and_propagate_exceptions(self):
        sql = "SELECT * FROM t"
        events = []

        def fail(names):
            raise LookupError("metadata rejected")

        self.assertFalse(rattlesql.visit(self.path, sql, events.append, on_columns=lambda names: False))
        with self.assertRaisesRegex(LookupError, "metadata rejected"):
            rattlesql.visit_image(self.image, sql, events.append, on_columns=fail)
        with self.assertRaises(rattlesql.Error):
            rattlesql.visit(self.path, "SELECT missing FROM t", events.append, on_columns=events.append)
        self.assertEqual(events, [])
