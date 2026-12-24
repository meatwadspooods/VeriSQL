"""Compares what VeriSQL tells people with docs/sample-reports.md."""

import pytest
import table_facts
from sample_reports import sample_line_about_saving, sample_report

from verisql.application.analyze_query import Analysis, Proven
from verisql.cli.report import NOTHING_SAVED, SAVED, describe, describe_replay
from verisql.domain.binding import BoundColumnEquals, BoundQuery, BoundTable
from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.rewrite import CheckedPair, KeyNotReturned, NoDistinct, NotProven

HOLDINGS = TableName("demo", "holdings")
ACCOUNT_7 = ColumnEquals("account_id", 7)


def holdings_of_account_7(repeats: Repeats) -> BoundQuery:
    table = BoundTable(HOLDINGS, ("account_id", "asset_id", "units"), primary_key=(0, 1))
    return BoundQuery(table, repeats, columns=(0, 1, 2), filter=BoundColumnEquals(0, 7))


PAIR = CheckedPair(
    holdings_of_account_7(Repeats.REMOVE), holdings_of_account_7(Repeats.KEEP), "text", "checker"
)


@pytest.mark.parametrize(
    ("number", "analysis"),
    [
        (
            1,
            KeyNotReturned(Query(Repeats.REMOVE, ("account_id", "units"), HOLDINGS), ("asset_id",)),
        ),
        (2, NoDistinct(Query(Repeats.KEEP, ("units",), HOLDINGS, ACCOUNT_7))),
        (3, Unsupported(Reason.NOT_IN_SUPPORTED_FORM, 14)),
        (4, Proven(PAIR, table_facts.HOLDINGS)),
        (5, NotProven.STALE),
        (6, NotProven.INCONCLUSIVE),
        (7, NotProven.REJECTED),
    ],
)
def test_report_matches_its_sample(number: int, analysis: Analysis) -> None:
    assert describe(analysis) == sample_report(number)


@pytest.mark.parametrize(
    ("number", "result"),
    [
        (6, NotProven.INCONCLUSIVE),
        (8, PAIR),
        (9, Proven(PAIR, table_facts.HOLDINGS)),
        (10, NotProven.STALE),
        (11, NotProven.REJECTED),
    ],
)
def test_replay_report_matches_its_sample(
    number: int, result: CheckedPair | Proven | NotProven
) -> None:
    assert describe_replay(result) == sample_report(number)


def test_lines_about_saving_match_their_samples() -> None:
    assert (sample_line_about_saving(1), sample_line_about_saving(2)) == (SAVED, NOTHING_SAVED)


def test_names_every_missing_key_column() -> None:
    query = Query(Repeats.REMOVE, ("units",), HOLDINGS)

    assert "(account_id, asset_id)" in describe(KeyNotReturned(query, ("account_id", "asset_id")))


def test_names_the_table_that_was_refused() -> None:
    assert "Where: demo.missing\n" in describe(Unsupported(Reason.TABLE_NOT_FOUND, "demo.missing"))


def test_column_name_cannot_control_the_terminal() -> None:
    # A generated column is refused by its real name, which can hold any character.
    report = describe(Unsupported(Reason.COLUMN_IS_GENERATED, "a\x1b[2J\u202eb"))

    assert r"Where: 'a\x1b[2J\u202eb'" in report
