#!/usr/bin/env python3
"""Pull live postings from public ATS job-board APIs.

Job boards are slow to read and easy to get wrong: some adverts are images,
some bodies are behind a login, and aggregators carry stale roles. The ATS
that sits behind an employer's careers page has none of those problems. These
endpoints are public, unauthenticated, and return structured data with titles,
locations, absolute URLs and update dates.

Eleven vendors are supported. Greenhouse, Lever, Ashby, Workable,
SmartRecruiters, Recruitee, BambooHR, Breezy, Rippling and Workday return JSON;
Personio returns XML. Every parser was checked against a live board
(greenhouse/canonical, lever/leverdemo, ashby/openai, workable/blueground,
smartrecruiters/BoschGroup, recruitee/bunq, bamboohr/vercel,
breezy/breezy, rippling/rippling, personio/personio,
workday/cisco.wd5.myworkdayjobs.com/Cisco_Careers). A board that changes its
payload shape gets skipped rather than guessed at.

Usage:
    python3 scripts/scan_ats.py --config ~/job-hunt/config.yml
    python3 scripts/scan_ats.py --board greenhouse:canonical --titles "soc analyst,junior"
    python3 scripts/scan_ats.py --config config.yml --json --out postings.json

Workday boards take a host/site token, e.g.
    --board workday:cisco.wd5.myworkdayjobs.com/Cisco_Careers

Output is a TSV on stdout: provider, company, title, location, updated, url.
Diagnostics go to stderr, so piping stdout into a file stays clean.

Exit codes:
    0  the scan ran and produced whatever it produced
    1  no boards were configured, so there was nothing to scan
    2  every board failed; a broken search, not an empty market
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

try:
    import yaml
except ImportError:  # pragma: no cover - dependency guard
    sys.exit("pyyaml is required: python3 -m pip install pyyaml")

USER_AGENT = "j0bhunter/0.5 (+https://github.com/Himath-Rajapaksha/j0bhunter)"
TIMEOUT = 45

ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
    "lever": "https://api.lever.co/v0/postings/{token}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{token}",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{token}?details=true",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100",
    "recruitee": "https://{token}.recruitee.com/api/offers/",
    "bamboohr": "https://{token}.bamboohr.com/careers/list",
    "breezy": "https://{token}.breezy.hr/json",
    "personio": "https://{token}.jobs.personio.de/xml",
    "rippling": "https://api.rippling.com/platform/api/ats/v1/board/{token}/jobs",
    # Workday is special: the token is "host/site" and the call is a POST.
    "workday": "https://{host}/wday/cxs/{tenant}/{site}/jobs",
}

# Personio answers with XML rather than JSON.
XML_PROVIDERS = {"personio"}


def fetch_bytes(url: str, timeout: int = TIMEOUT, body: dict | None = None) -> bytes:
    """Fetch a URL, asking for gzip. `body` makes it a JSON POST."""
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip", "Accept": "*/*"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        if (response.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return raw


def fetch_json(url: str, timeout: int = TIMEOUT, body: dict | None = None):
    raw = fetch_bytes(url, timeout=timeout, body=body)
    return json.loads(raw.decode("utf-8", errors="replace"))


def split_workday(token: str) -> tuple[str, str, str]:
    """Split 'host/site' into (host, tenant, site)."""
    host, _, site = token.partition("/")
    host = host.strip()
    site = site.strip()
    if not host or not site or "." not in host:
        raise ValueError(
            "workday token must be host/site, e.g. "
            "cisco.wd5.myworkdayjobs.com/Cisco_Careers"
        )
    return host, host.split(".")[0], site


def _as_list(payload) -> list:
    """Accept a bare list, or the usual wrapper keys, whichever a vendor sends."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("jobs", "content", "postings", "results", "data", "offers", "result", "jobPostings"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


def _text(value) -> str:
    return " ".join(str(value or "").split())


