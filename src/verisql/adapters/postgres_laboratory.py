"""Runs an experiment in the throwaway container: make a table, check both answers, then time."""

import json
import random
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from verisql.adapters.laboratory_sql import SEPARATOR, write_checks, write_table, write_timing
from verisql.adapters.throwaway_container import ContainerError, ThrowawayContainer
from verisql.domain.experiment import Experiment, Method, Trial
from verisql.domain.speed import NotMeasured, Observation, PairedTimes

TIME = re.compile(r"^Time: ([0-9.]+) ms", re.MULTILINE)
REMOVAL_STEPS = frozenset({"Aggregate", "Unique"})
SORTING_STEPS = frozenset({"Sort", "Incremental Sort"})


@dataclass(frozen=True)
class PostgresLaboratory:
    container: ThrowawayContainer

    def run(self, experiment: Experiment) -> tuple[Observation, ...] | NotMeasured:
        """Check every table, even after a problem, because different answers matter most."""
        order = random.Random(experiment.seed)
        problems: set[NotMeasured] = set()
        observations = []
        for trial in experiment.trials:
            problem = self.find_problem(experiment, trial)
            if problem is not None:
                problems.add(problem)
            elif not problems:
                observations.append(self.measure(experiment, trial, order))
        return min(problems, key=lambda problem: problem.value) if problems else tuple(observations)

    def find_problem(self, experiment: Experiment, trial: Trial) -> NotMeasured | None:
        method = trial.kind.method
        script = write_table(experiment, trial) + write_checks(experiment, method)
        parts = [part.strip() for part in self.container.run_sql(script).split(SEPARATOR)]
        columns, other_columns, missing, added, rows, other_rows, plan, other_plan = parts
        if columns != other_columns or (missing, added) != ("0", "0") or rows != other_rows:
            return NotMeasured.ANSWERS_DIFFER
        if rows != str(trial.returned_rows):
            return NotMeasured.WRONG_ROW_COUNT
        is_expected = (find_method(plan), find_method(other_plan)) == (method, None)
        return None if is_expected else NotMeasured.OTHER_STEPS

    def measure(self, experiment: Experiment, trial: Trial, order: random.Random) -> Observation:
        sessions = (
            self.measure_session(experiment, trial.kind.method, order)
            for _ in range(experiment.sessions)
        )
        return Observation(trial, tuple(sessions))

    def measure_session(
        self, experiment: Experiment, method: Method, order: random.Random
    ) -> tuple[PairedTimes, ...]:
        original_first = balanced_order(experiment.pairs, order)
        pair = (experiment.original, experiment.candidate)
        warm_ups = pair * experiment.warm_ups
        runs = (query for first in original_first for query in (pair if first else pair[::-1]))
        output = self.container.run_sql(write_timing(iter((*warm_ups, *runs)), method))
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


def find_method(plan: str) -> Method | None:
    """Tell from PostgreSQL's plan how it removed repeated rows, or that it did not."""
    steps = list(walk_steps(json.loads(plan)[0]["Plan"]))
    names = {step["Node Type"] for step in steps}
    if any(step.get("Strategy") == "Hashed" for step in steps):
        spilled = any(step.get("HashAgg Batches", 1) > 1 for step in steps)
        return Method.SORTING if spilled else Method.HASHING
    if names & SORTING_STEPS:
        return Method.SORTING
    return Method.PRESORTED if names & REMOVAL_STEPS else None


def walk_steps(plan: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield plan
    for child in plan.get("Plans", []):
        yield from walk_steps(child)
