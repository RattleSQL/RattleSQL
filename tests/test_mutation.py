"""Keep disposable proof packages out of the persistent Bazel cache."""
from contextlib import ExitStack
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import mutation


class MutationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(mutation, "ROOT", self.root))
        self.build = stack.enter_context(patch.object(mutation.subprocess, "run"))
        self.target = self.root / "mutation_example"
        self.target.mkdir()
        self.bin = self.root / ".local/bazel-data/build/bin"
        self.bin.mkdir(parents=True)
        (self.root / "bazel-bin").symlink_to(self.bin)
        self.output = self.bin / self.target.name

    def test_remove_only_new_output(self):
        shared = self.bin / "wire"
        shared.mkdir()
        source = shared / "wire.rtc"
        source.write_text("baseline")
        source.chmod(0o444)

        def reject(command, **kwargs):
            cache = self.output / "wire/wire.contracts.cache"
            cache.mkdir(parents=True)
            (cache / "input").hardlink_to(source)
            (cache / "source").symlink_to(shared)
            cache.chmod(0o555)
            return subprocess.CompletedProcess(command, 1, stdout="expected proof failure")

        self.build.side_effect = reject
        result = mutation.check_copy(self.target, "wire", "wire")
        self.assertEqual((result.returncode, result.stdout), (1, "expected proof failure"))
        self.assertFalse(self.output.exists())
        self.assertTrue(self.target.exists())
        self.assertEqual(source.read_text(), "baseline")
        self.assertEqual(source.stat().st_mode & 0o777, 0o444)

    def test_preserve_existing_package(self):
        self.output.mkdir()
        with self.assertRaises(FileExistsError):
            mutation.check_copy(self.target, "wire", "wire")
        self.build.assert_not_called()
        self.assertTrue(self.output.exists())

    def test_leave_unrelated_output_root_alone(self):
        outside = self.root / "other/bin"
        outside.mkdir(parents=True)
        (self.root / "bazel-bin").unlink()
        (self.root / "bazel-bin").symlink_to(outside)
        self.build.side_effect = lambda *args, **kwargs: (outside / self.target.name).mkdir()
        mutation.check_copy(self.target, "writer", "images")
        self.assertTrue((outside / self.target.name).exists())
