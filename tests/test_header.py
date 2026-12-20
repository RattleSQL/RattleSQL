import os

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

    def test_links_cannot_hide_a_sidecar(self):
        self.create("CREATE TABLE t(x); INSERT INTO t VALUES (42)")
        original = self.file
        folder = original.parent / "links"
        folder.mkdir()
        first = folder / "one.db"
        first.symlink_to("../" + original.name)
        for name, target in (("relative", first.name), ("absolute", first)):
            self.file = folder / name
            self.file.symlink_to(target)
            self.assertEqual(self.cli("SELECT * FROM t"), "[42]\n")
            for base in (original, self.file):
                for suffix in ("-journal", "-wal"):
                    with self.subTest(name=name, base=base.name, suffix=suffix):
                        sidecar = base.with_name(base.name + suffix)
                        sidecar.write_bytes(b"pending")
                        try:
                            self.assertIn("journal or WAL", self.cli("SELECT * FROM t", error=True))
                            self.assertEqual(sidecar.read_bytes(), b"pending")
                        finally:
                            sidecar.unlink()

    def test_refuse_multiple_hard_links(self):
        self.create("CREATE TABLE t(x)")
        original = self.file
        alias = original.with_name("other.db")
        alias.hardlink_to(original)
        for name in (original, alias):
            self.file = name
            self.assertIn("hard link", self.cli("--schema", error=True))
        self.file = original
        alias.unlink()
        self.assertEqual(self.cli("--tables"), '["t",2]\n')

    def test_refuse_dangling_sidecar(self):
        self.create("CREATE TABLE t(x)")
        sidecar = self.file.with_name(self.file.name + "-journal")
        sidecar.symlink_to("missing")
        self.assertIn("journal or WAL", self.cli("--tables", error=True))
        self.assertTrue(sidecar.is_symlink())

    def test_refuse_link_loop_and_fifo_without_waiting_for_a_writer(self):
        self.file.symlink_to(self.file.name)
        self.assertIn("link", self.cli("--tables", error=True))
        self.file.unlink()
        os.mkfifo(self.file)
        self.assertIn("regular file", self.cli("--tables", error=True))
