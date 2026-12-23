"""What PostgreSQL guarantees about a table, and which tables VeriSQL can reason about.

The proof relies on the primary key preventing repeated rows. Every rule here refuses a table for
which that could be untrue, or which docs/contract.md leaves out.
"""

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
    """PostgreSQL reads the bare name as this column. It reads `user` as the login name."""


@dataclass(frozen=True)
class PrimaryKeyFacts:
    columns: tuple[str, ...]
    is_enforced: bool
    is_valid: bool
    can_be_postponed: bool
    uses_periods: bool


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


def find_table_refusal(table: TableFacts) -> Unsupported | None:
    """Return the first reason to refuse the table, or None if VeriSQL can reason about it."""
    reason = find_table_problem(table) or find_key_problem(table.primary_key)
    if reason is not None:
        return Unsupported(reason, table.name.to_sql())
    generated = [column.name for column in table.columns if column.is_generated]
    return Unsupported(Reason.COLUMN_IS_GENERATED, generated[0]) if generated else None


def find_table_problem(table: TableFacts) -> Reason | None:
    if not table.works_unquoted:
        return Reason.NAME_NEEDS_QUOTES
    if not (table.is_ordinary and table.is_permanent and table.uses_standard_storage):
        return Reason.NOT_AN_ORDINARY_TABLE
    if table.has_parent or table.has_children:
        return Reason.HAS_RELATED_TABLES
    return Reason.HAS_ROW_SECURITY if table.has_row_security else None


def find_key_problem(key: PrimaryKeyFacts | None) -> Reason | None:
    if key is None:
        return Reason.NO_PRIMARY_KEY
    if not (key.is_enforced and key.is_valid):
        return Reason.KEY_NOT_CHECKED
    if key.can_be_postponed:
        return Reason.KEY_CAN_BE_POSTPONED
    return Reason.KEY_USES_PERIODS if key.uses_periods else None
