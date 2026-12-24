"""Compares what VeriSQL tells people with docs/sample-reports.md."""

import re
from pathlib import Path

import pytest

from verisql.application.analyze_query import Analysis
from verisql.cli.report import describe
from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.rewrite import Candidate, KeyNotReturned, NoDistinct

SAMPLES = (Path(__file__).parents[2] / "docs" / "sample-reports.md").read_text()
HOLDINGS = TableName("demo", "holdings")
ACCOUNT_7 = ColumnEquals("account_id", 7)
WHOLE_ROW = ("account_id", "asset_id", "units")


@pytest.mark.parametrize(
    ("number", "analysis"),
    [
        (
            1,
            KeyNotReturned(Query(Repeats.REMOVE, ("account_id", "units"), HOLDINGS), ("asset_id",)),
        ),
        (2, NoDistinct(Query(Repeats.KEEP, ("units",), HOLDINGS, ACCOUNT_7))),
        (3, Unsupported(Reason.NOT_IN_SUPPORTED_FORM, 14)),
        (
            4,
            Candidate(
                Query(Repeats.REMOVE, WHOLE_ROW, HOLDINGS, ACCOUNT_7),
                Query(Repeats.KEEP, WHOLE_ROW, HOLDINGS, ACCOUNT_7),
                key=("account_id", "asset_id"),
            ),
        ),
    ],
)
def test_report_matches_its_sample(number: int, analysis: Analysis) -> None:
    samples = re.findall(r"^```text\n(.*?)^```", SAMPLES, re.MULTILINE | re.DOTALL)

    assert describe(analysis) == samples[number - 1]


def test_names_every_missing_key_column() -> None:
    query = Query(Repeats.REMOVE, ("units",), HOLDINGS)

    assert "(account_id, asset_id)" in describe(KeyNotReturned(query, ("account_id", "asset_id")))


def test_names_the_table_that_was_refused() -> None:
    assert "Where: demo.missing\n" in describe(Unsupported(Reason.TABLE_NOT_FOUND, "demo.missing"))


def test_column_name_cannot_control_the_terminal() -> None:
    # A generated column is refused by its real name, which can hold any character.
    report = describe(Unsupported(Reason.COLUMN_IS_GENERATED, "a\x1b[2J\u202eb"))

    assert r"Where: 'a\x1b[2J\u202eb'" in report
