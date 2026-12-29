"""Grow a full index leaf up to the preview's 64 MiB database limit."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import experimental
from test_index_update import build_split, ordered


def digest(path):
    result = sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            result.update(block)
    return result.digest()


class UpdateLimit(unittest.TestCase):
    def test_last_page(self):
        for pages in (16383, 16384):
            with self.subTest(pages=pages), TemporaryDirectory() as folder:
                path = Path(folder) / "transfer.db"
                sql = build_split(path)
                # The unrelated row stays on its own table leaf. Each extra
                # overflow page holds 4,092 payload bytes and a four-byte link.
                with closing(sqlite3.connect(path)) as db:
                    count, = db.execute("PRAGMA page_count").fetchone()
                    db.execute("INSERT INTO other VALUES(zeroblob(?))", ((pages - count) * 4092,))
                    db.commit()
                    self.assertEqual(db.execute("PRAGMA page_count").fetchone(), (pages,))
                    self.assertEqual(db.execute("PRAGMA freelist_count").fetchone(), (0,))
                    if pages == 16383:
                        self.assertEqual(db.execute(sql).rowcount, 1)
                    expected = ordered(db, "NOT INDEXED")
                    db.rollback()
                with path.open("rb") as stream:
                    token = int.from_bytes(stream.read(28)[24:], "big")
                if pages == 16384:
                    before = digest(path)
                    with self.assertRaisesRegex(experimental.Refused, "invalid transaction image length"):
                        experimental.update(path, sql, expected_counter=token, experimental=True)
                    self.assertEqual(digest(path), before)
                else:
                    self.assertTrue(experimental.update(path, sql, expected_counter=token, experimental=True))
                self.assertEqual(path.stat().st_size, 64 * 1024 * 1024)
                self.assertFalse(path.with_name("transfer.db-journal").exists())
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    self.assertEqual(ordered(db, "NOT INDEXED"), expected)
                    self.assertEqual(ordered(db, 'INDEXED BY "by priority"'), expected)


if __name__ == "__main__":
    unittest.main()
