import json
import sqlite3

from support import DatabaseCase, PAGE_SIZES


class TreeTests(DatabaseCase):
    def test_schema_across_many_pages(self):
        self.create("".join(f"CREATE TABLE n{i}(a INT, b TEXT);" for i in range(160)), 512)
        db = sqlite3.connect(self.file)
        expected = [list(r) for r in db.execute("SELECT rowid,* FROM sqlite_schema ORDER BY rowid")]
        db.close()
        self.assertEqual([json.loads(r) for r in self.cli("--schema").splitlines()], expected)

    def test_all_record_encodings(self):
        values = [None, 0, 1, -1, -128, 127, -32768, 32767, -8388608, 8388607,
                  -(1 << 31), (1 << 31) - 1, -(1 << 47), (1 << 47) - 1,
                  -(1 << 63), (1 << 63) - 1, 0.25, -5.125, 1e-20, 1e25,
                  "Hello\n世界 🐍", '\x00"\\\t', "", bytes(range(256)), b""]
        self.create("CREATE TABLE t(value)", rows=[(v,) for v in values])
        expected = [[i, {"hex": v.hex()} if isinstance(v, bytes) else v]
                    for i, v in enumerate(values, start=1)]
        result = [json.loads(r) for r in self.cli("--scan", "T").splitlines()]
        self.assertEqual(result, expected)

    def test_rowid_varints_and_primary_key_storage(self):
        ids = sorted({-(1 << 63), -1, 0, 1, (1 << 63)-1} |
                     {2**k + dx for k in range(7, 57, 7) for dx in (-1, 0)})
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)",
                    rows=[(key, str(key)) for key in reversed(ids)])
        result = [json.loads(r) for r in self.cli("--scan", "t").splitlines()]
        self.assertEqual(result, [[k, None, str(k)] for k in ids])

    def test_local_and_overflow(self):
        for size in PAGE_SIZES:
            with self.subTest(size=size):
                lengths = [size - 40, size - 39, size - 38, size, 2*size+13]
                rows = [("x" * n,) for n in lengths]
                self.create("CREATE TABLE t(x)", size, rows)
                result = [json.loads(r) for r in self.cli("--scan", "t").splitlines()]
                self.assertEqual(result, [[i, x] for i, (x,) in enumerate(rows, start=1)])

    def test_missing_nonrowid_and_bad_encoding(self):
        self.create("CREATE TABLE t(x PRIMARY KEY) WITHOUT ROWID;")
        self.cli("--scan", "absent", error=True)
        self.cli("--scan", "t", error=True)
        self.create("PRAGMA encoding='UTF-16le'; CREATE TABLE t(x);")
        self.cli("--scan", "t", error=True)

    def test_cycle_and_invalid_cell_pointer(self):
        self.create("CREATE TABLE t(x)", 512, [("abc"*20,) for _ in range(100)])
        data = bytearray(self.file.read_bytes())
        self.assertEqual(data[512], 5)
        off = int.from_bytes(data[524:526], "big")
        data[512+off:516+off] = (2).to_bytes(4, "big")
        self.file.write_bytes(data)
        self.assertIn("repeated page", self.cli("--scan", "t", error=True))
        data[524:526] = b"\xff\xff"
        self.file.write_bytes(data)
        self.assertIn("invalid cell", self.cli("--scan", "t", error=True))

    def test_probes_share_the_repeated_page_guard(self):
        self.create("CREATE TABLE t(x)", 512, [("abc"*20,) for _ in range(100)])
        data = bytearray(self.file.read_bytes())
        self.assertEqual(data[512], 5)
        # Point the rightmost child at the leftmost child. COUNT avoids
        # emitting partial output while probing two different slots.
        off = int.from_bytes(data[524:526], "big")
        data[520:524] = data[512+off:516+off]
        self.file.write_bytes(data)
        self.assertIn("repeated page", self.cli("SELECT count(*) FROM t WHERE rowid IN (1,100)", error=True))

    def test_overflow_chain_integrity(self):
        self.create("CREATE TABLE t(x)", 512, [(bytes(2000),)])
        source = self.file.read_bytes()
        # Root 2 has a single cell packed against the end of the page.
        first = int.from_bytes(source[1020:1024], "big")
        self.assertEqual(first, 3)
        last = len(source) // 512
        for page, link, detail in [(first, first, "repeated page"),
                                   (first, 0, "outside snapshot"),
                                   (last, 1, "extra overflow")]:
            with self.subTest(page=page, link=link):
                data = bytearray(source)
                at = (page - 1) * 512
                data[at:at + 4] = link.to_bytes(4, "big")
                self.file.write_bytes(data)
                self.assertIn(detail, self.cli("SELECT x FROM t WHERE rowid=1", error=True))

    def test_overflow_transitions(self):
        # One BLOB field. Its record header is three bytes for these lengths.
        size = 512
        maximum = size - 35
        minimum = (size - 12) * 32 // 255 - 23
        payloads = [maximum, minimum + size - 4, maximum + size - 4]
        values = [bytes([delta + 1]) * (p + delta - 3)
                  for p in payloads for delta in (-1, 0, 1)]
        self.create("CREATE TABLE t(x BLOB)", size, [(v,) for v in values])
        for rowid, value in enumerate(values, 1):
            self.assertEqual(json.loads(self.cli(f"SELECT x FROM t WHERE rowid={rowid}")),
                             [{"hex": value.hex()}])
