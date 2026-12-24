"""Checks when VeriSQL proposes to remove DISTINCT."""

import pytest

from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.rewrite import (
    Candidate,
    KeyNotReturned,
    NoDistinct,
    propose_without_distinct,
)

HOLDINGS = TableName("demo", "holdings")
KEY = ("account_id", "asset_id")


@pytest.mark.parametrize(
    "columns",
    [
        pytest.param(("account_id", "asset_id"), id="only the key"),
        pytest.param(("units", "asset_id", "account_id"), id="key in another order"),
    ],
)
@pytest.mark.parametrize("condition", [None, ColumnEquals("account_id", 7)])
def test_proposes_the_same_query_without_distinct(
    columns: tuple[str, ...], condition: ColumnEquals | None
) -> None:
    query = Query(Repeats.REMOVE, columns, HOLDINGS, condition)

    assert propose_without_distinct(query, KEY) == Candidate(
        original=query,
        suggested=Query(Repeats.KEEP, columns, HOLDINGS, condition),
        key=KEY,
    )


@pytest.mark.parametrize(
    ("columns", "missing"),
    [
        (("account_id", "units"), ("asset_id",)),
        (("units",), ("account_id", "asset_id")),
    ],
)
def test_q02_names_the_key_columns_that_are_not_returned(
    columns: tuple[str, ...], missing: tuple[str, ...]
) -> None:
    query = Query(Repeats.REMOVE, columns, HOLDINGS)

    assert propose_without_distinct(query, KEY) == KeyNotReturned(query, missing)


def test_filter_does_not_replace_a_key_column() -> None:
    query = Query(Repeats.REMOVE, ("asset_id",), HOLDINGS, ColumnEquals("account_id", 7))

    assert propose_without_distinct(query, KEY) == KeyNotReturned(query, ("account_id",))


def test_needs_a_key() -> None:
    with pytest.raises(ValueError, match="primary key"):
        propose_without_distinct(Query(Repeats.REMOVE, ("units",), HOLDINGS), key=())


def test_proposes_nothing_without_distinct() -> None:
    query = Query(Repeats.KEEP, KEY, HOLDINGS)

    assert propose_without_distinct(query, KEY) == NoDistinct(query)
