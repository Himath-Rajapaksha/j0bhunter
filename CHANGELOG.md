# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.2] - 2026-12-11

### Added

- `topjobs` feed type. The topjobs.lk advert pages are session-gated for
  scripts, but its public listing table per functional area carries the title,
  employer, opening and closing dates, town and advert link. One listing request
  per area replaces hundreds of advert fetches; a live ITT/SEC/SDQ/HNS run read
  245 postings and kept 138 after filtering.
- `parse_date` now understands topjobs' word dates (`Thu Dec 10 2026`), so the
  freshness filter works on those rows instead of treating every date as
  unknown.

## [0.5.1] - 2026-12-10

### Added

- Per-source yield. Both scanners report `fetched, matched, new` for every
  board and feed, and record `status: empty` when a source returns nothing.
  A silent zero now prints `WARNING: source returned nothing` instead of
  looking like a quiet market. `--report PATH` writes the yield table as JSON.
- `--fail-on-empty`: exit `3` when a source returned zero postings, for a pass
  that must not treat a broken source as an empty market.
- `--dedupe-against PATH` on both scanners: seed the seen index from an earlier
  scan's TSV or JSON so the same role found by both is drafted once.

### Fixed

- Dedupe now keys on a canonical URL (host lowercased, tracking parameters,
  fragment and trailing slash removed, query sorted) as well as normalized
  company plus title. The same advert arriving from RSS, JSON and a JobPosting
  page previously counted three times; a live itpro.lk run now collapses 225
  rows from those three sources to one set, with 0 new from the second and
  third.
- `scan_feeds.py --max-age-days` now overrides `search.feed_max_age_days`
  instead of being overridden by it.

## [0.5.0] - 2026-12-10

### Added

- `scripts/scan_feeds.py`, a second scanner for the sources an ATS cannot see.
  It reads `rss` and `atom` feeds, `json` endpoints (with an optional `mapping`
  and `url_template`), `sitemap` and `sitemapindex` files, schema.org
  `JobPosting` blocks (`jsonld`), and plain `html` link lists. Output is the
  same TSV/JSON shape `scan_ats.py` emits, so one pass can concatenate the two.
  `jsonld` also accepts `from_sitemap:`, which fetches every advert URL in a
  sitemap in parallel and reads its `JobPosting` block — the widest extraction
  path for boards with no feed.
- Six more ATS providers in `scan_ats.py`: Recruitee, BambooHR, Breezy,
  Personio, Rippling and Workday (which is a JSON `POST` and takes a
  `host/site` token). Each parser was checked against a live board.
- `search.feeds` and `search.feed_max_age_days` in the config, validated by
  `validate_config.py` (unknown feed type, and a feed with neither `url` nor
  `from_sitemap`, are errors).
- `tests/test_scan_feeds.py`: 27 tests covering every source type, dedupe,
  filters, path filtering, URL templates and the CLI exit codes.
- The sample config now ships real Sri Lankan feeds: `itpro.lk` JSON and RSS,
  `itjobs.lk`, `jobpal.lk`, `maruads.lk`, `rajayejobs.com`, and a `jsonld`
  source driven from itpro.lk's sitemap.

### Fixed

- Feed rows deduplicate by normalized company and title with a trailing
  "at <company>" removed, so the same role in RSS and JSON appears once.
  Numeric location ids are treated as unknown instead of printed as a place.
  Blogger feeds that put an email in `dc:creator` use the feed label instead.

## [0.4.0] - 2026-12-10

### Fixed

- A missing `~/.job-hunt-root` resolves to an empty `~/job-hunt` and looks
  exactly like a first run, so a session could start scanning from nothing
  while a populated hunt sat elsewhere. The root section now says to stop when
  the resolved root has no `state/sent.tsv` and a populated one exists, and to
  write the pin for the account the agent runs as.
- The `SKILL.md` title still said "Job Hunt Loop" after the rename.

### Added

- `assets/loop.svg`: an animated diagram of one pass, at the top of the README.
  It animates through the four stages and sends a dot back along the return leg,
  because the loop is the product and a static flow chart undersells it. It also
  reads correctly frozen, since SMIL does not run everywhere.
- Two tests: every local image the README points at exists, and the SVG still
  carries a `<title>`, a `<desc>` and an `role="img"`, so a decoration cannot
  quietly become inaccessible.

## [0.3.0] - 2026-12-08

### Changed

- Renamed to `j0bhunter`. The skill folder, the frontmatter `name`, the
  repository and every install path now agree, which the spec requires and a
  renamed-skill bug punishes: a `name` that disagrees with its directory fails
  to load in some harnesses and loads under the wrong name in others.
