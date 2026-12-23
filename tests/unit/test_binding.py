"""Checks how a query is matched with its table, without a database."""

from dataclasses import replace
from typing import Any

import pytest

from verisql.domain.binding import BoundQuery, BoundTable, PositionEquals, bind_query
from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import ColumnFacts, PrimaryKeyFacts, TableFacts

INTEGER = ColumnFacts(
    "note", is_integer=True, is_required=True, is_generated=False, works_unquoted=True
)
HOLDINGS = TableName("demo", "holdings")
TABLE = TableFacts(
    HOLDINGS,
    is_ordinary=True,
    is_permanent=True,
    uses_standard_storage=True,
    has_parent=False,
    has_children=False,
    has_row_security=False,
    works_unquoted=True,
    columns=(
        replace(INTEGER, name="note", is_integer=False, is_required=False, works_unquoted=False),
        replace(INTEGER, name="account_id"),
        replace(INTEGER, name="asset_id"),
        replace(INTEGER, name="price"),
        replace(INTEGER, name="units"),
    ),
    primary_key=PrimaryKeyFacts(
        ("asset_id", "account_id"),  # declared in the other order than the columns
        is_enforced=True,
        is_valid=True,
        can_be_postponed=False,
        uses_periods=False,
    ),
)


def test_binds_columns_to_positions_among_the_used_columns() -> None:
    query = Query(Repeats.REMOVE, ("units", "account_id"), HOLDINGS, ColumnEquals("asset_id", 7))

    assert bind_query(query, TABLE) == BoundQuery(
        BoundTable(HOLDINGS, ("account_id", "asset_id", "units"), primary_key=(1, 0)),
        Repeats.REMOVE,
        columns=(2, 0),
        filter=PositionEquals(1, 7),
    )


def test_keeps_column_that_only_the_filter_uses() -> None:
    query = Query(Repeats.KEEP, ("units",), HOLDINGS, ColumnEquals("price", 0))

    assert bind_query(query, TABLE) == BoundQuery(
        BoundTable(HOLDINGS, ("account_id", "asset_id", "price", "units"), primary_key=(1, 0)),
        Repeats.KEEP,
        columns=(3,),
        filter=PositionEquals(2, 0),
    )


def test_same_positions_in_another_column_or_table_are_not_equal() -> None:
    other = TableName("demo", "old_holdings")
    units = bind_query(Query(Repeats.KEEP, ("units",), HOLDINGS), TABLE)
    price = bind_query(Query(Repeats.KEEP, ("price",), HOLDINGS), TABLE)
    old_units = bind_query(Query(Repeats.KEEP, ("units",), other), replace(TABLE, name=other))

    assert isinstance(units, BoundQuery)
    assert isinstance(price, BoundQuery)
    assert isinstance(old_units, BoundQuery)
    assert units.columns == price.columns == old_units.columns
    assert len({units, price, old_units}) == 3


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"is_integer": False}, Reason.COLUMN_NOT_INTEGER),
        ({"is_required": False}, Reason.COLUMN_CAN_BE_NULL),
        ({"works_unquoted": False}, Reason.NAME_NEEDS_QUOTES),
    ],
)
@pytest.mark.parametrize(
    "name",
    [
        pytest.param("units", id="returned"),
        pytest.param("price", id="in the filter"),
        pytest.param("asset_id", id="only in the key"),
    ],
)
def test_refuses_unsupported_column(name: str, change: dict[str, Any], reason: Reason) -> None:
    columns = tuple(
        replace(column, **change) if column.name == name else column for column in TABLE.columns
    )
    query = Query(Repeats.REMOVE, ("units", "account_id"), HOLDINGS, ColumnEquals("price", 7))

    assert bind_query(query, replace(TABLE, columns=columns)) == Unsupported(reason, name)


@pytest.mark.parametrize(
    "query",
    [
        Query(Repeats.KEEP, ("units", "missing"), HOLDINGS),
        Query(Repeats.KEEP, ("units",), HOLDINGS, ColumnEquals("missing", 7)),
    ],
)
def test_refuses_missing_column(query: Query) -> None:
    assert bind_query(query, TABLE) == Unsupported(Reason.COLUMN_NOT_FOUND, "missing")


def test_refuses_unsupported_table() -> None:
    query = Query(Repeats.KEEP, ("units",), HOLDINGS)

    assert bind_query(query, replace(TABLE, primary_key=None)) == Unsupported(
        Reason.NO_PRIMARY_KEY, "demo.holdings"
    )


def test_rejects_facts_about_another_table() -> None:
    query = Query(Repeats.KEEP, ("units",), TableName("demo", "old_holdings"))

    with pytest.raises(ValueError, match="another table"):
        bind_query(query, TABLE)
