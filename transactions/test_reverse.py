"""Only SQLite creates the journal. Neither recovery path sees the other's writes."""
import json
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
        replay = json.loads(Path("site/rollback.json").read_text())
        self.assertEqual(json.loads(json.dumps(reverse.twice())), replay)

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
