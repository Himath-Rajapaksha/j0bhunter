---
name: j0bhunter
description: Use when the user wants job applications drafted on a recurring basis, a daily or weekly job hunt or job search pass run from their CV, an application tracker seeded and maintained, follow-ups on applications already sent, or a hunt resumed from where a previous pass stopped. Also use when the user says they are applying daily, asks to find jobs, asks what to send today, or asks which CV to attach to a role.
---

# j0bhunter

A stateful loop: read the candidate config, scan sources, triage to a shortlist, draft application packs in deadline order, write a dated folder, update state.

**Core principle: day two is the product.** A one-off draft is disposable. The state files are what stop the same advert being re-read and the same role being re-drafted tomorrow. Build the state before you build the mails.

**The output is an application pack, not a paragraph.** Every drafted job ships as a complete block: where it closes, who receives it, the subject, the body, and the exact attachment path that exists on disk. A draft with a bracketed slot is not a draft, it is a to-do.

## First run: resolve root, then config

Hunt root, first match wins: `$JOB_HUNT_ROOT`, then the path in `~/.job-hunt-root` if that file exists and is not empty, then `./job-hunt` if it exists, then `~/job-hunt`.
Config lives at `<root>/config.yml`. State lives at `<root>/state/`.

When the user names a root explicitly, write that absolute path into `~/.job-hunt-root` so the next session finds it from any directory. Do not rely on the working directory for this, and do not symlink into `$HOME` as a substitute.

A wrong root is worse than no root, because it looks like a first run. If the resolved root has no `state/sent.tsv` but a pinned or obvious root does, stop and use the populated one. Starting fresh over live state re-scans every board, re-drafts roles that were already sent, and silently loses the reason tomorrow's pass is cheap. The pin lives in the user's home, so write it for the account the agent actually runs as, not only for the one you happen to be.

If `config.yml` is missing, run **setup** before anything else:

1. Find the CV. Check `cv.md` in the working directory, then `~/career-ops-data/cv.md`, then `~/cv.md`. If none exists, ask for one path. Do not proceed without a CV.
2. Read the whole CV. Extract: name, email, phone, location, links, current status, role families the CV actually supports, and 5 to 10 concrete evidence lines (each one a thing the candidate built or did, with the number that proves it).
3. Copy this skill's `config.example.yml` to `<root>/config.yml` and fill it from the CV. Derive `attach_for` keywords from the role families. Put one evidence line per entry in `evidence`.
4. Show the filled config in one block and ask one question: is anything in here wrong. Fix what they name, write the file.
5. Create `state/sent.tsv`, `state/discovered.tsv`, `state/followups.tsv` with header rows only.
6. Make sure each variant's `pdf` path exists. If one does not, either build it from the CV source or set that variant's `pdf` to empty and note in the brief that its applications go out without an attachment. Never point at a file you have not opened.
7. Record the cadence the user asked for in `search.cadence`. "A few times a week" is a cadence, not a daily pass, and the difference belongs in the file rather than in someone's memory.

Never draft an application before `config.yml` exists. A draft written without the CV open is a draft full of brackets.

## Modes

| Mode | Trigger | Writes |
|---|---|---|
| `pass` (default) | "run today's pass", "find jobs", "apply daily" | dated folder, state |
| `setup` | no config, or "set this up" | config, state headers |
| `status` | "where am I", "what's due" | nothing, report only |
| `followup` | applications silent 7+ days | dated folder, `followups.tsv` |

## Shipped tools

Four scripts sit beside this file. They exist because the checks below are the ones an agent ticks optimistically, and a script cannot be optimistic.

| Command | Answers | Exit codes |
|---|---|---|
| `python3 scripts/validate_config.py <root>/config.yml` | Is the config complete, and does every attachment exist, post-date the CV source, and carry the candidate's own name and email? | `0` run the pass, `1` stop |
| `python3 scripts/scan_ats.py --config <root>/config.yml` | What is on the public ATS boards right now, filtered by title, place and age? | `0` clean, `2` every board failed (a broken search, not an empty market), `3` a board returned nothing and `--fail-on-empty` was set |
| `python3 scripts/scan_feeds.py --config <root>/config.yml` | What is on the RSS, JSON, sitemap, JobPosting and topjobs feeds right now? Same filters, same TSV shape. | `0` clean, `2` every feed failed, `3` a feed returned nothing and `--fail-on-empty` was set |
| `python3 scripts/check_drafts.py --config <root>/config.yml <folder>/applications.md` | Does every block pass the mechanical half of the quality gate? | `0` sendable, `1` at least one block is not |

