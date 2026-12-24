"""The `verisql` command."""

import argparse
import signal
import sys
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from types import FrameType
from typing import NoReturn

from verisql.adapters.lean_checker import CheckerError, LeanChecker
from verisql.adapters.postgres_catalog import CatalogError, PostgresCatalog
from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import Analysis, AnalyzeQuery
from verisql.cli.report import describe
from verisql.domain.query import LONGEST_TEXT
from verisql.domain.rewrite import NotProven

FINISHED = 0  # a refusal is a result too
NOT_FINISHED = 1  # argparse uses 2 for a wrong command

STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class QueryFileError(Exception):
    """The file with the query cannot be used."""


class PrivateArgumentParser(argparse.ArgumentParser):
    """Explains a wrong command without repeating it, because it can hold SQL or a password."""

    def error(self, message: str) -> NoReturn:  # noqa: ARG002 - the message repeats the command
        super().error("This command is not complete or not known. Add --help to see how to use it.")


def main(arguments: Sequence[str] | None = None) -> int:
    options = parse_options(arguments)
    try:
        with predictable_signals(), closing(PostgresCatalog()) as catalog:
            analyze_query = AnalyzeQuery(read_query, catalog.read_table, LeanChecker().check)
            analysis = analyze_query.analyze(read_query_file(options.query_file))
    except (QueryFileError, CatalogError, CheckerError) as error:
        # The cause is left out, because it can hold names, SQL or connection details.
        print(f"verisql: {error}", file=sys.stderr)
        return NOT_FINISHED
    print_report(describe(analysis))
    return exit_status(analysis)


def exit_status(analysis: Analysis) -> int:
    """Warn scripts when VeriSQL had a suggestion but could not prove it."""
    return NOT_FINISHED if isinstance(analysis, NotProven) else FINISHED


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
    print(report.encode(encoding, "backslashreplace").decode(encoding), end="")


def parse_options(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = PrivateArgumentParser(
        prog="verisql",
        description="Find unnecessary work in a PostgreSQL query. VeriSQL never runs the query.",
        epilog="VeriSQL connects like psql, for example with PGHOST, PGDATABASE and PGUSER.",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    analyze = commands.add_parser("analyze", help="look for an unnecessary DISTINCT")
    analyze.add_argument("query_file", type=Path, metavar="FILE", help="a file with one query")
    return parser.parse_args(arguments)


def read_query_file(path: Path) -> str:
    """Read the text exactly as it is. One extra character is enough to see that it is too long."""
    try:
        with path.open(encoding="utf-8", newline="") as file:
            return file.read(LONGEST_TEXT + 1)
    except (OSError, UnicodeDecodeError) as error:
        raise QueryFileError("The query file could not be read as UTF-8 text.") from error
