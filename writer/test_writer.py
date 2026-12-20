"""Round-trip a fresh image. Only SQLite opens the temporary database for editing."""
from contextlib import closing
import json
import os
from pathlib import Path
import random
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

WRITER = os.environ.get("RATTLESQL_WRITER", "bazel-bin/writer/writer")
READER = os.environ.get("RATTLESQL_BIN", ".local/rattlesql")
SQL = "SELECT * FROM items ORDER BY id"
DDL = "CREATE TABLE items(id INTEGER PRIMARY KEY, value TEXT)"


class Images(unittest.TestCase):
    def compare(self, path, rows):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("SELECT sql FROM sqlite_schema").fetchall(), [(DDL,)])
            self.assertEqual(db.execute(SQL).fetchall(), rows)
        # Force seeks to both sides of the first interior split and an absent key.
        if len(rows) >= 256:
            for pos in (0, 127, 128, 255, len(rows) - 1):
                key, value = rows[pos]
                query = f"SELECT value FROM items WHERE id = {key}"
                self.assertEqual(json.loads(subprocess.check_output([READER, path, query])), [value])
            missing = "SELECT * FROM items WHERE id = 999"
            self.assertEqual(subprocess.check_output([READER, path, missing]), b"")
        output = subprocess.check_output([READER, path, SQL])
        self.assertEqual([tuple(json.loads(line)) for line in output.splitlines()], rows)

    def round_trip(self, rows, pages=2):
        args = [str(value) for row in rows for value in row]
        with closing(sqlite3.connect(":memory:")) as reference:
            reference.execute(DDL)
            reference.executemany("INSERT INTO items VALUES (?, ?)", rows)
            self.assertEqual(reference.execute(SQL).fetchall(), rows)
        image = subprocess.check_output([WRITER, *args])
        self.assertEqual(len(image) % 4096, 0)
        self.assertEqual(int.from_bytes(image[28:32], "big") * 4096, len(image))
        if pages is not None:
            self.assertEqual(len(image), pages * 4096)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "new.db"
            with path.open("xb") as dbfile:
                dbfile.write(image)
            self.compare(path, rows)
            # Exercise SQLite's own page allocation and balancing on our file.
            occupied = {key for key, _ in rows}
            key = 111
            while key in occupied:
                key += 1
            addition = (key, "edited" * 900)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("INSERT INTO items VALUES (?, ?)", addition)
            self.compare(path, sorted(rows + [addition]))

    def reject(self, args, message):
        result = subprocess.run([WRITER, *args], capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn(message, result.stderr.decode())
        self.assertEqual(result.stdout, b"")

    def test_empty(self):
        self.round_trip([])

    def test_every_rowid_width(self):
        ids = [-(1 << 63), -1, 0, 1]
        for bits in range(7, 57, 7):
            ids.extend([(1 << bits) - 1, 1 << bits])
        self.round_trip([(i, "月 🌑\n'") for i in ids + [(1 << 63) - 1]])

    def test_serial_type_boundaries(self):
        for size in [0, 1, 57, 58, 4057]:
            with self.subTest(size=size):
                self.round_trip([(-1, "x" * size)])

    def test_exact_leaf_capacity(self):
        self.round_trip([(1, "x" * 4057), (2, "y" * 15)])
        self.round_trip([(1, "x" * 4057), (2, "y" * 16)], 4)

    def test_interior_levels(self):
        for leaves, pages in [(256, 258), (257, 261)]:
            with self.subTest(leaves=leaves):
                self.round_trip([(i, "t" * 2100) for i in range(-leaves, 0)], pages)
        # Three signed keys, each on its own leaf with a distinct overflow chain.
        self.round_trip([(i, "v" * 7000) for i in [-(1 << 63), 0, (1 << 63) - 1]], 8)

    def test_overflow(self):
        # With 4 KiB pages the local minimum is 489 and a link leaves 4092 bytes.
        # At 4577 text bytes a four-byte record header fills the chain exactly.
        for size, pages in [(4058, 3), (4576, 3), (4577, 3), (4578, 3),
                            (8149, 3), (8150, 4), (120000, 31)]:
            with self.subTest(size=size):
                self.round_trip([(1, "z" * size)], pages)
        self.round_trip([(-2, "雪" * 3000), (7, "q" * 5000)], 5)

    def test_mixed_pages(self):
        # Mix local records, overflow chains and quoted UTF-8 text in one tree.
        rng = random.Random(427)
        lengths = [1, 57, 58, 1999, 2100, 4057, 4058, 8150, 3, 5]
        for case in range(48):
            with self.subTest(case=case):
                keys = sorted(rng.sample(range(-10**8, 10**8), rng.randrange(1, 55)))
                rows = [(key, rng.choice(["⏳", "a", " ", '"']) * rng.choice(lengths)) for key in keys]
                self.round_trip(rows, pages=None)

    def test_no_output_on_invalid_input(self):
        self.reject(["1"], "pairs")
        for n in ["bad", str(1 << 63), str(-(1 << 63) - 1)]:
            self.reject([n, "one"], "invalid rowid")
        for n in ["-1", "0"]:
            self.reject(["0", "one", n, "two"], "strictly increasing")
