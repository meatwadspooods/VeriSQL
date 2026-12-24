"""The `verisql` command."""

import argparse
import os
import signal
import sys
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from types import FrameType
from typing import NoReturn, TextIO

from verisql.adapters.evidence_file import fingerprint, load_evidence, save_evidence
from verisql.adapters.lean_checker import CheckerError, LeanChecker
from verisql.adapters.postgres_catalog import CatalogError, PostgresCatalog
from verisql.adapters.postgres_laboratory import PostgresLaboratory
from verisql.adapters.private_file import PrivateFileError, require_free_place
from verisql.adapters.speed_file import load_speed, save_speed
from verisql.adapters.sql_reader import read_query
from verisql.adapters.throwaway_container import (
    ContainerError,
    ThrowawayContainer,
    find_local_docker,
)
from verisql.application.analyze_query import Analysis, AnalyzeQuery, Proven
from verisql.application.measure_speed import MeasuredChange, MeasureSpeed, SpeedResult
from verisql.application.replay_evidence import Evidence, ReplayEvidence, evidence_of
from verisql.application.replay_speed import ReplaySpeed, UnusableTimes, speed_evidence_of
from verisql.cli.report import NOTHING_SAVED, SAVED, describe, describe_replay
from verisql.cli.speed_report import (
    NO_TIMES_SAVED,
    TIMES_SAVED,
    describe_saved_speed,
    describe_speed,
)
from verisql.domain.experiment import Experiment
from verisql.domain.query import LONGEST_TEXT
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.speed import NotMeasured, Observation, SpeedPolicy, Unclear

FINISHED = 0  # a refusal is a result too
NOT_FINISHED = 1  # argparse uses 2 for a wrong command

CONTAINER_STAYED = (
    "verisql: The test server could not be removed. It ends by itself within 15 minutes."
)

STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class QueryFileError(Exception):
    """The file with the query cannot be used."""


class PrivateArgumentParser(argparse.ArgumentParser):
    """Explains a wrong command without repeating it, because it can hold SQL or a password."""

    def error(self, message: str) -> NoReturn:  # noqa: ARG002 - the message repeats the command
        super().error("This command is not complete or not known. Add --help to see how to use it.")


class ReportError(Exception):
    """Nobody can read the report, for example because the disk is full."""


EXPECTED_ERRORS = (
    QueryFileError,
    CatalogError,
    CheckerError,
    ContainerError,
    PrivateFileError,
    ReportError,
)


def main(arguments: Sequence[str] | None = None) -> int:
    options = parse_options(arguments)
    try:
        with predictable_signals(), closing(PostgresCatalog()) as catalog:
            status: int = options.run(options, catalog)
    except EXPECTED_ERRORS as error:
        # The cause is left out, because it can hold names, SQL or connection details.
        tell(f"verisql: {error}\n")
        return NOT_FINISHED
    return status


def analyze(options: argparse.Namespace, catalog: PostgresCatalog) -> int:
    analyze_query = AnalyzeQuery(read_query, catalog.read_table, LeanChecker().check)
    analysis = analyze_query.analyze(read_query_file(options.query_file))
    print_report(describe(analysis))
    if options.save is not None:
        return save(analysis, options.save)
    return exit_status(analysis)


def save(analysis: Analysis, path: Path) -> int:
    """Warn scripts when nothing was saved, or they could go on with an older file."""
    if not isinstance(analysis, Proven):
        print_report(f"\n{NOTHING_SAVED}")
        return NOT_FINISHED
    save_evidence(path, evidence_of(analysis))
    print_report(f"\n{SAVED}")
    return FINISHED


def replay(options: argparse.Namespace, catalog: PostgresCatalog) -> int:
    if options.speed is not None:
        return replay_speed(options, catalog)
    evidence = load_evidence(options.evidence_file)
    use_case = ReplayEvidence(read_query, catalog.read_table, LeanChecker().check)
    check = use_case.replay_on_current_table if options.check_table else use_case.replay
    result = check(evidence)
    print_report(describe_replay(result))
    return exit_status(result)


def replay_speed(options: argparse.Namespace, catalog: PostgresCatalog) -> int:
    evidence, speed = load_evidence(options.evidence_file), load_speed(options.speed)
    replay_evidence = ReplayEvidence(read_query, catalog.read_table, LeanChecker().check)
    use_case = ReplaySpeed(replay_evidence.replay, fingerprint, SpeedPolicy())
    result = use_case.replay_times(evidence, speed)
    print_report(describe_saved_speed(result))
    return exit_status(result)


def measure(options: argparse.Namespace, catalog: PostgresCatalog) -> int:
    if options.save is not None:
        require_free_place(options.save)
    evidence = load_evidence(options.evidence_file)
    replay_evidence = ReplayEvidence(read_query, catalog.read_table, LeanChecker().check)
    use_case = MeasureSpeed(replay_evidence.replay, run_in_container, SpeedPolicy())
    result = use_case.measure(evidence)
    print_report(describe_speed(result))
    if options.save is not None and not save_times(result, evidence, options.save):
        return NOT_FINISHED
    return exit_status(result)