def _join(*parts) -> str:
    return ", ".join(_text(part) for part in parts if _text(part))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_greenhouse(payload, token: str) -> list[dict]:
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        location = job.get("location")
        if isinstance(location, dict):
            location = location.get("name")
        rows.append(
            {
                "provider": "greenhouse",
                "company": token,
                "title": _text(job.get("title")),
                "location": _text(location),
                "updated": _text(job.get("updated_at")),
                "url": _text(job.get("absolute_url")),
            }
        )
    return rows


def parse_lever(payload, token: str) -> list[dict]:
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        categories = job.get("categories") or {}
        if not isinstance(categories, dict):
            categories = {}
        rows.append(
            {
                "provider": "lever",
                "company": token,
                "title": _text(job.get("text") or job.get("title")),
                "location": _text(categories.get("location") or job.get("workplaceType")),
                "updated": _text(job.get("updatedAt") or job.get("createdAt")),
                "url": _text(job.get("hostedUrl") or job.get("applyUrl")),
            }
        )
    return rows


def parse_ashby(payload, token: str) -> list[dict]:
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        if job.get("isListed") is False:
            continue
        rows.append(
            {
                "provider": "ashby",
                "company": token,
                "title": _text(job.get("title")),
                "location": _text(job.get("location")),
                "updated": _text(job.get("publishedAt") or job.get("updatedAt")),
                "url": _text(job.get("jobUrl") or job.get("applyUrl")),
            }
        )
    return rows


def parse_workable(payload, token: str) -> list[dict]:
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        location = job.get("location")
        if isinstance(location, dict):
            parts = [location.get("city"), location.get("country")]
            location = ", ".join(_text(p) for p in parts if _text(p))
        elif not location:
            parts = [job.get("city"), job.get("state"), job.get("country")]
            location = ", ".join(_text(p) for p in parts if _text(p))
        url = job.get("url") or job.get("shortlink") or job.get("application_url")
        rows.append(
            {
                "provider": "workable",
                "company": token,
                "title": _text(job.get("title")),
                "location": _text(location),
                "updated": _text(job.get("published_on") or job.get("created_at")),
                "url": _text(url),
            }
        )
    return rows


def parse_smartrecruiters(payload, token: str) -> list[dict]:
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        location = job.get("location")
        if isinstance(location, dict):
            parts = [location.get("city"), location.get("country")]
            location = ", ".join(_text(p) for p in parts if _text(p))
        # The API hands back its own address; link to the human page instead.
        job_id = _text(job.get("id") or job.get("uuid"))
        url = _text(job.get("ref") or job.get("jobAdUrl"))
        if job_id:
            url = f"https://jobs.smartrecruiters.com/{urllib.parse.quote(token, safe='')}/{job_id}"
        rows.append(
            {
                "provider": "smartrecruiters",
                "company": token,
                "title": _text(job.get("name")),
                "location": _text(location),
                "updated": _text(job.get("releasedDate")),
                "url": url,
            }
        )
    return rows


def parse_recruitee(payload, token: str) -> list[dict]:
    """Recruitee: https://{token}.recruitee.com/api/offers/ -> {"offers": [...]}"""
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        locations = job.get("locations")
        if isinstance(locations, list) and locations:
            first = locations[0] if isinstance(locations[0], dict) else {}
            location = _join(first.get("city"), first.get("country"))
        else:
            location = _join(job.get("city"), job.get("country"))
        rows.append(
            {
                "provider": "recruitee",
                "company": token,
                "title": _text(job.get("title")),
                "location": location,
                "updated": _text(job.get("published_at") or job.get("created_at")),
                "url": _text(job.get("careers_url") or job.get("careers_apply_url")),
            }
        )
    return rows


