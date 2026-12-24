"""Checks which tables VeriSQL can reason about, without a database."""

from dataclasses import replace
from typing import Any

import pytest
from table_facts import ACCOUNT, ASSET, HOLDINGS, KEY, UNITS

from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import TableFacts, find_table_refusal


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
        (replace(HOLDINGS, primary_key=replace(KEY, columns=())), Reason.NO_PRIMARY_KEY),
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
    table = replace(HOLDINGS, columns=(ACCOUNT, ASSET, replace(UNITS, is_generated=True)))

    assert find_table_refusal(table) == Unsupported(Reason.COLUMN_IS_GENERATED, "units")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"is_integer": False}, Reason.COLUMN_NOT_INTEGER),
        ({"is_required": False}, Reason.COLUMN_CAN_BE_NULL),
        ({"works_unquoted": False}, Reason.NAME_NEEDS_QUOTES),
    ],
)
def test_names_the_unsupported_key_column(change: dict[str, Any], reason: Reason) -> None:
    table = replace(HOLDINGS, columns=(ACCOUNT, replace(ASSET, **change), UNITS))

    assert find_table_refusal(table) == Unsupported(reason, "asset_id")
