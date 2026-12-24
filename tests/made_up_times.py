"""Stands in for the laboratory, with times that nobody measured."""

from itertools import count

from verisql.domain.experiment import Experiment
from verisql.domain.speed import Observation, PairedTimes


def always_saves(experiment: Experiment) -> tuple[Observation, ...]:
    return repeat_pair(experiment, PairedTimes(5.0, 1.0))


def always_loses(experiment: Experiment) -> tuple[Observation, ...]:
    return repeat_pair(experiment, PairedTimes(1.0, 5.0))


def uneven_times(experiment: Experiment) -> tuple[Observation, ...]:
    """Saves time, and no two pairs are the same, so that a mix-up is visible."""
    numbers = count()

    def session() -> tuple[PairedTimes, ...]:
        steps = (next(numbers) / 1_000 for _ in range(experiment.pairs))
        return tuple(PairedTimes(round(6 + step, 3), round(1 + step / 2, 4)) for step in steps)

    return tuple(
        Observation(trial, tuple(session() for _ in range(experiment.sessions)))
        for trial in experiment.trials
    )


def repeat_pair(experiment: Experiment, pair: PairedTimes) -> tuple[Observation, ...]:
    session = (pair,) * experiment.pairs
    return tuple(
        Observation(trial, (session,) * experiment.sessions) for trial in experiment.trials
    )
