#!/usr/bin/env python3
"""Tests for scripts/scan_feeds.py.

Payloads below are trimmed from live responses (itpro.lk RSS, itpro.lk
api/v1/jobs, a sitemap, a JobPosting page), so each parser is tested against
the shape the site actually sends rather than one we invented.

Run with:  python3 tests/test_scan_feeds.py
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import scan_feeds as sf  # noqa: E402

RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel>
<title>ITPro.lk - Latest IT Jobs</title>
<item>
  <title>Full-Stack Engineers at Via Codos Private Limited</title>
  <link>https://itpro.lk/job/16072/full-stack-engineers/</link>
  <pubDate>Thu, 10 Dec 2026 20:56:22 +0530</pubDate>
  <dc:creator>Via Codos</dc:creator>
</item>
<item>
  <title>Scrum Master at Xeynergy</title>
  <link>https://itpro.lk/job/16071/scrum-master-at-xeynergy/</link>
  <pubDate>Thu, 10 Dec 2026 19:00:00 +0530</pubDate>
  <dc:creator>Xeynergy</dc:creator>
</item>
</channel>
</rss>
"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Tech Jobs</title>
  <entry>
    <title>SOC Analyst</title>
    <link href="https://example.lk/jobs/soc-analyst"/>
    <published>2026-12-05T10:00:00Z</published>
    <author><name>Acme Lanka</name></author>
  </entry>
</feed>
"""

ITPRO_JSON = [
    {
        "id": "16072",
        "title": "Full-Stack/AI/Backend/Devops Engineers",
        "location": "76",
        "company": "Via Codos Private Limited",
        "created_on": "2026-12-10 20:56:22",
    },
    {
        "id": "16071",
        "title": "Scrum Master",
        "location": "Colombo",
        "company": "Xeynergy",
        "created_on": "2026-12-10 19:00:00",
    },
]

SITEMAP = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://xpress.jobs/jobs/1234-senior-accountant</loc><lastmod>2026-12-01</lastmod></url>
  <url><loc>https://xpress.jobs/jobs/1235-it-support-officer</loc><lastmod>2026-12-02</lastmod></url>
</urlset>
"""

SITEMAP_INDEX = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://example.lk/sitemap-jobs.xml</loc></sitemap>
</sitemapindex>
"""

JSONLD_PAGE = """<!doctype html><html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "JobPosting",
  "title": "Full-Stack Engineers",
  "datePosted": "2026-12-10",
  "url": "https://itpro.lk/job/16072/",
  "hiringOrganization": {"@type": "Organization", "name": "Via Codos"},
  "jobLocation": {"@type": "Place", "address": {"addressLocality": "Colombo", "addressCountry": "LK"}}
}
</script>
<script type="application/ld+json">{"@type": "BreadcrumbList"}</script>
</head><body></body></html>
"""

HTML_PAGE = """<html><body>
<a href="/jobs/1-soc-analyst">SOC Analyst</a>
<a href="/jobs/2-help-desk">Help Desk Officer</a>
<a href="/about">About us</a>
</body></html>
"""

TOPJOBS_PAGE = """<html><body>
<table>
<tr id="tr0" onclick="createAlert('0','0000000399','0001581082','0000000525','tok')">
  <td>1</td>
  <td>1581082</td>
  <td>
    <span id="hdnJC0" hidden>0001581082</span>
    <h2><span>Compliance Officer - Head Office </span></h2>
    <h1>Maga Engineering (Pvt) Ltd</h1>
  </td>
  <td>Please Refer the advertisement &nbsp;</td>
  <td nowrap> Thu Dec 10 2026</td>
  <!-- <td class="add_startdate"><b>Opening Date:</b> Thu Dec 10 2026</td> -->
  <td nowrap> Tue Dec 15 2026</td>
  <!-- <td class="add_enddate"><b>Closing Date:</b> Tue Dec 15 2026</td> -->
  <td nowrap> Nawala</td>
</tr>
</table>
</body></html>
"""


