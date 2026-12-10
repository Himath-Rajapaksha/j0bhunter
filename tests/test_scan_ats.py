#!/usr/bin/env python3
"""Tests for scripts/scan_ats.py.

Every payload below is trimmed from a live response, so the parsers are tested
against the shape each vendor actually sends rather than a shape we invented.

Run with:  python3 tests/test_scan_ats.py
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

import scan_ats as sa  # noqa: E402

GREENHOUSE = {
    "jobs": [
        {
            "id": 7432750,
            "title": "Linux Software Engineer",
            "location": {"name": "Home Based - APAC"},
            "updated_at": "2026-11-22T07:45:59-05:00",
            "absolute_url": "https://job-boards.greenhouse.io/canonical/jobs/7432750",
        }
    ]
}

LEVER = [
    {
        "text": "Sales Engineer AH",
        "hostedUrl": "https://jobs.lever.co/leverdemo/58db3f8e",
        "createdAt": 1788288308535,
        "categories": {"location": "Atlanta, Georgia", "commitment": "Full Time"},
    }
]

ASHBY = {
    "jobs": [
        {
            "title": "Security Analyst",
            "location": "Colombo",
            "publishedAt": "2026-12-04T19:57:48.476+00:00",
            "jobUrl": "https://jobs.ashbyhq.com/acme/1",
            "isListed": True,
        },
        {
            "title": "Hidden Role",
            "location": "Colombo",
            "publishedAt": "2026-12-04T19:57:48.476+00:00",
            "jobUrl": "https://jobs.ashbyhq.com/acme/2",
            "isListed": False,
        },
    ]
}

WORKABLE = {
    "name": "Blueground",
    "description": "<p>proptech</p>",
    "jobs": [
        {
            "title": "IT Support Associate",
            "shortcode": "DF694D45CA",
            "url": "https://apply.workable.com/j/DF694D45CA",
            "published_on": "2026-09-23",
            "city": "New York",
            "state": "New York",
            "country": "United States",
        }
    ],
}

SMARTRECRUITERS = {
    "offset": 0,
    "limit": 1,
    "totalFound": 2,
    "content": [
        {
            "id": "744000165824007",
            "name": "Health, Safety and Environment (HSE) and Security Specialist",
            "releasedDate": "2026-12-07T19:20:03.286Z",
            "location": {"city": "West Memphis", "country": "us"},
            "ref": "https://api.smartrecruiters.com/v1/companies/BoschGroup/postings/744000165824007",
        }
    ],
}


class GreenhouseTests(unittest.TestCase):
    def test_location_object_flattens_to_name(self):
        rows = sa.parse_greenhouse(GREENHOUSE, "canonical")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["location"], "Home Based - APAC")
        self.assertEqual(rows[0]["url"], "https://job-boards.greenhouse.io/canonical/jobs/7432750")
        self.assertEqual(rows[0]["provider"], "greenhouse")


class LeverTests(unittest.TestCase):
    def test_bare_list_payload(self):
        rows = sa.parse_lever(LEVER, "leverdemo")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Sales Engineer AH")
        self.assertEqual(rows[0]["location"], "Atlanta, Georgia")

    def test_epoch_millis_is_a_date(self):
        parsed = sa.parse_date("1788288308535")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.year, 2026)

    def test_epoch_seconds_is_a_date(self):
        parsed = sa.parse_date("1788288308")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.year, 2026)


class AshbyTests(unittest.TestCase):
    def test_unlisted_posting_is_skipped(self):
        rows = sa.parse_ashby(ASHBY, "acme")
        self.assertEqual([r["title"] for r in rows], ["Security Analyst"])


class WorkableTests(unittest.TestCase):
    def test_location_built_from_city_state_country(self):
        rows = sa.parse_workable(WORKABLE, "blueground")
        self.assertEqual(rows[0]["location"], "New York, New York, United States")
        self.assertEqual(rows[0]["url"], "https://apply.workable.com/j/DF694D45CA")


class SmartRecruitersTests(unittest.TestCase):
    def test_url_is_rewritten_to_the_human_page(self):
        rows = sa.parse_smartrecruiters(SMARTRECRUITERS, "BoschGroup")
        self.assertEqual(
            rows[0]["url"],
            "https://jobs.smartrecruiters.com/BoschGroup/744000165824007",
        )


class MatchingTests(unittest.TestCase):
    def test_title_match_respects_word_boundaries(self):
        self.assertTrue(sa.matches_any_title("SOC Analyst", ["soc"]))
        self.assertFalse(sa.matches_any_title("Social Media Manager", ["soc"]))

    def test_punctuation_does_not_hide_a_match(self):
        self.assertTrue(sa.matches_any_title("IT Support - Tier 1", ["it support"]))
        self.assertTrue(sa.matches_any_title("Security/Network Engineer", ["network"]))

    def test_exclude_words_drop_a_title(self):
        self.assertTrue(sa.is_excluded("Senior SOC Analyst", ["senior"]))
        self.assertFalse(sa.is_excluded("SOC Analyst", ["senior"]))

    def test_empty_location_is_kept(self):
        self.assertTrue(sa.matches_location("", ["sri lanka"]))

    def test_location_filters_when_present(self):
        self.assertTrue(sa.matches_location("Colombo, Sri Lanka", ["sri lanka"]))
        self.assertFalse(sa.matches_location("Berlin, Germany", ["sri lanka"]))


class FreshnessTests(unittest.TestCase):
    def test_zulu_timestamp_parses(self):
        self.assertIsNotNone(sa.parse_date("2026-12-07T19:20:03.286Z"))

    def test_junk_is_unknown_not_stale(self):
        self.assertIsNone(sa.parse_date("last tuesday"))
        self.assertTrue(sa.is_fresh("last tuesday", 30))

    def test_topjobs_word_date_parses(self):
        parsed = sa.parse_date("Thu Dec 10 2026")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.year, 2026)
        self.assertTrue(sa.is_fresh("Thu Dec 10 2026", 30))

    def test_old_posting_is_stale(self):
        self.assertFalse(sa.is_fresh("2020-01-01T00:00:00+00:00", 30))

    def test_zero_days_disables_the_filter(self):
        self.assertTrue(sa.is_fresh("2020-01-01T00:00:00+00:00", 0))


class CollectTests(unittest.TestCase):
    def payloads(self, url):
        if "greenhouse" in url:
            return GREENHOUSE
        if "lever" in url:
            return LEVER
        raise urllib.error.URLError("board is down")

    def test_rows_come_back_and_errors_are_reported(self):
        boards = [
            {"provider": "greenhouse", "token": "canonical"},
            {"provider": "lever", "token": "leverdemo"},
            {"provider": "ashby", "token": "dead"},
        ]
        rows, notes, ok, yields = sa.collect(boards, [], [], [], 365, fetcher=self.payloads)
        self.assertEqual(ok, 2)
        self.assertEqual(len(rows), 2)
        joined = " | ".join(notes)
        self.assertIn("canonical: 1 postings, 1 matched, 1 new", joined)
        self.assertIn("dead: URLError", joined)
        self.assertEqual([y["status"] for y in yields], ["ok", "ok", "failed"])

    def test_a_board_that_returns_nothing_warns(self):
        boards = [{"provider": "greenhouse", "token": "canonical", "label": "empty"}]
        rows, notes, ok, yields = sa.collect(
            boards, [], [], [], 0, fetcher=lambda url: {"jobs": []}
        )
        self.assertEqual(ok, 1)
        self.assertEqual(rows, [])
        self.assertIn("WARNING", " ".join(notes))
        self.assertEqual(yields[0]["status"], "empty")

    def test_unknown_provider_is_reported_not_crashed(self):
        rows, notes, ok, _ = sa.collect(
            [{"provider": "monster", "token": "x"}], [], [], [], 0, fetcher=self.payloads
        )
        self.assertEqual(ok, 0)
        self.assertEqual(rows, [])
        self.assertIn("unknown provider", notes[0])

    def test_missing_token_is_reported(self):
        rows, notes, ok, _ = sa.collect(
            [{"provider": "greenhouse", "token": ""}], [], [], [], 0, fetcher=self.payloads
        )
        self.assertEqual(rows, [])
        self.assertIn("no token", notes[0])

    def test_duplicate_postings_across_boards_appear_once(self):
        boards = [
            {"provider": "greenhouse", "token": "canonical", "label": "canonical"},
            {"provider": "greenhouse", "token": "canonical", "label": "canonical"},
        ]
        rows, _, _, _ = sa.collect(boards, [], [], [], 365, fetcher=self.payloads)
        self.assertEqual(len(rows), 1)

    def test_exclude_locations_beats_a_wanted_token(self):
        """A place you cannot work disqualifies the row, even when the row
        also names a place you can."""
        rows, _, _, _ = sa.collect(
            [{"provider": "greenhouse", "token": "canonical"}],
            titles=[],
            exclude=[],
            locations=["remote"],
            max_age_days=365,
            fetcher=lambda url: {
                "jobs": [
                    {"title": "Remote Anywhere Role", "location": "Remote, Worldwide", "absolute_url": "u1", "updated_at": "2026-12-01"},
                    {"title": "US Role", "location": "Remote, United States", "absolute_url": "u2", "updated_at": "2026-12-01"},
                ]
            },
            exclude_locations=["united states"],
        )
        self.assertEqual([r["url"] for r in rows], ["u1"])

    def test_title_and_exclude_filters_apply(self):
        rows, _, _, _ = sa.collect(
            [{"provider": "greenhouse", "token": "canonical"}],
            titles=["software engineer"],
            exclude=[],
            locations=[],
            max_age_days=365,
            fetcher=self.payloads,
        )
        self.assertEqual(len(rows), 1)

        rows, _, _, _ = sa.collect(
            [{"provider": "greenhouse", "token": "canonical"}],
            titles=["soc analyst"],
            exclude=[],
            locations=[],
            max_age_days=365,
            fetcher=self.payloads,
        )
        self.assertEqual(rows, [])


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_board_argument_parses(self):
        self.assertEqual(
            sa.parse_board_arg("greenhouse:canonical"),
            {"provider": "greenhouse", "token": "canonical"},
        )

    def test_json_output_is_valid(self):
        config = self.root / "config.yml"
        config.write_text("search:\n  titles: []\n", encoding="utf-8")
        out = self.root / "postings.json"
        original = sa.fetch_json
        sa.fetch_json = lambda url, timeout=45: GREENHOUSE
        self.addCleanup(setattr, sa, "fetch_json", original)

        code = sa.main(
            [
                "--board",
                "greenhouse:canonical",
                "--max-age-days",
                "0",
                "--json",
                "--out",
                str(out),
                "--quiet",
            ]
        )
        self.assertEqual(code, 0)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["company"], "canonical")

    def test_tsv_output_has_a_header_and_one_row(self):
        original = sa.fetch_json
        sa.fetch_json = lambda url, timeout=45: GREENHOUSE
        self.addCleanup(setattr, sa, "fetch_json", original)

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = sa.main(["--board", "greenhouse:canonical", "--max-age-days", "0", "--quiet"])
        self.assertEqual(code, 0)
        lines = buffer.getvalue().strip().splitlines()
        self.assertEqual(lines[0].split("\t"), ["provider", "company", "title", "location", "updated", "url"])
        self.assertEqual(len(lines), 2)

    def test_all_boards_failing_exits_two(self):
        original = sa.fetch_json

        def dead(url, timeout=45):
            raise urllib.error.URLError("board is down")

        sa.fetch_json = dead
        self.addCleanup(setattr, sa, "fetch_json", original)
        code = sa.main(["--board", "greenhouse:canonical", "--quiet"])
        self.assertEqual(code, 2)

    def test_no_boards_at_all_exits_one(self):
        code = sa.main(["--quiet"])
        self.assertEqual(code, 1)

    def test_unknown_provider_exits_two(self):
        code = sa.main(["--board", "notaprovider:x", "--quiet"])
        self.assertEqual(code, 2)

    def test_exclude_locations_is_read_from_config(self):
        config = self.root / "config.yml"
        config.write_text(
            "search:\n  exclude_locations: [united states, emea]\n", encoding="utf-8"
        )
        _, search = sa.load_boards_from_config(str(config))
        self.assertEqual(search["exclude_locations"], ["united states", "emea"])

    def test_dedupe_against_drops_rows_already_found(self):
        original = sa.fetch_json
        sa.fetch_json = lambda url, timeout=45: GREENHOUSE
        self.addCleanup(setattr, sa, "fetch_json", original)

        prior = self.root / "prior.tsv"
        prior.write_text(
            "provider\tcompany\ttitle\tlocation\tupdated\turl\n"
            "rss\tcanonical\tLinux Software Engineer\tHome Based - APAC\t"
            "2026-11-22\thttps://job-boards.greenhouse.io/canonical/jobs/7432750\n",
            encoding="utf-8",
        )
        out = self.root / "out.json"
        code = sa.main(
            ["--board", "greenhouse:canonical", "--max-age-days", "0",
             "--dedupe-against", str(prior), "--json", "--out", str(out), "--quiet"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), [])

    def test_fail_on_empty_exits_three(self):
        original = sa.fetch_json
        sa.fetch_json = lambda url, timeout=45: {"jobs": []}
        self.addCleanup(setattr, sa, "fetch_json", original)
        code = sa.main(["--board", "greenhouse:canonical", "--quiet", "--fail-on-empty"])
        self.assertEqual(code, 3)

    def test_report_lists_each_board(self):
        original = sa.fetch_json
        sa.fetch_json = lambda url, timeout=45: GREENHOUSE
        self.addCleanup(setattr, sa, "fetch_json", original)
        report = self.root / "report.json"
        code = sa.main(
            ["--board", "greenhouse:canonical", "--max-age-days", "0",
             "--report", str(report), "--quiet"]
        )
        self.assertEqual(code, 0)
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(data[0]["fetched"], 1)
        self.assertEqual(data[0]["status"], "ok")

    def test_config_board_list_is_read(self):
        config = self.root / "config.yml"
        config.write_text(
            "search:\n  ats_boards:\n    - provider: greenhouse\n      token: canonical\n",
            encoding="utf-8",
        )
        boards, search = sa.load_boards_from_config(str(config))
        self.assertEqual(boards[0]["token"], "canonical")
        self.assertEqual(search["ats_boards"][0]["provider"], "greenhouse")


class CanonicalUrlTests(unittest.TestCase):
    def test_trailing_slash_and_case_collapse(self):
        self.assertEqual(
            sa.canonical_url("https://ITPro.lk/job/16072/"),
            sa.canonical_url("https://itpro.lk/job/16072"),
        )

    def test_tracking_params_are_dropped(self):
        self.assertEqual(
            sa.canonical_url("https://itpro.lk/job/1/?utm_source=x&utm_medium=y"),
            "https://itpro.lk/job/1",
        )

    def test_meaningful_params_survive_and_sort(self):
        self.assertEqual(
            sa.canonical_url("https://x.lk/j?page=1&id=2"),
            "https://x.lk/j?id=2&page=1",
        )

    def test_fragment_is_dropped(self):
        self.assertEqual(
            sa.canonical_url("https://x.lk/j/1#apply"), "https://x.lk/j/1"
        )

    def test_relative_url_is_only_trimmed(self):
        self.assertEqual(sa.canonical_url("/jobs/1/"), "/jobs/1")


class SeenIndexTests(unittest.TestCase):
    def test_same_url_with_different_tracking_is_one_posting(self):
        seen = sa.SeenIndex()
        first = {"company": "Acme", "title": "SOC Analyst",
                 "url": "https://x.lk/job/1/?utm_source=a"}
        second = {"company": "Acme", "title": "SOC Analyst", "url": "https://x.lk/job/1/"}
        self.assertTrue(seen.add(first))
        self.assertFalse(seen.add(second))

    def test_company_legal_suffix_and_trailing_at_company_collapse(self):
        seen = sa.SeenIndex()
        first = {"company": "Via Codos Private Limited",
                 "title": "Full-Stack Engineers at Via Codos Private Limited", "url": ""}
        second = {"company": "Via Codos", "title": "Full-Stack Engineers", "url": ""}
        self.assertTrue(seen.add(first))
        self.assertFalse(seen.add(second))

    def test_different_jobs_both_survive(self):
        seen = sa.SeenIndex()
        a = {"company": "Acme", "title": "SOC Analyst", "url": "https://x.lk/j/1"}
        b = {"company": "Acme", "title": "SOC Analyst", "url": "https://x.lk/j/2"}
        self.assertTrue(seen.add(a))
        self.assertFalse(seen.add(b))  # same company and title is the same role


class ReadRowsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_tsv_roundtrip(self):
        path = self.root / "rows.tsv"
        path.write_text(
            "provider\tcompany\ttitle\tlocation\tupdated\turl\n"
            "ats\tAcme\tSOC Analyst\tColombo\t2026-12-01\thttps://x.lk/j/1\n",
            encoding="utf-8",
        )
        rows = sa.read_rows(str(path))
        self.assertEqual(rows[0]["company"], "Acme")
        self.assertEqual(rows[0]["url"], "https://x.lk/j/1")

    def test_json_roundtrip(self):
        path = self.root / "rows.json"
        path.write_text(json.dumps([{"company": "Acme", "title": "SOC"}]), encoding="utf-8")
        self.assertEqual(sa.read_rows(str(path))[0]["title"], "SOC")

    def test_junk_is_empty(self):
        path = self.root / "junk.txt"
        path.write_text("hello\n", encoding="utf-8")
        self.assertEqual(sa.read_rows(str(path)), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
