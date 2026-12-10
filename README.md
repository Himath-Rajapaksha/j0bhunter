# j0bhunter

[![CI](https://github.com/Himath-Rajapaksha/j0bhunter/actions/workflows/ci.yml/badge.svg)](https://github.com/Himath-Rajapaksha/j0bhunter/actions/workflows/ci.yml)

A stateful job-application loop for AI coding agents. It reads your CV, finds entry-level postings, triages them, and drafts one complete application pack per role, in deadline order. It never sends anything.

Day one produces drafts. Day two is the point: the state files stop the same advert being re-read and the same role being re-drafted.

![One pass: scan boards and ATS feeds, triage and log every reject, draft the shortlist in deadline order, write state, then the next pass starts where this one stopped](assets/loop.svg)

## Why this exists

Applying for jobs daily fails for a boring reason. Each session starts from nothing, so you re-read the same boards, re-score the same postings, and re-draft the same roles. Nothing accumulates. Meanwhile the drafts themselves are usually unusable, because an agent working without your CV open fills the gaps with bracketed placeholders or invented requirements.

This skill fixes both. State lives on disk, so every pass starts where the last one stopped. And the output is a finished artifact: closing date, recipient, subject, body, and the exact attachment path, verified to exist and to be your CV.

## What a pass produces

```
<root>/
├── config.yml              your identity, CV variants, search rules
├── state/
│   ├── sent.tsv            every application drafted or sent
│   ├── discovered.tsv      every posting seen, including the rejects
│   └── followups.tsv       anything silent for 7+ days
└── 2026Dec6/               one folder per pass
    ├── 00-brief.md         counts, deadline table, blockers, first action
    ├── applications.md     one complete block per job, in deadline order
    └── discovered.tsv      this pass's slice
```

An `applications.md` block looks like [this](examples/2026Dec6/applications.md), and a brief looks like [this](examples/2026Dec6/00-brief.md).

## Install

The skill is a single folder. Copy it wherever your agent looks for skills.

```bash
git clone https://github.com/Himath-Rajapaksha/j0bhunter.git
cp -r j0bhunter ~/.config/opencode/skills/     # OpenCode
cp -r j0bhunter ~/.claude/skills/               # Claude Code
cp -r j0bhunter ~/.agents/skills/               # Codex, Copilot CLI, Gemini CLI
```

It follows the [agentskills.io](https://agentskills.io/specification) layout: `SKILL.md` with `name` and `description` frontmatter, plus supporting files.

## Quick start

**First run, no config yet.** Say something like *"set up my job hunt, my CV is at ~/cv.md"*. The agent reads the CV, writes `config.yml`, creates the state headers, and checks the CV PDFs.

**Every run after that.** Say *"run today's pass"*. Or ask *"what's due"* for a status read with no scanning.

The hunt root resolves as `$JOB_HUNT_ROOT`, then `~/.job-hunt-root`, then `./job-hunt`, then `~/job-hunt`. Name a root once and the skill pins it.

## Repo layout

```
SKILL.md                  the procedure the agent follows
config.example.yml        blank config, filled during setup
scripts/
  validate_config.py      schema and attachment checks, exit 1 means stop
  scan_ats.py             pulls live postings from public ATS board APIs
  scan_feeds.py           pulls RSS, JSON, sitemap, JobPosting and topjobs feeds
  check_drafts.py         lints drafted blocks against the quality gate
assets/
  loop.svg                the diagram at the top of this file, animated
examples/
  config.sample.yml       a filled config for a fictional candidate
  2026Dec6/               one complete pass, brief and application block
tests/
  test_validate_config.py
  test_skill.py
  test_scan_ats.py
  test_scan_feeds.py
  test_check_drafts.py
.github/workflows/ci.yml  tests on 3.9, 3.12, 3.13
```

## Configuration

Everything person-specific lives in `config.yml`, so the procedure stays generic. Start from [config.example.yml](config.example.yml) and see [a filled one](examples/config.sample.yml).

| Section | Holds |
|---|---|
| `identity` | Name, email, phone, location, links, current status |
| `cv.source` | The canonical CV. The only source of facts. Never attached |
| `cv.variants` | One entry per CV: PDF path, title line, `attach_for` keywords, `evidence` lines, `avoid` words |
| `search` | Locations and `exclude_locations`, cadence, seniority bands, excluded titles, experience ceiling, daily cap, minimum score, titles to match, `ats_boards` and `feeds` to poll |
| `sources` | Boards, employer pages, login-walled sites, aggregators, each with its read rule |
| `never_list` | Achievements you have chosen to leave off, honoured everywhere |
| `style` | Language, word ceiling, greeting, banned words |

`attach_for` is what routes a job to a CV. A title containing `soc` or `vapt` gets the security variant; `help desk` gets the support variant. No match means `default_variant`, with a line in the brief saying why.

## Validate before a pass

```bash
python3 scripts/validate_config.py path/to/config.yml
```

It checks the schema, then the three things a pass cannot recover from: the CV source exists, each variant PDF exists and is not older than the source, and each PDF's first page carries your own name and email.

That last check exists because freshness does not prove identity. A copied or renamed file passes existence and freshness and still puts a stranger's CV in an employer's inbox. The check has caught exactly that.

```
OK  schema valid, attachments verified, 2 variant(s). Safe to run a pass.
```

Exit code 1 means stop. Use `--schema-only` to check structure without touching the filesystem, which is what CI runs against the shipped examples.

## Search harder: read the ATS, not the board

Most of a job board is noise: advert bodies behind a login, roles that are years too senior, and stale posts an aggregator never closed. The ATS behind an employer's careers page has none of those problems. Those endpoints are public, unauthenticated, and return structured postings with titles, locations, dates and links.

```bash
python3 scripts/scan_ats.py --config ~/job-hunt/config.yml
python3 scripts/scan_ats.py --board greenhouse:canonical --titles "soc,it support" --json
```

```
greenhouse  canonical  Linux Software Engineer  Home Based - APAC  2026-11-22  https://job-boards.greenhouse.io/canonical/jobs/7432750
```

Supported: Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, BambooHR, Breezy, Personio, Rippling and Workday. Each parser was checked against a live board, so a payload that changes shape is reported and skipped rather than guessed at. Title matching respects word boundaries, so `soc` does not match `social`.

Exit `0` is a clean scan. Exit `2` means every board failed, which is a broken search rather than an empty market, and the difference is the reason the code exists.

`exclude_locations` is the filter that makes remote work usable. A posting that names a country you cannot work in is out even when it also names one you can, because "Remote, United States" is not remote work for someone who needs local payroll. Run a live pass and the difference is stark: Canonical's 319 postings produce three that accept Sri Lanka, while GitLab, Cloudflare, Elastic, Datadog, Okta, Twilio, Keeper Security and Deel produce none. Scanning those eight boards every morning returns nothing, which is the argument for the exclusion list rather than a shelf of hope.

Two more caveats worth knowing. Some boards are 14 MB, so the scan asks for gzip and unpacks it, which took a live 884-posting board from 17 seconds to 3.5. And on SmartRecruiters, `releasedDate` is the refresh date rather than the publication date, so freshness filtering there proves nothing and the title filter has to do the work.

## Search wider: read the feeds

Most local boards have no Greenhouse-style API, but they do publish something structured. `scan_feeds.py` reads six shapes, all public and unauthenticated, and emits the same TSV as the ATS scanner:

```bash
python3 scripts/scan_feeds.py --config ~/job-hunt/config.yml
python3 scripts/scan_feeds.py --feed rss:https://itpro.lk/rss/all/ --titles "soc analyst" --json
python3 scripts/scan_feeds.py --feed json:https://itpro.lk/api/v1/jobs?limit=100
```

| `type` | Reads | Use it for |
|---|---|---|
| `rss` / `atom` | RSS 2.0 and Atom | boards that syndicate new postings |
| `json` | a JSON array or wrapper, with optional `mapping` and `url_template` | small public APIs |
| `sitemap` | `urlset` and `sitemapindex` | enumerating advert URLs when there is no feed |
| `jsonld` | schema.org `JobPosting` blocks | pages that mark up each advert |
| `html` | posting-looking links | last resort |
| `topjobs` | topjobs.lk listing tables, one request per functional area | topjobs.lk, whose advert pages need a session |

`jsonld` is the widest path. Point `from_sitemap:` at a board's sitemap and each advert page is fetched in parallel and its `JobPosting` block read:

```yaml
feeds:
  - type: jsonld
    from_sitemap: https://itpro.lk/sitemap.xml
    path_filter: "/job/"
    limit: 100
    label: itpro.lk
```

A JSON endpoint that omits the advert URL still works: `mapping.url_template` builds it from a field (`"https://itpro.lk/job/{id}/"`), and a numeric location id is treated as unknown rather than printed as a place. Feed rows are deduplicated by canonical URL and by normalized company plus title, so the same role in an RSS feed, a JSON endpoint and a JobPosting page appears once.

`sitemap` rows are page leads whose title comes from the URL slug, not verified postings. Every source keeps the same hard rule as the rest of the skill: read, never submit.

`topjobs.lk` needs its own type. Its advert pages are session-gated for scripts, but the public listing table per functional area carries everything Step 3 needs before the click: title, employer, opening date, closing date, town, and the advert link. Set `type: topjobs` with the areas to read (IT and security are `ITT` and `SEC`; software, hardware and networking are `SDQ` and `HNS`), and the scanner fetches one listing per area instead of every advert. A live run of those four areas returned 245 postings, of which 138 survived the title and freshness filters.

### Know what a source actually yielded

Both scanners print one line per source: `label: fetched postings, matched, new`. `new` is what survived dedupe. A live itpro.lk run makes the difference visible — 100 JSON postings, 25 RSS items and 100 JobPosting pages collapsed to one set, with the RSS and JobPosting passes adding 0 new rows each:

```
itpro.lk: 100 postings, 29 matched, 29 new
itpro.lk-rss: 25 postings, 9 matched, 0 new
itpro.lk-jsonld: 100 postings, 25 matched, 0 new
```

A source that fetches nothing prints `WARNING: source returned nothing`, because a changed selector and a quiet market look identical otherwise. Pass `--report report.json` to write the yield table, and `--fail-on-empty` to exit `3` when a source goes silent.

To collapse duplicates across the two scanners, chain them:

```bash
python3 scripts/scan_ats.py  --config ~/job-hunt/config.yml --json --out ats.json
python3 scripts/scan_feeds.py --config ~/job-hunt/config.yml --dedupe-against ats.json --json --out feeds.json
```

Both use the same key: a canonical URL (lowercased host, no tracking parameters, no trailing slash, sorted query) and a normalized company and title (`Private Limited` and a trailing `at <company>` removed).

## Write better: lint the drafts, do not admire them

```bash
python3 scripts/check_drafts.py --config ~/job-hunt/config.yml 2026Dec8/applications.md
```

It fails a block when the body runs past the word ceiling, carries an em dash, an exclamation mark or a bracketed placeholder, uses a banned word, names an attachment that is not on disk, disagrees with itself over the attachment name, opens with a stock phrase, repeats another draft's opening, or reproduces a second paragraph almost word for word. It warns when the signature is thin or the requirements line is missing.

```
### 2. Intern - Digital Forensics - Sri Lanka CERT
  FAIL  subject is 86 characters, over the 78 limit
5 block(s) in 1 file(s): 1 failure(s), 0 warning(s), 1 block(s) not ready
```

It does not judge whether the writing is good. It removes the errors that are objectively wrong, so the reading is spent on judgement. When the employer dictates the subject line, add `**Subject fixed:** yes` and a long subject stands, because their instruction outranks a length rule. When the application goes through a web form instead of an address, write `**Send via:** form` in place of the recipient and subject, since a form has neither.

## Development

```bash
make test      # 91 tests, no network, no real PDFs
make lint      # byte-compile every script
make validate CONFIG=~/job-hunt/config.yml
make scan CONFIG=~/job-hunt/config.yml
make drafts FILE=2026Dec8/applications.md
```

Tests use only the standard library plus `pyyaml`, and run on Python 3.9 through 3.13. CI runs the same suite on every push, plus two checks a unit test cannot make: the shipped example must lint clean, and an ATS token that 404s must exit non-zero.

## The safety model

Twelve rules, and the pass is not finished until each one holds.

1. Never send, submit, or click Apply. Draft only.
2. Every fact traces to the CV or the `identity` block. No invented metrics, employers, skills, dates, or authorship.
3. Never invent job requirements. An unreadable body produces a header-only block flagged `REQUIREMENTS UNKNOWN`, which is a complete and valid output.
4. An aggregator listing is not a job until the employer's own page or ATS carries it.
5. Never infer the employer. A posting that hides the company is a red flag.
6. Verify the attachment: exists, not older than the CV source, and carrying your name and email on page 1.
7. Corroborate the employer: careers page, ATS entry, registry listing, or a reply domain that belongs to them.
8. Deduplicate against `sent.tsv` and `discovered.tsv`.
9. Deadline order, always.
10. No bracketed placeholders in a finished draft.
11. Honour `style` and `never_list`.
12. A draft is not finished until `check_drafts.py` exits 0 on it. Fix the block, not the linter.

Zero drafts is a valid pass. A day with two strong applications beats a day with twenty generic ones.

## Source types

| Type | Rule |
|---|---|
| `board` | Discover from the listing, read requirements on the employer's page |
| `employer` | Read the page directly, and read the PDF or OCR the image it serves |
| `login_walled` | One attempt per posting per run, then record the block and ask for pasted text |
| `aggregator` | Unconfirmed by default, the employer's URL is canonical |

## Design notes

The rules in this skill were not written from imagination. Each one comes from watching an agent fail without them.

- An agent given two listings with no skill produced `[MODULE AREAS FROM YOUR CV]` and `[ONE OR TWO SENTENCES...]` instead of reading the CV, wrote a single throwaway file, and named an attachment that did not exist.
- With the skill, an agent opened the attachment and found a PDF belonging to a different person inside a config that claimed otherwise. Existence and freshness had both passed. That produced rule 6.
- Another run refused a named employer that had no careers page and a reply domain that did not match. That produced rule 7.
- Setup, given only a bare CV, added a cadence the schema lacked, pinned a root, and rendered the missing PDFs. Those became schema fields and setup steps.

## Requirements

Python 3.9 or later, `pyyaml`, and Poppler's `pdftotext` for the identity check. The scanner uses only `urllib` from the standard library, so there is nothing new to install. Everything else is prose the agent follows.

## License

MIT. See [LICENSE](LICENSE). Release history is in [CHANGELOG.md](CHANGELOG.md).
