"""Matches a query with its table, in the shape the Lean proof uses (lean/VeriSQL).

The proof names columns by position, counting only the columns that the query or the primary key
uses. The same position can therefore mean another column in another query, so a bound query also
keeps the names. Two bound queries are equal only if they mean the same.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import ColumnFacts, TableFacts, find_table_refusal


@dataclass(frozen=True)
class BoundTable:
    name: TableName
    columns: tuple[str, ...]
    """The used columns, in the order of the table. All are integers that are never NULL."""
    primary_key: tuple[int, ...]


@dataclass(frozen=True)
class PositionEquals:
    """The condition `column = value`."""

    column: int
    value: int


@dataclass(frozen=True)
class BoundQuery:
    table: BoundTable
    repeats: Repeats
    columns: tuple[int, ...]
    filter: PositionEquals | None


def bind_query(query: Query, table: TableFacts) -> BoundQuery | Unsupported:
    if table.name != query.table:
        raise ValueError("The facts describe another table.")
    used = names_in_query(query) + names_in_key(table)
    refusal = find_table_refusal(table) or find_column_refusal(used, table)
    if refusal is not None:
        return refusal
    columns = tuple(column.name for column in table.columns if column.name in used)
    return BoundQuery(
        BoundTable(table.name, columns, positions_of(names_in_key(table), columns)),
        query.repeats,
        positions_of(query.columns, columns),
        bind_filter(query.filter, columns),
    )


def bind_filter(condition: ColumnEquals | None, columns: tuple[str, ...]) -> PositionEquals | None:
    if condition is None:
        return None
    return PositionEquals(columns.index(condition.column), condition.value)


def names_in_query(query: Query) -> tuple[str, ...]:
    return query.columns + ((query.filter.column,) if query.filter else ())


def names_in_key(table: TableFacts) -> tuple[str, ...]:
    return table.primary_key.columns if table.primary_key else ()


def positions_of(names: Iterable[str], columns: tuple[str, ...]) -> tuple[int, ...]:
    return tuple(columns.index(name) for name in names)


def find_column_refusal(names: Iterable[str], table: TableFacts) -> Unsupported | None:
    """Return the first reason to refuse one of these columns, or None if all are supported."""
    columns = {column.name: column for column in table.columns}
    for name in names:
        reason = find_column_problem(columns.get(name))
        if reason is not None:
            return Unsupported(reason, name)
    return None


def find_column_problem(column: ColumnFacts | None) -> Reason | None:
    if column is None:
        return Reason.COLUMN_NOT_FOUND
    if not column.works_unquoted:
        return Reason.NAME_NEEDS_QUOTES
    if not column.is_integer:
        return Reason.COLUMN_NOT_INTEGER
    return None if column.is_required else Reason.COLUMN_CAN_BE_NULL
