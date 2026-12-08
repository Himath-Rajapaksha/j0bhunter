#!/usr/bin/env python3
"""Tests for scripts/check_drafts.py.

Run with:  python3 tests/test_check_drafts.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_drafts as cd  # noqa: E402

IDENTITY = {"name": "A. Perera", "email": "a.perera@example.com"}

BODY = (
    "Dear Hiring Manager,\n\n"
    "The Junior SOC Analyst role advertised on your careers page closes this week, "
    "and I am applying for it because the log-reading half is the work I already do "
    "on my own lab machines every weekend without being asked.\n\n"
    "logtriage ranks brute-force sources from sshd logs in under two seconds, and "
    "pcap-notes collects twelve written teardowns of public captures, each with the "
    "filter used and the indicator extracted from it.\n\n"
    "I am available immediately and my CV is attached."
    "\n\nA. Perera\n+94 77 000 0000\na.perera@example.com\nlinkedin.com/in/aperera"
)


def block(
    heading: str = "1. Junior SOC Analyst - Lanka Cyber Defence",
    subject: str = "Junior SOC Analyst - A. Perera",
    body: str = BODY,
    extra: str = "",
    cv_path: str | None = None,
) -> str:
    cv_path = cv_path or str(Path(tempfile.gettempdir()) / "cv-security.pdf")
    return (
        f"### {heading}\n"
        "**Closes:** 12 Dec 2026\n"
        "**Send to:** careers@example.lk\n"
        f"**Subject:** {subject}\n"
        "**Attach:** cv-security.pdf\n"
        f"**CV file:** {cv_path}\n"
        "**Requirements:** Linux, Python, Wireshark, log analysis.\n"
        f"{extra}\n"
        f"{body}\n"
    )


class LintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pdf = self.root / "cv-security.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\n")

    def lint_text(self, text: str, **kwargs):
        path = self.root / "applications.md"
        path.write_text(text, encoding="utf-8")
        return cd.lint([str(path)], kwargs.pop("words_cap", 180), cd.DEFAULT_BANNED, IDENTITY, **kwargs)

    def test_clean_block_passes(self):
        blocks, failures = self.lint_text(block(cv_path=str(self.pdf)))
        self.assertEqual(failures, 0, [f.message for b in blocks for f in b.findings if f.level == cd.FAIL])

    def test_em_dash_fails(self):
        body = BODY.replace("under two seconds", "under two seconds \u2014 fast")
        blocks, failures = self.lint_text(block(body=body, cv_path=str(self.pdf)))
        self.assertEqual(failures, 1)
        self.assertTrue(any("em dash" in f.message for b in blocks for f in b.findings))

    def test_bracket_placeholder_fails(self):
        body = BODY.replace("under two seconds", "under [INSERT SPEED] seconds")
        blocks, failures = self.lint_text(block(body=body, cv_path=str(self.pdf)))
        self.assertEqual(failures, 1)
        self.assertTrue(any("placeholder" in f.message for b in blocks for f in b.findings))

    def test_over_word_cap_fails(self):
        body = BODY + "\n\n" + ("word " * 200)
        blocks, failures = self.lint_text(block(body=body, cv_path=str(self.pdf)))
        self.assertEqual(failures, 1)
        self.assertTrue(any("ceiling" in f.message for b in blocks for f in b.findings))

    def test_exclamation_fails(self):
        body = BODY.replace("attached.", "attached!")
        blocks, failures = self.lint_text(block(body=body, cv_path=str(self.pdf)))
        self.assertEqual(failures, 1)

    def test_missing_header_fails(self):
        text = block(cv_path=str(self.pdf)).replace("**Send to:** careers@example.lk\n", "")
        blocks, failures = self.lint_text(text)
        self.assertEqual(failures, 1)

    def test_missing_attachment_file_fails(self):
        blocks, failures = self.lint_text(block(cv_path=str(self.root / "nope.pdf")))
        self.assertEqual(failures, 1)
        self.assertTrue(any("does not exist" in f.message for b in blocks for f in b.findings))

    def test_attach_and_cv_file_mismatch_fails(self):
        text = block(cv_path=str(self.pdf)).replace(
            "**Attach:** cv-security.pdf", "**Attach:** other-name.pdf"
        )
        blocks, failures = self.lint_text(text)
        self.assertTrue(any("different files" in f.message for b in blocks for f in b.findings))

    def test_signature_missing_email_fails(self):
        body = BODY.replace("a.perera@example.com", "")
        blocks, failures = self.lint_text(block(body=body, cv_path=str(self.pdf)))
        self.assertTrue(any("candidate email" in f.message for b in blocks for f in b.findings))

    def test_banned_word_fails(self):
        body = BODY.replace("I am available immediately", "I am passionate and available immediately")
        blocks, failures = self.lint_text(block(body=body, cv_path=str(self.pdf)))
        self.assertTrue(any("banned wording" in f.message for b in blocks for f in b.findings))

    def test_greeting_required_fails_when_absent(self):
        body = BODY.replace("Dear Hiring Manager,\n\n", "")
        blocks, failures = self.lint_text(
            block(body=body, cv_path=str(self.pdf)), greeting_required=True
        )
        self.assertEqual(failures, 1)
        self.assertTrue(any("greeting" in f.message for b in blocks for f in b.findings))

    def test_greeting_only_warns_by_default(self):
        body = BODY.replace("Dear Hiring Manager,\n\n", "")
        blocks, failures = self.lint_text(block(body=body, cv_path=str(self.pdf)))
        self.assertEqual(failures, 0)
        self.assertTrue(any(f.level == cd.WARN and "greeting" in f.message for b in blocks for f in b.findings))

    def test_employer_fixed_subject_is_exempt(self):
        long_subject = "Application for Internship in Digital Forensics and Web Application Security"
        text = block(subject=long_subject, cv_path=str(self.pdf)) + "**Subject fixed:** yes\n"
        blocks, failures = self.lint_text(text)
        self.assertEqual(failures, 0, [f.message for b in blocks for f in b.findings if f.level == cd.FAIL])

    def test_long_subject_fails_without_exemption(self):
        long_subject = (
            "Application for the Internship in Digital Forensics, "
            "Web Application Development and Security"
        )
        blocks, failures = self.lint_text(block(subject=long_subject, cv_path=str(self.pdf)))
        self.assertEqual(failures, 1)

    def test_duplicate_openings_fail(self):
        text = block(cv_path=str(self.pdf)) + "\n" + block(
            heading="2. SOC Analyst - Other Co", subject="SOC Analyst - A. Perera", cv_path=str(self.pdf)
        )
        blocks, failures = self.lint_text(text)
        self.assertEqual(failures, 1)
        self.assertTrue(any("opening repeats" in f.message for b in blocks for f in b.findings))

    def test_different_openings_do_not_fail(self):
        other_body = BODY.replace(
            "The Junior SOC Analyst role", "Your second post for the Junior SOC Analyst role"
        ).replace(
            "logtriage ranks brute-force sources from sshd logs",
            "I wrote pcap-notes after a weekend spent ranking brute-force sources from sshd logs",
        )
        text = block(cv_path=str(self.pdf)) + "\n" + block(
            heading="2. SOC Analyst - Other Co",
            subject="SOC Analyst - A. Perera",
            body=other_body,
            cv_path=str(self.pdf),
        )
        blocks, failures = self.lint_text(text)
        self.assertEqual(failures, 0, [f.message for b in blocks for f in b.findings if f.level == cd.FAIL])


class ExampleTests(unittest.TestCase):
    """The shipped example must pass the shipped linter, or the repo argues
    with itself. Its CV path is fictional, so existence is skipped."""

    def test_shipped_example_lints_clean(self):
        import yaml

        repo = Path(__file__).resolve().parent.parent
        cfg = yaml.safe_load((repo / "examples" / "config.sample.yml").read_text(encoding="utf-8"))
        style = cfg.get("style") or {}
        identity = cfg.get("identity") or {}
        blocks, failures = cd.lint(
            [str(repo / "examples" / "2026Dec6" / "applications.md")],
            int(style.get("max_words") or 180),
            list(style.get("banned_words") or cd.DEFAULT_BANNED),
            identity,
            str(style.get("greeting") or "").lower() == "required",
            False,
        )
        self.assertEqual(failures, 0, [f.message for b in blocks for f in b.findings if f.level == cd.FAIL])


class FormApplicationTests(unittest.TestCase):
    """A web-form posting has no recipient and no subject to get wrong."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pdf = self.root / "cv-security.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\n")

    def lint_text(self, text: str):
        path = self.root / "applications.md"
        path.write_text(text, encoding="utf-8")
        return cd.lint([str(path)], 180, cd.DEFAULT_BANNED, IDENTITY, True)

    def form_block(self) -> str:
        return block(cv_path=str(self.pdf)).replace(
            "**Send to:** careers@example.lk\n**Subject:** Junior SOC Analyst - A. Perera\n",
            "**Send via:** form, employer careers portal\n",
        )

    def test_form_block_needs_no_recipient_or_subject(self):
        blocks, failures = self.lint_text(self.form_block())
        self.assertEqual(
            failures, 0, [f.message for b in blocks for f in b.findings if f.level == cd.FAIL]
        )

    def test_email_block_still_requires_both(self):
        text = block(cv_path=str(self.pdf)).replace(
            "**Send to:** careers@example.lk\n", ""
        ).replace("**Subject:** Junior SOC Analyst - A. Perera\n", "")
        blocks, failures = self.lint_text(text)
        self.assertEqual(failures, 1)
        self.assertIn("missing header", " ".join(f.message for b in blocks for f in b.findings))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_no_blocks_is_not_a_pass(self):
        path = self.root / "brief.md"
        path.write_text("# 2026Dec8\n\nNothing here but a brief.\n", encoding="utf-8")
        self.assertEqual(cd.main([str(path), "--quiet"]), 1)

    def test_missing_config_is_an_error(self):
        path = self.root / "applications.md"
        path.write_text(block(), encoding="utf-8")
        self.assertEqual(cd.main(["--config", str(self.root / "nope.yml"), str(path)]), 1)

    def test_clean_file_exits_zero(self):
        pdf = self.root / "cv-security.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        path = self.root / "applications.md"
        path.write_text(block(cv_path=str(pdf)), encoding="utf-8")
        self.assertEqual(cd.main([str(path), "--quiet"]), 0)


class ParseTests(unittest.TestCase):
    def test_headers_and_body_split(self):
        blocks = cd.split_blocks(block())
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].headers["Closes"], "12 Dec 2026")
        self.assertIn("Dear Hiring Manager", blocks[0].body)
        self.assertNotIn("**Closes:**", blocks[0].body)

    def test_signature_is_stripped_from_body(self):
        blocks = cd.split_blocks(block())
        self.assertNotIn("+94 77 000 0000", blocks[0].body)
        self.assertTrue(any("a.perera@example.com" in line for line in blocks[0].signature))

    def test_strip_greeting(self):
        self.assertTrue(cd.strip_greeting("Dear Hiring Manager,\n\nThe role").startswith("The role"))
        self.assertEqual(cd.strip_greeting("No greeting here"), "No greeting here")


if __name__ == "__main__":
    unittest.main(verbosity=2)
