"""The one form of query VeriSQL supports, as defined in docs/contract.md.

These records check their own values and types. Not every query comes from the SQL reader, and a
wrong value could silently change the SQL that PostgreSQL runs.
"""

from dataclasses import dataclass
from enum import Enum

# The words PostgreSQL 19.0 puts in quotes when they are names. Without quotes, some mean something
# else: `SELECT user` returns the current login. A test compares this list with the server's.
SPECIAL_WORDS = frozenset(
    """
    all analyse analyze and any array as asc asymmetric authorization between bigint binary bit
    boolean both case cast char character check coalesce collate collation column concurrently
    constraint create cross current_catalog current_date current_role current_schema
    current_time current_timestamp current_user dec decimal default deferrable desc distinct do
    else end except exists extract false fetch float for foreign freeze from full grant greatest
    group grouping having ilike in initially inner inout int integer intersect interval into is
    isnull join json json_array json_arrayagg json_exists json_object json_objectagg json_query
    json_scalar json_serialize json_table json_value lateral leading least left like limit
    localtime localtimestamp merge_action national natural nchar none normalize not notnull null
    nullif numeric offset on only or order out outer overlaps overlay placing position precision
    primary real references returning right row select session_user setof similar smallint some
    substring symmetric system_user table tablesample then time timestamp to trailing treat trim
    true union unique user using values varchar variadic verbose when where window with
    xmlattributes xmlconcat xmlelement xmlexists xmlforest xmlnamespaces xmlparse xmlpi xmlroot
    xmlserialize xmltable
    """.split()  # noqa: SIM905 - a list of 164 strings would be harder to read
)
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
    """Whether PostgreSQL reads this text, without quotes, as exactly this name."""
    if type(name) is not str:  # a subclass could be written into SQL as another name
        return False
    has_plain_characters = name.isascii() and name.isidentifier() and name == name.lower()
    return has_plain_characters and len(name) <= LONGEST_NAME and name not in SPECIAL_WORDS


def is_supported_integer(value: int) -> bool:
    # Python also counts True as an integer, and it would be written as "True".
    return type(value) is int and 0 <= value <= LARGEST_INTEGER
