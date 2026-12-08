#!/usr/bin/env python3
"""Lint drafted application blocks before the candidate sends them.

The skill's quality gate is prose the agent ticks off, and prose checklists
get ticked optimistically. This script turns the mechanical half of that gate
into something that can fail: word ceiling, banned words, em dashes, brackets,
greeting and signature shape, subject length, attachment path, and whether two
drafts in the same pass read as twins.

It does not judge whether the writing is any good. It checks the things that
are objectively wrong.

Usage:
    python3 scripts/check_drafts.py ~/job-hunt/2026Dec8/applications.md
    python3 scripts/check_drafts.py --config ~/job-hunt/config.yml 2026Dec*/applications.md

Exit code 0 means every mechanical check passed. Exit code 1 means at least
one FAIL, and the draft should not be sent until it is fixed.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys
from dataclasses import dataclass, field

try:
    import yaml
except ImportError:  # pragma: no cover - dependency guard
    sys.exit("pyyaml is required: python3 -m pip install pyyaml")

FAIL = "FAIL"
WARN = "WARN"

METADATA_RE = re.compile(r"^\*\*(?P<key>[A-Za-z ]+):\*\*\s*(?P<value>.*)$")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
BLOCK_SPLIT_RE = re.compile(r"^### ", re.MULTILINE)

DEFAULT_BANNED = [
    "leverage",
    "seamless",
    "robust",
    "cutting-edge",
    "synergy",
    "passionate",
    "spearhead",
    "delve",
    "landscape",
    "tapestry",
    "testament",
    "elevate",
    "unlock",
    "empower",
    "holistic",
    "excited to",
    "thrilled",
]

REQUIRED_HEADERS = ["Closes", "Send to", "Subject"]
PLACEHOLDER_RE = re.compile(r"\[[^\]]{2,}\]|\{\{[^}]{2,}\}\}|<[A-Z][^>]{3,}>")


@dataclass
class Finding:
    level: str
    message: str


@dataclass
class Block:
    heading: str
    headers: dict = field(default_factory=dict)
    body: str = ""
    signature: list = field(default_factory=list)
    findings: list = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.heading[:70]

    def fail(self, message: str) -> None:
        self.findings.append(Finding(FAIL, message))

    def warn(self, message: str) -> None:
        self.findings.append(Finding(WARN, message))

    @property
    def failed(self) -> bool:
        return any(f.level == FAIL for f in self.findings)


def split_blocks(text: str) -> list[Block]:
    blocks: list[Block] = []
    for chunk in BLOCK_SPLIT_RE.split(text)[1:]:
        lines = chunk.splitlines()
        heading = lines[0].strip() if lines else "(untitled)"
        block = Block(heading=heading)

        body_lines: list[str] = []
        for line in lines[1:]:
            match = METADATA_RE.match(line.strip())
            if match and not block.body:
                block.headers[match.group("key").strip()] = match.group("value").strip()
                continue
            if line.strip() == "---":
                continue
            body_lines.append(line)

        # Split the signature off the tail: the last run of short lines after
        # the final blank-line-separated paragraph.
        while body_lines and not body_lines[-1].strip():
            body_lines.pop()
        tail: list[str] = []
        while body_lines and body_lines[-1].strip() and len(body_lines[-1].strip()) < 90:
            tail.insert(0, body_lines.pop().strip())
            if len(tail) >= 6:
                break
        block.signature = tail
        block.body = "\n".join(body_lines).strip()
        blocks.append(block)
    return blocks


def body_paragraphs(body: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]


def strip_greeting(body: str) -> str:
    """Drop the salutation so twin detection compares the actual opening line."""
    lines = body.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and re.match(r"^(dear|hello|hi)\b", lines[0].strip(), re.I):
        lines.pop(0)
    while lines and not lines[0].strip():
        lines.pop(0)
    return "\n".join(lines)


def opening_key(text: str, words: int = 6) -> str:
    return " ".join(text.split()[:words]).lower()


def check_block(
    block: Block,
    words_cap: int,
    banned: list[str],
    identity: dict,
    greeting_required: bool = False,
    check_files: bool = True,
) -> None:
    headers = block.headers

    # A posting applied for through a web form has no recipient and no subject
    # line, and demanding both made every form application look broken.
    form_only = str(headers.get("Send via", "")).strip().lower().startswith("form")

    for key in REQUIRED_HEADERS:
        if form_only and key in ("Send to", "Subject"):
            continue
        if not headers.get(key):
            block.fail(f"missing header: {key}")

    send_to = headers.get("Send to", "")
    if send_to and not EMAIL_RE.search(send_to):
        if not re.search(r"form|portal|apply|web", send_to, re.I):
            block.fail(f"'Send to' is neither an address nor a form: {send_to!r}")

    subject = "" if form_only else headers.get("Subject", "")
    fixed = str(headers.get("Subject fixed", "")).strip().lower().startswith(
        ("yes", "true", "1", "employer")
    )
    if subject and not fixed:
        if len(subject) > 78:
            block.fail(f"subject is {len(subject)} characters, over the 78 limit")
        if "\u2014" in subject:
            block.fail("subject contains an em dash")
        if "  " in subject:
            block.warn("subject has a double space")
    elif subject and fixed and len(subject) > 78:
        block.warn("subject is long, but the employer specified it, so it stands")

    body = block.body
    if not body:
        block.fail("no body text found")
        return

    words = len(body.split())
    if words > words_cap:
        block.fail(f"body is {words} words, over the {words_cap} ceiling")
    elif words < 80:
        block.warn(f"body is only {words} words, which reads thin")

    if "\u2014" in body:
        block.fail("body contains an em dash")
    if "!" in body:
        block.fail("body contains an exclamation mark")
    if PLACEHOLDER_RE.search(body):
        block.fail(f"body contains a placeholder: {PLACEHOLDER_RE.search(body).group(0)!r}")

    lowered = body.lower()
    hits = [word for word in banned if word.lower() in lowered]
    if hits:
        block.fail("banned wording: " + ", ".join(sorted(set(hits))))

    if not re.search(r"^(dear|hello|hi)\b", body, re.I | re.M):
        if greeting_required:
            block.fail("no greeting line; open with 'Dear ...' or 'Hello ...'")
        else:
            block.warn("no greeting line; the body opens straight into the pitch")

    for phrase in ("i am writing to express", "i am writing to apply"):
        if phrase in lowered:
            block.fail(f"opens with the stock phrase {phrase!r}")

    # Attachment: the named file, and the absolute path if one is given.
    attach = headers.get("Attach", "")
    cv_path = headers.get("CV file", "")
    if cv_path and not os.path.isabs(cv_path):
        block.warn(f"'CV file' is not absolute: {cv_path}")
    if check_files and cv_path and os.path.isabs(cv_path) and not os.path.isfile(cv_path):
        block.fail(f"CV file does not exist: {cv_path}")
    if attach and cv_path and os.path.basename(attach) != os.path.basename(cv_path):
        block.fail("'Attach' and 'CV file' name different files")

    # Signature: name plus the candidate's email, from config when available.
    if len(block.signature) < 3:
        block.warn("signature looks short: expected name, phone, email, link")
    email = identity.get("email", "")
    if email and email not in body and email not in "\n".join(block.signature):
        block.fail(f"signature does not contain the candidate email {email!r}")
    if not headers.get("Requirements"):
        block.warn("no 'Requirements' line: say what the advert asked for, or that it was unreadable")


def check_twins(blocks: list[Block]) -> None:
    """Two drafts in one pass must not read as the same letter."""
    seen_openings: dict[str, str] = {}
    seen_second: dict[str, str] = {}
    seen_second_long: dict[str, str] = {}

    for block in blocks:
        paragraphs = body_paragraphs(strip_greeting(block.body))
        if paragraphs:
            key = opening_key(paragraphs[0])
            if key in seen_openings:
                block.fail(f"opening repeats {seen_openings[key]!r}")
            else:
                seen_openings[key] = block.label
        if len(paragraphs) > 1:
            short = opening_key(paragraphs[1], 4)
            long = opening_key(paragraphs[1], 8)
            if long in seen_second_long:
                block.fail(
                    "second paragraph repeats "
                    f"{seen_second_long[long]!r} almost word for word"
                )
            elif short in seen_second:
                block.warn(f"second paragraph opens the same way as {seen_second[short]!r}")
            seen_second.setdefault(short, block.label)
            seen_second_long.setdefault(long, block.label)


def lint(
    paths: list[str],
    words_cap: int,
    banned: list[str],
    identity: dict,
    greeting_required: bool = False,
    check_files: bool = True,
) -> tuple[list[Block], int]:
    blocks: list[Block] = []
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for block in split_blocks(text):
            check_block(block, words_cap, banned, identity, greeting_required, check_files)
            blocks.append(block)

    check_twins(blocks)
    failures = sum(1 for block in blocks if block.failed)
    return blocks, failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint drafted application blocks")
    parser.add_argument("paths", nargs="*", help="applications.md files or globs")
    parser.add_argument("--config", help="config.yml for word ceiling, banned words and identity")
    parser.add_argument("--max-words", type=int, help="override the word ceiling")
    parser.add_argument("--require-greeting", action="store_true", help="treat a missing greeting as a failure")
    parser.add_argument(
        "--no-file-check",
        action="store_true",
        help="skip the attachment existence check, for fictional examples",
    )
    parser.add_argument("--quiet", action="store_true", help="only print failures")
    args = parser.parse_args(argv)

    identity: dict = {}
    words_cap = 180
    banned = list(DEFAULT_BANNED)
    greeting_required = False

    if args.config and not os.path.isfile(args.config):
        print(f"config not found: {args.config}", file=sys.stderr)
        return 1

    if args.config:
        with open(args.config, encoding="utf-8") as handle:
            cfg = yaml.safe_load(handle) or {}
        identity = cfg.get("identity") or {}
        style = cfg.get("style") or {}
        words_cap = int(style.get("max_words") or words_cap)
        banned = list(style.get("banned_words") or banned)
        greeting_required = str(style.get("greeting") or "").lower() == "required"

    if args.max_words:
        words_cap = args.max_words
    if args.require_greeting:
        greeting_required = True

    paths: list[str] = []
    for pattern in args.paths:
        expanded = sorted(glob.glob(pattern))
        paths.extend(expanded or ([pattern] if os.path.isfile(pattern) else []))

    if not paths:
        print("no draft files found", file=sys.stderr)
        return 1

    blocks, failures = lint(
        paths, words_cap, banned, identity, greeting_required, not args.no_file_check
    )

    if not blocks:
        print(
            "no application blocks found; this file was not checked, which is not a pass",
            file=sys.stderr,
        )
        return 1

    for block in blocks:
        if not block.findings:
            continue
        print(f"\n### {block.label}")
        for finding in block.findings:
            if args.quiet and finding.level != FAIL:
                continue
            print(f"  {finding.level}  {finding.message}")

    total_fail = sum(1 for b in blocks for f in b.findings if f.level == FAIL)
    total_warn = sum(1 for b in blocks for f in b.findings if f.level == WARN)

    print(
        f"\n{len(blocks)} block(s) in {len(paths)} file(s): "
        f"{total_fail} failure(s), {total_warn} warning(s), {failures} block(s) not ready"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
