"""Compare typed parameters across the Python cursor and callback paths."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from fixture import parameter_cases, DATA_ERRORS, REJECTED
import rattlesql


class TypedParameters(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "params.db"
        self.cases = parameter_cases(self.path)
        self.image = self.path.read_bytes()

    def test_sqlite_results(self):
        for connect, visit, source in [(rattlesql.connect, rattlesql.visit, self.path),
                                       (rattlesql.connect_image, rattlesql.visit_image, self.image)]:
            with closing(connect(source)) as db:
                cursor = db.cursor()
                for sql, params, names, expected in self.cases:
                    with self.subTest(sql=sql, param=repr(params[0])[:40], connect=connect.__name__):
                        cursor.execute(sql, params)
                        self.assertEqual([d[0] for d in cursor.description], names)
                        buffered = cursor.fetchall()
                        self.assertEqual(buffered, expected)
                        types = [tuple(map(type, row)) for row in expected]
                        self.assertEqual([tuple(map(type, row)) for row in buffered], types)
                        rows = []
                        self.assertTrue(visit(source, sql, rows.append, params))
                        self.assertEqual(rows, expected)
                        self.assertEqual([tuple(map(type, row)) for row in rows], types)
        self.assertEqual(self.path.read_bytes(), self.image)

    def test_data_errors_after_columns(self):
        for visit, source in [(rattlesql.visit, self.path), (rattlesql.visit_image, self.image)]:
            for sql, params, name in DATA_ERRORS:
                with self.subTest(sql=sql, visit=visit):
                    columns = []
                    with self.assertRaises(rattlesql.OperationalError) as failed:
                        visit(source, sql, self.fail, params, on_columns=columns.append)
                    self.assertEqual(failed.exception.code, "RSQL_READ")
                    self.assertEqual(columns, [(name,)])

    def test_rejections_before_callbacks(self):
        for sql, params in REJECTED:
            with self.subTest(sql=sql), self.assertRaises(rattlesql.OperationalError):
                rattlesql.visit(self.path, sql, self.fail, params, on_columns=self.fail)
        sql = "SELECT id FROM sample WHERE raw=?"
        for params in ([1.5], [True], [memoryview(b"x")], [bytearray(b"x")], b"x", "x"):
            with self.assertRaises(TypeError):
                rattlesql.query_image(self.image, sql, params)
        with self.assertRaises(UnicodeEncodeError):
            rattlesql.query(self.path, sql, ["\ud800"])
        with self.assertRaises(rattlesql.ProgrammingError), closing(rattlesql.connect(self.path)) as db:
            db.execute(sql, [1.5])
