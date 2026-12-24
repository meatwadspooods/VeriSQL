"""What an experiment found out about speed, and what follows from it."""

from dataclasses import dataclass
from enum import Enum, auto
from random import Random
from statistics import median

from verisql.domain.experiment import Experiment, Trial

RESAMPLES = 5_000
PROMISED_GAIN_MS = 1.0
CLOCK_STEP_MS = 0.001
HOUR_MS = 3_600_000.0  # far longer than any script may run
OUTSIDE = RESAMPLES * 25 // 1_000  # on each side of the middle 95%


@dataclass(frozen=True)
class PairedTimes:
    """Both queries, measured right after each other. Milliseconds until the last row arrived."""

    original_ms: float
    candidate_ms: float

    def __post_init__(self) -> None:
        if not all(
            CLOCK_STEP_MS <= time <= HOUR_MS for time in (self.original_ms, self.candidate_ms)
        ):
            raise ValueError("A query cannot take this time.")

    @property
    def saved_microseconds(self) -> int:
        """Whole numbers, because 4.004 - 3.004 is a little less than 1 for a computer."""
        return round(self.original_ms * 1_000) - round(self.candidate_ms * 1_000)


type Session = tuple[PairedTimes, ...]


@dataclass(frozen=True)
class Observation:
    trial: Trial
    sessions: tuple[Session, ...]


class NotMeasured(Enum):
    """Why an experiment has no times."""

    ANSWERS_DIFFER = auto()  # the proof or VeriSQL is wrong
    WRONG_ROW_COUNT = auto()  # the table is not what the experiment asked for
    OTHER_STEPS = auto()  # more differs than the way to remove repeats that the table is for


@dataclass(frozen=True)
class Estimate:
    """The median saving of one session in milliseconds, and its 95% interval."""

    median: float
    low: float
    high: float


def estimate_saving(session: Session, seed: int) -> Estimate:
    """Draw as many pairs again and again. The medians show how much chance could change."""
    saved = [pair.saved_microseconds for pair in session]
    draw = Random(seed)
    medians = sorted(median(draw.choices(saved, k=len(saved))) for _ in range(RESAMPLES))
    return Estimate(
        median(saved) / 1_000,
        low=medians[OUTSIDE] / 1_000,
        high=medians[-OUTSIDE - 1] / 1_000,
    )


@dataclass(frozen=True)
class SizeResult:
    """What all tables together say about one number of returned rows."""

    returned_rows: int
    least_ms: float
    most_ms: float
    saves_time: bool


@dataclass(frozen=True)
class SavesTime:
    sizes: tuple[SizeResult, ...]
    from_rows: int
    """This size and every larger measured one save time."""


@dataclass(frozen=True)
class SomeSizesOnly:
    """Some sizes save time, but not the largest one."""

    sizes: tuple[SizeResult, ...]


@dataclass(frozen=True)
class NoGain:
    sizes: tuple[SizeResult, ...]


@dataclass(frozen=True)
class Unclear:
    """The candidate was slower in at least one session."""

    sizes: tuple[SizeResult, ...]


type Verdict = SavesTime | SomeSizesOnly | NoGain | Unclear


def promised_sizes(verdict: Verdict) -> set[int]:
    """A table that was slower takes back what the other tables promise."""
    if isinstance(verdict, Unclear):
        return set()
    return {size.returned_rows for size in verdict.sizes if size.saves_time}


@dataclass(frozen=True)
class SpeedPolicy:
    """Decides when a saving is large and certain enough to report."""

    least_gain_ms: float = 1.25
    """More than PROMISED_GAIN_MS, because a real table can save a little less."""
    largest_loss_ms: float = 0.1

    def judge(self, experiment: Experiment, observations: tuple[Observation, ...]) -> Verdict:
        require_complete(experiment, observations)
        by_size = estimate_by_size(experiment, observations)
        sizes = tuple(self.judge_size(rows, found) for rows, found in by_size.items())
        if any(one.high < -self.largest_loss_ms for found in by_size.values() for one in found):
            return Unclear(sizes)
        return summarize(sizes)

    def judge_size(self, returned_rows: int, estimates: list[Estimate]) -> SizeResult:
        medians = [estimate.median for estimate in estimates]
        saves_time = all(estimate.low > self.least_gain_ms for estimate in estimates)
        return SizeResult(returned_rows, min(medians), max(medians), saves_time)


def require_complete(experiment: Experiment, observations: tuple[Observation, ...]) -> None:
    if not is_complete(experiment, observations):
        raise ValueError("The measurements of the experiment are not complete.")


def is_complete(experiment: Experiment, observations: tuple[Observation, ...]) -> bool:
    """A missing table could be the one that saves nothing."""
    trials = tuple(observation.trial for observation in observations)
    expected = [experiment.pairs] * experiment.sessions
    return (
        bool(trials)
        and trials == experiment.trials
        and all([len(session) for session in found.sessions] == expected for found in observations)
    )


def estimate_by_size(
    experiment: Experiment, observations: tuple[Observation, ...]
) -> dict[int, list[Estimate]]:
    """Every session of every table, from few to many returned rows."""
    sizes = sorted({trial.returned_rows for trial in experiment.trials})
    by_size: dict[int, list[Estimate]] = {size: [] for size in sizes}
    for observation in observations:
        by_size[observation.trial.returned_rows] += [
            estimate_saving(session, experiment.seed) for session in observation.sessions
        ]
    return by_size


def summarize(sizes: tuple[SizeResult, ...]) -> Verdict:
    if not any(size.saves_time for size in sizes):
        return NoGain(sizes)
    if not sizes[-1].saves_time:
        return SomeSizesOnly(sizes)
    too_little = [size.returned_rows for size in sizes if not size.saves_time]
    after = max(too_little, default=0)
    return SavesTime(sizes, min(size.returned_rows for size in sizes if size.returned_rows > after))
