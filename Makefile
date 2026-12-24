PYTHON := .venv/bin/python

.PHONY: bootstrap build check lint test

bootstrap:
	python3.15 -m venv .venv
	$(PYTHON) -m pip install --requirement requirements.txt
	$(PYTHON) -m pip install --no-deps --editable .

build:
	cd ./lean && lake build

check: lint test

lint:
	$(PYTHON) -m pip check
	$(PYTHON) -m ruff format --check .
	$(PYTHON) -m ruff check .
	$(PYTHON) -m mypy

test: build
	$(PYTHON) tests/disposable_server.py
