"""Runs an experiment in the throwaway container: make a table, check both answers, then time."""

import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import batched

from verisql.adapters.laboratory_sql import (
    SEPARATOR,
    write_comparison,
    write_descriptions,
    write_plans,
    write_settings,
    write_table,
    write_timing,
)
from verisql.adapters.query_plans import Plan, judge_plans
from verisql.adapters.throwaway_container import ContainerError, ThrowawayContainer
from verisql.domain.experiment import Experiment, Trial
from verisql.domain.query import Query
from verisql.domain.speed import NotMeasured, Observation, PairedTimes, Session

TIME = re.compile(r"^Time: ([0-9.]+) ms", re.MULTILINE)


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
            self.container.run_sql(write_table(experiment, trial))
            found = self.find_problem(experiment, trial)
            if found is NotMeasured.ANSWERS_DIFFER:
                return found
            problem = problem or found
            if problem is None:
                observations.append(self.measure(experiment, trial, order))
        return problem or tuple(observations)

    def find_problem(self, experiment: Experiment, trial: Trial) -> NotMeasured | None:
        """Ask one thing at a time, so that no later failure can hide different answers."""
        columns, other_columns = self.ask(write_descriptions(experiment), answers=2)
        if columns != other_columns:
            return NotMeasured.ANSWERS_DIFFER
        settings = write_settings(trial.kind.method)
        if not self.has_same_rows(experiment, settings):
            return NotMeasured.ANSWERS_DIFFER
        return judge_plans(trial, *self.read_plans(experiment, settings))

    def has_same_rows(self, experiment: Experiment, settings: str) -> bool:
        return self.ask(write_comparison(experiment, settings), answers=1) == ["0"]

    def read_plans(self, experiment: Experiment, settings: str) -> tuple[Plan, Plan]:
        original, candidate = self.ask(write_plans(experiment, settings), answers=2)
        return Plan.read(original), Plan.read(candidate)

    def ask(self, script: str, answers: int) -> list[str]:
        """Nothing at all would look like the same answer twice."""
        found = [part.strip() for part in self.container.run_sql(script).split(SEPARATOR)]
        if len(found) != answers or not all(found):
            raise ContainerError("PostgreSQL did not answer completely.")
        return found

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
        queries = order_queries(experiment, original_first)
        times = read_times(self.container.run_sql(write_timing(queries, settings)))
        if len(times) != len(queries):
            raise ContainerError("PostgreSQL did not report every time.")
        warm_up_runs = 2 * experiment.warm_ups
        return pair_times(original_first, times[warm_up_runs:])


def balanced_order(pairs: int, order: random.Random) -> list[bool]:
    """Whether the original runs first, for half of the pairs."""
    original_first = [number % 2 == 0 for number in range(pairs)]
    order.shuffle(original_first)
    return original_first


def order_queries(experiment: Experiment, original_first: Sequence[bool]) -> list[Query]:
    """The warm-ups, and then the pairs that count."""
    pair = [experiment.original, experiment.candidate]
    queries = pair * experiment.warm_ups
    for first in original_first:
        queries += pair if first else reversed(pair)
    return queries


def read_times(output: str) -> list[float]:
    return [float(time) for time in TIME.findall(output)]


def pair_times(original_first: Sequence[bool], times: Sequence[float]) -> Session:
    """Undo the order in which the queries of each pair ran."""
    return tuple(
        PairedTimes(*(both if first else reversed(both)))
        for first, both in zip(original_first, batched(times, 2, strict=True), strict=True)
    )