def save_times(result: SpeedResult, evidence: Evidence, path: Path) -> bool:
    if not isinstance(result, MeasuredChange):
        print_report(f"\n{NO_TIMES_SAVED}")
        return False
    save_speed(path, speed_evidence_of(result, fingerprint(evidence)))
    print_report(f"\n{TIMES_SAVED}")
    return True


def run_in_container(experiment: Experiment) -> tuple[Observation, ...] | NotMeasured:
    container = ThrowawayContainer(find_local_docker())
    try:
        with container:
            return PostgresLaboratory(container, show_progress).run(experiment)
    finally:
        clear_progress()
        if container.stayed_behind:
            tell(f"{CONTAINER_STAYED}\n")


def show_progress(number: int, total: int) -> None:
    if is_watched():
        tell(f"\rMeasuring in test table {number} of {total}")


def clear_progress() -> None:
    if is_watched():
        tell("\r\x1b[K")


def is_watched() -> bool:
    return sys.stderr is not None and sys.stderr.isatty()


def tell(text: str) -> None:
    """Write to the error output if possible. A failure there must not replace the real result.

    It would also make Python print the hidden cause of an error.
    """
    if sys.stderr is None:
        return
    try:
        print(text, end="", file=sys.stderr, flush=True)
    except OSError:
        discard_unwritten(sys.stderr)


def discard_unwritten(stream: TextIO) -> None:
    """Python would try to write the rest once more when it ends, and fail in its own way."""
    with suppress(OSError):
        os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())


def exit_status(result: Analysis | CheckedPair | SpeedResult | UnusableTimes) -> int:
    """Warn scripts when a change is not proven, or no longer, or its speed is unclear."""
    outcome = result.verdict if isinstance(result, MeasuredChange) else result
    is_warning = isinstance(outcome, NotProven | NotMeasured | UnusableTimes | Unclear)
    return NOT_FINISHED if is_warning else FINISHED


@contextmanager
def predictable_signals() -> Iterator[None]:
    """End through an exception when stopped, so that the connection and the checker are closed.

    Whoever started VeriSQL may have chosen to ignore SIGCHLD. The exit status of the checker would
    then be lost, and Python would report a success.
    """
    handlers = {number: signal.signal(number, exit_on_signal) for number in STOP_SIGNALS}
    handlers[signal.SIGCHLD] = signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    try:
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)


def exit_on_signal(number: int, _frame: FrameType | None) -> NoReturn:
    for further in STOP_SIGNALS:
        signal.signal(further, signal.SIG_IGN)  # so that the cleanup can finish
    sys.exit(128 + number)


def print_report(report: str) -> None:
    """Write characters that the terminal cannot show as codes, such as \\xe9."""
    if sys.stdout is None:
        raise ReportError("The report could not be written.")
    encoding = sys.stdout.encoding
    try:
        print(report.encode(encoding, "backslashreplace").decode(encoding), end="", flush=True)
    except OSError as error:
        discard_unwritten(sys.stdout)
        raise ReportError("The report could not be written.") from error


def parse_options(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = PrivateArgumentParser(
        prog="verisql",
        description="Find unnecessary work in a PostgreSQL query. VeriSQL never runs the query on "
        "your server.",
        epilog="VeriSQL connects like psql, for example with PGHOST, PGDATABASE and PGUSER.",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    add_analyze(commands.add_parser("analyze", help="look for an unnecessary DISTINCT"))
    add_replay(commands.add_parser("replay", help="check saved evidence again"))
    add_measure(commands.add_parser("measure", help="find out from how many rows it saves time"))
    return parser.parse_args(arguments)


def add_analyze(command: argparse.ArgumentParser) -> None:
    command.set_defaults(run=analyze)
    command.add_argument("query_file", type=Path, metavar="FILE", help="a file with one query")
    command.add_argument(
        "--save", type=Path, metavar="FILE", help="save the evidence of a proven change here"
    )


def add_replay(command: argparse.ArgumentParser) -> None:
    command.set_defaults(run=replay)
    command.add_argument("evidence_file", type=Path, metavar="FILE", help="saved evidence")
    also = command.add_mutually_exclusive_group()
    also.add_argument(
        "--speed", type=Path, metavar="FILE", help="also work out the result of saved measurements"
    )
    also.add_argument(
        "--check-table",
        action="store_true",
        help="also compare the table with the one on the server",
    )


def add_measure(command: argparse.ArgumentParser) -> None:
    command.set_defaults(run=measure)
    command.description = (
        "Time both queries of a proven change on made-up tables, in a throwaway PostgreSQL "
        "server on this computer. Needs Docker and takes one to two minutes."
    )
    command.add_argument("evidence_file", type=Path, metavar="FILE", help="saved evidence")
    command.add_argument("--save", type=Path, metavar="FILE", help="save the measurements here")


def read_query_file(path: Path) -> str:
    """Read the text exactly as it is. One extra character is enough to see that it is too long."""
    try:
        with path.open(encoding="utf-8", newline="") as file:
            return file.read(LONGEST_TEXT + 1)
    except (OSError, UnicodeDecodeError) as error:
        raise QueryFileError("The query file could not be read as UTF-8 text.") from error
