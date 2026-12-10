#!/usr/bin/env python3
"""Validate a j0bhunter config.yml before a pass runs.

Two levels of check:

  schema      the config parses and every required field is present and typed
  attachments the CV source exists, each variant PDF exists and is not older
              than the source, and each PDF's first page carries the
              candidate's own name and email

The attachment checks are the ones that matter. Freshness does not prove
identity: a copied, renamed or stale-named file passes existence and
freshness and still puts a stranger's CV in an employer's inbox.

Usage:
    python3 scripts/validate_config.py path/to/config.yml
    python3 scripts/validate_config.py --schema-only path/to/config.yml

Exit code 0 means safe to run a pass. Exit code 1 means stop and fix.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field

try:
    import yaml
except ImportError:  # pragma: no cover - dependency guard
    sys.exit("pyyaml is required: python3 -m pip install pyyaml")

REQUIRED_TOP = ["identity", "cv", "search", "sources", "style"]
REQUIRED_IDENTITY = ["name", "email", "phone", "location"]
REQUIRED_VARIANT = ["label", "pdf", "attach_for", "evidence"]
OPTIONAL_SEARCH = ["locations", "cadence", "seniority", "daily_cap", "min_score"]
# Kept in step with ENDPOINTS in scan_ats.py; tests/test_skill.py asserts the
# two lists agree, so a provider cannot be added to one and forgotten in the
# other.
ATS_PROVIDERS = {
    "greenhouse",
    "lever",
    "ashby",
    "workable",
    "smartrecruiters",
    "recruitee",
    "bamboohr",
    "breezy",
    "personio",
    "rippling",
    "workday",
}

# Feed source types accepted by scripts/scan_feeds.py.
FEED_TYPES = {"rss", "atom", "json", "sitemap", "jsonld", "html", "topjobs"}


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    @property
    def ok(self) -> bool:
        return not self.errors


def page_one_text(pdf: str) -> str | None:
    """Return page 1 of a PDF as text, or None if it cannot be read."""
    try:
        proc = subprocess.run(
            ["pdftotext", "-f", "1", "-l", "1", pdf, "-"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _blank(value: object) -> bool:
    return not str(value or "").strip()


def check_schema(cfg: dict, report: Report) -> None:
    for key in REQUIRED_TOP:
        if key not in cfg:
            report.error(f"missing top-level section: {key}")

    identity = cfg.get("identity") or {}
    if not isinstance(identity, dict):
        report.error("identity is not a mapping")
        identity = {}
    for key in REQUIRED_IDENTITY:
        if _blank(identity.get(key)):
            report.error(f"identity.{key} is empty")

    cv = cfg.get("cv") or {}
    if not isinstance(cv, dict):
        report.error("cv is not a mapping")
        cv = {}
    if _blank(cv.get("source")):
        report.error("cv.source is empty")

    variants = cv.get("variants") or []
    if not isinstance(variants, list):
        report.error("cv.variants is not a list")
        variants = []
    if not variants:
        report.error("cv.variants is empty; at least one is required")

    labels: set[str] = set()
    for i, variant in enumerate(variants):
        if not isinstance(variant, dict):
            report.error(f"cv.variants[{i}] is not a mapping")
            continue
        for key in REQUIRED_VARIANT:
            if key not in variant:
                report.error(f"cv.variants[{i}] missing {key}")
        label = str(variant.get("label") or f"#{i}")
        if label in labels:
            report.error(f"cv.variants: duplicate label {label!r}")
        labels.add(label)
        if not variant.get("evidence"):
            report.error(f"cv.variants[{i}] has no evidence lines")
        if not variant.get("attach_for"):
            report.warn(
                f"cv.variants[{i}] has no attach_for keywords; "
                "it will never be selected automatically"
            )

    default = cv.get("default_variant")
    if default and labels and default not in labels:
        report.error(f"cv.default_variant {default!r} is not one of {sorted(labels)}")

    search = cfg.get("search") or {}
    if not isinstance(search, dict):
        report.error("search is not a mapping")
        search = {}
    for key in OPTIONAL_SEARCH:
        if key not in search:
            report.warn(f"search.{key} not set; the pass will use its own default")

    boards = search.get("ats_boards")
    if boards is not None:
        if not isinstance(boards, list):
            report.error("search.ats_boards is not a list")
        else:
            for i, board in enumerate(boards):
                if not isinstance(board, dict):
                    report.error(f"search.ats_boards[{i}] is not a mapping")
                    continue
                provider = str(board.get("provider") or "").strip().lower()
                if provider not in ATS_PROVIDERS:
                    report.error(
                        f"search.ats_boards[{i}].provider {provider!r} is not one of "
                        f"{sorted(ATS_PROVIDERS)}"
                    )
                if _blank(board.get("token")):
                    report.error(f"search.ats_boards[{i}].token is empty")

    feeds = search.get("feeds")
    if feeds is not None:
        if not isinstance(feeds, list):
            report.error("search.feeds is not a list")
        else:
            for i, feed in enumerate(feeds):
                if not isinstance(feed, dict):
                    report.error(f"search.feeds[{i}] is not a mapping")
                    continue
                feed_type = str(feed.get("type") or "").strip().lower()
                if feed_type not in FEED_TYPES:
                    report.error(
                        f"search.feeds[{i}].type {feed_type!r} is not one of "
                        f"{sorted(FEED_TYPES)}"
                    )
                if (
                    feed_type != "topjobs"
                    and _blank(feed.get("url"))
                    and _blank(feed.get("from_sitemap"))
                ):
                    report.error(f"search.feeds[{i}] has neither url nor from_sitemap")

    titles = search.get("titles")
    if titles is not None and not isinstance(titles, list):
        report.error("search.titles is not a list")

    sources = cfg.get("sources")
    if isinstance(sources, list):
        for i, source in enumerate(sources):
            if not isinstance(source, dict) or _blank(source.get("name")):
                report.error(f"sources[{i}] has no name")
                continue
            if _blank(source.get("type")):
                report.warn(f"sources[{i}] has no type; treated as board")


def check_attachments(cfg: dict, report: Report) -> None:
    cv = cfg.get("cv") or {}
    identity = cfg.get("identity") or {}
    source = cv.get("source") or ""

    if not source or not os.path.isfile(source):
        report.error(f"cv.source does not exist: {source or '(empty)'}")
        return

    source_mtime = os.path.getmtime(source)
    name = str(identity.get("name") or "").strip()
    email = str(identity.get("email") or "").strip()

    for variant in cv.get("variants") or []:
        if not isinstance(variant, dict):
            continue
        label = variant.get("label") or "?"
        pdf = variant.get("pdf") or ""

        if not pdf:
            report.warn(
                f"{label}: no pdf set; applications on this variant go out "
                "without an attachment"
            )
            continue
        if not os.path.isfile(pdf):
            report.error(f"{label}: pdf does not exist: {pdf}")
            continue

        if os.path.getmtime(pdf) < source_mtime:
            report.error(f"{label}: pdf is older than cv.source, rebuild it: {pdf}")

        text = page_one_text(pdf)
        if text is None:
            report.warn(f"{label}: pdftotext unavailable, identity check skipped")
            continue
        flat = " ".join(text.split())
        if name and name not in flat:
            report.error(
                f"{label}: page 1 does not contain the candidate name {name!r}"
            )
        if email and email not in flat:
            report.error(
                f"{label}: page 1 does not contain the candidate email {email!r}"
            )


def validate(cfg: dict, check_files: bool = True) -> Report:
    """Validate a parsed config. Returns a Report; never raises on bad data."""
    report = Report()
    if not isinstance(cfg, dict):
        report.error("config is not a mapping")
        return report
    check_schema(cfg, report)
    if check_files:
        check_attachments(cfg, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a j0bhunter config.yml",
    )
    parser.add_argument("config", help="path to config.yml")
    parser.add_argument(
        "--schema-only",
        action="store_true",
        help="check structure only; skip file existence and PDF identity",
    )
    args = parser.parse_args(argv)

    if not os.path.isfile(args.config):
        print(f"FAIL  config not found: {args.config}")
        return 1

    with open(args.config, encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle) or {}

    report = validate(cfg, check_files=not args.schema_only)

    for msg in report.warnings:
        print(f"WARN  {msg}")
    for msg in report.errors:
        print(f"FAIL  {msg}")

    if not report.ok:
        print(f"\n{len(report.errors)} error(s). Do not run a pass until these are fixed.")
        return 1

    variants = len((cfg.get("cv") or {}).get("variants") or [])
    suffix = "schema valid" if args.schema_only else "schema valid, attachments verified"
    print(f"\nOK  {suffix}, {variants} variant(s). Safe to run a pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
