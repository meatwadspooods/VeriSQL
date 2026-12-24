"""The `verisql` command."""

import argparse
import os
import signal
import sys
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from types import FrameType
from typing import NoReturn

from verisql.adapters.evidence_file import EvidenceFileError, load_evidence, save_evidence
from verisql.adapters.lean_checker import CheckerError, LeanChecker
from verisql.adapters.postgres_catalog import CatalogError, PostgresCatalog
from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import Analysis, AnalyzeQuery, Proven
from verisql.application.replay_evidence import ReplayEvidence, evidence_of
from verisql.cli.report import NOTHING_SAVED, SAVED, describe, describe_replay
from verisql.domain.query import LONGEST_TEXT
from verisql.domain.rewrite import CheckedPair, NotProven

FINISHED = 0  # a refusal is a result too
NOT_FINISHED = 1  # argparse uses 2 for a wrong command

STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class QueryFileError(Exception):
    """The file with the query cannot be used."""


class PrivateArgumentParser(argparse.ArgumentParser):
    """Explains a wrong command without repeating it, because it can hold SQL or a password."""

    def error(self, message: str) -> NoReturn:  # noqa: ARG002 - the message repeats the command
        super().error("This command is not complete or not known. Add --help to see how to use it.")


class ReportError(Exception):
    """Nobody can read the report, for example because the disk is full."""


EXPECTED_ERRORS = (QueryFileError, CatalogError, CheckerError, EvidenceFileError, ReportError)


def main(arguments: Sequence[str] | None = None) -> int:
    options = parse_options(arguments)
    try:
        with predictable_signals(), closing(PostgresCatalog()) as catalog:
            status: int = options.run(options, catalog)
    except EXPECTED_ERRORS as error:
        # The cause is left out, because it can hold names, SQL or connection details.
        print(f"verisql: {error}", file=sys.stderr)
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
    evidence = load_evidence(options.evidence_file)
    use_case = ReplayEvidence(read_query, catalog.read_table, LeanChecker().check)
    check = use_case.replay_on_current_table if options.check_table else use_case.replay
    result = check(evidence)
    print_report(describe_replay(result))
    return exit_status(result)


def exit_status(result: Analysis | CheckedPair) -> int:
    """Warn scripts when a change is not proven, or no longer."""
    return NOT_FINISHED if isinstance(result, NotProven) else FINISHED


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
    sys.exit(128 + number)


def print_report(report: str) -> None:
    """Write characters that the terminal cannot show as codes, such as \\xe9."""
    encoding = sys.stdout.encoding
    try:
        print(report.encode(encoding, "backslashreplace").decode(encoding), end="", flush=True)
    except OSError as error:
        # Python would try to write the rest once more when it ends, and fail with its own message.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        raise ReportError("The report could not be written.") from error


def parse_options(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = PrivateArgumentParser(
        prog="verisql",
        description="Find unnecessary work in a PostgreSQL query. VeriSQL never runs the query.",
        epilog="VeriSQL connects like psql, for example with PGHOST, PGDATABASE and PGUSER.",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    add_analyze(commands.add_parser("analyze", help="look for an unnecessary DISTINCT"))
    add_replay(commands.add_parser("replay", help="check saved evidence again"))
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
    command.add_argument(
        "--check-table",
        action="store_true",
        help="also compare the table with the one on the server",
    )


def read_query_file(path: Path) -> str:
    """Read the text exactly as it is. One extra character is enough to see that it is too long."""
    try:
        with path.open(encoding="utf-8", newline="") as file:
            return file.read(LONGEST_TEXT + 1)
    except (OSError, UnicodeDecodeError) as error:
        raise QueryFileError("The query file could not be read as UTF-8 text.") from error
