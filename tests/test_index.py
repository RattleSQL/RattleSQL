"""Physical index entries live on both interior and leaf pages."""
from contextlib import closing
import json
import sqlite3

from support import DatabaseCase, PAGE_SIZES


class IndexTests(DatabaseCase):
    def compare_index(self, name, sql):
        with closing(sqlite3.connect(self.file)) as db:
            expected = [[{"hex": v.hex()} if isinstance(v, bytes) else v for v in row]
                        for row in db.execute(sql)]
        actual = [json.loads(line) for line in self.cli("--index", name).splitlines()]
        self.assertEqual(actual, expected)

    def test_nonunique_descending_index(self):
        ids = [-(2**63), *range(-500, 500), 2**63-1]
        self.create('CREATE TABLE t(id INTEGER PRIMARY KEY, category, sub);'
                    'CREATE INDEX "By category" ON t(category DESC, sub);', 512,
                    [(i, i % 7 if i % 3 else None, "雪" + str(i % 17)) for i in ids])
        self.assertEqual(self.file.read_bytes()[1024], 2)  # interior index
        self.compare_index("by category", "SELECT category, sub, id FROM t ORDER BY category DESC, sub, id")
        self.cli("--index", "missing", error=True)
        self.cli("--index", "t", error=True)

    def test_index_payload_boundaries(self):
        for page in PAGE_SIZES:
            with self.subTest(page=page):
                maximum = ((page - 12) * 64 // 255) - 23
                minimum = ((page - 12) * 32 // 255) - 23
                rows = []
                for n in [maximum, page - 4 + minimum, page - 4 + maximum]:
                    # Place the BLOB length near serial-type and overflow boundaries.
                    for delta in range(-6, 2):
                        rows.append((bytes([len(rows)]) * (n + delta),))
                self.create("CREATE TABLE t(b BLOB UNIQUE)", page, rows)
                self.compare_index("sqlite_autoindex_t_1", "SELECT b, rowid FROM t ORDER BY b, rowid")

    def test_without_rowid_and_its_secondary_index(self):
        self.create('''CREATE TABLE t(note TEXT, a INTEGER, b TEXT, PRIMARY KEY(b DESC,a)) WITHOUT ROWID;
                       CREATE INDEX idx ON t(a);''', 512,
                    [("n"*200, i % 4, str(i)) for i in range(100)])
        self.compare_index("t", "SELECT b, a, note FROM t ORDER BY b DESC, a")
        self.compare_index("idx", "SELECT a, b FROM t ORDER BY a, b DESC")
        self.cli("--scan", "t", error=True)

    def test_index_cycle_and_bad_cell(self):
        self.create("CREATE TABLE t(k); CREATE INDEX ix ON t(k);", 512,
                    [(str(i)*4,) for i in range(400)])
        data = bytearray(self.file.read_bytes())
        root = 1024
        self.assertEqual(data[root], 2)
        offset = int.from_bytes(data[root + 12:root + 14], "big")
        data[root + offset:root + offset + 4] = (3).to_bytes(4, "big")
        self.file.write_bytes(data)
        self.assertIn("repeated page", self.cli("--index", "ix", error=True))
        data[root + 12:root + 14] = b"\x00\x02"
        self.file.write_bytes(data)
        self.assertIn("invalid cell", self.cli("--index", "ix", error=True))


class NumericFilterTests(DatabaseCase):
    def compare(self, sql):
        with closing(sqlite3.connect(self.file)) as db:
            expected = [list(row) for row in db.execute(sql)]
        actual = [json.loads(line) for line in self.cli(sql).splitlines()]
        self.assertEqual(actual, expected)
        self.assertEqual([list(map(type, row)) for row in actual], [list(map(type, row)) for row in expected])

    def test_numeric_storage_classes(self):
        values = [None, -(2**63), -(2**53)-1, -3, -1.5, 0, 0.5, 1, 1.25, 2, 2**53, 2**53+1,
                  2**63-1, float(2**63), -1.0e200, "no", bytes(1800), "345", "1abc", "雪"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, memo TEXT);"
                    "CREATE INDEX by_k ON t(k)", 512,
                    [(i, k, f"m{i}") for i, k in enumerate(values)])
        for condition in ("=0","=345", "=-3", "=9223372036854775807", "=-9223372036854775808",
                          "=9007199254740993", "BETWEEN -9223372036854775808 AND 9223372036854775807",
                          "BETWEEN -1 AND 1", "BETWEEN -2 AND 0", "BETWEEN 1 AND 2", "BETWEEN 3 AND 2"):
            with self.subTest(condition=condition):
                for projection in ("memo", "k,id", "count(*)"):
                    self.compare(f"SELECT {projection} FROM t NOT INDEXED WHERE k {condition} ORDER BY rowid")
                self.compare(f"SELECT id FROM t WHERE k {condition} ORDER BY id DESC LIMIT 2")