class RssTests(unittest.TestCase):
    def test_rss_items_become_rows(self):
        rows = sf.parse_rss(RSS, "itpro.lk", "https://itpro.lk/rss/all/")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["title"], "Full-Stack Engineers at Via Codos Private Limited")
        self.assertEqual(rows[0]["url"], "https://itpro.lk/job/16072/full-stack-engineers/")
        self.assertEqual(rows[0]["company"], "Via Codos")

    def test_atom_entry_parses(self):
        rows = sf.parse_rss(ATOM, "example.lk")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "SOC Analyst")
        self.assertEqual(rows[0]["company"], "Acme Lanka")
        self.assertEqual(rows[0]["url"], "https://example.lk/jobs/soc-analyst")

    def test_broken_xml_is_empty_not_an_exception(self):
        self.assertEqual(sf.parse_rss(b"not xml", "x"), [])


class JsonTests(unittest.TestCase):
    def test_itpro_shape(self):
        rows = sf.parse_json(ITPRO_JSON, "itpro.lk")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["title"], "Full-Stack/AI/Backend/Devops Engineers")
        self.assertEqual(rows[0]["company"], "Via Codos Private Limited")
        self.assertEqual(rows[1]["location"], "Colombo")
        self.assertEqual(rows[0]["updated"], "2026-12-10 20:56:22")

    def test_wrapper_keys_are_unwrapped(self):
        payload = {"jobs": [{"title": "Security Analyst", "url": "https://x/1"}]}
        rows = sf.parse_json(payload, "x")
        self.assertEqual(rows[0]["title"], "Security Analyst")

    def test_nested_location_is_flattened(self):
        payload = [{"title": "IT Support", "location": {"city": "Colombo", "country": "LK"}}]
        rows = sf.parse_json(payload, "x")
        self.assertEqual(rows[0]["location"], "Colombo, LK")

    def test_numeric_location_id_is_unknown(self):
        rows = sf.parse_json([{"title": "QA Intern", "location": "79"}], "x")
        self.assertEqual(rows[0]["location"], "")

    def test_url_template_builds_a_canonical_url(self):
        payload = [{"id": "16072", "title": "Engineer", "location": "76"}]
        rows = sf.parse_json(
            payload,
            "itpro.lk",
            mapping={"url_template": "https://itpro.lk/job/{id}/"},
        )
        self.assertEqual(rows[0]["url"], "https://itpro.lk/job/16072/")

    def test_explicit_mapping_overrides_guessing(self):
        payload = [{"headline": "SOC Analyst", "href": "/j/1", "where": "Colombo"}]
        rows = sf.parse_json(
            payload,
            "x",
            "https://example.lk",
            mapping={"title": "headline", "url": "href", "location": "where"},
        )
        self.assertEqual(rows[0]["title"], "SOC Analyst")
        self.assertEqual(rows[0]["url"], "https://example.lk/j/1")
        self.assertEqual(rows[0]["location"], "Colombo")


class SitemapTests(unittest.TestCase):
    def test_urlset_becomes_candidate_rows(self):
        rows = sf.parse_sitemap(SITEMAP, "xpress")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["url"], "https://xpress.jobs/jobs/1234-senior-accountant")
        self.assertEqual(rows[0]["updated"], "2026-12-01")
        self.assertIn("Accountant", rows[0]["title"])

    def test_index_follows_one_level_of_children(self):
        children = {"https://example.lk/sitemap-jobs.xml": SITEMAP}
        rows = sf.parse_sitemap(SITEMAP_INDEX, "x", fetcher=lambda u: children[u])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["company"], "x")

    def test_broken_sitemap_is_empty(self):
        self.assertEqual(sf.parse_sitemap(b"nope", "x"), [])

    def test_path_filter_keeps_only_matching_urls(self):
        rows = sf.parse_sitemap(SITEMAP, "x")
        kept = sf._filter_paths(rows, r"/jobs/\d+-it-")
        self.assertEqual(len(kept), 1)
        self.assertIn("it-support", kept[0]["url"])


class JsonLdTests(unittest.TestCase):
    def test_jobposting_extracted_and_breadcrumb_ignored(self):
        rows = sf.parse_jsonld(JSONLD_PAGE, "https://itpro.lk/job/16072/", "itpro.lk")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["title"], "Full-Stack Engineers")
        self.assertEqual(row["company"], "Via Codos")
        self.assertEqual(row["location"], "Colombo, LK")
        self.assertEqual(row["updated"], "2026-12-10")
        self.assertEqual(row["provider"], "jsonld")

    def test_graph_wrapper_is_unwrapped(self):
        page = (
            '<script type="application/ld+json">'
            + json.dumps({"@graph": [{"@type": "JobPosting", "title": "SOC Analyst"}]})
            + "</script>"
        )
        rows = sf.parse_jsonld(page, "https://example.lk/1", "x")
        self.assertEqual(rows[0]["title"], "SOC Analyst")


