"""Checks that a query is always valid and always written back as the same SQL."""

import pytest

from verisql.domain.query import ColumnEquals, Query, Repeats, TableName

HOLDINGS = TableName("demo", "holdings")


@pytest.mark.parametrize(
    ("query", "sql"),
    [
        pytest.param(
            Query(Repeats.KEEP, ("units",), HOLDINGS),
            "SELECT units FROM demo.holdings",
            id="one column",
        ),
        pytest.param(
            Query(Repeats.REMOVE, ("units", "account_id"), HOLDINGS),
            "SELECT DISTINCT units, account_id FROM demo.holdings",
            id="distinct columns in the order given",
        ),
        pytest.param(
            Query(Repeats.REMOVE, ("asset_id",), HOLDINGS, ColumnEquals("account_id", 7)),
            "SELECT DISTINCT asset_id FROM demo.holdings WHERE account_id = 7",
            id="filter on a column that is not returned",
        ),
    ],
)
def test_query_is_written_as_sql(query: Query, sql: str) -> None:
    assert query.to_sql() == sql


@pytest.mark.parametrize("name", ["a", "_", "_1", "account_id", "a" * 63])
def test_accepts_plain_name(name: str) -> None:
    query = Query(Repeats.KEEP, (name,), TableName(name, name), ColumnEquals(name, 0))

    assert query.to_sql() == f"SELECT {name} FROM {name}.{name} WHERE {name} = 0"


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("", id="empty"),
        pytest.param("1a", id="starts with a digit"),
        pytest.param("Units", id="uppercase"),
        pytest.param('"units"', id="quoted"),
        pytest.param("a$", id="dollar sign"),
        pytest.param("a\n", id="trailing line break"),
        pytest.param("a\u00a0b", id="non-breaking space"),
        pytest.param("größe", id="letters outside ASCII"),
        pytest.param("a; DROP TABLE demo.holdings", id="second statement"),
        pytest.param("a" * 64, id="longer than PostgreSQL keeps"),
        pytest.param("select", id="keyword select"),
        pytest.param("distinct", id="keyword distinct"),
        pytest.param("from", id="keyword from"),
        pytest.param("where", id="keyword where"),
    ],
)
def test_rejects_name_that_sql_could_read_differently(name: str) -> None:
    with pytest.raises(ValueError, match="schema name"):
        TableName(name, "holdings")
    with pytest.raises(ValueError, match="table name"):
        TableName("demo", name)
    with pytest.raises(ValueError, match="column name"):
        ColumnEquals(name, 7)
    with pytest.raises(ValueError, match="column name"):
        Query(Repeats.KEEP, ("units", name), HOLDINGS)


@pytest.mark.parametrize("value", [0, 2_147_483_647])
def test_accepts_smallest_and_largest_value(value: int) -> None:
    assert ColumnEquals("units", value).value == value


@pytest.mark.parametrize("value", [-1, 2_147_483_648, True, 7.0])
def test_rejects_value_that_is_not_a_supported_integer(value: int) -> None:
    with pytest.raises(ValueError, match="value"):
        ColumnEquals("units", value)


def test_rejects_query_without_columns() -> None:
    with pytest.raises(ValueError, match="at least one column"):
        Query(Repeats.KEEP, (), HOLDINGS)


def test_rejects_column_returned_twice() -> None:
    with pytest.raises(ValueError, match="twice"):
        Query(Repeats.KEEP, ("units", "asset_id", "units"), HOLDINGS)
