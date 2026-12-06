.PHONY: help test validate lint clean

PY ?= python3

help:
	@echo "make test      run the test suite"
	@echo "make validate  check a config: make validate CONFIG=~/job-hunt/config.yml"
	@echo "make lint      byte-compile every script"
	@echo "make clean     remove caches"

test:
	$(PY) tests/test_validate_config.py
	$(PY) tests/test_skill.py

CONFIG ?= examples/config.sample.yml

validate:
	$(PY) scripts/validate_config.py --schema-only $(CONFIG)

lint:
	$(PY) -m compileall -q scripts tests

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
