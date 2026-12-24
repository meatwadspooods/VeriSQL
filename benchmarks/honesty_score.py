"""Scores the honesty test: does VeriSQL promise a saving that a new table does not have?

These rules were fixed before the first result. Changing them afterwards would make them worthless.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from verisql.domain.speed import Estimate, NotMeasured, Unclear, Verdict

LIMIT_MS = 1.0
FEWEST_TABLES = 20
FEWEST_WITH_GAIN = 10
LEAST_FOUND = 0.75


class Outcome(Enum):
    PASSED = "passed"
    FAILED = "failed"
    DOES_NOT_COUNT = "does not count"


@dataclass(frozen=True)
class TableScore:
    """What VeriSQL promised for one new table, and what the table really saved at each size."""

    name: str
    verdict: Verdict | NotMeasured
    actual: dict[int, tuple[Estimate, ...]]

    @property
    def promised(self) -> set[int]:
        if isinstance(self.verdict, NotMeasured | Unclear):
            return set()
        return {size.returned_rows for size in self.verdict.sizes if size.saves_time}

    @property
    def wrong(self) -> set[int]:
        return {
            size
            for size in self.promised
            if any(estimate.median < LIMIT_MS for estimate in self.actual[size])
        }

    @property
    def gains(self) -> set[int]:
        return {
            size
            for size, estimates in self.actual.items()
            if all(estimate.low > LIMIT_MS for estimate in estimates)
        }

    @property
    def uncertain(self) -> set[int]:
        """An interval includes the limit, or one session is above it and the other below."""
        return {
            size
            for size, estimates in self.actual.items()
            if min(one.low for one in estimates) <= LIMIT_MS <= max(one.high for one in estimates)
        }

    @property
    def is_found(self) -> bool:
        return bool(self.promised & self.gains)


def decide(tables: Sequence[TableScore]) -> Outcome:
    if any(table.wrong for table in tables):
        return Outcome.FAILED
    with_gain = [table for table in tables if table.gains]
    if len(tables) < FEWEST_TABLES or len(with_gain) < FEWEST_WITH_GAIN:
        return Outcome.DOES_NOT_COUNT
    found = sum(table.is_found for table in with_gain)
    return Outcome.PASSED if found >= LEAST_FOUND * len(with_gain) else Outcome.FAILED
