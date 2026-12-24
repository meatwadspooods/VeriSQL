"""Measures a proven change, after checking its evidence once more."""

from collections.abc import Callable
from dataclasses import dataclass

from verisql.application.replay_evidence import Evidence
from verisql.domain.experiment import Experiment, NoExperiment, plan_experiment
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.speed import NotMeasured, Observation, SpeedPolicy, Verdict

type Replay = Callable[[Evidence], CheckedPair | NotProven]
type RunExperiment = Callable[[Experiment], tuple[Observation, ...] | NotMeasured]
type Finding = Verdict | NoExperiment | NotMeasured


@dataclass(frozen=True)
class MeasuredChange:
    """A change that is proven, and what we found out about its speed."""

    pair: CheckedPair
    finding: Finding


@dataclass(frozen=True)
class MeasureSpeed:
    replay: Replay
    run_experiment: RunExperiment
    """Expensive, so it is called only if there is something to measure."""
    policy: SpeedPolicy

    def measure(self, evidence: Evidence) -> MeasuredChange | NotProven:
        pair = self.replay(evidence)
        if isinstance(pair, NotProven):
            return pair
        return MeasuredChange(pair, self.find_out(pair))

    def find_out(self, pair: CheckedPair) -> Finding:
        experiment = plan_experiment(pair)
        if isinstance(experiment, NoExperiment):
            return experiment
        observations = self.run_experiment(experiment)
        if isinstance(observations, NotMeasured):
            return observations
        return self.policy.judge(experiment, observations)
