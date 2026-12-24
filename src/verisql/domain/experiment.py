"""Plans how to measure a proven change: on made-up tables, without any real name or number.

Only the shape of the query matters for the work that DISTINCT does. So each table is a different
way in which PostgreSQL can meet that shape, and none of them imitates the real table.
"""

from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import Self

from verisql.domain.binding import BoundQuery
from verisql.domain.query import Query, TableName
from verisql.domain.rewrite import CheckedPair

LAB_TABLE = TableName("lab", "example")
MATCHING_VALUE = 0  # stands for the number in WHERE
MOST_INDEX_COLUMNS = 32  # PostgreSQL's limit
SIZES = (1_000, 2_000, 5_000, 10_000, 20_000, 50_000, 100_000)


class Method(Enum):
    """How PostgreSQL removes repeated rows."""

    PRESORTED = auto()  # rows arrive sorted from an index, so repeats are next to each other
    HASHING = auto()  # it remembers every row in memory
    SORTING = auto()  # it sorts the rows first, on disk if there are many


@dataclass(frozen=True)
class TableKind:
    name: str
    method: Method
    rows_per_match: int = 2
    """With WHERE, one of this many rows is returned."""
    unused_characters: int = 0
    """The length of a text column that the query does not use."""


PRESORTED = TableKind("rows arrive sorted", Method.PRESORTED)
IN_MEMORY = TableKind("in memory", Method.HASHING)
SORTING = TableKind("sorting", Method.SORTING)
WIDE_ROWS = TableKind("wide rows", Method.HASHING, unused_characters=400)
FEW_MATCHES = TableKind("few matches", Method.HASHING, rows_per_match=10)
KINDS = (PRESORTED, IN_MEMORY, SORTING, WIDE_ROWS, FEW_MATCHES)


@dataclass(frozen=True)
class Trial:
    """One table to measure."""

    kind: TableKind
    returned_rows: int


@dataclass(frozen=True)
class Experiment:
    original: Query
    candidate: Query
    columns: tuple[str, ...]
    key: tuple[str, ...]
    trials: tuple[Trial, ...]
    warm_ups: int = 5
    """How often each query runs before the clock counts."""
    pairs: int = 30
    sessions: int = 2
    seed: int = 20261224
    """Decides which query of a pair runs first."""

    @classmethod
    def of(cls, pair: CheckedPair) -> Self:
        """Only a proven change is worth measuring."""
        if returns_at_most_one_row(pair.original):
            raise ValueError("The query returns at most one row, so there is nothing to measure.")
        original, candidate = without_names(pair.original), without_names(pair.candidate)
        return cls(
            original.to_query(),
            candidate.to_query(),
            columns=original.table.columns,
            key=original.table.key_names,
            trials=tuple(Trial(kind, size) for kind in kinds_for(original) for size in SIZES),
        )


def returns_at_most_one_row(query: BoundQuery) -> bool:
    """Whether WHERE fixes the whole primary key."""
    return query.filter is not None and set(query.table.primary_key) == {query.filter.column}


def without_names(query: BoundQuery) -> BoundQuery:
    """Both queries of a pair get the same new names, because these depend only on positions."""
    columns = tuple(f"c{number}" for number, _ in enumerate(query.table.columns, start=1))
    table = replace(query.table, name=LAB_TABLE, columns=columns)
    condition = query.filter and replace(query.filter, value=MATCHING_VALUE)
    return replace(query, table=table, filter=condition)


def kinds_for(query: BoundQuery) -> tuple[TableKind, ...]:
    impossible = set()
    if query.filter is None:
        impossible.add(FEW_MATCHES)  # every row is returned
    if len(query.table.columns) > MOST_INDEX_COLUMNS:
        impossible.add(PRESORTED)  # no index can keep the rows sorted by all columns
    return tuple(kind for kind in KINDS if kind not in impossible)
