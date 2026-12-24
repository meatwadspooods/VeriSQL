"""Reads PostgreSQL's plans, and decides whether two of them differ only as a test table intends."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any, Self

from verisql.domain.experiment import Method, Trial
from verisql.domain.speed import NotMeasured


@dataclass(frozen=True)
class Step:
    """One step of a plan, with everything that could make two steps different."""

    node: str
    strategy: str | None = None
    index: str | None = None
    index_condition: str | None = None
    filter: str | None = None
    is_on_disk: bool = False

    @classmethod
    def read(cls, plan: dict[str, Any]) -> Self:
        return cls(
            plan["Node Type"],
            strategy=plan.get("Strategy"),
            index=plan.get("Index Name"),
            index_condition=plan.get("Index Cond"),
            filter=plan.get("Filter"),
            is_on_disk=plan.get("HashAgg Batches", 1) > 1,
        )


UNIQUE = Step("Unique")
HASH = Step("Aggregate", strategy="Hashed")
# What the original must do on top of exactly the same steps as the candidate.
REMOVAL_STEPS = {
    Method.PRESORTED: (UNIQUE,),
    Method.HASHING: (HASH,),
    Method.SORTING: (UNIQUE, Step("Sort")),
}
REMOVAL_ON_DISK = (replace(HASH, is_on_disk=True),)
REMOVING_NODES = ("Unique", "Aggregate", "Sort", "Incremental Sort")


@dataclass(frozen=True)
class Plan:
    """What PostgreSQL did for one query. The last step comes first."""

    steps: tuple[Step, ...]
    rows: float

    @classmethod
    def read(cls, printed: str) -> Self:
        plan = json.loads(printed)[0]["Plan"]
        return cls(tuple(read_steps(plan)), plan["Actual Rows"])

    @property
    def removes_repeats(self) -> bool:
        return any(step.node in REMOVING_NODES for step in self.steps)

    @property
    def is_parallel(self) -> bool:
        return any(step.node.startswith("Gather") for step in self.steps)


def read_steps(plan: dict[str, Any]) -> Iterator[Step]:
    yield Step.read(plan)
    for child in plan.get("Plans", ()):
        yield from read_steps(child)


def judge_plans(trial: Trial, original: Plan, candidate: Plan) -> NotMeasured | None:
    if original.rows != candidate.rows:
        return NotMeasured.ANSWERS_DIFFER
    if original.rows != trial.returned_rows:
        return NotMeasured.WRONG_ROW_COUNT
    is_expected = has_expected_steps(trial.kind.method, original, candidate)
    return None if is_expected else NotMeasured.OTHER_STEPS


def has_expected_steps(method: Method, original: Plan, candidate: Plan) -> bool:
    if candidate.removes_repeats or candidate.is_parallel:
        return False
    if method is Method.FREE_CHOICE:
        return reads_alike(original, candidate) or leaves_index(original, candidate)
    return original.steps == REMOVAL_STEPS[method] + candidate.steps


def reads_alike(original: Plan, candidate: Plan) -> bool:
    """The original only adds one of the known ways to remove repeats."""
    removals = (*REMOVAL_STEPS.values(), REMOVAL_ON_DISK)
    return any(original.steps == removal + candidate.steps for removal in removals)


def leaves_index(original: Plan, candidate: Plan) -> bool:
    """Only the original needs sorted rows. The candidate reads the whole table instead."""
    if len(original.steps) != 2:
        return False
    removal, reading = original.steps
    is_sorted_index = reading == Step(
        "Index Only Scan", index=reading.index, index_condition=reading.index_condition
    )
    whole_table = Step("Seq Scan", filter=reading.index_condition)
    return removal == UNIQUE and is_sorted_index and candidate.steps == (whole_table,)
