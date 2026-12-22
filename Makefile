PYTHON := .venv/bin/python

.PHONY: bootstrap check

bootstrap:
	python3.15 -m venv .venv
	$(PYTHON) -m pip install --requirement requirements.txt

check:
	$(PYTHON) -m pip check
	$(PYTHON) -m ruff format --check .
	$(PYTHON) -m ruff check .
	$(PYTHON) -m mypy
	$(PYTHON) -m pytest