def parse_bamboohr(payload, token: str) -> list[dict]:
    """BambooHR: https://{token}.bamboohr.com/careers/list -> {"result": [...]}"""
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        location = job.get("location") or {}
        if isinstance(location, dict):
            place = _join(
                location.get("city"), location.get("state"), location.get("country")
            )
        else:
            place = _text(location)
        if not place and job.get("isRemote"):
            place = "Remote"
        job_id = _text(job.get("id"))
        url = f"https://{token}.bamboohr.com/careers/{job_id}" if job_id else ""
        rows.append(
            {
                "provider": "bamboohr",
                "company": token,
                "title": _text(job.get("jobOpeningName") or job.get("title")),
                "location": place,
                "updated": _text(job.get("datePosted") or job.get("postedDate")),
                "url": url,
            }
        )
    return rows


def parse_breezy(payload, token: str) -> list[dict]:
    """Breezy HR: https://{token}.breezy.hr/json -> list of positions."""
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        location = job.get("location") or {}
        if isinstance(location, dict):
            place = _text(location.get("name")) or _join(
                location.get("city"), location.get("state")
            )
            if not place and location.get("is_remote"):
                place = "Remote"
        else:
            place = _text(location)
        rows.append(
            {
                "provider": "breezy",
                "company": token,
                "title": _text(job.get("name") or job.get("title")),
                "location": place,
                "updated": _text(job.get("published_date")),
                "url": _text(job.get("url")),
            }
        )
    return rows


def parse_personio(payload, token: str) -> list[dict]:
    """Personio: https://{token}.jobs.personio.de/xml -> <workzag-jobs> XML."""
    rows = []
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    try:
        root = ET.fromstring(payload)
    except (ET.ParseError, TypeError):
        return rows
    for position in root.iter():
        if _local(position.tag) != "position":
            continue
        fields = {}
        for child in position:
            fields[_local(child.tag)] = _text(child.text)
        job_id = fields.get("id", "")
        offices = [
            _text(child.text)
            for child in position
            if _local(child.tag) == "office" and _text(child.text)
        ]
        rows.append(
            {
                "provider": "personio",
                "company": fields.get("subcompany") or token,
                "title": fields.get("name", ""),
                "location": _join(*offices),
                "updated": fields.get("createdat") or fields.get("createdat", ""),
                "url": (
                    f"https://{token}.jobs.personio.de/job/{job_id}" if job_id else ""
                ),
            }
        )
    return rows


def parse_rippling(payload, token: str) -> list[dict]:
    """Rippling: https://api.rippling.com/platform/api/ats/v1/board/{token}/jobs"""
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        location = job.get("workLocation")
        if isinstance(location, dict):
            location = location.get("label")
        rows.append(
            {
                "provider": "rippling",
                "company": token,
                "title": _text(job.get("name")),
                "location": _text(location),
                "updated": _text(job.get("createdAt") or job.get("updatedAt")),
                "url": _text(job.get("url")),
            }
        )
    return rows


def parse_workday(payload, token: str) -> list[dict]:
    """Workday: POST /wday/cxs/{tenant}/{site}/jobs -> {"jobPostings": [...]}"""
    host, _, site = token.partition("/")
    rows = []
    for job in _as_list(payload):
        if not isinstance(job, dict):
            continue
        path = _text(job.get("externalPath"))
        url = f"https://{host}/{site}{path}" if path else ""
        rows.append(
            {
                "provider": "workday",
                "company": token,
                "title": _text(job.get("title")),
                "location": _text(job.get("locationsText")),
                "updated": _text(
                    job.get("postedOn") or job.get("startDate") or job.get("endDate")
                ),
                "url": url,
            }
        )
    return rows


PARSERS = {
    "greenhouse": parse_greenhouse,
    "lever": parse_lever,
    "ashby": parse_ashby,
    "workable": parse_workable,
    "smartrecruiters": parse_smartrecruiters,
    "recruitee": parse_recruitee,
    "bamboohr": parse_bamboohr,
    "breezy": parse_breezy,
    "personio": parse_personio,
    "rippling": parse_rippling,
    "workday": parse_workday,
}


def normalize(text: str) -> str:
    """Lowercase and collapse punctuation so title matching is forgiving."""
    cleaned = []
    for char in text.lower():
        cleaned.append(" " if not (char.isalnum() or char == "+") else char)
    return " ".join("".join(cleaned).split())


