from support import DatabaseCase, PAGE_SIZES


class HeaderTests(DatabaseCase):
    def test_all_page_sizes(self):
        for size in PAGE_SIZES:
            with self.subTest(size=size):
                self.create("CREATE TABLE t(x)", size)
                self.assertEqual(self.cli(),
                    f"page_size={size} pages=2 usable={size} encoding=1\n")

    def test_invalid_headers(self):
        self.create("CREATE TABLE t(x)")
        data = self.file.read_bytes()
        for offset, value in [(0, b"?"), (16, b"\x03\x01"), (18, b"\x02"),
                              (22, b"\x01"), (31, b"\x09")]:
            with self.subTest(offset=offset):
                doc = bytearray(data)
                doc[offset:offset + len(value)] = value
                self.file.write_bytes(doc)
                self.cli(error=True)
        for stop in (0, 1, 99, 100, len(data)-1):
            with self.subTest(stop=stop):
                self.file.write_bytes(data[:stop])
                self.cli(error=True)

    def test_refuse_sidecars_without_modifying_them(self):
        self.create("CREATE TABLE t(x)")
        for suffix in ("-journal", "-wal"):
            with self.subTest(suffix=suffix):
                sidecar = self.file.with_name(self.file.name + suffix)
                sidecar.write_bytes(b"unrecovered")
                self.assertIn("journal or WAL", self.cli("--schema", error=True))
                self.assertEqual(sidecar.read_bytes(), b"unrecovered")
                sidecar.unlink()
