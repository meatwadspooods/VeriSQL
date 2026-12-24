"""Checks what the policy concludes from prepared times."""

from dataclasses import replace

import pytest
from checked_pairs import pair_on

from verisql.domain.binding import BoundTable
from verisql.domain.experiment import (
    IN_MEMORY,
    PRESORTED,
    SIZES,
    Experiment,
    Trial,
    plan_experiment,
)
from verisql.domain.query import TableName
from verisql.domain.speed import (
    NoGain,
    Observation,
    PairedTimes,
    SavesTime,
    SizeResult,
    SomeSizesOnly,
    SpeedPolicy,
    Unclear,
    Verdict,
    estimate_saving,
    promised_sizes,
)

SMALL, MIDDLE, LARGE = SIZES[-3:]
STEADY = (0.0,) * 30


def experiment(*trials: Trial) -> Experiment:
    table = BoundTable(TableName("demo", "example"), ("a", "b"), (0,))
    whole = plan_experiment(pair_on(table, (0, 1)))
    assert isinstance(whole, Experiment)
    return replace(whole, trials=trials)


def session(saved_ms: float, noise: tuple[float, ...] = STEADY) -> tuple[PairedTimes, ...]:
    return tuple(PairedTimes(100 + saved_ms + extra, 100) for extra in noise)


def judge(saved: dict[Trial, tuple[float, float]]) -> Verdict:
    """Judge tables in which the two sessions always saved these milliseconds."""
    observations = tuple(
        Observation(trial, tuple(session(saved_ms) for saved_ms in both))
        for trial, both in saved.items()
    )
    return SpeedPolicy().judge(experiment(*saved), observations)


def by_size(small: float, middle: float, large: float) -> dict[Trial, tuple[float, float]]:
    saved = {SMALL: small, MIDDLE: middle, LARGE: large}
    return {Trial(IN_MEMORY, size): (ms, ms) for size, ms in saved.items()}


def test_saves_time_from_the_first_size_without_a_later_gap() -> None:
    assert first_row_count(judge(by_size(2, 3, 4))) == SMALL
    assert first_row_count(judge(by_size(0.5, 3, 4))) == MIDDLE
    assert first_row_count(judge(by_size(3, 0.5, 4))) == LARGE
    assert first_row_count(judge(by_size(0.5, 0.5, 4))) == LARGE


def first_row_count(verdict: Verdict) -> int:
    assert isinstance(verdict, SavesTime)
    return verdict.from_rows


def test_gain_that_ends_before_the_largest_size_is_some_sizes_only() -> None:
    verdict = judge(by_size(3, 3, 0.5))

    assert isinstance(verdict, SomeSizesOnly)
    assert [size.saves_time for size in verdict.sizes] == [True, True, False]


def test_nothing_over_the_limit_is_no_gain() -> None:
    assert isinstance(judge(by_size(0, 0.5, 1.25)), NoGain)
    assert isinstance(judge(by_size(0, 0.5, 1.26)), SavesTime)


@pytest.mark.parametrize("weak", [(0.5, 3.0), (3.0, 0.5)])
def test_every_table_and_session_must_save_time(weak: tuple[float, float]) -> None:
    strong = (3.0, 3.0)

    for sessions in ((weak, strong), (strong, weak)):
        trials = (Trial(PRESORTED, LARGE), Trial(IN_MEMORY, LARGE))
        assert isinstance(judge(dict(zip(trials, sessions, strict=True))), NoGain)


def test_reports_the_smallest_and_largest_saving_of_each_size() -> None:
    verdict = judge({Trial(PRESORTED, LARGE): (2, 3), Trial(IN_MEMORY, LARGE): (9, 7)})

    (size,) = verdict.sizes
    assert (size.returned_rows, size.least_ms, size.most_ms) == (LARGE, 2, 9)


def test_slower_anywhere_makes_everything_unclear() -> None:
    fast = {Trial(IN_MEMORY, size): (5.0, 5.0) for size in SIZES}
    slow = {Trial(PRESORTED, SMALL): (5.0, -0.2)}

    assert isinstance(judge(fast | slow), Unclear)
    assert isinstance(judge({Trial(PRESORTED, SMALL): (-0.1, -0.1)}), NoGain)
    assert isinstance(judge({Trial(PRESORTED, SMALL): (-0.1, -0.101)}), Unclear)


