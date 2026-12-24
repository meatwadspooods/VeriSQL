"""Works out again what saved times say. Only the times themselves are taken from the file."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto

from verisql.application.measure_speed import MeasuredChange, Replay
from verisql.application.replay_evidence import Evidence
from verisql.domain.experiment import RULES, Experiment, NoExperiment, plan_experiment
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.speed import Observation, Session, SpeedPolicy, is_complete


@dataclass(frozen=True)
class TimedTable:
    kind: str
    returned_rows: int
    sessions: tuple[Session, ...]


@dataclass(frozen=True)
class SpeedEvidence:
    """What someone needs to work out a verdict again. It can have been edited since."""

    evidence_fingerprint: str
    """Belongs to the evidence for the change that was measured."""
    rules: int
    tables: tuple[TimedTable, ...]


class UnusableTimes(Enum):
    """Why saved times say nothing about a change, although it is proven."""

    OTHER_RULES = auto()
    DO_NOT_FIT = auto()  # to the evidence, or to the experiment that belongs to it


def speed_evidence_of(change: MeasuredChange, fingerprint: str) -> SpeedEvidence:
    tables = tuple(
        TimedTable(found.trial.kind.name, found.trial.returned_rows, found.sessions)
        for found in change.observations
    )
    return SpeedEvidence(fingerprint, RULES, tables)


@dataclass(frozen=True)
class ReplaySpeed:
    replay: Replay
    fingerprint: Callable[[Evidence], str]
    policy: SpeedPolicy

    def replay_times(
        self, evidence: Evidence, speed: SpeedEvidence
    ) -> MeasuredChange | NotProven | UnusableTimes:
        pair = self.replay(evidence)
        if isinstance(pair, NotProven):
            return pair
        if speed.evidence_fingerprint != self.fingerprint(evidence):
            return UnusableTimes.DO_NOT_FIT
        if speed.rules != RULES:
            return UnusableTimes.OTHER_RULES
        return self.judge_again(pair, speed.tables)

    def judge_again(
        self, pair: CheckedPair, tables: tuple[TimedTable, ...]
    ) -> MeasuredChange | UnusableTimes:
        experiment = plan_experiment(pair)
        if isinstance(experiment, NoExperiment):
            return UnusableTimes.DO_NOT_FIT
        observations = match_tables(experiment, tables)
        if not is_complete(experiment, observations):
            return UnusableTimes.DO_NOT_FIT
        return MeasuredChange(pair, self.policy.judge(experiment, observations), observations)


def match_tables(experiment: Experiment, tables: tuple[TimedTable, ...]) -> tuple[Observation, ...]:
    """Give each saved table its planned trial. Nothing is complete if one of them differs."""
    planned = [(trial.kind.name, trial.returned_rows) for trial in experiment.trials]
    if planned != [(table.kind, table.returned_rows) for table in tables]:
        return ()
    return tuple(
        Observation(trial, table.sessions)
        for trial, table in zip(experiment.trials, tables, strict=True)
    )
