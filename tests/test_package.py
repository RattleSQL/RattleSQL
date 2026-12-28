"""Check links in the CLI guide before staging a release."""
import re
import unittest
from unittest.mock import patch

from support import BINARY, ROOT
from tools import package


class PackagedGuide(unittest.TestCase):
    def test_sibling_documents_follow_the_tag(self):
        tag = "v1.2.3"
        with patch.object(package, "BINARY", BINARY):
            files = package.cli_files(tag)
        guide = files["README.md"].decode()
        source = (ROOT / "docs/cli.md").read_text()
        links = set(re.findall(r"\]\(([^)]+)\)", guide))
        for link in re.findall(r"\]\(([^)]+)\)", source):
            path = link.split("#", 1)[0]
            if "/" not in path and path.endswith(".md"):
                with self.subTest(link=link):
                    self.assertTrue((ROOT / "docs" / path).is_file())
                    self.assertIn(f"https://github.com/RattleSQL/RattleSQL/blob/{tag}/docs/{link}", links)
        self.assertIn("examples/snapshot.py", links)
        self.assertIn("examples/snapshot.py", files)
