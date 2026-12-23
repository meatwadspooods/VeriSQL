"""The one form of query VeriSQL supports, as defined in docs/contract.md.

These records check their own values and types. Not every query comes from the SQL reader, and a
wrong value could silently change the SQL that PostgreSQL runs.
"""

from dataclasses import dataclass
from enum import Enum

KEYWORDS = frozenset({"select", "distinct", "from", "where"})
LONGEST_NAME = 63  # PostgreSQL silently shortens longer names, which could match another table
LARGEST_INTEGER = 2_147_483_647
LONGEST_TEXT = 64 * 1024  # characters


class QueryTooLongError(ValueError):
    """VeriSQL could not read back the SQL it would write for this query."""


class Repeats(Enum):
    """What a query does with repeated rows. REMOVE is SQL's DISTINCT."""

    KEEP = "keep"
    REMOVE = "remove"


@dataclass(frozen=True)
class TableName:
    schema: str
    name: str

    def __post_init__(self) -> None:
        require_plain_name("schema", self.schema)
        require_plain_name("table", self.name)

    def to_sql(self) -> str:
        return f"{self.schema}.{self.name}"


@dataclass(frozen=True)
class ColumnEquals:
    """The condition `column = value`."""

    column: str
    value: int

    def __post_init__(self) -> None:
        require_plain_name("column", self.column)
        if not is_supported_integer(self.value):
            raise ValueError(f"The value must be a whole number from 0 to {LARGEST_INTEGER}.")

    def to_sql(self) -> str:
        return f"{self.column} = {self.value}"


@dataclass(frozen=True)
class Query:
    repeats: Repeats
    columns: tuple[str, ...]
    table: TableName
    filter: ColumnEquals | None = None

    def __post_init__(self) -> None:
        self._require_types()
        for column in self.columns:
            require_plain_name("column", column)
        if not self.columns:
            raise ValueError("A query must return at least one column.")
        if len(set(self.columns)) < len(self.columns):
            raise ValueError("A query cannot return a column twice.")
        if len(self.to_sql()) > LONGEST_TEXT:
            raise QueryTooLongError(f"The query is too long: over {LONGEST_TEXT} characters.")

    def _require_types(self) -> None:
        require_type("query", self, Query)
        require_type("repeats", self.repeats, Repeats)
        require_type("columns", self.columns, tuple)  # a list could change after this check
        require_type("table", self.table, TableName)
        if self.filter is not None:
            require_type("filter", self.filter, ColumnEquals)

    def to_sql(self) -> str:
        """Write the query so that equal queries always give the same text."""
        distinct = "DISTINCT " if self.repeats is Repeats.REMOVE else ""
        where = f" WHERE {self.filter.to_sql()}" if self.filter else ""
        return f"SELECT {distinct}{', '.join(self.columns)} FROM {self.table.to_sql()}{where}"


def require_type(part: str, value: object, expected: type) -> None:
    if type(value) is not expected:  # a subclass could be written into SQL as something else
        raise ValueError(f"The {part} must be a {expected.__name__}.")


def require_plain_name(kind: str, name: str) -> None:
    if not is_plain_name(name):
        # The name itself is private, so the message leaves it out.
        raise ValueError(f"The {kind} name is not a plain lowercase name.")


def is_plain_name(name: str) -> bool:
    """Whether the name fits VeriSQL's SQL without quotes.

    Only PostgreSQL knows all of its own special words, such as `user`. Those are checked when the
    query is matched with its table.
    """
    if type(name) is not str:  # a subclass could be written into SQL as another name
        return False
    has_plain_characters = name.isascii() and name.isidentifier() and name == name.lower()
    return has_plain_characters and len(name) <= LONGEST_NAME and name not in KEYWORDS


def is_supported_integer(value: int) -> bool:
    # Python also counts True as an integer, and it would be written as "True".
    return type(value) is int and 0 <= value <= LARGEST_INTEGER
