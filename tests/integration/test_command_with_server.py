"""Runs the installed command against a real PostgreSQL server."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from psycopg import Connection
from psycopg.rows import TupleRow

from verisql.adapters.postgres_catalog import connect

VERISQL = Path(sys.executable).with_name("verisql")


@pytest.fixture
def server_settings(provisioner: Connection[TupleRow], monkeypatch: pytest.MonkeyPatch) -> None:
    """Lead psql, and so VeriSQL, to the test server and the holdings table."""
    monkeypatch.setenv("PGHOST", "127.0.0.1")
    monkeypatch.setenv("PGPORT", os.environ["VERISQL_TEST_PORT"])
    monkeypatch.setenv("PGDATABASE", os.environ["VERISQL_TEST_DATABASE"])
    monkeypatch.setenv("PGUSER", "verisql_reader")


@pytest.mark.usefixtures("server_settings")
@pytest.mark.parametrize(
    ("text", "headline"),
    [
        ("SELECT DISTINCT account_id, asset_id FROM demo.holdings", "Proposed, not verified"),
        ("SELECT DISTINCT account_id, units FROM demo.holdings", "No safe rewrite found"),
        ("SELECT units FROM demo.missing", "Unsupported"),
    ],
)
def test_analyze_prints_a_report(tmp_path: Path, text: str, headline: str) -> None:
    query = tmp_path / "query.sql"
    query.write_text(text)

    finished = subprocess.run(
        [VERISQL, "analyze", query], capture_output=True, text=True, timeout=30
    )

    assert (finished.returncode, finished.stderr) == (0, "")
    assert finished.stdout.splitlines()[0] == headline


@pytest.mark.usefixtures("server_settings")
def test_connection_has_safe_settings_whatever_the_user_has(
    provisioner: Connection[TupleRow], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGOPTIONS", "-c search_path=public -c statement_timeout=0")
    provisioner.execute("ALTER ROLE verisql_reader SET quote_all_identifiers = on")
    names = (
        "search_path",
        "quote_all_identifiers",
        "default_transaction_read_only",
        "statement_timeout",
        "lock_timeout",
    )
    try:
        with connect() as connection:
            settings = [
                connection.execute("SELECT current_setting(%s)", [name]).fetchone()
                for name in names
            ]
    finally:
        provisioner.execute("ALTER ROLE verisql_reader RESET quote_all_identifiers")

    assert settings == [("pg_catalog",), ("off",), ("on",), ("1min",), ("5s",)]
