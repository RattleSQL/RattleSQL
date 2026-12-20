"""Reopen the frozen journal bytes with a separate Python process."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import capture
import crash
import reverse


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.path = Path(directory.name).resolve() / "replay.zip"
        capture.build(cls.path)

    def run_archive(self, path):
        return subprocess.run([sys.executable, "-I", path], cwd=path.parent,
                              capture_output=True, timeout=20)

    def test_matches_recorded_transfers(self):
        original = self.path.read_bytes()
        result = self.run_archive(self.path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertIn(b"All 18 recovered files", result.stdout)
        with ZipFile(self.path) as good:
            info = json.loads(good.read("capture.json"))
        cases = {case["cut"]: case for case in info["cases"]}
        self.assertEqual(list(cases), [*crash.CUTS, *reverse.STAGES, "rollback"])
        for item in json.loads(Path("site/transfer.json").read_text()):
            case = cases[item["cut"]]
            self.assertEqual(case["raw"], item["raw"])
            self.assertEqual(case["reopened"], item["reopened"])
        twice = json.loads(Path("site/rollback.json").read_text())
        self.assertEqual(cases["rollback"]["raw"], twice["partial"])
        self.assertEqual(cases["rollback"]["reopened"], twice["recovered"])

    def test_lost_journal(self):
        broken = self.path.with_name("missing.zip")
        with ZipFile(self.path) as good, ZipFile(broken, "x") as bad:
            # Drop the journal and its declaration so SQLite sees a valid half transfer.
            info = json.loads(good.read("capture.json"))
            for case in info["cases"]:
                if case["cut"] == "debit":
                    case["journal"] = False
            bad.writestr("capture.json", json.dumps(info))
            for name in good.namelist():
                if name not in ("capture.json", "debit/journal.bin"):
                    bad.writestr(name, good.read(name))
        failed = self.run_archive(broken)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b"debit gave unexpected balances", failed.stderr)

    def test_right_balances_wrong_bytes(self):
        changed = self.path.with_name("different.zip")
        with ZipFile(self.path) as good, ZipFile(changed, "x") as bad:
            for name in good.namelist():
                data = bytearray(good.read(name))
                if name == "ready/pages.bin":
                    data[63] ^= 1  # SQLite user_version. Neither account is affected.
                bad.writestr(name, data)
        failed = self.run_archive(changed)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b"ready differs from the file recovered by RattleSQL", failed.stderr)
