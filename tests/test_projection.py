"""An omitted column should cost neither a materialized value nor a trailing page."""
import json
import subprocess

from support import BINARY, DatabaseCase, PAGE_SIZES


class ProjectionTests(DatabaseCase):
    def project(self, sql, expected):
        run = subprocess.run([BINARY, self.file, "--stats", sql], text=True, check=True,
                             timeout=10, capture_output=True)
        self.assertEqual(json.loads(run.stdout), expected)
        stats = dict(s.split("=") for s in run.stderr.splitlines()[-1].split())
        return int(stats["pages_visited"])

    def test_projected_page_counts(self):
        for page in PAGE_SIZES:
            with self.subTest(page=page):
                blob = bytes(range(256)) * (page // 64)
                self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, name, a, b, p BLOB, tail TEXT)",
                            page, [(127, "Titan", 0, None, blob, "Saturn")])
                self.assertEqual(self.project("SELECT id FROM t", [127]), 1)
                self.assertEqual(self.project("SELECT name, b, name, a FROM t",
                                              ["Titan", None, "Titan", 0]), 1)
                full = self.project("SELECT * FROM t", [127, "Titan", 0, None, {"hex": blob.hex()}, "Saturn"])
                self.assertEqual(full, self.file.stat().st_size // page - 1)
                self.assertEqual(self.project("SELECT tail, id FROM t", ["Saturn", 127]), full)

    def test_interleaved_spans_and_trailing_zero_widths(self):
        self.create("CREATE TABLE t(x, y, z, value, a, b, c)", 512,
                    [(bytes(4096), "雪" * 800, bytes(5120), 123456789123, None, 0, 1)])
        self.assertEqual(self.project("SELECT a,b,c FROM t", [None, 0, 1]), 1)
        self.project("SELECT value,y,a,y FROM t", [123456789123, "雪"*800, None, "雪"*800])

    def test_followed_links_still_detect_a_cycle(self):
        self.create("CREATE TABLE t(name, body BLOB, tail)", 512, [("Titan", bytes(8192), "Saturn")])
        data = bytearray(self.file.read_bytes())
        self.assertEqual(int.from_bytes(data[1020:1024], "big"), 3)
        data[1024:1028] = (3).to_bytes(4, "big")
        self.file.write_bytes(data)
        for q in ("SELECT tail FROM t", "SELECT * FROM t", "SELECT body FROM t"):
            self.assertIn("repeated page", self.cli(q, error=True))
        # Scope of the check is the chain we actually touch. This is not integrity_check.
        self.assertEqual(self.project("SELECT name FROM t", ["Titan"]), 1)

    def test_cycle_on_each_side_of_bitmap_boundaries(self):
        self.create("CREATE TABLE t(data BLOB, tail TEXT)", 512, [(bytes(140000), "last")])
        source = self.file.read_bytes()
        self.assertEqual(self.project("SELECT tail FROM t", ["last"]), len(source) // 512 - 1)
        for page in (63, 64, 65, 127, 128, 129, 255, 256, 257):
            with self.subTest(page=page):
                data = bytearray(source)
                start = (page - 1) * 512
                self.assertEqual(int.from_bytes(data[start:start+4], "big"), page + 1)
                data[start:start+4] = (page - 1).to_bytes(4, "big")
                self.file.write_bytes(data)
                self.assertIn("repeated page", self.cli("SELECT tail FROM t", error=True))
