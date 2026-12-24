"""The `verisql` command."""

import argparse
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import NoReturn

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
from verisql.cli.signals import predictable_signals
from verisql.cli.speed_report import (
    NO_TIMES_SAVED,
    TIMES_SAVED,
    describe_saved_speed,
    describe_speed,
)
from verisql.cli.terminal import ReportError, clear_progress, print_report, show_progress, tell
from verisql.domain.experiment import Experiment, NoExperiment
from verisql.domain.query import LONGEST_TEXT
from verisql.domain.refusal import Unsupported
from verisql.domain.rewrite import CheckedPair, KeyNotReturned, NoDistinct, NotProven
from verisql.domain.speed import NotMeasured, Observation, SpeedPolicy, Unclear

FINISHED = 0  # a refusal is a result too
NOT_FINISHED = 1  # argparse uses 2 for a wrong command

CONTAINER_STAYED = "verisql: The test server may still be there. Remove it with `{command}`.\n"


class QueryFileError(Exception):
    """The file with the query cannot be used."""


class PrivateArgumentParser(argparse.ArgumentParser):
    """Explains a wrong command without repeating it, because it can hold SQL or a password."""

    def error(self, message: str) -> NoReturn:  # noqa: ARG002 - the message repeats the command
        super().error("This command is not complete or not known. Add --help to see how to use it.")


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


def evidence_replay(catalog: PostgresCatalog) -> ReplayEvidence:
    return ReplayEvidence(read_query, catalog.read_table, LeanChecker().check)


def replay(options: argparse.Namespace, catalog: PostgresCatalog) -> int:
    if options.speed is not None:
        return replay_speed(options, catalog)
    evidence = load_evidence(options.evidence_file)
    use_case = evidence_replay(catalog)
    check = use_case.replay_on_current_table if options.check_table else use_case.replay
    result = check(evidence)
    print_report(describe_replay(result))
    return exit_status(result)


def replay_speed(options: argparse.Namespace, catalog: PostgresCatalog) -> int:
    evidence, speed = load_evidence(options.evidence_file), load_speed(options.speed)
    use_case = ReplaySpeed(evidence_replay(catalog).replay, fingerprint, SpeedPolicy())
    result = use_case.replay_times(evidence, speed)
    print_report(describe_saved_speed(result))
    return exit_status(result)


def measure(options: argparse.Namespace, catalog: PostgresCatalog) -> int:
    if options.save is not None:
        require_free_place(options.save)
    evidence = load_evidence(options.evidence_file)
    use_case = MeasureSpeed(evidence_replay(catalog).replay, run_in_container, SpeedPolicy())
    result = use_case.measure(evidence)
    if options.save is not None:
        return save_and_report(result, evidence, options.save)
    print_report(describe_speed(result))
    return exit_status(result)


def save_and_report(result: SpeedResult, evidence: Evidence, path: Path) -> int:
    """Save first, so that a broken output cannot cost the measurements."""
    report = describe_speed(result)
    if not isinstance(result, MeasuredChange):
        print_report(f"{report}\n{NO_TIMES_SAVED}")
        return NOT_FINISHED
    try:
        save_speed(path, speed_evidence_of(result, fingerprint(evidence)))
    except PrivateFileError:
        print_report(report)
        raise
    print_report(f"{report}\n{TIMES_SAVED}")
    return exit_status(result)


def run_in_container(experiment: Experiment) -> tuple[Observation, ...] | NotMeasured:
    container = ThrowawayContainer(find_local_docker())
    try:
        with container:
            return PostgresLaboratory(container, show_progress).run(experiment)
    finally:
        try:
            clear_progress()
        finally:  # also if someone stops VeriSQL just now
            if container.stayed_behind:
                tell(CONTAINER_STAYED.format(command=container.removal_command))


def exit_status(result: Analysis | CheckedPair | SpeedResult | UnusableTimes) -> int:
    """Warn scripts when a change is not proven, or no longer, or its speed is unclear."""
    match result:
        case NotProven() | NotMeasured() | UnusableTimes() | MeasuredChange(verdict=Unclear()):
            return NOT_FINISHED
        case Proven() | CheckedPair() | MeasuredChange():
            return FINISHED
        case Unsupported() | NoDistinct() | KeyNotReturned() | NoExperiment():
            return FINISHED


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