def contains_phrase(haystack: str, phrase: str) -> bool:
    """Word-boundary match on normalized text, so 'soc' misses 'social'."""
    phrase = normalize(phrase)
    if not phrase:
        return False
    padded = f" {normalize(haystack)} "
    return f" {phrase} " in padded


def matches_any_title(title: str, phrases: list[str]) -> bool:
    return any(contains_phrase(title, phrase) for phrase in phrases)


def is_excluded(title: str, words: list[str]) -> bool:
    return any(contains_phrase(title, word) for word in words)


def matches_location(location: str, tokens: list[str]) -> bool:
    """Keep empty locations (unknown) and anything matching a wanted place."""
    if not tokens:
        return True
    if not location.strip():
        return True
    return any(contains_phrase(location, token) for token in tokens)


def parse_date(value: str):
    """Best-effort date parse. Anything unreadable counts as unknown."""
    if not value:
        return None
    text = value.strip()
    if text.isdigit():
        # Lever and others send epoch milliseconds, occasionally seconds.
        seconds = int(text) / (1000 if len(text) >= 12 else 1)
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = text.replace("Z", "+00:00")
    for candidate in (text, text[:19], text[:10]):
        try:
            parsed = datetime.fromisoformat(candidate)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    # Word dates some feeds use ("10 Dec 2026", "Thu, 10 Dec 2026 ...").
    for fmt in ("%d %b %Y", "%d %B %Y", "%a, %d %b %Y %H:%M:%S %z", "%Y/%m/%d"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def is_fresh(updated: str, max_age_days: int) -> bool:
    if max_age_days <= 0:
        return True
    parsed = parse_date(updated)
    if parsed is None:
        return True
    return parsed >= datetime.now(timezone.utc) - timedelta(days=max_age_days)


def collect(
    boards: list[dict],
    titles: list[str],
    exclude: list[str],
    locations: list[str],
    max_age_days: int = 45,
    fetcher=None,
    xml_fetcher=None,
    exclude_locations: list[str] | None = None,
) -> tuple[list[dict], list[str], int]:
    """Fetch every board, filter, and return (rows, error messages)."""
    fetcher = fetcher or fetch_json
    xml_fetcher = xml_fetcher or fetch_bytes
    exclude_locations = exclude_locations or []
    rows: list[dict] = []
    errors: list[str] = []
    succeeded: set[str] = set()
    seen: set[tuple[str, str]] = set()

    for board in boards:
        provider = _text(board.get("provider")).lower()
        token = _text(board.get("token"))
        label = _text(board.get("label")) or token

        if provider not in PARSERS:
            errors.append(f"{label}: unknown provider {provider!r}")
            continue
        if not token:
            errors.append(f"{label}: no token")
            continue

        try:
            if provider == "workday":
                host, tenant, site = split_workday(token)
                url = f"https://{host}/wday/cxs/{tenant}/{urllib.parse.quote(site, safe='')}/jobs"
                payload = fetcher(
                    url,
                    body={
                        "appliedFacets": {},
                        "limit": int(board.get("limit") or 50),
                        "offset": 0,
                        "searchText": "",
                    },
                )
            elif provider in XML_PROVIDERS:
                url = ENDPOINTS[provider].format(token=urllib.parse.quote(token, safe=""))
                payload = xml_fetcher(url)
            else:
                url = ENDPOINTS[provider].format(token=urllib.parse.quote(token, safe=""))
                payload = fetcher(url)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
            errors.append(f"{label}: {type(exc).__name__} {exc}")
            continue

        board_rows = PARSERS[provider](payload, label)
        succeeded.add(label)
        kept = 0
        for row in board_rows:
            title = row["title"]
            if not title:
                continue
            if titles and not matches_any_title(title, titles):
                continue
            if exclude and is_excluded(title, exclude):
                continue
            if not matches_location(row["location"], locations):
                continue
            # A place you cannot work disqualifies the posting even when it
            # also names a place you can. "Remote, United States" is not a
            # remote job for someone who needs Sri Lankan payroll.
            if exclude_locations and is_excluded(row["location"], exclude_locations):
                continue
            if not is_fresh(row["updated"], max_age_days):
                continue
            key = (normalize(row["company"]), normalize(title))
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
            kept += 1
        errors.append(f"{label}: {len(board_rows)} postings, {kept} matched")

    rows.sort(key=lambda r: (r["updated"] or ""), reverse=True)
    return rows, errors, len(succeeded)


def load_boards_from_config(path: str) -> tuple[list[dict], dict]:
    with open(path, encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle) or {}
    search = cfg.get("search") or {}
    return list(search.get("ats_boards") or []), search


def parse_board_arg(value: str) -> dict:
    provider, _, token = value.partition(":")
    return {"provider": provider.strip(), "token": token.strip()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan public ATS job boards")
    parser.add_argument("--config", help="config.yml holding search.ats_boards and search.titles")
    parser.add_argument(
        "--board",
        action="append",
        default=[],
        metavar="PROVIDER:TOKEN",
        help="extra board, repeatable. Example: greenhouse:canonical, workday:host/site",
    )
    parser.add_argument("--titles", help="comma-separated title phrases, overrides config")
    parser.add_argument("--locations", help="comma-separated place tokens, overrides config")
    parser.add_argument("--exclude", help="comma-separated title words to drop, overrides config")
    parser.add_argument(
        "--exclude-locations",
        help="comma-separated places that disqualify a posting, overrides config",
    )
    parser.add_argument("--max-age-days", type=int, default=45, help="0 disables the freshness filter")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of TSV")
    parser.add_argument("--out", help="write to this file instead of stdout")
    parser.add_argument("--quiet", action="store_true", help="suppress per-board diagnostics")
    args = parser.parse_args(argv)

    search: dict = {}
    boards: list[dict] = []
    if args.config:
        boards, search = load_boards_from_config(args.config)

    boards.extend(parse_board_arg(b) for b in args.board)

    def list_arg(value, key):
        if value is not None:
            return [part.strip() for part in value.split(",") if part.strip()]
        return [str(v) for v in (search.get(key) or [])]

    titles = list_arg(args.titles, "titles")
    locations = list_arg(args.locations, "locations")
    exclude = [str(v) for v in (search.get("exclude_titles") or [])]
    if args.exclude is not None:
        exclude = [part.strip() for part in args.exclude.split(",") if part.strip()]

    exclude_locations = [str(v) for v in (search.get("exclude_locations") or [])]
    if args.exclude_locations is not None:
        exclude_locations = [
            part.strip() for part in args.exclude_locations.split(",") if part.strip()
        ]

    if not boards:
        print("no boards configured: add search.ats_boards or pass --board", file=sys.stderr)
        return 1

    rows, notes, boards_ok = collect(
        boards=boards,
        titles=titles,
        exclude=exclude,
        locations=locations,
        max_age_days=args.max_age_days,
        exclude_locations=exclude_locations,
    )

    if not args.quiet:
        for note in notes:
            print(note, file=sys.stderr)

    if boards_ok == 0:
        print(
            "every board failed; this is a broken search, not an empty market",
            file=sys.stderr,
        )
        return 2

    output = json.dumps(rows, indent=2) if args.json else None
    if output is None:
        header = "provider\tcompany\ttitle\tlocation\tupdated\turl"
        lines = [header]
        for row in rows:
            lines.append(
                "\t".join(
                    _text(row.get(key))
                    for key in ("provider", "company", "title", "location", "updated", "url")
                )
            )
        output = "\n".join(lines) + "\n"

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(output)
        if not args.quiet:
            print(f"wrote {len(rows)} postings to {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(output)

    if not args.quiet:
        print(f"{len(rows)} postings across {len(boards)} boards", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
