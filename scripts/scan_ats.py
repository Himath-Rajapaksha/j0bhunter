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

Diagnostics report per-board yield (fetched, matched, new), so a board that
returns nothing is visible instead of looking like a quiet day. Pass
--dedupe-against a previous scan's TSV/JSON to drop postings already seen by
another scanner; both scanners share the same canonical-URL key.

Exit codes:
    0  the scan ran and produced whatever it produced
    1  no boards were configured, so there was nothing to scan
    2  every board failed; a broken search, not an empty market
    3  --fail-on-empty was set and at least one board returned zero postings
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
    for fmt in ("%d %b %Y", "%d %B %Y", "%a, %d %b %Y %H:%M:%S %z",
                "%a %b %d %Y", "%Y/%m/%d"):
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


# ---------------------------------------------------------- identity + dedupe
# The same role arrives several ways: an ATS token, an RSS item, a JSON row,
# a sitemap URL, a JobPosting block. One canonical key for all of them is what
# stops a pass from re-reading the same advert, or drafting it twice.

TRACKING_PARAMS = {
    "gclid",
    "fbclid",
    "msclkid",
    "yclid",
    "mc_cid",
    "mc_eid",
    "ref_src",
    "ref_url",
    "_ga",
}


def canonical_url(url: str) -> str:
    """Normalize an advert URL so two sources pointing at one page agree.

    Lowercases scheme and host, drops tracking parameters and the fragment,
    sorts the remaining query, and strips a trailing slash. A URL that is not
    absolute is only trimmed, because there is no host to normalize.
    """
    url = _text(url)
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url.rstrip("/")
    if not parts.scheme or not parts.netloc:
        return url.rstrip("/")
    query = []
    for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered.startswith("utm_") or lowered in TRACKING_PARAMS:
            continue
        query.append((key, value))
    query.sort()
    path = parts.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            path,
            urllib.parse.urlencode(query),
            "",
        )
    )


def company_key(company: str) -> str:
    """Normalize a company name so 'Via Codos' and 'Via Codos (Pvt) Ltd' match."""
    normalized = normalize(company)
    for suffix in (
        " private limited",
        " pvt ltd",
        " pvt limited",
        " limited",
        " ltd",
        " plc",
        " inc",
        " llc",
        " pvt",
    ):
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)].strip()
    return normalized


def strip_company(title: str, company: str) -> str:
    """Drop a trailing 'at <company>' / '- <company>' so a board title and a
    feed title for the same role dedupe to one key."""
    if not normalize(company):
        return title
    lowered = title.lower()
    for separator in (" at ", " - ", " | ", " – "):
        suffix = separator + company.lower()
        if lowered.endswith(suffix):
            return title[: -len(suffix)]
    return title


def job_key(row: dict) -> tuple[str, str]:
    """Identity of a posting when it has no usable URL."""
    company = _text(row.get("company"))
    title = _text(row.get("title"))
    return (company_key(company), normalize(strip_company(title, company)))


class SeenIndex:
    """Collapse postings that describe the same advert.

    A row is a duplicate when its canonical URL has been seen, or when its
    normalized company and title have been seen. Two keys rather than one
    because a feed row often carries no URL and a board row often carries a
    different URL for the same page.
    """

    def __init__(self, rows=None):
        self.urls: set[str] = set()
        self.keys: set[tuple[str, str]] = set()
        if rows:
            self.add_all(rows)

    def is_duplicate(self, row: dict) -> bool:
        url = canonical_url(row.get("url", ""))
        if url and url in self.urls:
            return True
        key = job_key(row)
        return bool(key[0] and key[1] and key in self.keys)

    def add(self, row: dict) -> bool:
        """Record a row. Returns True when it is new, False when seen before."""
        duplicate = self.is_duplicate(row)
        url = canonical_url(row.get("url", ""))
        if url:
            self.urls.add(url)
        key = job_key(row)
        if key[0] and key[1]:
            self.keys.add(key)
        return not duplicate

    def add_all(self, rows) -> list[dict]:
        return [row for row in rows if self.add(row)]


