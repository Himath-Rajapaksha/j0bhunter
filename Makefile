.PHONY: help test validate scan scan-feeds drafts lint clean

PY ?= python3

help:
	@echo "make test      run the test suite"
	@echo "make validate  check a config: make validate CONFIG=~/job-hunt/config.yml"
	@echo "make scan      pull live ATS postings: make scan CONFIG=~/job-hunt/config.yml"
	@echo "make scan-feeds pull RSS/JSON/sitemap postings: make scan-feeds CONFIG=~/job-hunt/config.yml"
	@echo "make drafts    lint drafted blocks: make drafts FILE=2026Dec8/applications.md"
	@echo "make lint      byte-compile every script"
	@echo "make clean     remove caches"

test:
	$(PY) tests/test_validate_config.py
	$(PY) tests/test_skill.py
	$(PY) tests/test_scan_ats.py
	$(PY) tests/test_scan_feeds.py
	$(PY) tests/test_check_drafts.py

CONFIG ?= examples/config.sample.yml

validate:
	$(PY) scripts/validate_config.py --schema-only $(CONFIG)

scan:
	$(PY) scripts/scan_ats.py --config $(CONFIG)

scan-feeds:
	$(PY) scripts/scan_feeds.py --config $(CONFIG)

FILE ?= examples/2026Dec6/applications.md

drafts:
	$(PY) scripts/check_drafts.py --config $(CONFIG) --no-file-check $(FILE)

lint:
	$(PY) -m compileall -q scripts tests

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