- Installing is now `cp -r j0bhunter ~/.config/opencode/skills/` and the same
  for the other two targets, since the folder already carries its name.

### Added

- Two tests that would have caught the rename by hand: the frontmatter name
  must equal the repository folder name, and the README must install under
  that name.

## [0.2.0] - 2026-12-08

Searching and drafting both moved from prose the agent follows to checks that
can fail. A live pass had already drifted in exactly the ways the new tools
catch: two policy subjects were registered as losers, and five drafts opened
almost identically.

### Added

- `scripts/scan_ats.py`: pulls live postings from the public board APIs of
  Greenhouse, Lever, Ashby, Workable and SmartRecruiters. Title matching
  respects word boundaries, an unknown location is kept rather than dropped,
  and duplicates across boards collapse. Exit `2` when every board fails, so a
  broken search cannot be mistaken for an empty market. Asks for gzip: a live
  884-posting board went from 17s to 3.5s.
- `scripts/check_drafts.py`: the mechanical half of the quality gate. Word
  ceiling, em dashes, exclamation marks, placeholders, banned words, stock
  openings, twin opening paragraphs, attachment existence and agreement,
  signature contents, subject length. `--require-greeting` and
  `--no-file-check` for the cases that need them.
- `search.ats_boards`, `search.titles`, `search.ats_max_age_days`,
  `search.exclude_locations` and `style.greeting` in the config schema,
  validated rather than merely documented.
- `search.exclude_locations`: a posting that names a country the candidate
  cannot work in is out even when it also names one they can. A live pass made
  the case better than prose can: Canonical's 319 postings produce three that
  accept Sri Lanka, and eight comparable boards produce none.
- `**Send via:** form` in a block, so a web-form application is not failed for
  the recipient and subject it cannot have.
- Rule 12: a draft is not finished until the linter exits 0 on it.
- 58 new tests (87 total), all offline. CI now also asserts that the shipped
  example lints clean and that a 404ing ATS token exits non-zero.

### Changed

- `SKILL.md` gains a tools table and points Step 1 at the ATS scan before the
  by-hand boards, because the scan returns the employer link that Step 3 needs.
- The shipped example now carries a `Requirements` line, so the example and the
  linter agree.
- The validator knows the five ATS provider names; a test keeps that list and
  the scanner's in step.

### Fixed

- Lever sends epoch milliseconds, which the scanner read as an unparseable
  string and therefore as "fresh". It is now parsed as a date.
- SmartRecruiters returned its own API address as the posting URL; it now
  rewrites to the human page.
- Workable puts city, state and country at the top level rather than in a
  location object, so its postings came back with no location at all.
- `strip_greeting` left a blank line behind, which made every greeting-shaped
  body look like a duplicate of the one before it.

## [0.1.0] - 2026-12-06

First release. The rules were written by watching an agent fail without them,
not from imagination.

### Added

- `SKILL.md`: the loop, 11 hard rules, 4 modes (`pass`, `setup`, `status`,
  `followup`), source-type read rules, output contract, state schema, mail
  recipe and quality gate.
- `config.example.yml`: the person-specific half, six sections, blank by
  design so setup has something to fill.
- `scripts/validate_config.py`: schema check plus attachment verification
  (exists, not older than the CV source, candidate's own name and email on
  page 1). `--schema-only` skips the filesystem.
- `examples/config.sample.yml` and `examples/2026Dec6/`: a filled config and a
  complete pass, both for a fictional candidate.
- 29 tests covering schema, attachment verification, CLI exit codes and skill
  frontmatter structure. CI on Python 3.9, 3.12 and 3.13.

### Rules earned from observed failures

- Attachment identity check: a run found a PDF belonging to a different person
  inside a config that claimed otherwise. Existence and freshness had both
  passed.
- Employer corroboration: a run refused a named employer with no careers page
  and a reply domain that did not match the company.
- `blocked` status: listings that cannot be acted on had nowhere to go and were
  being forced into `todo`, which means "not reached yet".
- `search.cadence`: setup added a three-times-weekly cadence the schema had no
  field for.
- Pinned hunt root: setup named a root the resolution order could not find from
  another directory.

[0.4.0]: https://github.com/Himath-Rajapaksha/j0bhunter/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Himath-Rajapaksha/j0bhunter/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Himath-Rajapaksha/j0bhunter/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Himath-Rajapaksha/j0bhunter/releases/tag/v0.1.0
