PYTHON := .venv/bin/python
# The flag outranks COMPOSE_PROJECT_NAME, which could otherwise point at the development server.
TEST_SERVER := docker compose --project-name verisql-test --file compose.test.yaml

.PHONY: bootstrap check lint test

bootstrap:
	python3.15 -m venv .venv
	$(PYTHON) -m pip install --requirement requirements.txt

check: lint test

lint:
	$(PYTHON) -m pip check
	$(PYTHON) -m ruff format --check .
	$(PYTHON) -m ruff check .
	$(PYTHON) -m mypy

# One shell runs the whole recipe so the server stops even after a failure or Ctrl+C.
test:
	@trap 'status=$$?; $(TEST_SERVER) down || status=1; exit $$status' EXIT; trap 'exit 130' INT TERM; \
	$(TEST_SERVER) up --detach --wait && $(PYTHON) -m pytest
