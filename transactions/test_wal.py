"""Check every frame boundary against SQLite, including an uncommitted spill."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

import crash
import upgrade_cases as catalogue
from wal_capture import TABLE, capture, compare, packet, replay
from wal_checkpoint import exercise
from wal_readers import observe


def rechain(log, endian):
    """Re-encode the two SQLite checksum byte orders independently."""
    data = bytearray(log)
    width = 24 + int.from_bytes(log[8:12], "big")
    data[3] = 0x82 if endian == "<" else 0x83
    a = b = 0

    def include(buf):
        nonlocal a, b
        for x, y in struct.iter_unpack(endian + "II", buf):
            a = (a + x + b) & 0xffffffff
            b = (b + y + a) & 0xffffffff

    include(data[:24])
    struct.pack_into(">II", data, 24, a, b)
    for i in range(32, len(log), width):
        include(data[i:i+8])
        include(data[i+24:i+width])
        struct.pack_into(">II", data, i+16, a, b)
    return bytes(data)


class Wal(unittest.TestCase):
    def test_writer_retry_after_stale_read(self):
        # Two SQLite processes. The reader must drop its old view before it can write.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalogue.small_catalogue(root / "seed.db")
            worker = str(Path(catalogue.__file__).resolve())
            path = root / "wal/live.db"
            snapshot = root / "snapshot.db"
            update = "UPDATE Album SET Title='Retry session' WHERE AlbumId=1"
            with crash.child(root, worker, "--spill-worker", writer=sys.executable) as writer:
                crash.step(writer, "pinned")
                uri = path.as_uri() + "?mode=rw"
                with closing(sqlite3.connect(uri, uri=True, timeout=0, isolation_level=None)) as peer:
                    crash.resume(writer)
                    crash.step(writer, "spilled")
                    with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked") as busy:
                        peer.execute("BEGIN IMMEDIATE")
                    self.assertFalse(peer.in_transaction)
                    peer.execute("BEGIN")
                    self.assertEqual(catalogue.titles(peer), catalogue.EDITED)
                    crash.resume(writer)
                    crash.step(writer, "second")
                    with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked") as stale:
                        peer.execute(update)
                    if sys.version_info >= (3, 11):
                        self.assertEqual(busy.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
                        self.assertEqual(stale.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY_SNAPSHOT)
                    self.assertTrue(peer.in_transaction)
                    self.assertEqual(catalogue.titles(peer), catalogue.EDITED)
                    peer.execute("ROLLBACK")
                    peer.execute("BEGIN IMMEDIATE")
                    self.assertEqual(catalogue.titles(peer), catalogue.SECOND)
                    self.assertEqual(peer.execute(update).rowcount, 1)
                    peer.execute("COMMIT")
                    crash.kill(writer)
                    catalogue.backup(peer, snapshot)
            expected = (catalogue.SECOND[0], "Retry session")
            with closing(sqlite3.connect(uri, uri=True, timeout=0)) as reopened:
                self.assertEqual(catalogue.titles(reopened), expected)
            for sql, value in zip((catalogue.ARTIST, catalogue.ALBUM), expected):
                output = subprocess.check_output([crash.READER, snapshot, sql], timeout=10)
                self.assertEqual(json.loads(output), [value])

    def test_every_frame_and_torn_commits(self):
        for power in range(9, 17):
            size = 1 << power
            base, grown, shrunk, tail = capture(size)
            old = (len(base), ("Io",))
            large = compare(base, grown)
            small = compare(base, shrunk)
            self.assertEqual(large[1], ("Titan", "Europa"))
            self.assertEqual(small[1], ("Rhea",))
            self.assertGreater(large[0], old[0])
            self.assertGreater(large[0], small[0])
            # Check the empty WAL, header alone, every full frame and
            # both commit frames torn immediately before the final byte.
            cuts = {0, *range(32, len(tail)+1, size+24), len(grown)-1, len(shrunk)-1}
            for cut in sorted(cuts - {len(grown), len(shrunk)}):
                with self.subTest(size=size, end=cut):
                    expected = old if cut < len(grown) else large if cut < len(shrunk) else small
                    self.assertEqual(compare(base, tail[:cut]), expected)

    def test_readers_hold_checkpoint_and_restart(self):
        for power in range(9, 17):
            with self.subTest(size=1 << power):
                first, total, used = observe(1 << power)
                self.assertLess(first, total)
                self.assertEqual(used, 1)

    def test_kill_sqlite_during_checkpoint(self):
        self.assertEqual(exercise(4096, False), (7, 5))
        self.assertEqual(exercise(4096, True), (5, 4))

    def test_interrupted_checkpoint_requires_committed_first_page(self):
        size = 4096
        base, grown, _, _ = capture(size)
        target = replay(base, grown)
        partial = target[:size] + base[size:]
        self.assertEqual(replay(partial, grown), target)
        for log in (b"", grown[:32], grown[:-1], grown[:-1] + bytes([grown[-1] ^ 1])):
            self.reject(packet(partial, log), b"wrong database page count")
        # The same size in the header is insufficient. Match all of page 1.
        altered = bytearray(partial)
        altered[60] ^= 1
        self.reject(packet(altered, grown), b"wrong database page count")
        # A checksum-valid commit that lies about its final length must fail.
        short = bytearray(grown)
        struct.pack_into(">I", short, len(short) - (size + 24) + 4, len(target)//size - 1)
        self.reject(packet(base, rechain(short, "<")), b"wrong database page count")

    def test_checksums_salts_and_byte_orders(self):
        base, grown, committed, _ = capture(4096)
        for endian in ("<", ">"):
            encoded = rechain(committed, endian)
            self.assertEqual(compare(base, encoded)[1], ("Rhea",))
            self.assertEqual(replay(base, encoded), replay(base, committed))
            # Never skip a bad frame to reach a later valid commit.
            for start, expected in [(32, ("Io",)), (len(grown), ("Titan", "Europa"))]:
                for offset in (8, 12, 16, 20, 24, 24+4095):
                    damaged = bytearray(encoded)
                    damaged[start+offset] ^= 1
                    with self.subTest(endian=endian, start=start, offset=offset):
                        self.assertEqual(compare(base, damaged)[1], expected)

    def reject(self, data, reason):
        p = subprocess.run([crash.WRITER, "wal"], input=data, capture_output=True, timeout=10)
        self.assertEqual((p.returncode, p.stdout[:10]), (1, b""))
        self.assertIn(reason, p.stderr)

    def test_reject_bad_headers_and_impossible_sizes(self):
        base, grown, _, _ = capture(512)
        self.reject(b"", b"input sizes")
        self.reject(packet(base[:-1], grown), b"length")
        self.reject(packet(base, grown[:31]), b"short WAL header")
        self.reject(packet(base, grown)[:-1], b"short WAL input")
        self.reject(packet(base, grown) + b"x", b"trailing WAL input")
        self.reject(struct.pack(">II", 0, 2**32-1), b"input limit")
        self.reject(packet(base[:18] + b"\x01\x01" + base[20:], grown), b"WAL-mode")
        for i, reason in [(1, b"magic"), (5, b"version"), (9, b"page size"), (18, b"checksum"), (31, b"checksum")]:
            changed = bytearray(grown)
            changed[i] ^= 1
            self.reject(packet(base, changed), reason)
        for at, value, reason in [(32, 2**32-1, b"page limit"), (len(grown)-536+4, 2**32-1, b"commit size"),
                                  (len(grown)-536+4, len(base)//512 + 3, b"growth page")]:
            changed = bytearray(grown)
            struct.pack_into(">I", changed, at, value)
            self.reject(packet(base, rechain(changed, "<")), reason)

    def test_cli_still_refuses_wal(self):
        base, grown, _, _ = capture(4096)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.db"
            path.write_bytes(replay(base, grown))
            for sidecar in (False, True):
                if sidecar:
                    Path(str(path) + "-wal").write_bytes(grown)
                result = subprocess.run([crash.READER, path, TABLE], capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stdout), (1, b""))
                self.assertIn(b"journal", result.stderr)