class HtmlTests(unittest.TestCase):
    def test_only_posting_looking_links(self):
        rows = sf.parse_html(HTML_PAGE, "https://example.lk/jobs", "x")
        self.assertEqual([r["title"] for r in rows], ["SOC Analyst", "Help Desk Officer"])
        self.assertEqual(rows[0]["url"], "https://example.lk/jobs/1-soc-analyst")


class TopjobsTests(unittest.TestCase):
    def test_listing_row_becomes_a_posting(self):
        rows = sf.parse_topjobs(
            TOPJOBS_PAGE,
            "https://www.topjobs.lk/applicant/vacancybyfunctionalarea.jsp?FA=ITT&jst=OPEN",
            "topjobs.lk",
        )
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["title"], "Compliance Officer - Head Office")
        self.assertEqual(row["company"], "Maga Engineering (Pvt) Ltd")
        self.assertEqual(row["location"], "Nawala")
        self.assertEqual(row["updated"], "Thu Dec 10 2026")
        self.assertEqual(row["closing"], "Tue Dec 15 2026")
        self.assertIn("jc=0001581082", row["url"])
        self.assertIn("ec=0000000525", row["url"])

    def test_areas_are_fetched_and_rows_combined(self):
        calls = []

        def fetcher(url):
            calls.append(url)
            return TOPJOBS_PAGE.encode()

        rows, note, ok = sf.fetch_source(
            {"type": "topjobs", "areas": ["ITT", "SEC"], "label": "tj"}, fetcher=fetcher
        )
        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        self.assertIn("FA=ITT", calls[0])
        self.assertIn("FA=SEC", calls[1])
        self.assertEqual(len(rows), 2)

    def test_topjobs_needs_no_url(self):
        rows, _, ok = sf.fetch_source(
            {"type": "topjobs", "areas": ["ITT"], "label": "tj"},
            fetcher=lambda url: TOPJOBS_PAGE.encode(),
        )
        self.assertTrue(ok)
        self.assertEqual(len(rows), 1)


