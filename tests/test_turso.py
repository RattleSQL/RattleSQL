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
