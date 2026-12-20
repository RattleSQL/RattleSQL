"""Run Turso's overflow setups with SQLite as writer and result oracle."""
import json
import sqlite3

from support import DatabaseCase, ROOT

FIXTURES = ROOT / "third_party/turso"


class TursoTests(DatabaseCase):
    def test_overflow_columns(self):
        for name, table, count in [
            ("overflow-columns-before-and-after-large-value", "t", 40),
            ("overflow-values-across-end-of-page-bytes", "s", 521),
            ("overflow-record-header-spills-off-page", "w", 521),
        ]:
            with self.subTest(name=name):
                self.create((FIXTURES / f"{name}.sql").read_text(), 512)
                query = f"SELECT * FROM {table} ORDER BY rowid"
                db = sqlite3.connect(self.file)
                try:
                    expected = db.execute(query).fetchall()
                finally:
                    db.close()
                actual = self.cli(query).splitlines()
                self.assertEqual(len(expected), count)
                self.assertEqual(len(actual), count)
                for line, row in zip(actual, expected):
                    self.assertEqual(json.loads(line), [
                        {"hex": v.hex()} if isinstance(v, bytes) else v for v in row
                    ])

    def test_projections_on_both_sides_of_overflow(self):
        for name, table, projection in [
            ("overflow-columns-before-and-after-large-value", "t", "e, a, c, b, e"),
            ("overflow-values-across-end-of-page-bytes", "s", "tail, i, r, n, pad"),
            ("overflow-record-header-spills-off-page", "w", "last, c60, c30, c1, c2"),
        ]:
            with self.subTest(name=name):
                self.create((FIXTURES / f"{name}.sql").read_text(), 512)
                sql = f"SELECT {projection} FROM {table} ORDER BY rowid DESC"
                db = sqlite3.connect(self.file)
                try:
                    expected = list(db.execute(sql))
                finally:
                    db.close()
                actual = [json.loads(line) for line in self.cli(sql).splitlines()]
                self.assertEqual(actual, [list(row) for row in expected])

    def test_like_and_glob(self):
        self.create("""CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT);
                       INSERT INTO products VALUES (1, 'hat'), (4, 'sweater'), (5, 'sweatshirt');""")
        # Turso like.sqltest and glob/default.sqltest at e716c4d73a63. MIT, see third_party/turso/LICENSE.md.
        for sql in ("select * from products where name glob 'sweat*';",
                    "select * from products where name glob 'sweat?r';",
                    "select * from products where name like 'sweat%';",
                    "select * from products where name like 'SWEAT%';",
                    "select * from products where name like 'sweat_r';",
                    "select * from products where name like 'SwEaT_R';"):
            with self.subTest(sql=sql):
                db = sqlite3.connect(self.file)
                try:
                    expected = [list(row) for row in db.execute(sql)]
                finally:
                    db.close()
                self.assertEqual([json.loads(line) for line in self.cli(sql).splitlines()], expected)