class CollectTests(unittest.TestCase):
    def test_filters_and_dedupe(self):
        sources = [
            {"type": "rss", "url": "https://itpro.lk/rss/all/", "label": "itpro.lk"},
            {"type": "json", "url": "https://itpro.lk/api/v1/jobs", "label": "itpro.lk"},
        ]

        def fetcher(url):
            if url.endswith("api/v1/jobs"):
                return json.dumps(ITPRO_JSON).encode()
            return RSS

        rows, notes, ok, yields = sf.collect(
            sources,
            titles=["scrum master"],
            exclude=[],
            locations=[],
            max_age_days=365 * 5,
            fetcher=fetcher,
        )
        self.assertEqual(ok, 2)
        # The same role appears in RSS and JSON; it must be deduped.
        self.assertEqual([r["title"] for r in rows], ["Scrum Master at Xeynergy"])
        self.assertTrue(any("2 postings" in n for n in notes))
        self.assertEqual([y["new"] for y in yields], [1, 0])

    def test_same_url_from_two_sources_is_one_posting(self):
        rss = b"""<?xml version="1.0"?><rss><channel>
            <item><title>Scrum Master at Xeynergy</title>
            <link>https://itpro.lk/job/16071/</link></item></channel></rss>"""
        sources = [
            {"type": "rss", "url": "https://itpro.lk/rss", "label": "rss"},
            {"type": "json", "url": "https://itpro.lk/api/v1/jobs", "label": "json"},
        ]

        def fetcher(url):
            if url.endswith("api/v1/jobs"):
                return json.dumps(
                    [{"title": "Scrum Master", "company": "Xeynergy",
                      "url": "https://itpro.lk/job/16071/?utm_source=feed"}]
                ).encode()
            return rss

        rows, _, _, _ = sf.collect(
            sources, [], [], [], 0, fetcher=fetcher,
        )
        self.assertEqual(len(rows), 1)

    def test_a_feed_that_returns_nothing_warns(self):
        rows, notes, ok, yields = sf.collect(
            [{"type": "rss", "url": "https://x/rss", "label": "quiet"}],
            [], [], [], 0,
            fetcher=lambda u: b"<?xml version='1.0'?><rss><channel></channel></rss>",
        )
        self.assertEqual(ok, 1)
        self.assertEqual(rows, [])
        self.assertIn("WARNING", " ".join(notes))
        self.assertEqual(yields[0]["status"], "empty")

    def test_unknown_type_and_missing_url_do_not_count_as_ok(self):
        rows, notes, ok, _ = sf.collect(
            [{"type": "carrier-pigeon", "url": "x"}, {"type": "rss"}],
            [], [], [], 0, fetcher=lambda u: b"",
        )
        self.assertEqual(ok, 0)
        self.assertEqual(rows, [])
        self.assertTrue(any("unknown type" in n for n in notes))
        self.assertTrue(any("no url" in n for n in notes))

    def test_failed_fetch_is_reported(self):
        def dead(url):
            raise urllib.error.URLError("down")

        rows, notes, ok, _ = sf.collect(
            [{"type": "rss", "url": "https://x/rss", "label": "x"}],
            [], [], [], 0, fetcher=dead,
        )
        self.assertEqual(ok, 0)
        self.assertTrue(any("URLError" in n for n in notes))

    def test_jsonld_from_sitemap_reads_each_page(self):
        pages = {
            b"https://example.lk/sitemap.xml": SITEMAP,
            "https://xpress.jobs/jobs/1234-senior-accountant": JSONLD_PAGE,
            "https://xpress.jobs/jobs/1235-it-support-officer": JSONLD_PAGE,
        }

        def fetcher(url):
            key = url.encode() if isinstance(url, str) and url.endswith(".xml") else url
            return pages.get(key, pages.get(url, b"<html></html>"))

        source = {
            "type": "jsonld",
            "from_sitemap": "https://example.lk/sitemap.xml",
            "label": "example",
        }
        rows, notes, ok, _ = sf.collect(
            [source], titles=[], exclude=[], locations=[], max_age_days=0, fetcher=fetcher
        )
        self.assertEqual(ok, 1)
        # Both pages carry the same JobPosting in this fixture, so dedupe
        # leaves one row — the point is that both pages were fetched.
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["provider"], "jsonld")
        self.assertTrue(any("2 pages, 2 postings" in n for n in notes))

    def test_stale_rows_are_dropped(self):
        rows, _, _, _ = sf.collect(
            [{"type": "rss", "url": "https://itpro.lk/rss/all/"}],
            titles=[], exclude=[], locations=[],
            max_age_days=1,
            fetcher=lambda u: b"""<?xml version="1.0"?><rss><channel><item>
                <title>Old Job</title><link>https://x/1</link>
                <pubDate>Mon, 01 Jan 2020 00:00:00 +0000</pubDate></item></channel></rss>""",
        )
        self.assertEqual(rows, [])


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_feed_argument_parses(self):
        self.assertEqual(
            sf.parse_feed_arg("rss:https://itpro.lk/rss/all/"),
            {"type": "rss", "url": "https://itpro.lk/rss/all/"},
        )

    def test_tsv_output(self):
        original = sf.ats.fetch_bytes
        sf.ats.fetch_bytes = lambda url, timeout=45, body=None: RSS
        self.addCleanup(setattr, sf.ats, "fetch_bytes", original)

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = sf.main(
                ["--feed", "rss:https://itpro.lk/rss/all/", "--max-age-days", "0", "--quiet"]
            )
        self.assertEqual(code, 0)
        lines = buffer.getvalue().strip().splitlines()
        self.assertEqual(
            lines[0].split("\t"),
            ["provider", "company", "title", "location", "updated", "url"],
        )
        self.assertEqual(len(lines), 3)

    def test_json_output(self):
        original = sf.ats.fetch_bytes
        sf.ats.fetch_bytes = lambda url, timeout=45, body=None: RSS
        self.addCleanup(setattr, sf.ats, "fetch_bytes", original)

        out = self.root / "f.json"
        code = sf.main(
            ["--feed", "rss:https://x/rss", "--max-age-days", "0", "--json",
             "--out", str(out), "--quiet"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out.read_text(encoding="utf-8"))), 2)

    def test_no_feeds_exits_one(self):
        self.assertEqual(sf.main(["--quiet"]), 1)

    def test_all_feeds_failing_exits_two(self):
        def dead(url, timeout=45, body=None):
            raise urllib.error.URLError("down")

        original = sf.ats.fetch_bytes
        sf.ats.fetch_bytes = dead
        self.addCleanup(setattr, sf.ats, "fetch_bytes", original)
        self.assertEqual(sf.main(["--feed", "rss:https://x/rss", "--quiet"]), 2)

    def test_dedupe_against_a_prior_ats_scan(self):
        original = sf.ats.fetch_bytes
        sf.ats.fetch_bytes = lambda url, timeout=45, body=None: RSS
        self.addCleanup(setattr, sf.ats, "fetch_bytes", original)

        prior = self.root / "ats.tsv"
        prior.write_text(
            "provider\tcompany\ttitle\tlocation\tupdated\turl\n"
            "ats\tVia Codos Private Limited\tFull-Stack Engineers\t\t\t"
            "https://itpro.lk/job/16072/full-stack-engineers/\n",
            encoding="utf-8",
        )
        out = self.root / "out.json"
        code = sf.main(
            ["--feed", "rss:https://itpro.lk/rss/all/", "--max-age-days", "0",
             "--dedupe-against", str(prior), "--json", "--out", str(out), "--quiet"]
        )
        self.assertEqual(code, 0)
        titles = [row["title"] for row in json.loads(out.read_text(encoding="utf-8"))]
        self.assertEqual(titles, ["Scrum Master at Xeynergy"])

    def test_fail_on_empty_exits_three(self):
        original = sf.ats.fetch_bytes
        sf.ats.fetch_bytes = (
            lambda url, timeout=45, body=None:
            b"<?xml version='1.0'?><rss><channel></channel></rss>"
        )
        self.addCleanup(setattr, sf.ats, "fetch_bytes", original)
        code = sf.main(["--feed", "rss:https://x/rss", "--quiet", "--fail-on-empty"])
        self.assertEqual(code, 3)

    def test_report_lists_each_feed(self):
        original = sf.ats.fetch_bytes
        sf.ats.fetch_bytes = lambda url, timeout=45, body=None: RSS
        self.addCleanup(setattr, sf.ats, "fetch_bytes", original)
        report = self.root / "report.json"
        code = sf.main(
            ["--feed", "rss:https://x/rss", "--max-age-days", "0",
             "--report", str(report), "--quiet"]
        )
        self.assertEqual(code, 0)
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(data[0]["fetched"], 2)
        self.assertEqual(data[0]["status"], "ok")

    def test_explicit_max_age_beats_config(self):
        original = sf.ats.fetch_bytes
        sf.ats.fetch_bytes = (
            lambda url, timeout=45, body=None:
            b"""<?xml version="1.0"?><rss><channel>
                <item><title>Old Job</title><link>https://x/1</link>
                <pubDate>Mon, 01 Jan 2020 00:00:00 +0000</pubDate></item></channel></rss>"""
        )
        self.addCleanup(setattr, sf.ats, "fetch_bytes", original)
        config = self.root / "config.yml"
        config.write_text(
            "search:\n  feed_max_age_days: 3650\n  feeds:\n"
            "    - type: rss\n      url: https://x/rss\n",
            encoding="utf-8",
        )
        out = self.root / "out.json"
        code = sf.main(
            ["--config", str(config), "--max-age-days", "0",
             "--json", "--out", str(out), "--quiet"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out.read_text(encoding="utf-8"))), 1)

    def test_feeds_read_from_config(self):
        config = self.root / "config.yml"
        config.write_text(
            "search:\n  feeds:\n    - type: rss\n      url: https://itpro.lk/rss/all/\n",
            encoding="utf-8",
        )
        sources, search = sf.load_sources_from_config(str(config))
        self.assertEqual(sources[0]["type"], "rss")
        self.assertEqual(search["feeds"][0]["url"], "https://itpro.lk/rss/all/")


if __name__ == "__main__":
    unittest.main(verbosity=2)
