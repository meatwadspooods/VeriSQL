"""Why VeriSQL declines a query it cannot analyze."""

from dataclasses import dataclass
from enum import Enum


class Reason(Enum):
    NOT_IN_SUPPORTED_FORM = "This is not part of the supported form of a query."
    TEXT_TOO_LONG = "The text is too long."
    NAME_TOO_LONG = "PostgreSQL would shorten this name."
    COLUMN_RETURNED_TWICE = "The query already returns this column."
    NUMBER_TOO_LARGE = "The number does not fit PostgreSQL's integer type."


@dataclass(frozen=True)
class Unsupported:
    reason: Reason
    position: int
    """The character where the problem starts, counted from 1 as PostgreSQL does."""
