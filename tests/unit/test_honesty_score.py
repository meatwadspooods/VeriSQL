"""Checks the scoring of the honesty test, which was fixed before the first result."""

from dataclasses import replace

import pytest
from honesty_score import Outcome, TableScore, decide

from verisql.domain.speed import Estimate, NoGain, NotMeasured, SavesTime, SizeResult, Unclear

GAIN = Estimate(median=3, low=2, high=4)
NOTHING = Estimate(median=0.2, low=0.1, high=0.3)
MAYBE = Estimate(median=1.5, low=0.5, high=2)
ALMOST = Estimate(median=0.9, low=0.5, high=2)

TOO_LITTLE = SizeResult(1, least_ms=0, most_ms=1, saves_time=False)
SAVES = SizeResult(2, least_ms=2, most_ms=4, saves_time=True)
PROMISED = SavesTime((TOO_LITTLE, SAVES), from_rows=2)
NOT_PROMISED = NoGain((TOO_LITTLE, replace(SAVES, saves_time=False)))


def table(small: Estimate, large: Estimate, verdict: object = PROMISED) -> TableScore:
    return TableScore("table", verdict, {1: (small, small), 2: (large, large)})  # type: ignore[arg-type]


FOUND = table(NOTHING, GAIN)
MISSED = table(NOTHING, GAIN, NOT_PROMISED)
WITHOUT_GAIN = table(NOTHING, NOTHING, NOT_PROMISED)
WRONG = table(NOTHING, NOTHING)


def test_promise_is_wrong_if_either_session_saved_less_than_the_limit() -> None:
    assert FOUND.wrong == set()
    assert WRONG.wrong == {2}
    assert TableScore("table", PROMISED, {1: (GAIN, GAIN), 2: (GAIN, ALMOST)}).wrong == {2}
    assert TableScore("table", PROMISED, {1: (GAIN, GAIN), 2: (ALMOST, GAIN)}).wrong == {2}


def test_uncertain_saving_above_the_limit_is_not_wrong_and_no_gain() -> None:
    score = table(NOTHING, MAYBE)

    assert (score.wrong, score.gains, score.uncertain) == (set(), set(), {2})


def test_sessions_that_disagree_are_uncertain() -> None:
    score = TableScore("table", NOT_PROMISED, {1: (GAIN, NOTHING), 2: (GAIN, GAIN)})

    assert (score.uncertain, score.gains) == ({1}, {2})


def test_gain_is_found_only_at_a_size_where_it_was_promised() -> None:
    assert FOUND.is_found
    assert not MISSED.is_found
    assert not table(GAIN, MAYBE).is_found


@pytest.mark.parametrize("silent", [Unclear(PROMISED.sizes), NotMeasured.OTHER_STEPS])
def test_unclear_speed_promises_nothing(silent: object) -> None:
    score = table(NOTHING, GAIN, silent)

    assert (score.wrong, score.is_found, score.gains) == (set(), False, {2})


@pytest.mark.parametrize(
    ("tables", "expected"),
    [
        ([FOUND] * 20, Outcome.PASSED),
        ([FOUND] * 15 + [MISSED] * 5, Outcome.PASSED),
        ([FOUND] * 14 + [MISSED] * 6, Outcome.FAILED),
        ([FOUND] * 100 + [WRONG], Outcome.FAILED),
        ([FOUND] * 10 + [WITHOUT_GAIN] * 10, Outcome.PASSED),
        ([FOUND] * 9 + [WITHOUT_GAIN] * 11, Outcome.DOES_NOT_COUNT),
        ([FOUND] * 19, Outcome.DOES_NOT_COUNT),
        ([FOUND] * 9 + [WRONG], Outcome.FAILED),
    ],
)
def test_outcome_follows_the_plan(tables: list[TableScore], expected: Outcome) -> None:
    assert decide(tables) is expected