def test_uncertain_median_neither_saves_time_nor_is_slower() -> None:
    """The median is 3 ms, but almost half of the pairs saved nothing."""
    noise = (-3.0,) * 14 + STEADY[:16]
    trial = Trial(IN_MEMORY, LARGE)
    observation = Observation(trial, (session(3, noise), session(3, noise)))

    verdict = SpeedPolicy().judge(experiment(trial), (observation,))

    assert isinstance(verdict, NoGain)
    assert verdict.sizes[0].least_ms == 3


def test_loss_that_could_be_chance_is_not_slower() -> None:
    """The median is -1 ms, but almost half of the pairs lost nothing."""
    noise = (1.0,) * 14 + STEADY[:16]
    trial = Trial(IN_MEMORY, LARGE)
    observation = Observation(trial, (session(-1, noise), session(-1, noise)))

    assert isinstance(SpeedPolicy().judge(experiment(trial), (observation,)), NoGain)


def test_a_few_wild_pairs_change_nothing() -> None:
    estimate = estimate_saving(session(3, (500.0, -50.0, *STEADY[:28])), seed=1)

    assert (estimate.median, estimate.low, estimate.high) == (3, 3, 3)


@pytest.mark.parametrize(
    ("original", "candidate", "saved"),
    [(4.004, 3.004, 1.0), (4.251, 3.001, 1.25), (2.9, 3.0, -0.1)],
)
def test_exact_savings_stay_exact(original: float, candidate: float, saved: float) -> None:
    """Otherwise 1 ms could count as more or as less than 1 ms."""
    estimate = estimate_saving((PairedTimes(original, candidate),) * 30, seed=1)

    assert (estimate.median, estimate.low, estimate.high) == (saved, saved, saved)


def test_interval_holds_the_middle_95_percent() -> None:
    """For 30 different values, theory puts the ends near the 10th and the 21st value.

    The seed makes the ends exact. A 90% interval would be 11 to 20.
    """
    estimate = estimate_saving(session(0, tuple(float(number) for number in range(1, 31))), seed=1)

    assert (estimate.low, estimate.median, estimate.high) == (10.5, 15.5, 20.5)


def test_same_seed_gives_the_same_interval() -> None:
    values = session(0, tuple(number**1.5 for number in range(1, 31)))

    first, second = ([estimate_saving(values, seed) for seed in range(8)] for _ in range(2))

    assert first == second


COMPLETE = Observation(Trial(IN_MEMORY, LARGE), (session(3), session(3)))


@pytest.mark.parametrize(
    "observations",
    [
        pytest.param((), id="missing table"),
        pytest.param((COMPLETE, COMPLETE), id="table twice"),
        pytest.param((replace(COMPLETE, trial=Trial(PRESORTED, LARGE)),), id="another table"),
        pytest.param((replace(COMPLETE, trial=Trial(IN_MEMORY, SMALL)),), id="another size"),
        pytest.param((replace(COMPLETE, sessions=(session(3),)),), id="missing session"),
        pytest.param((replace(COMPLETE, sessions=(session(3),) * 3),), id="extra session"),
        pytest.param(
            (replace(COMPLETE, sessions=(session(3), session(3)[1:])),), id="missing pair"
        ),
    ],
)
def test_refuses_an_incomplete_experiment(observations: tuple[Observation, ...]) -> None:
    with pytest.raises(ValueError, match="complete"):
        SpeedPolicy().judge(experiment(COMPLETE.trial), observations)


def test_refuses_an_experiment_without_tables() -> None:
    with pytest.raises(ValueError, match="complete"):
        SpeedPolicy().judge(experiment(), ())


@pytest.mark.parametrize("time", [float("nan"), float("inf"), 0.0, -1.0])
def test_refuses_an_impossible_time(time: float) -> None:
    for times in ((time, 1.0), (1.0, time)):
        with pytest.raises(ValueError, match="time"):
            PairedTimes(*times)


def test_unclear_verdict_promises_nothing() -> None:
    sizes = (
        SizeResult(SMALL, -0.2, 0.1, saves_time=False),
        SizeResult(LARGE, 3, 9, saves_time=True),
    )

    assert promised_sizes(SavesTime(sizes, from_rows=LARGE)) == {LARGE}
    assert promised_sizes(Unclear(sizes)) == set()
