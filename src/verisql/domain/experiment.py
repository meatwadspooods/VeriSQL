"""Plans how to measure a proven change: on made-up tables, without any real name or number.

Only the shape of the query matters for the work that DISTINCT does. So each table is a different
way in which PostgreSQL can meet that shape, and none of them imitates the real table.
"""

from dataclasses import dataclass, replace
from enum import Enum, auto

from verisql.domain.binding import BoundQuery
from verisql.domain.query import Query, TableName
from verisql.domain.rewrite import CheckedPair

RULES = 1
"""The version of everything that decides a result: tables, SQL, server and policy."""
LAB_TABLE = TableName("lab", "example")
MATCHING_VALUE = 0  # stands for the number in WHERE
MOST_INDEX_COLUMNS = 32  # PostgreSQL's limit
SIZES = (1_000, 2_000, 5_000, 10_000, 20_000, 50_000, 100_000)


class Method(Enum):
    """How PostgreSQL removes repeated rows."""

    PRESORTED = auto()  # rows arrive sorted from an index, so repeats are next to each other
    HASHING = auto()  # it remembers every row in memory
    SORTING = auto()  # it sorts the rows first, on disk if there are many
    FREE_CHOICE = auto()  # it decides alone, and may read the table in another way without DISTINCT


@dataclass(frozen=True)
class TableKind:
    name: str
    """Also stands in saved files, so another name makes them unusable."""
    method: Method
    rows_per_match: int = 2
    """With WHERE, one of this many rows is returned."""
    unused_characters: int = 0
    """The length of a text column that the query does not use."""


PRESORTED = TableKind("rows arrive sorted", Method.PRESORTED)
IN_MEMORY = TableKind("in memory", Method.HASHING)
SORTING = TableKind("sorting", Method.SORTING)
WIDE_ROWS = TableKind("wide rows", Method.HASHING, unused_characters=400)
EVERY_ROW = TableKind("free choice, every row", Method.FREE_CHOICE, rows_per_match=1)
EVERY_SECOND_ROW = TableKind("free choice, every second row", Method.FREE_CHOICE)
FEW_MATCHES = TableKind("few matches", Method.HASHING, rows_per_match=10)
KINDS = (PRESORTED, IN_MEMORY, SORTING, WIDE_ROWS, EVERY_ROW, EVERY_SECOND_ROW, FEW_MATCHES)
KINDS_FOR_WHERE = (EVERY_SECOND_ROW, FEW_MATCHES)
"""Without WHERE every row is returned, so these would repeat other tables."""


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


class NoExperiment(Enum):
    """Why there is nothing useful to measure."""

    AT_MOST_ONE_ROW = auto()
    TOO_MANY_COLUMNS = auto()  # no index can keep the rows sorted, so one table would be missing


def plan_experiment(pair: CheckedPair) -> Experiment | NoExperiment:
    original, candidate = pair.original, pair.candidate
    if (original.table, original.filter) != (candidate.table, candidate.filter):
        raise ValueError("Both queries of a pair must read the same rows.")  # new names hide this
    if fixes_whole_key(original):
        return NoExperiment.AT_MOST_ONE_ROW
    if len(original.table.columns) > MOST_INDEX_COLUMNS:
        return NoExperiment.TOO_MANY_COLUMNS
    return build_experiment(without_names(original), without_names(candidate))


def fixes_whole_key(query: BoundQuery) -> bool:
    return query.filter is not None and set(query.table.primary_key) == {query.filter.column}


def build_experiment(original: BoundQuery, candidate: BoundQuery) -> Experiment:
    kinds = [kind for kind in KINDS if original.filter or kind not in KINDS_FOR_WHERE]
    return Experiment(
        original.to_query(),
        candidate.to_query(),
        columns=original.table.columns,
        key=original.table.key_names,
        trials=tuple(Trial(kind, size) for kind in kinds for size in SIZES),
    )


def without_names(query: BoundQuery) -> BoundQuery:
    """Both queries of a pair get the same new names, because these depend only on positions."""
    columns = tuple(f"c{number}" for number, _ in enumerate(query.table.columns, start=1))
    table = replace(query.table, name=LAB_TABLE, columns=columns)
    condition = query.filter and replace(query.filter, value=MATCHING_VALUE)
    return replace(query, table=table, filter=condition)
