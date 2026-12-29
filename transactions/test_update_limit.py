"""Split a full index leaf by growing to 64 MiB or reusing the last page."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from struct import unpack_from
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
        for pages, free in ((16383, 0), (16384, 0), (16384, 1)):
            with self.subTest(pages=pages, free=free), TemporaryDirectory() as folder:
                path = Path(folder) / "transfer.db"
                sql = build_split(path)
                refuse = pages == 16384 and not free
                with closing(sqlite3.connect(path)) as db:
                    if free:
                        # Reuse requires an ownership check of every tree.
                        # Keep each filler row local to its own leaf. Allow
                        # for the interior pages SQLite adds along the way.
                        insert = "INSERT INTO other VALUES(zeroblob(3000))"
                        db.executemany(insert, [()] * 16000)
                        while db.execute("PRAGMA page_count").fetchone()[0] < pages - 1:
                            db.execute(insert)
                        db.execute("CREATE TABLE retired(x)")
                        db.execute("DROP TABLE retired")
                    else:
                        # Each overflow page holds 4,092 bytes and a link.
                        count, = db.execute("PRAGMA page_count").fetchone()
                        db.execute("INSERT INTO other VALUES(zeroblob(?))", ((pages - count) * 4092,))
                    db.commit()
                    self.assertEqual(db.execute("PRAGMA page_count").fetchone(), (pages,))
                    self.assertEqual(db.execute("PRAGMA freelist_count").fetchone(), (free,))
                    if not refuse:
                        self.assertEqual(db.execute(sql).rowcount, 1)
                    expected = ordered(db, "NOT INDEXED")
                    db.rollback()
                with path.open("rb") as stream:
                    token, count, head, saved = unpack_from(">4I", stream.read(40), 24)
                    self.assertEqual((count, head, saved), (pages, pages if free else 0, free))
                    if free:
                        stream.seek(-4096, 2)
                        self.assertEqual(stream.read(8), bytes(8))
                if refuse:
                    before = digest(path)
                    with self.assertRaisesRegex(experimental.Refused, "invalid transaction image length"):
                        experimental.update(path, sql, expected_counter=token, experimental=True)
                    self.assertEqual(digest(path), before)
                else:
                    self.assertTrue(experimental.update(path, sql, expected_counter=token, experimental=True))
                self.assertEqual(path.stat().st_size, 64 * 1024 * 1024)
                self.assertFalse(path.with_name("transfer.db-journal").exists())
                if free:
                    with path.open("rb") as stream:
                        self.assertEqual(stream.read(40)[32:], bytes(8))
                        stream.seek(-4096, 2)
                        self.assertEqual(stream.read(1), b"\x0a")  # now an index leaf
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    self.assertEqual(ordered(db, "NOT INDEXED"), expected)
                    self.assertEqual(ordered(db, 'INDEXED BY "by priority"'), expected)


if __name__ == "__main__":
    unittest.main()
