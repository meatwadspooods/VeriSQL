"""Runs the installed command against a real PostgreSQL server."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from psycopg import Connection
from psycopg.rows import TupleRow
from sample_reports import sample_report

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
    ("number", "text"),
    [
        (1, "SELECT DISTINCT account_id, units FROM demo.holdings"),
        (2, "SELECT units FROM demo.holdings WHERE account_id = 7"),
        (3, "SELECT random() FROM demo.holdings"),
        (
            4,
            "SELECT DISTINCT account_id, asset_id, units FROM demo.holdings WHERE account_id = 7",
        ),
    ],
)
def test_analyze_prints_the_sample_report(tmp_path: Path, number: int, text: str) -> None:
    assert report_on(tmp_path, text) == sample_report(number)


@pytest.mark.usefixtures("server_settings")
def test_service_wins_over_several_hosts_as_in_psql(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = tmp_path / "services.conf"
    services.write_text(f"[test]\nhost=127.0.0.1\nport={os.environ['VERISQL_TEST_PORT']}\n")
    monkeypatch.setenv("PGSERVICEFILE", str(services))
    monkeypatch.setenv("PGSERVICE", "test")
    monkeypatch.setenv("PGHOST", "127.0.0.1,127.0.0.1")
    monkeypatch.setenv("PGPORT", "1,1")

    text = "SELECT units FROM demo.holdings WHERE account_id = 7"

    assert report_on(tmp_path, text) == sample_report(2)


@pytest.mark.usefixtures("server_settings")
def test_prints_a_name_that_the_terminal_cannot_show(
    tmp_path: Path, provisioner: Connection[TupleRow], monkeypatch: pytest.MonkeyPatch
) -> None:
    provisioner.execute("""
        CREATE TABLE demo.example (
            id integer PRIMARY KEY, größe integer GENERATED ALWAYS AS (id) STORED
        )
    """)
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")

    assert r"Where: gr\xf6\xdfe" in report_on(tmp_path, "SELECT id FROM demo.example")


def report_on(folder: Path, text: str) -> str:
    query = folder / "query.sql"
    query.write_text(text)
    finished = subprocess.run(
        [VERISQL, "analyze", query], capture_output=True, text=True, timeout=30
    )
    assert (finished.returncode, finished.stderr) == (0, "")
    return finished.stdout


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
