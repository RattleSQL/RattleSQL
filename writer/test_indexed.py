"""Cross-check the named unique index before and after native SQLite edits."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

WRITER = os.environ.get("RATTLESQL_WRITER", "bazel-bin/writer/writer")
READER = os.environ.get("RATTLESQL_BIN", ".local/rattlesql")
TABLE = "SELECT * FROM items ORDER BY id"
COVER = "SELECT rank,id FROM items INDEXED BY by_rank WHERE rank BETWEEN 0 AND 9223372036854775807 ORDER BY rank"


class Indexed(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-index-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"

    def write(self, rows):
        args = [str(x) for row in rows for x in row]
        data = subprocess.check_output([WRITER, "--indexed", *args], timeout=10)
        with self.path.open("xb") as db:
            db.write(data)

    def check(self, rows):
        expected = sorted(rows)
        keys = sorted((rank, i) for i, rank, _ in rows)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute(TABLE).fetchall(), expected)
            self.assertEqual(db.execute(COVER).fetchall(), keys)
        for cmd, result in [([TABLE], expected), ([COVER], keys), (["--index", "by_rank"], keys)]:
            out = subprocess.check_output([READER, self.path, *cmd], timeout=10)
            self.assertEqual([tuple(json.loads(row)) for row in out.splitlines()], result)

    def test_empty(self):
        self.write([])
        self.check([])

    def test_serial_widths_and_native_updates(self):
        ids = [-(1 << 63), -1, 0, 1, (1 << 63) - 1]
        for bits in [7, 15, 23, 31, 47]:
            n = 1 << bits
            ids.extend([-n - 1, -n, n - 1, n])
        ranks = sorted(set(abs(x) for x in ids if x != -(1 << 63)))
        ranks.extend(range(100, 100 + len(ids) - len(ranks)))
        rows = [(i, r, "月" * (4000 if i == -1 else 9)) for i, r in zip(ids, reversed(ranks))]
        self.write(rows)
        self.check(rows)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM items WHERE id = -1")
            db.execute("UPDATE items SET rank = 500 WHERE id = 0")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO items VALUES (500,500,'conflict')")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO items VALUES (500,-1,'invalid')")
        self.check([(i, 500 if i == 0 else r, v) for i, r, v in rows if i != -1])

    def test_promoted_keys_and_native_rebalance(self):
        # Both integers need eight bytes. 185 entries fit, the next one
        # needs an interior root. 371 fills two leaves plus one divider.
        for n, dividers in [(185, 0), (186, 1), (371, 1), (372, 2), (4096, 22)]:
            with self.subTest(n=n):
                self.path.unlink(missing_ok=True)
                rows = [(-(1 << 63) + i, (1 << 62) - i, "x" if i else "雪" * 3000) for i in range(n)]
                self.write(rows)
                data = self.path.read_bytes()
                self.assertEqual(int.from_bytes(data[28:32], "big") * 4096, len(data))
                root = data[8192:12288]
                self.assertEqual(root[0], 2 if dividers else 10)
                self.assertEqual(int.from_bytes(root[3:5], "big"), dividers or n)
                self.check(rows)
                if not dividers:
                    continue
                # Delete the first promoted key and most of its left child.
                pos = int.from_bytes(root[12:14], "big")
                rank = int.from_bytes(root[pos+8:pos+16], "big")
                self.assertEqual(rank, sorted(r for _, r, _ in rows)[(n-dividers)//(dividers+1)])
                with closing(sqlite3.connect(self.path)) as db, db:
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute("INSERT INTO items VALUES(1,?,'duplicate')", (rank,))
                    db.execute("DELETE FROM items WHERE rank<=?", (rank,))
                    db.execute("INSERT INTO items VALUES(1,?,'reused')", (rank,))
                self.check([row for row in rows if row[1] > rank] + [(1, rank, "reused")])

    def test_rejections_before_output(self):
        cases = [(["1", "0", "t", "1", "1", "u"], "rowids"),
                 (["1", "0", "t", "2", "0", "u"], "UNIQUE"),
                 (["0", "-1", "t"], "CHECK"), (["1"], "triples"),
                 ([str(x) for i in range(600) for x in (i, min(i, 598), "x")], "UNIQUE")]
        for args, reason in cases:
            with self.subTest(reason=reason):
                p = subprocess.run([WRITER, "--indexed", *args], capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 1)
                self.assertIn(reason, p.stderr.decode())
                self.assertEqual(p.stdout, b"")
