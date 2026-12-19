"""Exercise the same decoder used for real table keys, including its next cursor."""
import json
import subprocess
import unittest

from support import BINARY


class VarintTests(unittest.TestCase):
    def probe(self, data, start, value, end):
        result = subprocess.run([BINARY, "--varint", data.hex(), str(start)],
                                text=True, capture_output=True, timeout=5, check=True)
        self.assertEqual(json.loads(result.stdout), {"value": value, "next": end})
        self.assertEqual(result.stderr, "")

    def test_widths_offsets_and_suffix(self):
        for width in range(1, 10):
            encoded = b"\xff" * (width - 1) + (b"\xff" if width == 9 else b"\x7f")
            expected = 2 ** (64 if width == 9 else 7 * width) - 1
            for suffix in (b"", b"\x00", b"\xff\x80"):
                with self.subTest(width=width, suffix=suffix):
                    self.probe(b"\xde\xad" + encoded + suffix, 2, expected, width + 2)

    def test_truncation(self):
        for n in range(9):
            self.probe(b"\x42" + b"\x81" * n, 1, None, n + 1)
        self.probe(b"", 0, None, 0)
        self.probe(b"\x01", 7, None, 7)
        self.probe(b"", 2**64 - 1, None, 2**64 - 1)

    def test_noncanonical_and_ninth_payload_bit(self):
        self.probe(b"\x80\x00", 0, 0, 2)
        self.probe(b"\x80" * 9, 0, 128, 9)
        self.probe(bytes.fromhex("81 80 80 80 80 80 80 80 80"), 0, (1 << 57) + 128, 9)
        self.probe(bytes.fromhex("81 00 2a"), 0, 128, 2)

    def test_invalid_hex(self):
        for text in ("0", "gg", "🐍"):
            result = subprocess.run([BINARY, "--varint", text], text=True, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertIn("hex", result.stderr)
