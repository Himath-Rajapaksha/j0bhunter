#!/usr/bin/env python3
"""Structural checks on SKILL.md and the files it references.

Run with:  python3 tests/test_skill.py

The agentskills.io frontmatter is what makes the skill loadable at all, so a
typo there fails silently in every harness. These tests make it fail loudly.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "SKILL.md"

MAX_DESCRIPTION = 1024


def frontmatter() -> dict:
    text = SKILL.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        raise AssertionError("SKILL.md does not open with a --- frontmatter block")
    import yaml

    return yaml.safe_load(match.group(1)) or {}


class FrontmatterTests(unittest.TestCase):
    def test_name_is_present_and_slug_safe(self):
        name = frontmatter().get("name")
        self.assertTrue(name, "frontmatter has no name")
        self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertEqual(name, REPO.name, "name should match the directory")

    def test_description_is_trigger_shaped(self):
        desc = str(frontmatter().get("description") or "")
        self.assertTrue(desc.startswith("Use when"), desc[:60])
        self.assertLessEqual(len(desc), MAX_DESCRIPTION)
        self.assertGreater(len(desc), 80, "description is too short to route on")

    def test_frontmatter_has_no_stray_keys(self):
        keys = set(frontmatter())
        self.assertTrue(keys <= {"name", "description"}, keys)


class ContentTests(unittest.TestCase):
    def test_no_em_dashes(self):
        """House style: em dashes are banned in generated prose."""
        self.assertNotIn("\u2014", SKILL.read_text(encoding="utf-8"))

    def test_hard_rules_are_numbered_and_contiguous(self):
        text = SKILL.read_text(encoding="utf-8")
        numbers = [int(n) for n in re.findall(r"^(\d+)\. \*\*", text, re.MULTILINE)]
        self.assertTrue(numbers, "no numbered hard rules found")
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    def test_name_matches_the_repository_and_its_folder(self):
        """A skill whose name disagrees with its directory loads wrong or not
        at all, and the failure is silent in every harness."""
        self.assertEqual(frontmatter().get("name"), REPO.name)

    def test_readme_installs_under_the_skill_name(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for target in ("~/.config/opencode/skills/", "~/.claude/skills/", "~/.agents/skills/"):
            self.assertIn(f"cp -r {REPO.name} {target}", readme)

    def test_referenced_files_exist(self):
        for name in ("config.example.yml", "README.md", "LICENSE"):
            self.assertTrue((REPO / name).is_file(), f"{name} is missing")

    def test_readme_images_exist(self):
        """A README image is a link, and a link to nothing renders as a broken
        icon that nobody tests because it is only decoration."""
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        images = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", readme)
        self.assertTrue(images, "README lost its diagram")
        for src in images:
            if src.startswith(("http://", "https://")):
                continue
            self.assertTrue((REPO / src).is_file(), f"README points at missing {src}")

    def test_diagram_is_animated_and_explains_itself(self):
        """An SVG that only sits there is a screenshot with extra steps, and one
        without a title is invisible to a screen reader."""
        svg = (REPO / "assets" / "loop.svg").read_text(encoding="utf-8")
        self.assertIn("<animate", svg)
        self.assertIn("<title", svg)
        self.assertIn("<desc", svg)
        self.assertIn('role="img"', svg)

    def test_readme_documents_the_install_targets(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for target in (".config/opencode/skills", ".claude/skills", ".agents/skills"):
            self.assertIn(target, readme)

    def test_skill_names_every_shipped_script(self):
        text = SKILL.read_text(encoding="utf-8")
        for script in ("validate_config.py", "scan_ats.py", "scan_feeds.py", "check_drafts.py"):
            self.assertTrue((REPO / "scripts" / script).is_file(), f"{script} is missing")
            self.assertIn(script, text, f"SKILL.md never mentions {script}")


class ScriptContractTests(unittest.TestCase):
    """The validator and the scanner must not drift apart."""

    def test_ats_provider_lists_agree(self):
        sys.path.insert(0, str(REPO / "scripts"))
        import scan_ats
        import validate_config

        self.assertEqual(
            validate_config.ATS_PROVIDERS,
            set(scan_ats.ENDPOINTS),
            "validate_config.ATS_PROVIDERS and scan_ats.ENDPOINTS disagree",
        )

    def test_every_endpoint_is_https(self):
        sys.path.insert(0, str(REPO / "scripts"))
        import scan_ats

        for provider, template in scan_ats.ENDPOINTS.items():
            self.assertTrue(template.startswith("https://"), f"{provider} is not https")
            # Workday takes host/site rather than a single token.
            self.assertTrue(
                "{" in template,
                f"{provider} takes no placeholder token",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
