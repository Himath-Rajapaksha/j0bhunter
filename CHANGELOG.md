# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[0.1.0]: https://github.com/Himath-Rajapaksha/job-hunt-loop/releases/tag/v0.1.0
