"""What an experiment can find out about speed."""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum, auto

from verisql.domain.experiment import Trial


@dataclass(frozen=True)
class PairedTimes:
    """Both queries, measured right after each other. Milliseconds until the last row arrived."""

    original_ms: float
    candidate_ms: float


@dataclass(frozen=True)
class Observation:
    trial: Trial
    sessions: tuple[tuple[PairedTimes, ...], ...]

    def pairs(self) -> Iterator[PairedTimes]:
        for session in self.sessions:
            yield from session


class NotMeasured(Enum):
    """Why an experiment has no times. The most serious reason comes first."""

    ANSWERS_DIFFER = auto()  # the proof or VeriSQL is wrong
    WRONG_ROW_COUNT = auto()  # the table is not what the experiment asked for
    OTHER_STEPS = auto()  # PostgreSQL did not remove repeats in the way that the table is for
