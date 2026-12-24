"""The rule that removes DISTINCT, and what can become of its suggestion.

A candidate is only a suggestion. The rule is proven in lean/VeriSQL/DistinctRemoval.lean, but this
code is not, so the Lean checker checks every candidate.
"""

from dataclasses import dataclass, replace
from enum import Enum, auto

from verisql.domain.binding import BoundQuery
from verisql.domain.query import Query, Repeats


@dataclass(frozen=True)
class Candidate:
    original: Query
    suggested: Query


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
    return Candidate(query, replace(query, repeats=Repeats.KEEP))


@dataclass(frozen=True)
class CheckedPair:
    """An original query and a candidate that the Lean checker has accepted.

    Only adapters/lean_checker.py may create one. A test makes sure of that.
    """

    original: BoundQuery
    candidate: BoundQuery
    certificate: str
    """The exact text that the checker accepted."""
    checker: str
    """The fingerprint of the checker's source."""


class NotProven(Enum):
    """Why a candidate did not become a checked pair."""

    REJECTED = auto()  # it failed a check, so VeriSQL made a mistake
    INCONCLUSIVE = auto()  # the checker gave no clear answer
    STALE = auto()  # the table changed during the check
