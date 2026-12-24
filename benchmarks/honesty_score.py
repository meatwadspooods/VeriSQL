"""Scores the honesty test: does VeriSQL promise a saving that a new table does not have?

These rules were fixed before the first result. Changing them afterwards would make them worthless.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum

from verisql.adapters.query_plans import REMOVING_NODES, Plan, Step
from verisql.domain.speed import PROMISED_GAIN_MS, Estimate, NotMeasured, Verdict, promised_sizes

LIMIT_MS = PROMISED_GAIN_MS
FEWEST_TABLES = 20
FEWEST_WITH_GAIN = 10
# Tables whose repeats are removed from a sorted index. The saving is smallest there.
FEWEST_SORTED = 10
# Tables that PostgreSQL reads in another way without DISTINCT.
FEWEST_SWITCHED = 5
LEAST_FOUND = 0.75


class Outcome(Enum):
    PASSED = "passed"
    FAILED = "failed"
    DOES_NOT_COUNT = "does not count"


@dataclass(frozen=True)
class StepsPair:
    """What PostgreSQL chose to do for both queries."""

    original: Plan
    candidate: Plan

    @property
    def uses_sorted_index(self) -> bool:
        steps = self.original.steps
        return len(steps) == 2 and steps[0].node == "Unique" and steps[1].index is not None

    @property
    def is_switched(self) -> bool:
        return find_reading(self.original) != find_reading(self.candidate)


def find_reading(plan: Plan) -> tuple[Step, ...]:
    """How the table is read, without the steps that remove repeated rows."""
    kept = [step for step in plan.steps if step.node not in REMOVING_NODES]
    # Merging only keeps the order of the rows from parallel workers.
    return tuple(replace(step, node=step.node.replace("Gather Merge", "Gather")) for step in kept)


@dataclass(frozen=True)
class TableScore:
    """What VeriSQL promised for one new table, and what the table really saved at each size."""

    name: str
    verdict: Verdict | NotMeasured
    actual: Mapping[int, tuple[Estimate, ...]]
    steps: Mapping[int, StepsPair]

    @property
    def promised(self) -> set[int]:
        return set() if isinstance(self.verdict, NotMeasured) else promised_sizes(self.verdict)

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
    def switched(self) -> set[int]:
        return {size for size, steps in self.steps.items() if steps.is_switched}

    @property
    def is_sorted(self) -> bool:
        return any(steps.uses_sorted_index for steps in self.steps.values())

    @property
    def is_found(self) -> bool:
        return bool(self.promised & self.gains)


def decide(tables: Sequence[TableScore]) -> Outcome:
    if any(table.wrong for table in tables):
        return Outcome.FAILED
    with_gain = [table for table in tables if table.gains]
    if len(with_gain) < FEWEST_WITH_GAIN or not is_hard_enough(tables):
        return Outcome.DOES_NOT_COUNT
    found = sum(table.is_found for table in with_gain)
    return Outcome.PASSED if found >= LEAST_FOUND * len(with_gain) else Outcome.FAILED


def is_hard_enough(tables: Sequence[TableScore]) -> bool:
    """The first test had only few of the tables that can prove a promise wrong."""
    return (
        len(tables) >= FEWEST_TABLES
        and sum(table.is_sorted for table in tables) >= FEWEST_SORTED
        and sum(bool(table.switched) for table in tables) >= FEWEST_SWITCHED
    )