Add `--require-greeting` to `check_drafts.py` when `style.greeting` is `required`. Neither scanner nor linter judges whether the writing is good; they remove the errors that are objectively wrong, so the reading is spent on judgement.

## Hard rules

1. **Never send, submit, or click Apply.** Draft only. The candidate presses the button. If they say "just send it", the answer is the draft plus one line saying it is ready.
2. **Every fact traces to the CV or the `identity` block.** No invented metrics, employers, skills, dates, or authorship. Using a tool is not having built it.
3. **Never invent job requirements.** If the body is unreadable, the block is header-only and flagged `REQUIREMENTS UNKNOWN`. That is a complete, valid output.
4. **An aggregator listing is not a job until the employer says so.** Confirm it on the employer's own careers page or ATS and use that URL. Not found means `skipped_unconfirmed`, not "apply anyway".
5. **Never infer the employer.** A posting that hides the company is a red flag. Record it and stop on that listing.
6. **Verify the attachment before the block exists.** Three checks: the path exists, its mtime is not older than the CV source, and the PDF's own first page carries the candidate's name and email from `identity` (`pdftotext -f 1 -l 1`). Freshness does not prove identity: a copied, renamed, or stale-named file passes the first two checks and puts a stranger's CV in an employer's inbox. Any failure means stop and name the file.
7. **Corroborate the employer before drafting.** A named employer still needs one of: a careers page, an ATS entry, a registry listing, or an address whose domain belongs to them. If none of those exist, the posting is unverified. Log it and do not draft, whatever the closing date says.
8. **Deduplicate against `state/sent.tsv` and `state/discovered.tsv`** before drafting. Company plus role already in either means skip.
9. **Deadline order, always.** Closest closing date first.
10. **No bracketed placeholders in a finished draft.** Resolve from the CV or drop the sentence.
11. **Honour `style` and `never_list` from config.** Banned words, word ceiling, em dashes, and anything the candidate has decided not to list.
12. **A draft is not finished until `check_drafts.py` exits 0 on it.** Fix the block, do not edit the linter. If a finding is genuinely wrong for this mail, say so in the brief and leave the finding visible.

## The pass

**Step 0, load state.** Read `config.yml`, `state/sent.tsv`, and the newest dated folder. Anything in the newest folder was already covered.

**Step 1, scan.** Work the `sources` list. Target 30 to 60 raw hits before filtering. Run `scan_ats.py` when `search.ats_boards` is set, then `scan_feeds.py` when `search.feeds` is set. Both return live postings with titles, places, dates and links, and those links are the employer page you need for Step 3. Set `search.exclude_locations` to the places the candidate cannot work, and expect most remote boards to return nothing because of it. Fall back to reading boards by hand for everything the scanners cannot see. A directory or board that returns nothing is a broken source, not a quiet market, so say which one it was.

`scan_feeds.py` understands `rss` and `atom` feeds, `json` endpoints, `sitemap` pages, `jsonld` postings, plain `html` link lists, and `topjobs` listings. For a board with no feed but with schema.org markup, set `type: jsonld` and `from_sitemap:` to its sitemap; the scanner reads each advert page and pulls the JobPosting block. That is the widest extraction path, and it is still read-only.

`topjobs.lk` is a special case. Its advert pages are session-gated for scripts, but the public listing table per functional area already carries the title, employer, opening and closing dates, town and the advert link. Set `type: topjobs` with `areas: [ITT, SEC, SDQ, HNS]` (IT, security, software, hardware) and the scanner reads one listing page per area instead of trying to open every advert. The title, employer and dates are verified from the listing; the advert body is still login-gated, so Step 3 reads it in a browser.

