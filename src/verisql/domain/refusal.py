"""Why VeriSQL declines a query it cannot analyze."""

from dataclasses import dataclass
from enum import Enum


class Reason(Enum):
    # Problems in the text of the query.
    NOT_IN_SUPPORTED_FORM = "This is not part of the supported form of a query."
    TEXT_TOO_LONG = "The text is too long."
    NAME_TOO_LONG = "PostgreSQL would shorten this name."
    COLUMN_RETURNED_TWICE = "The query already returns this column."
    NUMBER_TOO_LARGE = "The number does not fit PostgreSQL's integer type."

    # Problems with the table or its columns.
    NAME_NEEDS_QUOTES = "PostgreSQL only understands this name in quotes."
    TABLE_NOT_FOUND = "PostgreSQL has no table with this name."
    NOT_AN_ORDINARY_TABLE = "Only ordinary, permanent tables are supported."
    HAS_RELATED_TABLES = "The table has a parent or child table, which its key does not cover."
    HAS_ROW_SECURITY = "Row security can hide rows from some users."
    COLUMN_IS_GENERATED = "Tables with generated columns are not supported."
    NO_PRIMARY_KEY = "The table has no primary key, so nothing prevents repeated rows."
    KEY_NOT_CHECKED = "PostgreSQL has not checked the primary key for every row."
    KEY_CAN_BE_POSTPONED = "A transaction can postpone the check of the primary key."
    KEY_USES_PERIODS = "The primary key uses WITHOUT OVERLAPS, which works differently."
    COLUMN_NOT_FOUND = "The table has no column with this name."
    COLUMN_NOT_INTEGER = "Only columns of type integer are supported."
    COLUMN_CAN_BE_NULL = "PostgreSQL does not guarantee that this column always has a value."


@dataclass(frozen=True)
class Unsupported:
    reason: Reason
    place: int | str
    """Where the problem is. In the text, this is the character where it starts, counted from 1 as
    PostgreSQL does. Otherwise it is the name of the table or column."""
