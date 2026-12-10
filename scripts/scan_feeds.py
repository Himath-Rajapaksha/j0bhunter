#!/usr/bin/env python3
"""Pull live postings from public job feeds that are not ATS boards.

Most Sri Lankan boards have no Greenhouse-style API. They do publish something
structured: RSS, a small JSON endpoint, a sitemap, or schema.org JobPosting
markup on each advert page. These sources are public and unauthenticated, so
the same rules as scan_ats.py apply: read them, never submit anything.

Six source types are supported:

    rss      RSS 2.0 or Atom feeds (itpro.lk, itjobs.lk, jobpal.lk, maruads.lk)
    json     a JSON array or the usual wrapper objects (itpro.lk/api/v1/jobs)
    sitemap  urlset or sitemapindex, including one level of child sitemaps
    jsonld   schema.org JobPosting blocks on an advert page
    html     a page whose links are the postings (last-resort extraction)
    topjobs  topjobs.lk functional-area listings (its adverts are session-gated
             for scripts, but the public listing table carries title, employer,
             dates, town and the advert link, so one request per area is enough)

`jsonld` can also be pointed at a sitemap (`from_sitemap:`), in which case it
fetches every advert URL in the sitemap and reads the JobPosting block on each
one. That is the most complete extraction path when a board publishes neither
RSS nor JSON but does mark up its adverts.

Usage:
    python3 scripts/scan_feeds.py --config ~/job-hunt/config.yml
    python3 scripts/scan_feeds.py --feed rss:https://itpro.lk/rss/all/ --titles "soc analyst"
    python3 scripts/scan_feeds.py --feed json:https://itpro.lk/api/v1/jobs?limit=100 --json --out postings.json

Output is a TSV on stdout: provider, company, title, location, updated, url.
Diagnostics go to stderr. This is deliberately the same shape scan_ats.py
emits, so a pass can concatenate the two streams and triage once.

Diagnostics report per-feed yield (fetched, matched, new), so a feed that
returns nothing is visible instead of looking like a quiet day. Pass
--dedupe-against a previous scan's TSV/JSON to drop postings an earlier scanner
already found; both scanners share the same canonical-URL key.

Exit codes:
    0  the scan ran
    1  no feeds were configured
    2  every feed failed; a broken search, not an empty market
    3  --fail-on-empty was set and at least one feed returned zero postings
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from html import unescape

try:
    import yaml
except ImportError:  # pragma: no cover - dependency guard
    sys.exit("pyyaml is required: python3 -m pip install pyyaml")

# Reuse the fetcher and the matching rules so the two scanners cannot drift.
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import scan_ats as ats  # noqa: E402

USER_AGENT = ats.USER_AGENT
TIMEOUT = ats.TIMEOUT

SOURCE_TYPES = {"rss", "atom", "json", "sitemap", "jsonld", "html", "topjobs"}

# topjobs.lk publishes its listings as one HTML table per functional area. The
# advert pages need a session, but the table is public, so we read the table and
# keep the advert link for Step 3 rather than fetching every advert.
TOPJOBS_URL = "https://www.topjobs.lk/applicant/vacancybyfunctionalarea.jsp"
TOPJOBS_AREAS = ("ITT", "SEC", "SDQ", "HNS")

# Fields a JSON posting might use, in preference order. Every source that we
# have seen uses one of these; an unknown shape is skipped, not guessed at.
TITLE_KEYS = ("title", "name", "position", "job_title", "jobTitle", "role")
URL_KEYS = ("url", "link", "absolute_url", "apply_url", "application_url",
            "careers_url", "careers_apply_url", "jobUrl", "hostedUrl")
LOCATION_KEYS = ("location", "city", "town", "place", "workLocation")
DATE_KEYS = ("created_on", "published_at", "publishedAt", "pubDate",
             "datePosted", "created_at", "date", "startDate", "updated_at")
COMPANY_KEYS = ("company", "employer", "organization", "company_name",
                "hiringOrganization", "subcompany")


def _text(value) -> str:
    return ats._text(value)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _first(mapping: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return _text(mapping[key])
    return ""


def _absolute(url: str, base: str) -> str:
    url = _text(url)
    if not url:
        return ""
    return urllib.parse.urljoin(base, url)


# ---------------------------------------------------------------- RSS / Atom

def parse_rss(raw: bytes, label: str, base_url: str = "") -> list[dict]:
    """Parse RSS 2.0 <item> or Atom <entry> into posting rows."""
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, TypeError):
        return []

    items = [el for el in root.iter() if _local(el.tag) in ("item", "entry")]
    rows = []
    for item in items:
        fields: dict[str, str] = {}
        for child in item:
            name = _local(child.tag)
            if name == "link":
                href = child.get("href")
                fields[name] = href if href else (child.text or "")
            elif name in ("creator", "author"):
                # Atom nests <author><name>; RSS uses dc:creator text.
                nested = [c for c in child if _local(c.tag) == "name"]
                fields[name] = (nested[0].text if nested else child.text) or ""
            else:
                fields[name] = child.text or ""
        url = _absolute(fields.get("link") or fields.get("guid"), base_url)
        company = _text(fields.get("creator") or fields.get("author") or "")
        # Blogger feeds put an email in dc:creator; that is not an employer.
        if not company or "@" in company:
            company = label
        rows.append(
            {
                "provider": "rss",
                "company": company,
                "title": _text(fields.get("title")),
                "location": "",  # RSS rarely carries a structured location
                "updated": _text(
                    fields.get("pubdate")
                    or fields.get("published")
                    or fields.get("updated")
                    or fields.get("date")
                ),
                "url": url,
            }
        )
    return rows


# --------------------------------------------------------------------- JSON

def parse_json(payload, label: str, base_url: str = "",
               mapping: dict | None = None) -> list[dict]:
    """Parse a JSON array, or a wrapper around one, into posting rows."""
    jobs = ats._as_list(payload)
    rows = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        source = job
        # Some boards nest the posting under a sub-object.
        for key in ("job", "posting", "vacancy", "data"):
            if key in job and isinstance(job[key], dict):
                source = job[key]
                break
        mapping = mapping or {}
        title = _text(source.get(mapping.get("title", ""))) if mapping.get("title") else ""
        if not title:
            title = _first(source, TITLE_KEYS)
        url = _text(source.get(mapping.get("url", ""))) if mapping.get("url") else ""
        if not url:
            url = _first(source, URL_KEYS)
        location = source.get(mapping.get("location", "")) if mapping.get("location") else ""
        if not location:
            location = next((source[k] for k in LOCATION_KEYS if source.get(k)), "")
        company = _text(source.get(mapping.get("company", ""))) if mapping.get("company") else ""
        if not company:
            company = _first(source, COMPANY_KEYS) or label
        if isinstance(location, dict):
            location = ", ".join(
                _text(location.get(k))
                for k in ("name", "city", "state", "country", "label")
                if _text(location.get(k))
            )
        # Some APIs send a numeric location id instead of a place name.
        location = "" if _text(location).isdigit() else _text(location)
        updated = _text(source.get(mapping.get("updated", ""))) if mapping.get("updated") else ""
        if not updated:
            updated = _first(source, DATE_KEYS)
        template = mapping.get("url_template") if mapping else ""
        if not url and template:
            try:
                url = template.format(**{k: _text(v) for k, v in source.items()})
            except (KeyError, IndexError, ValueError):
                url = ""
        rows.append(
            {
                "provider": "json",
                "company": company,
                "title": _text(title),
                "location": location,
                "updated": updated,
                "url": _absolute(url, base_url),
            }
        )
    return rows


# ------------------------------------------------------------------ sitemap

def _sitemap_locs(raw: bytes) -> tuple[list[dict], bool]:
    """Return ([(loc, lastmod)], is_index)."""
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, TypeError):
        return [], False
    is_index = _local(root.tag) == "sitemapindex"
    locs = []
    for entry in root.iter():
        if _local(entry.tag) not in ("url", "sitemap"):
            continue
        loc = ""
        lastmod = ""
        for child in entry:
            name = _local(child.tag)
            if name == "loc":
                loc = (child.text or "").strip()
            elif name == "lastmod":
                lastmod = (child.text or "").strip()
        if loc:
            locs.append({"loc": loc, "lastmod": lastmod})
    return locs, is_index


def _humanize(url: str) -> str:
    path = urllib.parse.urlparse(url).path.rstrip("/")
    slug = path.rsplit("/", 1)[-1] if path else ""
    slug = re.sub(r"\.(html?|php|aspx?)$", "", slug, flags=re.I)
    slug = re.sub(r"[-_]+", " ", slug)
    slug = re.sub(r"\d{4,}$", "", slug).strip()
    return slug.title() if slug else url


def parse_sitemap(raw: bytes, label: str, fetcher=None, depth: int = 1) -> list[dict]:
    """Turn a sitemap into candidate posting URLs.

    A sitemap lists pages, not postings, so the title is derived from the URL
    slug. The agent reads the page before drafting; this only makes the set of
    pages finite and fresh.
    """
    locs, is_index = _sitemap_locs(raw)
    rows = []
    if is_index and depth > 0 and fetcher:
        for child in locs:
            try:
                child_raw = fetcher(child["loc"])
            except (urllib.error.URLError, TimeoutError, ValueError):
                continue
            rows.extend(parse_sitemap(child_raw, label, fetcher, depth - 1))
        return rows
    for entry in locs:
        rows.append(
            {
                "provider": "sitemap",
                "company": label,
                "title": _humanize(entry["loc"]),
                "location": "",
                "updated": entry["lastmod"],
                "url": entry["loc"],
            }
        )
    return rows


# ------------------------------------------------------------------- JSON-LD

JSONLD_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)


def _flatten_address(location) -> str:
    if isinstance(location, list):
        return " / ".join(filter(None, (_flatten_address(item) for item in location)))
    if not isinstance(location, dict):
        return _text(location)
    address = location.get("address")
    if isinstance(address, dict):
        parts = [
            address.get("addressLocality"),
            address.get("addressRegion"),
            address.get("addressCountry"),
        ]
        joined = ", ".join(_text(p) for p in parts if _text(p))
        if joined:
            return joined
    return _text(location.get("name"))


def parse_jsonld(html: str, page_url: str, label: str) -> list[dict]:
    """Extract schema.org JobPosting blocks from an HTML page."""
    rows = []
    for block in JSONLD_RE.findall(html):
        try:
            data = json.loads(block.strip())
        except (json.JSONDecodeError, AttributeError):
            continue
        candidates = data if isinstance(data, list) else [data]
        # Some pages nest everything under @graph.
        expanded = []
        for candidate in candidates:
            if isinstance(candidate, dict) and isinstance(candidate.get("@graph"), list):
                expanded.extend(candidate["@graph"])
            else:
                expanded.append(candidate)
        for job in expanded:
            if not isinstance(job, dict):
                continue
            job_type = job.get("@type")
            types = job_type if isinstance(job_type, list) else [job_type]
            if "JobPosting" not in types:
                continue
            org = job.get("hiringOrganization")
            company = _text(org.get("name")) if isinstance(org, dict) else _text(org)
            rows.append(
                {
                    "provider": "jsonld",
                    "company": company or label,
                    "title": _text(job.get("title")),
                    "location": _flatten_address(job.get("jobLocation")),
                    "updated": _text(job.get("datePosted")),
                    "url": _absolute(job.get("url") or page_url, page_url),
                }
            )
    return rows


# --------------------------------------------------------------------- HTML

LINK_RE = re.compile(
    r'<a[^>]+href=["\']([^"\']*(?:/job|/jobs|/vacanc|/career|/position|/opening)[^"\']*)["\'][^>]*>(.*?)</a>',
    re.I | re.S,
)
TAG_RE = re.compile(r"<[^>]+>")


def parse_html(html: str, page_url: str, label: str) -> list[dict]:
    """Last resort: pull posting-looking anchors out of a listing page."""
    rows = []
    seen: set[str] = set()
    for href, inner in LINK_RE.findall(html):
        url = _absolute(unescape(href), page_url)
        if not url or url in seen:
            continue
        title = _text(unescape(TAG_RE.sub(" ", inner)))
        if not title or len(title) < 4:
            continue
        seen.add(url)
        rows.append(
            {
                "provider": "html",
                "company": label,
                "title": title,
                "location": "",
                "updated": "",
                "url": url,
            }
        )
    return rows


# ------------------------------------------------------------------ topjobs

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
TOPJOBS_ROW_RE = re.compile(
    r'(<tr[^>]*id=["\']tr\d+["\'][^>]*>.*?</tr>)', re.I | re.S
)
CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.I | re.S)
ALERT_RE = re.compile(
    r"createAlert\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'"
)
H2_RE = re.compile(r"<h2[^>]*>.*?<span[^>]*>(.*?)</span>.*?</h2>", re.I | re.S)
H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
TOPJOBS_DATE_RE = re.compile(
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+[A-Z][a-z]{2}\s+\d{1,2}\s+\d{4}"
)


def _clean(fragment: str) -> str:
    return _text(unescape(TAG_RE.sub(" ", fragment or "")))


def parse_topjobs(html: str, page_url: str, label: str) -> list[dict]:
    """Parse topjobs.lk's listing table into posting rows.

    Each visible row is: index, job ref, title/employer, description, opening
    date, closing date, town. Comments hold duplicate date cells, so they are
    stripped first. The advert link is reconstructed from the row's
    ac/jc/ec codes, which is the same link the page's own preview opens.
    """
    rows = []
    for block in TOPJOBS_ROW_RE.findall(COMMENT_RE.sub("", html)):
        alert = ALERT_RE.search(block)
        ac = alert.group(2) if alert else ""
        jc = alert.group(3) if alert else ""
        ec = alert.group(4) if alert else ""
        if not jc and not ec:
            # Fall back to the hidden spans when createAlert is absent.
            for name, current in (("AC", ac), ("JC", jc), ("EC", ec)):
                if current:
                    continue
                found = re.search(
                    rf'id="hdn{name}\d+"[^>]*>\s*([0-9A-Za-z]+)', block
                )
                if not found:
                    continue
                if name == "AC":
                    ac = found.group(1)
                elif name == "JC":
                    jc = found.group(1)
                else:
                    ec = found.group(1)

        title = _clean(H2_RE.search(block).group(1)) if H2_RE.search(block) else ""
        company = _clean(H1_RE.search(block).group(1)) if H1_RE.search(block) else ""

        cells = [_clean(cell) for cell in CELL_RE.findall(block)]
        opening = closing = town = ""
        if len(cells) >= 7:
            opening, closing, town = cells[4], cells[5], cells[6]
        else:
            dates = TOPJOBS_DATE_RE.findall(_clean(block))
            opening = dates[0] if dates else ""
            closing = dates[1] if len(dates) > 1 else ""
        if not opening:
            found = TOPJOBS_DATE_RE.search(_clean(block))
            opening = found.group(0) if found else ""

        if not title:
            continue
        if jc or ec:
            url = (
                "https://www.topjobs.lk/employer/JobAdvertismentServlet"
                f"?rid=0&ac={ac}&jc={jc}&ec={ec}"
            )
        else:
            url = page_url
        rows.append(
            {
                "provider": "topjobs",
                "company": company or label,
                "title": title,
                "location": town,
                "updated": opening,
                "closing": closing,
                "url": url,
            }
        )
    return rows


# ------------------------------------------------------------------ collect

TYPE_PARSERS = {
    "rss": parse_rss,
    "atom": parse_rss,
    "json": parse_json,
    "sitemap": parse_sitemap,
    "jsonld": parse_jsonld,
    "html": parse_html,
}


def _filter_paths(rows: list[dict], pattern: str) -> list[dict]:
    """Keep rows whose URL matches an optional regex from the source config."""
    if not pattern:
        return rows
    try:
        regex = re.compile(pattern)
    except re.error:
        return rows
    return [row for row in rows if regex.search(row.get("url", ""))]


def _with_params(url: str, params: dict | None) -> str:
    if not params:
        return url
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    if not query:
        return url
    separator = "&" if urllib.parse.urlparse(url).query else "?"
    return f"{url}{separator}{query}"


def fetch_source(source: dict, fetcher=None) -> tuple[list[dict], str | None, bool]:
    """Fetch one source and return (rows, note, succeeded)."""
    fetcher = fetcher or ats.fetch_bytes
    stype = _text(source.get("type")).lower()
    url = _text(source.get("url"))
    label = _text(source.get("label")) or urllib.parse.urlparse(url).netloc or stype
    if stype not in SOURCE_TYPES:
        return [], f"{label}: unknown type {stype!r}", False
    if not url and not source.get("from_sitemap") and stype != "topjobs":
        return [], f"{label}: no url", False

    try:
        if stype == "topjobs":
            base = url or TOPJOBS_URL
            areas = source.get("areas") or list(TOPJOBS_AREAS)
            jst = _text(source.get("jst")) or "OPEN"
            rows: list[dict] = []
            errors: list[Exception] = []
            for area in areas:
                target = _with_params(base, {"FA": area, "jst": jst})
                try:
                    raw = fetcher(target)
                except (urllib.error.URLError, urllib.error.HTTPError,
                        TimeoutError, ValueError) as exc:
                    errors.append(exc)
                    continue
                text = raw if isinstance(raw, str) else raw.decode("utf-8", errors="replace")
                rows.extend(parse_topjobs(text, target, label))
            if not rows and errors and len(errors) == len(areas):
                raise errors[0]
            return rows, None, True

        if stype == "jsonld" and source.get("from_sitemap"):
            sitemap_raw = fetcher(source["from_sitemap"])
            locs, is_index = _sitemap_locs(sitemap_raw)
            if is_index:
                # Follow child sitemaps too, so a split sitemap still works.
                children = locs
                locs = []
                for child in children:
                    try:
                        child_locs, _ = _sitemap_locs(fetcher(child["loc"]))
                    except (urllib.error.URLError, TimeoutError, ValueError):
                        continue
                    locs.extend(child_locs)
            urls = _filter_paths(
                [{"url": entry["loc"]} for entry in locs], source.get("path_filter") or ""
            )
            urls = [entry["url"] for entry in urls][: int(source.get("limit") or 200)]

            def read_page(page_url: str) -> list[dict]:
                try:
                    html = fetcher(page_url)
                    if isinstance(html, bytes):
                        html = html.decode("utf-8", errors="replace")
                    return parse_jsonld(html, page_url, label)
                except (urllib.error.URLError, TimeoutError, ValueError):
                    return []

            rows = []
            with ThreadPoolExecutor(max_workers=int(source.get("workers") or 6)) as pool:
                for page_rows in pool.map(read_page, urls):
                    rows.extend(page_rows)
            # The page count is the one success note worth keeping: it says how
            # much of the sitemap was actually read.
            return rows, f"{label}: {len(urls)} pages, {len(rows)} postings", True

        if stype == "json":
            raw = fetcher(_with_params(url, source.get("params")))
            text = raw if isinstance(raw, str) else raw.decode("utf-8", errors="replace")
            payload = json.loads(text)
            rows = parse_json(payload, label, url, source.get("mapping"))
            return rows, None, True

        raw = fetcher(url)
        if stype in ("rss", "atom"):
            rows = parse_rss(raw, label, url)
        elif stype == "sitemap":
            rows = parse_sitemap(raw, label, fetcher=fetcher)
            rows = _filter_paths(rows, source.get("path_filter") or "")
            if source.get("limit"):
                rows = rows[: int(source["limit"])]
        elif stype == "jsonld":
            rows = parse_jsonld(raw.decode("utf-8", errors="replace"), url, label)
        elif stype == "html":
            rows = parse_html(raw.decode("utf-8", errors="replace"), url, label)
        else:  # pragma: no cover - guarded above
            rows = []
        return rows, None, True
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
        return [], f"{label}: {type(exc).__name__} {exc}", False


def collect(
    sources: list[dict],
    titles: list[str],
    exclude: list[str],
    locations: list[str],
    max_age_days: int = 45,
    exclude_locations: list[str] | None = None,
    fetcher=None,
    seen: "ats.SeenIndex | None" = None,
) -> tuple[list[dict], list[str], int, list[dict]]:
    """Return (rows, notes, feeds_ok, yields).

    Same identity and dedupe rules as scan_ats.py: a canonical URL first, then
    normalized company and title. A source that returns nothing is recorded as
    status "empty" rather than silently passing for a quiet market.
    """
    exclude_locations = exclude_locations or []
    rows: list[dict] = []
    notes: list[str] = []
    yields: list[dict] = []
    ok = 0
    seen = seen or ats.SeenIndex()

    for source in sources:
        source_rows, note, succeeded = fetch_source(source, fetcher=fetcher)
        label = (
            _text(source.get("label"))
            or urllib.parse.urlparse(_text(source.get("url"))).netloc
            or _text(source.get("type"))
        )
        provider = _text(source.get("type")).lower()
        if note:
            notes.append(note)
        if not succeeded:
            yields.append(
                {"label": label, "provider": provider, "status": "failed",
                 "fetched": 0, "matched": 0, "new": 0}
            )
            continue
        ok += 1
        matched = 0
        new = 0
        for row in source_rows:
            title = row["title"]
            if not title:
                continue
            if titles and not ats.matches_any_title(title, titles):
                continue
            if exclude and ats.is_excluded(title, exclude):
                continue
            if not ats.matches_location(row["location"], locations):
                continue
            if exclude_locations and ats.is_excluded(row["location"], exclude_locations):
                continue
            if not ats.is_fresh(row["updated"], max_age_days):
                continue
            matched += 1
            if seen.add(row):
                rows.append(row)
                new += 1

        fetched = len(source_rows)
        if fetched == 0:
            if note and notes and notes[-1] == note:
                notes.pop()
            notes.append(
                f"{label}: 0 postings (WARNING: source returned nothing, "
                "it may have changed or gone quiet)"
            )
        else:
            notes.append(f"{label}: {fetched} postings, {matched} matched, {new} new")
        yields.append(
            {"label": label, "provider": provider,
             "status": "empty" if fetched == 0 else "ok",
             "fetched": fetched, "matched": matched, "new": new}
        )

    rows.sort(key=lambda r: (r["updated"] or ""), reverse=True)
    return rows, notes, ok, yields


def load_sources_from_config(path: str) -> tuple[list[dict], dict]:
    with open(path, encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle) or {}
    search = cfg.get("search") or {}
    return list(search.get("feeds") or []), search


def parse_feed_arg(value: str) -> dict:
    stype, _, url = value.partition(":")
    return {"type": stype.strip(), "url": url.strip()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan public job feeds")
    parser.add_argument("--config", help="config.yml holding search.feeds and search.titles")
    parser.add_argument(
        "--feed",
        action="append",
        default=[],
        metavar="TYPE:URL",
        help="extra feed, repeatable. Types: rss, json, sitemap, jsonld, html, topjobs",
    )
    parser.add_argument("--titles", help="comma-separated title phrases, overrides config")
    parser.add_argument("--locations", help="comma-separated place tokens, overrides config")
    parser.add_argument("--exclude", help="comma-separated title words to drop, overrides config")
    parser.add_argument(
        "--exclude-locations",
        help="comma-separated places that disqualify a posting, overrides config",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=None,
        help="0 disables the freshness filter; defaults to search.feed_max_age_days",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of TSV")
    parser.add_argument("--out", help="write to this file instead of stdout")
    parser.add_argument(
        "--dedupe-against",
        action="append",
        default=[],
        metavar="PATH",
        help="drop postings already listed in this TSV/JSON file, repeatable",
    )
    parser.add_argument("--report", help="write a per-feed yield report as JSON")
    parser.add_argument(
        "--fail-on-empty",
        action="store_true",
        help="exit 3 when a feed returned zero postings",
    )
    parser.add_argument("--quiet", action="store_true", help="suppress per-feed diagnostics")
    args = parser.parse_args(argv)

    search: dict = {}
    sources: list[dict] = []
    if args.config:
        sources, search = load_sources_from_config(args.config)
    sources.extend(parse_feed_arg(item) for item in args.feed)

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

    if not sources:
        print("no feeds configured: add search.feeds or pass --feed", file=sys.stderr)
        return 1

    if args.max_age_days is not None:
        max_age = args.max_age_days
    else:
        max_age = search.get("feed_max_age_days", 45)

    seen = ats.SeenIndex()
    for path in args.dedupe_against:
        try:
            seen.add_all(ats.read_rows(path))
        except OSError as exc:
            print(f"could not read {path}: {exc}", file=sys.stderr)

    rows, notes, ok, yields = collect(
        sources=sources,
        titles=titles,
        exclude=exclude,
        locations=locations,
        max_age_days=int(max_age or 0),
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

    if ok == 0:
        print(
            "every feed failed; this is a broken search, not an empty market",
            file=sys.stderr,
        )
        return 2

    if args.json:
        output = json.dumps(rows, indent=2)
    else:
        lines = ["provider\tcompany\ttitle\tlocation\tupdated\turl"]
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
        print(f"{len(rows)} postings across {len(sources)} feeds", file=sys.stderr)

    if args.fail_on_empty:
        empty = [item["label"] for item in yields if item["status"] == "empty"]
        if empty:
            print(
                "these feeds returned zero postings: " + ", ".join(empty),
                file=sys.stderr,
            )
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
