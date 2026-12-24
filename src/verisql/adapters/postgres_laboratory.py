"""Runs an experiment in the throwaway container: make a table, check both answers, then time."""

import json
import random
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Self

from verisql.adapters.laboratory_sql import (
    SEPARATOR,
    write_comparison,
    write_descriptions,
    write_plans,
    write_settings,
    write_table,
    write_timing,
)
from verisql.adapters.throwaway_container import ContainerError, ThrowawayContainer
from verisql.domain.experiment import Experiment, Method, Trial
from verisql.domain.speed import NotMeasured, Observation, PairedTimes, Session

TIME = re.compile(r"^Time: ([0-9.]+) ms", re.MULTILINE)
STEP_DETAILS = ("Node Type", "Strategy", "Index Name", "Index Cond", "Filter")

# What the original must do on top of exactly the same steps as the candidate.
REMOVAL_STEPS = {
    Method.PRESORTED: ("Node Type: Unique",),
    Method.HASHING: ("Node Type: Aggregate Strategy: Hashed",),
    Method.SORTING: ("Node Type: Unique", "Node Type: Sort"),
}
REMOVING_NODES = ("Unique", "Aggregate", "Sort", "Incremental Sort")
REMOVAL_ON_DISK = ("Node Type: Aggregate Strategy: Hashed on disk",)
SORTED_INDEX = re.compile(r"Node Type: Index Only Scan Index Name: \w+(?: Index Cond: (.+))?")


@dataclass(frozen=True)
class Plan:
    """What PostgreSQL did for one query. The last step comes first."""

    steps: tuple[str, ...]
    rows: float

    @classmethod
    def read(cls, printed: str) -> Self:
        plan = json.loads(printed)[0]["Plan"]
        return cls(tuple(describe_steps(plan)), plan["Actual Rows"])

    @property
    def reading(self) -> tuple[str, ...]:
        """How the table is read, without the steps that remove repeated rows."""
        removing = tuple(f"Node Type: {node}" for node in REMOVING_NODES)
        kept = (step for step in self.steps if not step.startswith(removing))
        # Merging only keeps the order of the rows from parallel workers.
        return tuple(step.replace("Gather Merge", "Gather") for step in kept)


def describe_steps(plan: dict[str, Any]) -> Iterator[str]:
    details = [f"{name}: {plan[name]}" for name in STEP_DETAILS if name in plan]
    if plan.get("HashAgg Batches", 1) > 1:
        details.append("on disk")
    yield " ".join(details)
    for child in plan.get("Plans", ()):
        yield from describe_steps(child)


def judge_plans(trial: Trial, original: Plan, candidate: Plan) -> NotMeasured | None:
    if original.rows != candidate.rows:
        return NotMeasured.ANSWERS_DIFFER
    if original.rows != trial.returned_rows:
        return NotMeasured.WRONG_ROW_COUNT
    is_expected = has_expected_steps(trial.kind.method, original, candidate)
    return None if is_expected else NotMeasured.OTHER_STEPS


def has_expected_steps(method: Method, original: Plan, candidate: Plan) -> bool:
    if candidate.steps != candidate.reading:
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
    if len(original.steps) != 2 or original.steps[0] != "Node Type: Unique":
        return False
    index = SORTED_INDEX.fullmatch(original.steps[1])
    if index is None:
        return False
    condition = f" Filter: {index[1]}" if index[1] else ""
    return candidate.steps == (f"Node Type: Seq Scan{condition}",)


type Progress = Callable[[int, int], None]
"""Gets the number of the table that is next, and how many there are."""


@dataclass(frozen=True)
class PostgresLaboratory:
    container: ThrowawayContainer
    show_progress: Progress = lambda _number, _total: None

    def run(self, experiment: Experiment) -> tuple[Observation, ...] | NotMeasured:
        """After a problem, only look for different answers, which are the worst problem."""
        order = random.Random(experiment.seed)
        problem: NotMeasured | None = None
        observations = []
        for number, trial in enumerate(experiment.trials, start=1):
            self.show_progress(number, len(experiment.trials))
            found = self.find_problem(experiment, trial)
            if found is NotMeasured.ANSWERS_DIFFER:
                return found
            problem = problem or found
            if problem is None:
                observations.append(self.measure(experiment, trial, order))
        return problem or tuple(observations)

    def find_problem(self, experiment: Experiment, trial: Trial) -> NotMeasured | None:
        """Ask one thing at a time, so that no later failure can hide different answers."""
        columns, other_columns = self.ask(
            write_table(experiment, trial) + write_descriptions(experiment)
        )
        if columns != other_columns:
            return NotMeasured.ANSWERS_DIFFER
        settings = write_settings(trial.kind.method)
        if self.ask(write_comparison(experiment, settings)) != ["0"]:
            return NotMeasured.ANSWERS_DIFFER
        plans = self.ask(write_plans(experiment, settings))
        original, candidate = (Plan.read(plan) for plan in plans)
        return judge_plans(trial, original, candidate)

    def ask(self, script: str) -> list[str]:
        return [part.strip() for part in self.container.run_sql(script).split(SEPARATOR)]

    def measure(self, experiment: Experiment, trial: Trial, order: random.Random) -> Observation:
        sessions = (
            self.measure_session(experiment, write_settings(trial.kind.method), order)
            for _ in range(experiment.sessions)
        )
        return Observation(trial, tuple(sessions))

    def measure_session(
        self, experiment: Experiment, settings: str, order: random.Random
    ) -> Session:
        original_first = balanced_order(experiment.pairs, order)
        pair = (experiment.original, experiment.candidate)
        warm_ups = pair * experiment.warm_ups
        runs = (query for first in original_first for query in (pair if first else pair[::-1]))
        output = self.container.run_sql(write_timing(iter((*warm_ups, *runs)), settings))
        times = [float(time) for time in TIME.findall(output)]
        if len(times) != 2 * (experiment.warm_ups + experiment.pairs):
            raise ContainerError("PostgreSQL did not report every time.")
        measured = times[len(warm_ups) :]
        return tuple(
            PairedTimes(*(both if first else both[::-1]))
            for first, both in zip(
                original_first, zip(measured[::2], measured[1::2], strict=True), strict=True
            )
        )


def balanced_order(pairs: int, order: random.Random) -> list[bool]:
    """Whether the original runs first, for half of the pairs."""
    original_first = [number % 2 == 0 for number in range(pairs)]
    order.shuffle(original_first)
    return original_first