Both scanners print a per-source yield line: `label: fetched postings, matched, new`. `new` is how many survived dedupe, so a source that fetched 100 and produced 0 new is either a duplicate of one you already read or a filter doing its job. A source that fetched 0 prints `WARNING: source returned nothing`, which means treat it as a broken source and say so, not as a quiet market. To collapse the same role found by both scanners, run them in order and pass the first output to the second with `--dedupe-against`:

```bash
python3 scripts/scan_ats.py --config config.yml --json --out ats.json
python3 scripts/scan_feeds.py --config config.yml --dedupe-against ats.json --json --out feeds.json
```

Both dedupe on a canonical URL (tracking parameters, trailing slash and case removed) and on normalized company plus title, so `itpro.lk/job/16072/` from RSS, JSON and JobPosting counts once. `--report report.json` writes the yield table for the brief.

**Step 2, triage.** Score 1 to 5, and write every posting to `discovered.tsv` including the rejects. The reject list is what makes tomorrow cheap.

| Score | Meaning | Action |
|---|---|---|
| 5 | Entry level, direct match, closes soon | draft |
| 4 | Entry level, one gap, still worth a mail | draft |
| 3 | Seniority unclear or weak fit | log, do not draft |
| 2 | Wrong track, too senior, too far | log |
| 1 | Scam, unpaid, age-restricted | log, flag it |

Draft only what reaches `search.min_score`, and stop at `search.daily_cap`. Zero drafts is a valid pass: say so and stop.

**Step 3, confirm.** Anything from an aggregator gets confirmed at the employer. Record the canonical URL.

A login gate on the advert body is not a dead end. Open the advert page itself and read the address off it: boards such as topjobs.lk hide the duties behind a session but still publish the employer's email, because "apply by email" needs one. That address is the whole application once the title and closing date are known. Harvest it before you mark a posting blocked, and mark it blocked only when the page carries no address and the employer's own site carries none either.

**Step 4, draft.** Deadline order. One variant per application, chosen by `attach_for` keyword match against the title. No match means `default_variant`, with one line in the brief saying why.

**Step 5, write the dated folder.** See the output contract.

**Step 6, update state.** Append every drafted row with status `drafted`. Never write `sent` yourself.

**Step 7, report.** Five lines maximum: found, triaged, drafted, what closes in 48 hours, what is blocked.

## Reading each source type

| Type | Rule |
|---|---|
| `board` | Discover from the listing. Read requirements on the employer's own page, never from the listing snippet. |
| `employer` | Read the page directly. If it serves a PDF or an image, read the file itself. OCR an image. |
| `login_walled` | One attempt per posting per run. Body unreadable means stop, record the block, and ask for pasted text. Never retry through guest endpoints or a second tool. |
| `aggregator` | Unconfirmed by default. Employer's URL is canonical. |

A `sitemap` feed lists pages, not postings: the title is derived from the URL slug. Treat those rows as leads to open, not as verified roles. `jsonld` and `rss` rows carry the advert's own title and link and can be triaged directly.

## Output contract

One folder per run at `<root>/<YYYYMonD>/`, holding three files. The day's `discovered.tsv` is also appended to `state/discovered.tsv`, which is the master reject list and the reason tomorrow's pass is cheap.

`00-brief.md` opens with counts, then the deadline table, then blockers, then the first action:

```markdown
# 2026Dec7

Found 41, triaged to 12, drafted 4, skipped 8.

| Closes | Role | Employer | CV | Status |
|---|---|---|---|---|
| 08 Dec | IT Support Trainee | Example Ltd | IT Support | drafted |
| 10 Dec | Security Intern | Example Bank | Security | drafted |

Blocked: LinkedIn shortlist needs a signed-in session.
Stale: two aggregator listings not found at the employer.
Start with: Example Bank, closes in 48 hours.
```

`applications.md` holds one block per job, in deadline order, with these fields in this order and nothing missing:

```markdown
### 1. Junior IT Support Executive - Example Ltd
**Closes:** 09 Dec
**Send to:** hiring@example.lk
**Subject:** Junior IT Support Executive - <candidate name>
**Attach:** <filename>.pdf
**CV file:** /absolute/path/<filename>.pdf
**Requirements:** <what the advert asked for, or that it was unreadable>

<REQUIREMENTS UNKNOWN, only when the body was unreadable>

Dear Hiring Manager,

<120 to 180 words>

<candidate name>
<phone>
<email>
<primary link>
```

