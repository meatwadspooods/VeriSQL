"""Checks that a query is always valid and always written back as the same SQL."""

from collections.abc import Callable
from typing import Any

import pytest

from verisql.domain.query import LONGEST_TEXT, ColumnEquals, Query, Repeats, TableName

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


class TextWrittenDifferently(str):
    """Equals the text it is made from, but would appear in SQL as another name."""

    def __format__(self, _format: str) -> str:
        return "other"


@pytest.mark.parametrize(
    ("kind", "build"),
    [
        pytest.param("schema", lambda name: TableName(name, "holdings"), id="schema"),
        pytest.param("table", lambda name: TableName("demo", name), id="table"),
        pytest.param("column", lambda name: ColumnEquals(name, 7), id="filter column"),
        pytest.param(
            "column",
            lambda name: Query(Repeats.KEEP, ("asset_id", name), HOLDINGS),
            id="returned column",
        ),
    ],
)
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
        pytest.param("user", id="current user"),
        pytest.param("current_date", id="current date"),
        pytest.param("null", id="missing value"),
        pytest.param(None, id="missing"),
        pytest.param(["units"], id="list"),
        pytest.param(TextWrittenDifferently("units"), id="text that is written differently"),
    ],
)
def test_rejects_name_that_sql_could_read_differently(
    kind: str, build: Callable[[Any], object], name: object
) -> None:
    with pytest.raises(ValueError, match=f"{kind} name"):
        build(name)


@pytest.mark.parametrize("value", [0, 2_147_483_647])
def test_accepts_smallest_and_largest_value(value: int) -> None:
    assert ColumnEquals("units", value).value == value


@pytest.mark.parametrize("value", [-1, 2_147_483_648, True, 7.0])
def test_rejects_value_that_is_not_a_supported_integer(value: int) -> None:
    with pytest.raises(ValueError, match="value"):
        ColumnEquals("units", value)


class OtherTable(TableName):
    def to_sql(self) -> str:
        return "demo.other"


class OtherFilter(ColumnEquals):
    def to_sql(self) -> str:
        return "units = 8"


def test_rejects_query_without_columns() -> None:
    with pytest.raises(ValueError, match="at least one column"):
        Query(Repeats.KEEP, (), HOLDINGS)


def test_rejects_column_returned_twice() -> None:
    with pytest.raises(ValueError, match="twice"):
        Query(Repeats.KEEP, ("units", "asset_id", "units"), HOLDINGS)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("repeats", "remove", id="repeats as text"),
        pytest.param("columns", ["units"], id="columns that can change later"),
        pytest.param("columns", "units", id="columns as text"),
        pytest.param("table", "demo.holdings", id="table as text"),
        pytest.param("table", OtherTable("demo", "holdings"), id="table written differently"),
        pytest.param("filter", OtherFilter("units", 7), id="filter written differently"),
        pytest.param("filter", {}, id="empty filter"),
        pytest.param("filter", {"column": "units", "value": 7}, id="filter as a dictionary"),
    ],
)
def test_rejects_part_of_the_wrong_type(field: str, value: object) -> None:
    parts: dict[str, Any] = {"repeats": Repeats.REMOVE, "columns": ("units",), "table": HOLDINGS}

    with pytest.raises(ValueError, match=f"{field} must be"):
        Query(**{**parts, field: value})


def test_rejects_query_that_verisql_could_not_read_back() -> None:
    columns = tuple(f"c{number:062}" for number in range(1007))
    longest = Query(Repeats.KEEP, (*columns, "a" * 62), TableName("demo", "t"))

    assert len(longest.to_sql()) == LONGEST_TEXT
    with pytest.raises(ValueError, match="too long"):
        Query(Repeats.KEEP, (*columns, "a" * 63), TableName("demo", "t"))


def test_rejects_query_that_is_written_differently() -> None:
    class OtherQuery(Query):
        def to_sql(self) -> str:
            return "SELECT DISTINCT units FROM demo.holdings"

    with pytest.raises(ValueError, match="query must be"):
        OtherQuery(Repeats.REMOVE, ("account_id", "asset_id"), HOLDINGS)
