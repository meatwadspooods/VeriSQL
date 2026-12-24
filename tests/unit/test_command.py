"""Checks the command where it needs no database."""

from pathlib import Path

import pytest

from verisql.cli.main import main
from verisql.domain.query import LONGEST_TEXT

PRIVATE = "secret_host_name"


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
