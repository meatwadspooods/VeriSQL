"""Builds pairs of queries as the Lean checker would accept them."""

from dataclasses import replace

from verisql.domain.binding import BoundColumnEquals, BoundQuery, BoundTable
from verisql.domain.query import Repeats
from verisql.domain.rewrite import CheckedPair


def pair_on(
    table: BoundTable, returned: tuple[int, ...], condition: BoundColumnEquals | None = None
) -> CheckedPair:
    """The original removes repeats, and the candidate keeps them."""
    original = BoundQuery(table, Repeats.REMOVE, returned, condition)
    return CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")
