"""Exercise the guide and plan rules without touching the working tree."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import context


class ContextTests(unittest.TestCase):
    def test_budget_in_unicode_characters(self):
        full = ("雪" * 120 + "\n") * context.LIMIT
        self.assertEqual(list(context.limits(full)), [])
        self.assertIn(f"{context.LIMIT + 1} lines", next(context.limits(full + "x")))
        self.assertIn("121 characters", next(context.limits("a" * 121)))

    def test_scope_and_inheritance(self):
        def guides(path):
            return list(map(str, context.guide_chain(Path(path))))

        self.assertEqual(guides("wire/src/lib.rt"), ["AGENTS.md", "wire/AGENTS.md", "wire/src/AGENTS.md"])
        self.assertEqual(guides("wire/proofs/Lib.antt"), ["AGENTS.md", "wire/AGENTS.md"])
        self.assertEqual(guides("proofs/Lib.antt"), ["AGENTS.md"])
        self.assertEqual(guides("site/icon.png"), ["AGENTS.md"])

    def test_missing_guides_and_broken_references(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(context, "ROOT", Path(directory)):
            root = Path(directory)
            (root / "AGENTS.md").write_text("Start here")
            plan = "## Now\nRun the [first case](tests/case.py)."
            files = {Path("AGENTS.md"), Path("PLAN.md"), Path("tests/case.py")}
            errors = list(context.check(files, plan))
            self.assertTrue(any("tests/AGENTS.md" in error for error in errors))
            self.assertTrue(any("tests/case.py" in error for error in errors))
            (root / "tests").mkdir()
            (root / "tests/AGENTS.md").write_text("Run tests")
            (root / "tests/case.py").touch()
            files.add(Path("tests/AGENTS.md"))
            self.assertEqual(list(context.check(files, plan)), [])

    def test_readme_follows_the_progress_file(self):
        report = {"release": "v9", "updated": "2026-12-05", "today": "It reads.",
                  "rows": [{"name": "Save", "works": [2, "Yes"], "tested": [1, "Some"], "proved": [0, "Not yet"]}]}
        page = "Intro\n<!-- today -->\nold\n<!-- /today -->\nWhy\n<!-- progress -->\n<!-- /progress -->\nEnd\n"
        filled = context.status(page, report)
        self.assertIn("> **In development.** It reads.", filled)
        self.assertIn("| **Save** | ● Yes | ◐ Partly | ○ Not yet |", filled)
        self.assertIn("As of v9, 5 December 2026.", filled)
        self.assertNotIn("old", filled)
        self.assertEqual(context.status(filled, report), filled)
        self.assertEqual(context.written(filled), 3)
        with self.assertRaisesRegex(ValueError, "progress"):
            context.status("<!-- today --><!-- /today -->", report)

    def test_compaction_preserves_evidence_and_open_work(self):
        done = "- [x] M1. Shipped. [Evidence](README.md)\n"
        open_work = "- [ ] M2. Next.\n  - Keep me.\n"
        no_evidence = "- [x] M3. Unlinked.\n  - Keep this too.\n"
        other_section = "## Decisions\n" + done + "  - Preserve rationale.\n"
        prefix = "## Milestones\n" + done
        suffix = open_work + no_evidence + other_section
        plan = prefix + "  - Old task.\n    More detail.\n" + suffix
        reduced = context.compact(plan)
        self.assertEqual(reduced, prefix + suffix)
        self.assertEqual(context.compact(reduced), reduced)
        with self.assertRaisesRegex(ValueError, "unfinished"):
            context.compact(prefix + "  - [ ] Still active.\n")
