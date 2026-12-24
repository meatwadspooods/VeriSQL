"""Checks the command where it needs no database."""

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from verisql.cli.main import exit_status, main
from verisql.cli.report import NOTHING_SAVED
from verisql.domain.query import LONGEST_TEXT
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.rewrite import NotProven

PRIVATE = "secret_host_name"

RUN_COMMAND = "import sys; from verisql.cli.main import main; sys.exit(main())"


@pytest.fixture(autouse=True)
def unreachable_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGHOST", "127.0.0.1")
    monkeypatch.setenv("PGPORT", "1")
    monkeypatch.setenv("PGDATABASE", PRIVATE)


def query_file(folder: Path, content: bytes) -> str:
    path = folder / "query.sql"
    path.write_bytes(content)
    return str(path)


def test_refusal_is_a_success_and_needs_no_server(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(["analyze", query_file(tmp_path, b"SELECT random() FROM demo.holdings")])

    assert status == 0
    assert capsys.readouterr().out.startswith("Unsupported\n")


def test_counts_characters_as_they_are_in_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["analyze", query_file(tmp_path, b"SELECT a\r\nFROM t")])

    assert "Where: character 17\n" in capsys.readouterr().out


def test_refuses_text_that_is_too_long(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["analyze", query_file(tmp_path, b" " * (LONGEST_TEXT + 1))])

    assert "The query is too long" in capsys.readouterr().out


def test_unreachable_server_is_an_error_without_private_details(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    require_connection_error(tmp_path, capsys)


def test_impossible_host_name_is_an_error_without_private_details(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGHOST", f"{PRIVATE}..example")

    require_connection_error(tmp_path, capsys)


def require_connection_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status = main(["analyze", query_file(tmp_path, b"SELECT units FROM demo.holdings")])

    output = capsys.readouterr()
    assert (status, output.out) == (1, "")
    assert output.err == (
        "verisql: PostgreSQL could not be reached. "
        "Check that psql can connect with the same settings.\n"
    )


def test_file_that_is_not_text_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(["analyze", query_file(tmp_path, b"SELECT \xff FROM demo.holdings")])

    output = capsys.readouterr()
    assert (status, output.out) == (1, "")
    assert output.err == "verisql: The query file could not be read as UTF-8 text.\n"


def test_missing_file_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(tmp_path / "missing.sql")]) == 1
    assert capsys.readouterr().err == "verisql: The query file could not be read as UTF-8 text.\n"


@pytest.mark.parametrize("arguments", [[], ["analyze"], ["unknown"]])
def test_wrong_command_explains_its_use(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(arguments)

    assert stopped.value.code == 2
    assert "usage: verisql" in capsys.readouterr().err


@pytest.mark.parametrize(
    "arguments", [["analyze", "query.sql", f"--password={PRIVATE}"], [f"SELECT {PRIVATE}"]]
)
def test_wrong_command_does_not_repeat_what_was_typed(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(arguments)

    assert stopped.value.code == 2
    assert PRIVATE not in capsys.readouterr().err


@pytest.mark.parametrize("analysis", NotProven)
def test_exit_status_warns_when_a_suggestion_was_not_proven(analysis: NotProven) -> None:
    assert exit_status(analysis) == 1


def test_refusal_has_the_exit_status_of_a_success() -> None:
    assert exit_status(Unsupported(Reason.TABLE_NOT_FOUND, "demo.missing")) == 0


def test_leaves_the_signal_handlers_as_they_were(tmp_path: Path) -> None:
    before = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        main(["analyze", str(tmp_path / "missing.sql")])

        assert signal.getsignal(signal.SIGTERM) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGTERM, before)


@pytest.mark.parametrize("unbuffered", ["", "1"])
def test_report_that_nobody_can_read_is_an_error(tmp_path: Path, unbuffered: str) -> None:
    reader, writer = os.pipe()
    os.close(reader)
    try:
        finished = subprocess.run(
            [sys.executable, "-c", RUN_COMMAND, "analyze", query_file(tmp_path, b"SELECT 1")],
            stdout=writer,
            stderr=subprocess.PIPE,
            env={**os.environ, "PYTHONUNBUFFERED": unbuffered},
        )
    finally:
        os.close(writer)

    assert finished.stderr == b"verisql: The report could not be written.\n"
    assert finished.returncode == 1


def test_replay_of_another_file_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(["replay", query_file(tmp_path, b"SELECT 1")])

    output = capsys.readouterr()
    assert (status, output.out) == (1, "")
    assert output.err == (
        "verisql: The evidence file is damaged, was edited or comes from another version of "
        "VeriSQL.\n"
    )


def test_says_that_nothing_was_saved(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    evidence = tmp_path / "evidence.json"
    query = query_file(tmp_path, b"SELECT random() FROM demo.holdings")

    assert main(["analyze", query, "--save", str(evidence)]) == 1

    assert capsys.readouterr().out.endswith(f"\n\n{NOTHING_SAVED}")
    assert not evidence.exists()
