#!/usr/bin/env python3
"""Tests for scripts/validate_config.py.

Run with:  python3 tests/test_validate_config.py

No pytest, no network, no real PDFs. The PDF text reader is patched so the
tests exercise the validation logic rather than Poppler.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import validate_config as vc  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
EXAMPLE = REPO / "config.example.yml"
SAMPLE = REPO / "examples" / "config.sample.yml"


def load_yaml(path: Path) -> dict:
    import yaml

    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


class SchemaTests(unittest.TestCase):
    def test_shipped_example_has_every_key_a_filled_config_needs(self):
        """config.example.yml is blank by design, but must not lose keys."""
        cfg = load_yaml(EXAMPLE)
        for section in vc.REQUIRED_TOP:
            self.assertIn(section, cfg)
        for key in vc.REQUIRED_IDENTITY:
            self.assertIn(key, cfg["identity"])
        self.assertTrue(cfg["cv"]["variants"], "example has no variant skeleton")
        for key in vc.REQUIRED_VARIANT:
            self.assertIn(key, cfg["cv"]["variants"][0])
        for key in vc.OPTIONAL_SEARCH:
            self.assertIn(key, cfg["search"])

    def test_blank_example_is_caught_before_a_pass(self):
        """The skeleton must fail validation, or setup could be skipped."""
        report = vc.validate(load_yaml(EXAMPLE), check_files=False)
        self.assertFalse(report.ok)
        self.assertTrue(any("identity.name" in e for e in report.errors))

    def test_shipped_sample_is_structurally_valid(self):
        """examples/config.sample.yml must stay a valid filled example."""
        report = vc.validate(load_yaml(SAMPLE), check_files=False)
        self.assertTrue(report.ok, msg="; ".join(report.errors))

    def test_missing_section_is_an_error(self):
        cfg = load_yaml(SAMPLE)
        del cfg["sources"]
        report = vc.validate(cfg, check_files=False)
        self.assertFalse(report.ok)
        self.assertTrue(any("sources" in e for e in report.errors))

    def test_empty_identity_field_is_an_error(self):
        cfg = load_yaml(SAMPLE)
        cfg["identity"]["email"] = ""
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(any("identity.email" in e for e in report.errors))

    def test_duplicate_variant_labels_are_an_error(self):
        cfg = load_yaml(SAMPLE)
        cfg["cv"]["variants"][1]["label"] = cfg["cv"]["variants"][0]["label"]
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(any("duplicate label" in e for e in report.errors))

    def test_unknown_default_variant_is_an_error(self):
        cfg = load_yaml(SAMPLE)
        cfg["cv"]["default_variant"] = "Nope"
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(any("default_variant" in e for e in report.errors))

    def test_variant_without_evidence_is_an_error(self):
        cfg = load_yaml(SAMPLE)
        cfg["cv"]["variants"][0]["evidence"] = []
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(any("no evidence" in e for e in report.errors))

    def test_variant_without_attach_for_only_warns(self):
        cfg = load_yaml(SAMPLE)
        cfg["cv"]["variants"][0]["attach_for"] = []
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(report.ok, msg="; ".join(report.errors))
        self.assertTrue(any("attach_for" in w for w in report.warnings))

    def test_unknown_feed_type_is_an_error(self):
        cfg = load_yaml(SAMPLE)
        cfg["search"]["feeds"] = [{"type": "carrier-pigeon", "url": "https://x/rss"}]
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(any("feeds[0].type" in e for e in report.errors))

    def test_feed_without_url_or_sitemap_is_an_error(self):
        cfg = load_yaml(SAMPLE)
        cfg["search"]["feeds"] = [{"type": "rss"}]
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(any("neither url nor from_sitemap" in e for e in report.errors))

    def test_unknown_ats_provider_is_an_error(self):
        cfg = load_yaml(SAMPLE)
        cfg["search"]["ats_boards"] = [{"provider": "monster", "token": "x"}]
        report = vc.validate(cfg, check_files=False)
        self.assertTrue(any("ats_boards[0].provider" in e for e in report.errors))

    def test_non_mapping_config_is_an_error(self):
        report = vc.validate(["not", "a", "mapping"], check_files=False)
        self.assertFalse(report.ok)

    def test_empty_config_reports_every_missing_section(self):
        report = vc.validate({}, check_files=False)
        for section in vc.REQUIRED_TOP:
            self.assertTrue(
                any(section in e for e in report.errors),
                msg=f"no error raised for missing {section}",
            )


class AttachmentTests(unittest.TestCase):
    """Attachment checks with the PDF reader patched out."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

        self.source = self.root / "cv.md"
        self.source.write_text("# CV\n", encoding="utf-8")

        self.pdf = self.root / "cv-security.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake\n")
        # Make the PDF newer than the source.
        future = time.time() + 60
        os.utime(self.pdf, (future, future))

        self.cfg = {
            "identity": {
                "name": "A. Perera",
                "email": "a.perera@example.com",
                "phone": "+94 77 000 0000",
                "location": "Colombo",
            },
            "cv": {
                "source": str(self.source),
                "default_variant": "Security",
                "variants": [
                    {
                        "label": "Security",
                        "pdf": str(self.pdf),
                        "attach_for": ["soc"],
                        "evidence": ["logtriage, a log triage pipeline"],
                    }
                ],
            },
            "search": {"locations": ["Colombo"], "daily_cap": 3, "min_score": 4},
            "sources": [{"name": "topjobs.lk", "type": "board"}],
            "style": {"language": "en", "max_words": 180},
        }

        self._real_reader = vc.page_one_text
        vc.page_one_text = lambda pdf: "A. Perera a.perera@example.com +94 77 000 0000"
        self.addCleanup(lambda: setattr(vc, "page_one_text", self._real_reader))

    def test_valid_attachment_passes(self):
        report = vc.validate(self.cfg)
        self.assertTrue(report.ok, msg="; ".join(report.errors))

    def test_wrong_identity_in_pdf_is_an_error(self):
        """The case that motivated the check: a stranger's CV on disk."""
        vc.page_one_text = lambda pdf: "R M Himath Hansada Rajapaksha himath@example.org"
        report = vc.validate(self.cfg)
        self.assertTrue(any("candidate name" in e for e in report.errors))
        self.assertTrue(any("candidate email" in e for e in report.errors))

    def test_missing_pdf_is_an_error(self):
        self.cfg["cv"]["variants"][0]["pdf"] = str(self.root / "nope.pdf")
        report = vc.validate(self.cfg)
        self.assertTrue(any("does not exist" in e for e in report.errors))

    def test_pdf_older_than_source_is_an_error(self):
        past = time.time() - 86400
        os.utime(self.pdf, (past, past))
        report = vc.validate(self.cfg)
        self.assertTrue(any("older than cv.source" in e for e in report.errors))

    def test_missing_source_is_an_error(self):
        self.cfg["cv"]["source"] = str(self.root / "nope.md")
        report = vc.validate(self.cfg)
        self.assertTrue(any("cv.source does not exist" in e for e in report.errors))

    def test_unreadable_pdf_only_warns(self):
        vc.page_one_text = lambda pdf: None
        report = vc.validate(self.cfg)
        self.assertTrue(report.ok, msg="; ".join(report.errors))
        self.assertTrue(any("pdftotext unavailable" in w for w in report.warnings))

    def test_empty_pdf_path_only_warns(self):
        self.cfg["cv"]["variants"][0]["pdf"] = ""
        report = vc.validate(self.cfg)
        self.assertTrue(report.ok, msg="; ".join(report.errors))
        self.assertTrue(any("no pdf set" in w for w in report.warnings))

    def test_schema_only_skips_files(self):
        self.cfg["cv"]["variants"][0]["pdf"] = str(self.root / "nope.pdf")
        report = vc.validate(self.cfg, check_files=False)
        self.assertTrue(report.ok, msg="; ".join(report.errors))


class CliTests(unittest.TestCase):
    def test_exit_zero_on_sample_schema_only(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(vc.main(["--schema-only", str(SAMPLE)]), 0)

    def test_exit_one_on_missing_file(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(vc.main(["--schema-only", "/nonexistent/config.yml"]), 1)

    def test_exit_one_on_blank_example(self):
        """The shipped skeleton must not pass as a runnable config."""
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(vc.main(["--schema-only", str(EXAMPLE)]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
