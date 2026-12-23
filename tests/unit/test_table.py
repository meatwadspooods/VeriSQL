"""Checks which tables VeriSQL can reason about, without a database."""

from dataclasses import replace

import pytest

from verisql.domain.query import TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import ColumnFacts, PrimaryKeyFacts, TableFacts, find_table_refusal

ACCOUNT = ColumnFacts(
    "account_id", is_integer=True, is_required=True, is_generated=False, works_unquoted=True
)
UNITS = replace(ACCOUNT, name="units")
KEY = PrimaryKeyFacts(
    ("account_id",),
    is_enforced=True,
    is_valid=True,
    can_be_postponed=False,
    uses_periods=False,
)
HOLDINGS = TableFacts(
    TableName("demo", "holdings"),
    is_ordinary=True,
    is_permanent=True,
    uses_standard_storage=True,
    has_parent=False,
    has_children=False,
    has_row_security=False,
    works_unquoted=True,
    columns=(ACCOUNT, UNITS),
    primary_key=KEY,
)


def test_accepts_ordinary_table_with_primary_key() -> None:
    assert find_table_refusal(HOLDINGS) is None


@pytest.mark.parametrize(
    ("table", "reason"),
    [
        (replace(HOLDINGS, is_ordinary=False), Reason.NOT_AN_ORDINARY_TABLE),
        (replace(HOLDINGS, is_permanent=False), Reason.NOT_AN_ORDINARY_TABLE),
        (replace(HOLDINGS, uses_standard_storage=False), Reason.NOT_AN_ORDINARY_TABLE),
        (replace(HOLDINGS, has_parent=True), Reason.HAS_RELATED_TABLES),
        (replace(HOLDINGS, has_children=True), Reason.HAS_RELATED_TABLES),
        (replace(HOLDINGS, has_row_security=True), Reason.HAS_ROW_SECURITY),
        (replace(HOLDINGS, works_unquoted=False), Reason.NAME_NEEDS_QUOTES),
        (replace(HOLDINGS, primary_key=None), Reason.NO_PRIMARY_KEY),
        (replace(HOLDINGS, primary_key=replace(KEY, is_enforced=False)), Reason.KEY_NOT_CHECKED),
        (replace(HOLDINGS, primary_key=replace(KEY, is_valid=False)), Reason.KEY_NOT_CHECKED),
        (
            replace(HOLDINGS, primary_key=replace(KEY, can_be_postponed=True)),
            Reason.KEY_CAN_BE_POSTPONED,
        ),
        (replace(HOLDINGS, primary_key=replace(KEY, uses_periods=True)), Reason.KEY_USES_PERIODS),
    ],
)
def test_refuses_table_that_could_repeat_or_hide_rows(table: TableFacts, reason: Reason) -> None:
    assert find_table_refusal(table) == Unsupported(reason, "demo.holdings")


def test_names_the_generated_column() -> None:
    table = replace(HOLDINGS, columns=(ACCOUNT, replace(UNITS, is_generated=True)))

    assert find_table_refusal(table) == Unsupported(Reason.COLUMN_IS_GENERATED, "units")
