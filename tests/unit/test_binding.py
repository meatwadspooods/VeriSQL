"""Checks how a query is matched with its table, without a database."""

from dataclasses import replace
from typing import Any

import pytest
import table_facts
from table_facts import ACCOUNT, ASSET, KEY, UNITS

from verisql.domain.binding import BoundColumnEquals, BoundQuery, BoundTable, bind_query
from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported

HOLDINGS = table_facts.HOLDINGS.name
TABLE = replace(
    table_facts.HOLDINGS,
    columns=(
        replace(UNITS, name="note", is_integer=False, is_required=False, works_unquoted=False),
        ACCOUNT,
        ASSET,
        replace(UNITS, name="price"),
        UNITS,
    ),
    # Declared in the other order than the columns.
    primary_key=replace(KEY, columns=("asset_id", "account_id")),
)


def test_binds_columns_to_positions_among_the_used_columns() -> None:
    query = Query(Repeats.REMOVE, ("units", "account_id"), HOLDINGS, ColumnEquals("asset_id", 7))

    assert bind_query(query, TABLE) == BoundQuery(
        BoundTable(HOLDINGS, ("account_id", "asset_id", "units"), primary_key=(1, 0)),
        Repeats.REMOVE,
        columns=(2, 0),
        filter=BoundColumnEquals(1, 7),
    )


def test_keeps_column_that_only_the_filter_uses() -> None:
    query = Query(Repeats.KEEP, ("units",), HOLDINGS, ColumnEquals("price", 0))

    assert bind_query(query, TABLE) == BoundQuery(
        BoundTable(HOLDINGS, ("account_id", "asset_id", "price", "units"), primary_key=(1, 0)),
        Repeats.KEEP,
        columns=(3,),
        filter=BoundColumnEquals(2, 0),
    )


def test_keeps_filter_on_returned_column() -> None:
    query = Query(Repeats.REMOVE, ("units", "asset_id"), HOLDINGS, ColumnEquals("units", 7))

    assert bind_query(query, TABLE) == BoundQuery(
        BoundTable(HOLDINGS, ("account_id", "asset_id", "units"), primary_key=(1, 0)),
        Repeats.REMOVE,
        columns=(2, 1),
        filter=BoundColumnEquals(2, 7),
    )


def test_adds_no_filter() -> None:
    query = Query(Repeats.REMOVE, ("account_id", "asset_id"), HOLDINGS)

    assert bind_query(query, TABLE) == BoundQuery(
        BoundTable(HOLDINGS, ("account_id", "asset_id"), primary_key=(1, 0)),
        Repeats.REMOVE,
        columns=(0, 1),
        filter=None,
    )


@pytest.mark.parametrize("condition", [None, ColumnEquals("asset_id", 7)])
def test_bound_query_can_be_written_as_the_same_query(condition: ColumnEquals | None) -> None:
    query = Query(Repeats.REMOVE, ("units", "account_id"), HOLDINGS, condition)
    bound = bind_query(query, TABLE)

    assert isinstance(bound, BoundQuery)
    assert bound.to_query() == query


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


@pytest.mark.parametrize("other", [TableName("demo", "other"), TableName("other", "holdings")])
def test_rejects_facts_about_another_table(other: TableName) -> None:
    query = Query(Repeats.KEEP, ("units",), other)

    with pytest.raises(ValueError, match="another table"):
        bind_query(query, TABLE)
