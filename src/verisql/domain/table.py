"""What PostgreSQL guarantees about a table, and which tables VeriSQL can reason about.

The proof relies on the primary key preventing repeated rows. Every rule here refuses a table for
which that could be untrue, or which docs/contract.md leaves out. The same goes for columns.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from verisql.domain.query import TableName
from verisql.domain.refusal import Reason, Unsupported


@dataclass(frozen=True)
class ColumnFacts:
    name: str
    is_integer: bool
    is_required: bool
    """PostgreSQL has checked for every row that the column is not NULL."""
    is_generated: bool
    works_unquoted: bool
    """PostgreSQL would write the name without quotes. A bare `user` is the current role."""


@dataclass(frozen=True)
class PrimaryKeyFacts:
    columns: tuple[str, ...]
    is_enforced: bool
    is_valid: bool
    can_be_postponed: bool
    uses_periods: bool

    def __post_init__(self) -> None:
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("A key cannot repeat a column.")


@dataclass(frozen=True)
class TableFacts:
    name: TableName
    is_ordinary: bool
    """Not a view, a partitioned table or anything else that can be read like a table."""
    is_permanent: bool
    uses_standard_storage: bool
    has_parent: bool
    has_children: bool
    has_row_security: bool
    works_unquoted: bool
    columns: tuple[ColumnFacts, ...]
    primary_key: PrimaryKeyFacts | None

    def __post_init__(self) -> None:
        # Otherwise one column could be checked, and the proof could be about the other.
        if len({column.name for column in self.columns}) != len(self.columns):
            raise ValueError("Two columns cannot share a name.")


def find_table_refusal(table: TableFacts) -> Unsupported | None:
    """Return the first reason to refuse the table, or None if VeriSQL can reason about it."""
    reason = find_table_problem(table) or find_key_problem(table.primary_key)
    if reason is not None:
        return Unsupported(reason, table.name.to_sql())
    return find_generated_column_refusal(table) or find_column_refusal(names_in_key(table), table)


def find_table_problem(table: TableFacts) -> Reason | None:
    if not table.works_unquoted:
        return Reason.NAME_NEEDS_QUOTES
    if not (table.is_ordinary and table.is_permanent and table.uses_standard_storage):
        return Reason.NOT_AN_ORDINARY_TABLE
    if table.has_parent or table.has_children:
        return Reason.HAS_RELATED_TABLES
    return Reason.HAS_ROW_SECURITY if table.has_row_security else None


def find_key_problem(key: PrimaryKeyFacts | None) -> Reason | None:
    if key is None or not key.columns:
        return Reason.NO_PRIMARY_KEY
    if key.can_be_postponed:
        return Reason.KEY_CAN_BE_POSTPONED
    if key.uses_periods:
        return Reason.KEY_USES_PERIODS
    return None if key.is_enforced and key.is_valid else Reason.KEY_NOT_CHECKED


def find_generated_column_refusal(table: TableFacts) -> Unsupported | None:
    generated = [column.name for column in table.columns if column.is_generated]
    return Unsupported(Reason.COLUMN_IS_GENERATED, generated[0]) if generated else None


def names_in_key(table: TableFacts) -> tuple[str, ...]:
    return table.primary_key.columns if table.primary_key else ()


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
