"""The rule that removes DISTINCT, and what it can answer.

A candidate is only a suggestion. The rule is proven in lean/VeriSQL/DistinctRemoval.lean, but
nothing here checks that this code follows it.
"""

from dataclasses import dataclass, replace

from verisql.domain.query import Query, Repeats


@dataclass(frozen=True)
class Candidate:
    original: Query
    suggested: Query
    key: tuple[str, ...]
    """The primary key, which makes repeated rows impossible."""


@dataclass(frozen=True)
class NoDistinct:
    query: Query


@dataclass(frozen=True)
class KeyNotReturned:
    query: Query
    missing: tuple[str, ...]
    """The primary key columns that the query does not return."""


type Proposal = Candidate | NoDistinct | KeyNotReturned


def propose_without_distinct(query: Query, key: tuple[str, ...]) -> Proposal:
    """Suggest the query without DISTINCT if it returns the whole primary key of its table."""
    if query.repeats is Repeats.KEEP:
        return NoDistinct(query)
    if not key:
        raise ValueError("The rule needs a primary key.")
    missing = tuple(name for name in key if name not in query.columns)
    if missing:
        return KeyNotReturned(query, missing)
    return Candidate(query, replace(query, repeats=Repeats.KEEP), key)
