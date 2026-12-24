"""Checks the command where it needs no database."""

import io
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from test_experiment import checked_pair

from verisql.adapters.postgres_laboratory import Progress
from verisql.adapters.throwaway_container import ContainerError, LocalDocker, ThrowawayContainer
from verisql.application.measure_speed import MeasuredChange
from verisql.application.replay_speed import UnusableTimes
from verisql.cli import main as command
from verisql.cli.main import exit_status, main
from verisql.cli.report import NOTHING_SAVED
from verisql.cli.signals import STOP_SIGNALS, predictable_signals
from verisql.cli.terminal import clear_progress, show_progress
from verisql.domain.experiment import Experiment, NoExperiment
from verisql.domain.query import LONGEST_TEXT, Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.rewrite import NotProven
from verisql.domain.speed import (
    NoGain,
    NotMeasured,
    Observation,
    SavesTime,
    SomeSizesOnly,
    Unclear,
    Verdict,
)

QUERY = Query(Repeats.KEEP, ("c1",), TableName("lab", "example"))
PAIR = checked_pair(("account_id", "asset_id"))
EMPTY_EXPERIMENT = Experiment(QUERY, QUERY, columns=("c1",), key=("c1",), trials=())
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


@pytest.mark.parametrize(
    "arguments", [[], ["analyze"], ["unknown"], ["replay", "a", "--speed", "b", "--check-table"]]
)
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


def measured(verdict: Verdict) -> MeasuredChange:
    return MeasuredChange(PAIR, verdict, observations=())


@pytest.mark.parametrize("finding", [*NotMeasured, *UnusableTimes, measured(Unclear(()))])
def test_exit_status_warns_when_the_speed_is_unclear(
    finding: NotMeasured | UnusableTimes | MeasuredChange,
) -> None:
    assert exit_status(finding) == 1


@pytest.mark.parametrize(
    "finding",
    [
        *NoExperiment,
        measured(NoGain(())),
        measured(SavesTime((), from_rows=1)),
        measured(SomeSizesOnly(())),
    ],
)
def test_answer_about_speed_is_a_success(finding: NoExperiment | MeasuredChange) -> None:
    assert exit_status(finding) == 0


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class WorkingDocker(LocalDocker):
    def run(self, *_arguments: object, **_options: object) -> tuple[int, str]:
        return 0, ""


class BrokenDocker(LocalDocker):
    def run(self, *_arguments: object, **_options: object) -> tuple[int, str]:
        return 1, ""


def test_nothing_is_left_in_front_of_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    class Laboratory:
        def __init__(self, _container: ThrowawayContainer, progress: Progress) -> None:
            self.progress = progress

        def run(self, _experiment: Experiment) -> tuple[Observation, ...]:
            self.progress(1, 1)
            return ()

    terminal = Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)
    monkeypatch.setattr(command, "find_local_docker", lambda: WorkingDocker("unix:///nowhere"))
    monkeypatch.setattr(command, "PostgresLaboratory", Laboratory)

    command.run_in_container(EMPTY_EXPERIMENT)

    assert "test table 1 of 1" in terminal.getvalue()
    assert terminal.getvalue().endswith("\x1b[K")


def test_says_when_the_test_server_stays_behind(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(command, "find_local_docker", lambda: BrokenDocker("unix:///nowhere"))

    with pytest.raises(ContainerError, match="could not start"):
        command.run_in_container(EMPTY_EXPERIMENT)

    assert "`docker --host unix:///nowhere rm --force verisql_lab_" in capsys.readouterr().err


def test_stop_during_the_removal_is_not_silent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class StoppedDocker(LocalDocker):
        def run(self, arguments: tuple[str, ...], *_: object) -> tuple[int, str]:
            if arguments[0] == "rm":
                sys.exit(143)
            return 1, ""

    monkeypatch.setattr(command, "find_local_docker", lambda: StoppedDocker("unix:///nowhere"))

    with pytest.raises(SystemExit):
        command.run_in_container(EMPTY_EXPERIMENT)

    assert "`docker --host unix:///nowhere rm --force verisql_lab_" in capsys.readouterr().err


def test_stop_while_clearing_the_progress_is_not_silent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(command, "find_local_docker", lambda: BrokenDocker("unix:///nowhere"))
    monkeypatch.setattr(command, "clear_progress", lambda: sys.exit(143))

    with pytest.raises(SystemExit):
        command.run_in_container(EMPTY_EXPERIMENT)

    assert "rm --force verisql_lab_" in capsys.readouterr().err


def test_stop_just_before_the_removal_is_not_silent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def stop(_container: ThrowawayContainer) -> None:
        sys.exit(143)

    monkeypatch.setattr(command, "find_local_docker", lambda: BrokenDocker("unix:///nowhere"))
    monkeypatch.setattr(ThrowawayContainer, "_remove", stop)

    with pytest.raises(SystemExit):
        command.run_in_container(EMPTY_EXPERIMENT)

    assert "`docker --host unix:///nowhere rm --force verisql_lab_" in capsys.readouterr().err


def test_error_output_that_nobody_reads_keeps_the_exit_status(tmp_path: Path) -> None:
    reader, writer = os.pipe()
    os.close(reader)
    try:
        finished = subprocess.run(
            [sys.executable, "-c", RUN_COMMAND, "analyze", tmp_path / "missing.sql"], stderr=writer
        )
    finally:
        os.close(writer)

    assert finished.returncode == 1


def test_second_signal_does_not_interrupt_the_cleanup() -> None:
    cleaned = False
    with pytest.raises(SystemExit) as stopped, predictable_signals():
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        finally:
            for number in STOP_SIGNALS:
                os.kill(os.getpid(), number)
            cleaned = True

    assert cleaned
    assert stopped.value.code == 128 + signal.SIGTERM


def test_signal_that_the_caller_ignores_stays_ignored() -> None:
    """For example SIGHUP under nohup, so that a long measurement survives the terminal."""
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with predictable_signals():
            os.kill(os.getpid(), signal.SIGHUP)
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, before)


class FailsOnce(io.StringIO):
    """Like a terminal that is gone for a moment."""

    has_failed = False

    def write(self, text: str) -> int:
        if not self.has_failed:
            self.has_failed = True
            raise BlockingIOError
        return super().write(text)


@pytest.mark.parametrize("stream", [None, FailsOnce()])
def test_broken_error_output_reveals_nothing(
    stream: io.StringIO | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise Python would print the cause, which can hold SQL."""
    monkeypatch.setattr(sys, "stderr", stream)

    assert main(["replay", query_file(tmp_path, f"SELECT {PRIVATE}".encode())]) == 1
    assert stream is None or PRIVATE not in stream.getvalue()


@pytest.mark.parametrize("stream", [None, FailsOnce()])
def test_broken_error_output_does_not_stop_a_measurement(
    stream: io.StringIO | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    if stream is not None:
        monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setattr(sys, "stderr", stream)

    show_progress(1, 2)
    clear_progress()


def test_closed_output_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdout", None)

    assert main(["analyze", query_file(tmp_path, b"SELECT 1")]) == 1
    assert capsys.readouterr().err == "verisql: The report could not be written.\n"


def test_progress_is_only_for_people_at_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    file, terminal = io.StringIO(), Terminal()
    for stream in (file, terminal):
        monkeypatch.setattr(sys, "stderr", stream)
        show_progress(3, 49)
        clear_progress()

    assert file.getvalue() == ""
    assert "test table 3 of 49" in terminal.getvalue()
    assert terminal.getvalue().endswith("\x1b[K")  # nothing is left in front of the report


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
