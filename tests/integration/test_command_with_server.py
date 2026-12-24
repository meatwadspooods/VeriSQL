"""Runs the installed command against a real PostgreSQL server."""

import os
import signal
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from shlex import quote

import pytest
from psycopg import Connection
from psycopg.rows import TupleRow
from sample_reports import sample_report

from verisql.adapters.lean_checker import LeanChecker
from verisql.adapters.postgres_catalog import PostgresCatalog, connect
from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import AnalyzeQuery
from verisql.cli.main import main
from verisql.domain.binding import BoundQuery
from verisql.domain.query import TableName
from verisql.domain.rewrite import CheckedPair, NotProven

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


SAFE_QUERY = "SELECT DISTINCT account_id, asset_id FROM demo.holdings"


@pytest.mark.usefixtures("server_settings")
def test_q05_change_is_stale_when_the_key_is_dropped_during_the_check(
    provisioner: Connection[TupleRow],
) -> None:
    def drop_key_after_check(
        original: BoundQuery, candidate: BoundQuery
    ) -> CheckedPair | NotProven:
        answer = LeanChecker().check(original, candidate)
        provisioner.execute("ALTER TABLE demo.holdings DROP CONSTRAINT holdings_pkey")
        return answer

    with closing(PostgresCatalog()) as catalog:
        analysis = AnalyzeQuery(read_query, catalog.read_table, drop_key_after_check)

        assert analysis.analyze(SAFE_QUERY) is NotProven.STALE


@pytest.mark.usefixtures("server_settings")
def test_reads_the_table_again_on_the_same_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """Another server, such as a copy that lags behind, could still show the old table."""
    with closing(PostgresCatalog()) as catalog:
        first = catalog.read_table(TableName("demo", "holdings"))
        monkeypatch.setenv("PGPORT", "1")

        assert catalog.read_table(TableName("demo", "holdings")) == first


@pytest.mark.usefixtures("server_settings")
def test_failed_check_is_noticed_even_if_ended_programs_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Linux, VeriSQL can be started this way. A failure would then look like a success."""
    lake = tmp_path / "lake"
    lake.write_text("#!/bin/sh\nexit 3\n")
    lake.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    query = tmp_path / "query.sql"
    query.write_text(SAFE_QUERY)

    before = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    try:
        assert main(["analyze", str(query)]) == 1
    finally:
        signal.signal(signal.SIGCHLD, before)


@pytest.mark.usefixtures("server_settings")
def test_checker_that_is_not_ready_is_an_error_with_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))  # so Lake cannot be found

    finished = run_analyze(tmp_path, SAFE_QUERY)

    assert (finished.returncode, finished.stdout) == (1, "")
    assert finished.stderr == (
        "verisql: The Lean checker is not built, or its source changed. "
        "Install elan if you have not, then run `make build`.\n"
    )


@pytest.mark.usefixtures("server_settings")
@pytest.mark.parametrize("stop", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_stopping_the_command_also_stops_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: signal.Signals
) -> None:
    lake = tmp_path / "lake"  # stands in for a check that never ends
    started, new = quote(str(tmp_path / "started")), quote(str(tmp_path / "new"))
    lake.write_text(f"#!/bin/sh\necho $$ > {new}\n/bin/mv {new} {started}\nexec /bin/sleep 60\n")
    lake.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "query.sql").write_text(SAFE_QUERY)

    with subprocess.Popen(
        [VERISQL, "analyze", tmp_path / "query.sql"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as command:
        check = int(wait_for_text(tmp_path / "started"))
        command.send_signal(stop)
        output = command.communicate(timeout=30)

    assert (command.returncode, *output) == (128 + stop, b"", b"")
    with pytest.raises(ProcessLookupError):
        os.kill(check, 0)


def wait_for_text(path: Path) -> str:
    deadline = time.monotonic() + 30
    while not path.exists():
        assert time.monotonic() < deadline, "The check did not start."
        time.sleep(0.02)
    return path.read_text()


def report_on(folder: Path, text: str) -> str:
    finished = run_analyze(folder, text)
    assert (finished.returncode, finished.stderr) == (0, "")
    return finished.stdout


def run_analyze(folder: Path, text: str) -> subprocess.CompletedProcess[str]:
    query = folder / "query.sql"
    query.write_text(text)
    return subprocess.run([VERISQL, "analyze", query], capture_output=True, text=True, timeout=60)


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