def read_rows(path: str) -> list[dict]:
    """Read a previous scan's TSV or JSON output, for cross-scanner dedupe."""
    with open(path, encoding="utf-8") as handle:
        raw = handle.read()
    stripped = raw.lstrip()
    if stripped.startswith(("[", "{")):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            payload = _as_list(payload)
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
    lines = [line for line in raw.splitlines() if line.strip()]
    if not lines:
        return []
    header = lines[0].split("\t")
    if header[0] != "provider":
        return []
    return [dict(zip(header, line.split("\t"))) for line in lines[1:]]


def collect(
    boards: list[dict],
    titles: list[str],
    exclude: list[str],
    locations: list[str],
    max_age_days: int = 45,
    fetcher=None,
    xml_fetcher=None,
    exclude_locations: list[str] | None = None,
    seen: "SeenIndex | None" = None,
) -> tuple[list[dict], list[str], int, list[dict]]:
    """Fetch every board, filter, and return (rows, notes, boards_ok, yields).

    Each yield is a dict of label, provider, status, fetched, matched and new,
    so a source that silently returns nothing is visible in the run report.
    """
    fetcher = fetcher or fetch_json
    xml_fetcher = xml_fetcher or fetch_bytes
    exclude_locations = exclude_locations or []
    rows: list[dict] = []
    errors: list[str] = []
    yields: list[dict] = []
    succeeded = 0
    seen = seen or SeenIndex()

    for board in boards:
        provider = _text(board.get("provider")).lower()
        token = _text(board.get("token"))
        label = _text(board.get("label")) or token

        if provider not in PARSERS:
            errors.append(f"{label}: unknown provider {provider!r}")
            yields.append(
                {"label": label, "provider": provider, "status": "failed",
                 "fetched": 0, "matched": 0, "new": 0}
            )
            continue
        if not token:
            errors.append(f"{label}: no token")
            yields.append(
                {"label": label, "provider": provider, "status": "failed",
                 "fetched": 0, "matched": 0, "new": 0}
            )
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
            yields.append(
                {"label": label, "provider": provider, "status": "failed",
                 "fetched": 0, "matched": 0, "new": 0}
            )
            continue

        board_rows = PARSERS[provider](payload, label)
        succeeded += 1
        matched = 0
        new = 0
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
            matched += 1
            if seen.add(row):
                rows.append(row)
                new += 1

        fetched = len(board_rows)
        status = "empty" if fetched == 0 else "ok"
        if fetched == 0:
            errors.append(
                f"{label}: 0 postings (WARNING: source returned nothing, "
                "it may have changed or gone quiet)"
            )
        else:
            errors.append(f"{label}: {fetched} postings, {matched} matched, {new} new")
        yields.append(
            {"label": label, "provider": provider, "status": status,
             "fetched": fetched, "matched": matched, "new": new}
        )

    rows.sort(key=lambda r: (r["updated"] or ""), reverse=True)
    return rows, errors, succeeded, yields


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
    parser.add_argument(
        "--dedupe-against",
        action="append",
        default=[],
        metavar="PATH",
        help="drop postings already listed in this TSV/JSON file, repeatable",
    )
    parser.add_argument("--report", help="write a per-board yield report as JSON")
    parser.add_argument(
        "--fail-on-empty",
        action="store_true",
        help="exit 3 when a board returned zero postings",
    )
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

    seen = SeenIndex()
    for path in args.dedupe_against:
        try:
            seen.add_all(read_rows(path))
        except OSError as exc:
            print(f"could not read {path}: {exc}", file=sys.stderr)

    rows, notes, boards_ok, yields = collect(
        boards=boards,
        titles=titles,
        exclude=exclude,
        locations=locations,
        max_age_days=args.max_age_days,
        exclude_locations=exclude_locations,
        seen=seen,
    )

    if not args.quiet:
        for note in notes:
            print(note, file=sys.stderr)
        if args.dedupe_against:
            print(
                f"deduped against {len(args.dedupe_against)} file(s)",
                file=sys.stderr,
            )

    if args.report:
        with open(args.report, "w", encoding="utf-8") as handle:
            json.dump(yields, handle, indent=2)
            handle.write("\n")
        if not args.quiet:
            print(f"wrote yield report to {args.report}", file=sys.stderr)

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

    if args.fail_on_empty:
        empty = [item["label"] for item in yields if item["status"] == "empty"]
        if empty:
            print(
                "these boards returned zero postings: " + ", ".join(empty),
                file=sys.stderr,
            )
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
