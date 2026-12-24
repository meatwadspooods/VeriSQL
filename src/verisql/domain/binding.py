"""Matches a query with its table, in the shape the Lean proof uses (lean/VeriSQL).

The proof names columns by position, counting only the columns that the query or the primary key
uses. The same position can therefore mean another column in another query, so a bound query also
keeps the names. Two bound queries are equal only if they mean the same.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.refusal import Unsupported
from verisql.domain.table import (
    TableFacts,
    find_column_refusal,
    find_table_refusal,
    names_in_key,
)


@dataclass(frozen=True)
class BoundTable:
    name: TableName
    columns: tuple[str, ...]
    """The used columns, in the order of the table. All are integers that are never NULL."""
    primary_key: tuple[int, ...]

    @property
    def key_names(self) -> tuple[str, ...]:
        return tuple(self.columns[position] for position in self.primary_key)


@dataclass(frozen=True)
class BoundColumnEquals:
    """The condition `column = value`, where the column is a position in the bound table."""

    column: int
    value: int


@dataclass(frozen=True)
class BoundQuery:
    table: BoundTable
    repeats: Repeats
    columns: tuple[int, ...]
    filter: BoundColumnEquals | None

    def to_query(self) -> Query:
        """Replace the positions by the names they stand for."""
        names = self.table.columns
        condition = (
            ColumnEquals(names[self.filter.column], self.filter.value) if self.filter else None
        )
        return Query(
            self.repeats, tuple(names[place] for place in self.columns), self.table.name, condition
        )


def bind_query(query: Query, table: TableFacts) -> BoundQuery | Unsupported:
    if table.name != query.table:
        raise ValueError("The facts describe another table.")
    refusal = find_table_refusal(table) or find_column_refusal(names_in_query(query), table)
    if refusal is not None:
        return refusal
    used = names_in_query(query) + names_in_key(table)
    columns = tuple(column.name for column in table.columns if column.name in used)
    return BoundQuery(
        BoundTable(table.name, columns, positions_of(names_in_key(table), columns)),
        query.repeats,
        positions_of(query.columns, columns),
        bind_filter(query.filter, columns),
    )


def bind_filter(
    condition: ColumnEquals | None, columns: tuple[str, ...]
) -> BoundColumnEquals | None:
    if condition is None:
        return None
    return BoundColumnEquals(columns.index(condition.column), condition.value)


def names_in_query(query: Query) -> tuple[str, ...]:
    return query.columns + ((query.filter.column,) if query.filter else ())


def positions_of(names: Iterable[str], columns: tuple[str, ...]) -> tuple[int, ...]:
    return tuple(columns.index(name) for name in names)