`discovered.tsv` carries every posting seen: date, company, role, source, url, score, reason.

When the application goes through a web form rather than an address, write `**Send via:** form` in place of `Send to` and `Subject`. A form posting has neither, and asking for them made every form application look broken.

When the employer dictates the subject line, keep their wording and add `**Subject fixed:** yes` under it. `check_drafts.py` then leaves a long subject alone, because the employer's instruction outranks a length rule.

## Mail body recipe

Three paragraphs, 120 to 180 words, one lead proof point:

1. The role, and where it was advertised.
2. The strongest evidence line from that variant's `evidence` pool, tied to the closest thing the advert asks for, plus at most two supporting lines from the same pool. Three total is the ceiling; the whole pool is a CV dump and belongs in the attachment.
3. Availability, notice period, and the close.

Then the four-line sign-off. Open with the role, never with "I am writing to express my interest". No exclamation marks. Do not reuse the same opening sentence across mails in one pass; if a recruiter saw two, they should not read as twins.

If the requirements are unknown, keep paragraph 2 to the strongest evidence line alone and flag the block. Do not guess at criteria.

## State files

Tab separated, no quoting, append only. Never rewrite history.

`sent.tsv`: `date  company  role  email  cv  status  closes  notes`

| Status | Meaning |
|---|---|
| `todo` | live posting, not drafted yet (form-only, or not reached) |
| `blocked` | seen, cannot be acted on: body unreadable, employer uncorroborated, or address unverifiable. The note says which |
| `drafted` | written, not sent |
| `sent` | candidate confirmed it went out |
| `auto_reply` | automated acknowledgement only |
| `replied` | a human replied |
| `interview` | scheduled |
| `rejected` | explicit rejection |
| `closed` | expired before applying |

`discovered.tsv`: `date  company  role  source  url  score  reason`. Every posting seen, including the rejects. The master copy under `state/` is what stops a listing being re-read and re-scored tomorrow.

`followups.tsv`: `date_sent  company  role  email  cv  days_silent`. A `sent` row older than 7 days with no `replied` moves here, and its follow-up draft goes in that run's `applications.md` under `## Follow-ups`.

## Quality gate

Tick all of these or name the one that failed in the brief. An honest gap beats a clean-looking report.

Run `python3 scripts/validate_config.py <root>/config.yml` first. It checks the schema and all three attachment conditions in one command, and a non-zero exit means stop before scanning.

Run `python3 scripts/check_drafts.py --config <root>/config.yml <folder>/applications.md` before writing the brief. A non-zero exit means a block is not ready, and the finding names which.

- [ ] Every attachment exists, is newer than the CV source, and carries the candidate's own name and email on page 1
- [ ] Every employer is corroborated by a careers page, ATS entry, registry listing, or matching address domain
- [ ] Every body is within the word ceiling, with no em dashes, banned words, or brackets
- [ ] No two drafts in the pass open the same way, or share a second paragraph almost word for word
- [ ] Every job in `applications.md` has a row in both the dated `discovered.tsv` and `state/discovered.tsv`
- [ ] Nothing already in `sent.tsv` or `state/discovered.tsv` was drafted again
- [ ] No claim absent from the CV
- [ ] Nothing sent, submitted, or clicked
- [ ] The brief names the first action

## Common mistakes

| Mistake | Fix |
|---|---|
| Drafting before reading the CV | Setup first. Brackets are the symptom of a skipped read. |
| Producing mails but no state | State first, then mails. Without it the next pass repeats this one. |
| Writing the attachment name from memory | `ls -l` the exact path before the block exists. |
| Treating a listing snippet as the requirements | The snippet is a title. Read the employer's page. |
| Skipping the rejects | Log them. The reject list is the cheapest part of tomorrow. |
| Reusing one body across five jobs | Five employers, five openings. `check_drafts.py` fails twins for a reason. |
| Trusting the brief's own counts | Count the blocks. A brief that says "134 to 156 words" over bodies of 129 to 151 was not counted. |
| Padding a thin day | Zero drafts with a reason is a good pass. |
