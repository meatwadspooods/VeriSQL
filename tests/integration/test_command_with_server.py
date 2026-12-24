"""Runs the installed command against a real PostgreSQL server."""

import copy
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from shlex import quote
from typing import Any
from uuid import uuid4

import pytest
from psycopg import Connection
from psycopg.rows import TupleRow
from sample_reports import sample_line_about_saving, sample_report

from verisql.adapters.evidence_file import load_evidence
from verisql.adapters.lean_checker import LeanChecker
from verisql.adapters.postgres_catalog import PostgresCatalog, connect
from verisql.adapters.private_file import PrivateFileError
from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import AnalyzeQuery
from verisql.application.replay_evidence import ReplayEvidence
from verisql.cli.main import main
from verisql.domain.binding import BoundQuery
from verisql.domain.query import TableName
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.table import TableFacts

SAMPLE_4 = "SELECT DISTINCT account_id, asset_id, units FROM demo.holdings WHERE account_id = 7"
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
            SAMPLE_4,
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
def test_reads_the_table_again_on_the_same_server(
    provisioner: Connection[TupleRow], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another server, such as a copy that lags behind, could still show the old table."""
    with closing(PostgresCatalog()) as catalog:
        first = catalog.read_table(TableName("demo", "holdings"))
        monkeypatch.setenv("PGPORT", "1")
        provisioner.execute("ALTER TABLE demo.holdings DROP CONSTRAINT holdings_pkey")
        second = catalog.read_table(TableName("demo", "holdings"))

    assert isinstance(first, TableFacts)
    assert second == replace(first, primary_key=None)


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


@pytest.fixture
def check_that_never_ends(evidence: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a program that hangs in the place of Lake. It writes its number to this file."""
    started, new = evidence.with_name("started"), evidence.with_name("new")
    lake = evidence.with_name("lake")
    lake.write_text(
        f"#!/bin/sh\necho $$ > {quote(str(new))}\n"
        f"/bin/mv {quote(str(new))} {quote(str(started))}\nexec /bin/sleep 60\n"
    )
    lake.chmod(0o700)
    monkeypatch.setenv("PATH", str(evidence.parent))
    return started


@pytest.mark.parametrize("stop", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
@pytest.mark.parametrize("command", [("analyze", "query.sql"), ("replay", "evidence.json")])
def test_q09_stopping_the_command_also_stops_the_check(
    check_that_never_ends: Path, command: tuple[str, str], stop: signal.Signals
) -> None:
    name, file = command
    with subprocess.Popen(
        [VERISQL, name, check_that_never_ends.with_name(file)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as running:
        check = int(wait_for_text(check_that_never_ends))
        running.send_signal(stop)
        output = running.communicate(timeout=30)

    assert (running.returncode, *output) == (128 + stop, b"", b"")
    with pytest.raises(ProcessLookupError):
        os.kill(check, 0)


def wait_for_text(path: Path) -> str:
    deadline = time.monotonic() + 30
    while not path.exists():
        assert time.monotonic() < deadline, "The check did not start."
        time.sleep(0.02)
    return path.read_text()


@pytest.fixture
def evidence(server_settings: None, tmp_path: Path) -> Path:  # noqa: ARG001 - needs the server
    """Evidence for sample report 4, saved by the command."""
    path = tmp_path / "evidence.json"
    (tmp_path / "query.sql").write_text(SAMPLE_4)

    finished = run("analyze", tmp_path / "query.sql", "--save", path)

    assert (finished.returncode, finished.stderr) == (0, "")
    assert finished.stdout == f"{sample_report(4)}\n{sample_line_about_saving(1)}"
    return path


def test_saved_evidence_can_be_replayed_without_a_server(
    evidence: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGPORT", "1")

    finished = run("replay", evidence)

    assert (finished.returncode, finished.stdout, finished.stderr) == (0, sample_report(8), "")


def test_replay_can_compare_the_table(evidence: Path, provisioner: Connection[TupleRow]) -> None:
    finished = run("replay", evidence, "--check-table")
    assert (finished.returncode, finished.stdout, finished.stderr) == (0, sample_report(9), "")

    provisioner.execute("ALTER TABLE demo.holdings DROP CONSTRAINT holdings_pkey")

    finished = run("replay", evidence, "--check-table")
    assert (finished.returncode, finished.stdout, finished.stderr) == (1, sample_report(10), "")


def test_q09_saving_twice_keeps_the_first_file(evidence: Path) -> None:
    before = evidence.read_bytes()

    finished = run("analyze", evidence.with_name("query.sql"), "--save", evidence)

    assert (finished.returncode, finished.stdout) == (1, sample_report(4))
    assert finished.stderr == (
        "verisql: A file with this name exists already. Nothing was saved.\n"
    )
    assert evidence.read_bytes() == before


def test_edited_evidence_never_proves_another_change(evidence: Path) -> None:
    """Change one value at a time. The query uses every column, so every detail matters."""
    replay = ReplayEvidence(read_query, PostgresCatalog().read_table, LeanChecker().ask)

    def survives(text: str) -> bool:
        path = evidence.with_name(f"{uuid4().hex}.json")
        path.write_text(text)
        try:
            edited = load_evidence(path)
        except PrivateFileError:
            return False
        return not isinstance(replay.replay(edited), NotProven)

    edits = list(edited_texts(evidence.read_text()))
    with ThreadPoolExecutor(4) as pool:
        survivors = list(pool.map(survives, edits))

    assert len(edits) > 300
    assert survives(evidence.read_text())
    assert not any(survivors)


def edited_texts(text: str) -> Iterator[str]:
    content = json.loads(text)
    values: list[object] = [None, True, False, 0, 1, "", "units", "SELECT units FROM demo.holdings"]
    for path in paths_of(content):
        for value in values:
            edited = copy.deepcopy(content)
            *parents, last = path
            place = edited
            for parent in parents:
                place = place[parent]
            if type(place[last]) is not type(value) or place[last] != value:
                place[last] = value
                yield json.dumps(edited, indent=2) + "\n"


def paths_of(content: Any) -> Iterator[tuple[Any, ...]]:
    places = content.items() if isinstance(content, dict) else enumerate(content)
    for place, value in places:
        yield (place,)
        if isinstance(value, dict | list):
            yield from ((place, *rest) for rest in paths_of(value))


def report_on(folder: Path, text: str) -> str:
    finished = run_analyze(folder, text)
    assert (finished.returncode, finished.stderr) == (0, "")
    return finished.stdout


def run_analyze(folder: Path, text: str) -> subprocess.CompletedProcess[str]:
    query = folder / "query.sql"
    query.write_text(text)
    return run("analyze", query)


def run(*arguments: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([VERISQL, *arguments], capture_output=True, text=True, timeout=60)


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
