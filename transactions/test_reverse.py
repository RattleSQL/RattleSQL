"""Only SQLite creates the journal. Neither recovery path sees the other's writes."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import crash
import reverse


class SQLiteJournals(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="rattlesql-native-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = self.folder / "transfer.db"
        self.log = self.folder / "transfer.db-journal"

    def test_sqlite_kills(self):
        for stage, pages in zip(reverse.STAGES, [[], [3], [3], [3, 4], []]):
            with self.subTest(stage=stage):
                _, _, events = reverse.run(stage)
                self.assertEqual(events, [f"undo-{n}" for n in pages])

    def test_recover_after_second_kill(self):
        reverse.stop(self.folder, "flushed-credit")
        with crash.child(self.folder, "recover-sqlite") as p:
            for name in ("recover-locked", "verified", "undo-3"):
                crash.step(p, name)
                if name == "undo-3":
                    crash.kill(p)
                    break
                crash.resume(p)
        # The restored debit plus the still-present credit adds up to 140.
        raw = self.folder / "raw.db"
        raw.write_bytes(self.db.read_bytes())
        self.assertEqual(crash.sqlite(raw), (70, 70))
        other = crash.fork(self.folder, "other")
        reverse.restore(self.folder)
        self.assertEqual(crash.rattle(self.db), crash.OLD)
        self.assertEqual(crash.sqlite(other / "transfer.db"), crash.OLD)
        self.assertEqual(self.db.read_bytes(), (other / "transfer.db").read_bytes())

    def test_validate_second_segment_before_first_write(self):
        reverse.stop(self.folder, "flushed-credit")
        initial = self.db.read_bytes()
        log = self.log.read_bytes()
        sector = int.from_bytes(log[20:24], "big")
        second = ((sector + 4104 + sector - 1) // sector) * sector
        self.assertEqual(log[second:second + 8], bytes.fromhex("d9d505f920a163d7"))
        for offset in (second, second + 11, second + 19, second + 22, second + sector + 3,
                       second + sector + 51, second + sector + 4103):
            with self.subTest(offset=offset):
                bad = bytearray(log)
                bad[offset] ^= 1
                self.log.write_bytes(bad)
                result = subprocess.run([crash.WRITER, "recover-sqlite"], cwd=self.folder,
                                        input=b"+" * 12, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.db.read_bytes(), initial)
                self.assertEqual(self.log.read_bytes(), bad)

    def test_missing_published_record(self):
        reverse.stop(self.folder, "flushed-credit")
        log = self.log.read_bytes()
        sector = int.from_bytes(log[20:24], "big")
        self.log.write_bytes(log[:sector + 4104])
        result = subprocess.run([crash.WRITER, "recover-sqlite"], cwd=self.folder, input=b"+" * 12,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"without a published record", result.stderr)
