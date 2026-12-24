"""Checks the scoring of the honesty test, which was fixed before the first result."""

from dataclasses import replace

import pytest
from honesty_score import Outcome, StepsPair, TableScore, decide

from verisql.adapters.query_plans import Plan, Step
from verisql.domain.speed import Estimate, NoGain, NotMeasured, SavesTime, SizeResult, Unclear

GAIN = Estimate(median=3, low=2, high=4)
NOTHING = Estimate(median=0.2, low=0.1, high=0.3)
MAYBE = Estimate(median=1.5, low=0.5, high=2)
ALMOST = Estimate(median=0.9, low=0.5, high=2)

TOO_LITTLE = SizeResult(1, least_ms=0, most_ms=1, saves_time=False)
SAVES = SizeResult(2, least_ms=2, most_ms=4, saves_time=True)
PROMISED = SavesTime((TOO_LITTLE, SAVES), from_rows=2)
NOT_PROMISED = NoGain((TOO_LITTLE, replace(SAVES, saves_time=False)))


SCAN = Step("Seq Scan")
INDEX = Step("Index Only Scan", index="one")
HASH = Step("Aggregate", strategy="Hashed")
UNIQUE = Step("Unique")
GATHER = Step("Gather")


def steps_pair(original: tuple[Step, ...], candidate: tuple[Step, ...]) -> StepsPair:
    return StepsPair(Plan(original, rows=1), Plan(candidate, rows=1))


HASHED = steps_pair((HASH, SCAN), (SCAN,))
SORTED = steps_pair((UNIQUE, INDEX), (INDEX,))
SWITCHED = steps_pair((UNIQUE, INDEX), (SCAN,))


def table(small: Estimate, large: Estimate, verdict: object = PROMISED) -> TableScore:
    return measured({1: (small, small), 2: (large, large)}, verdict)


def measured(actual: dict[int, tuple[Estimate, ...]], verdict: object = PROMISED) -> TableScore:
    return TableScore("table", verdict, actual, {1: HASHED, 2: SWITCHED})  # type: ignore[arg-type]


FOUND = table(NOTHING, GAIN)
MISSED = table(NOTHING, GAIN, NOT_PROMISED)
WITHOUT_GAIN = table(NOTHING, NOTHING, NOT_PROMISED)
WRONG = table(NOTHING, NOTHING)


def test_promise_is_wrong_if_either_session_saved_less_than_the_limit() -> None:
    assert FOUND.wrong == set()
    assert WRONG.wrong == {2}
    assert measured({1: (GAIN, GAIN), 2: (GAIN, ALMOST)}).wrong == {2}
    assert measured({1: (GAIN, GAIN), 2: (ALMOST, GAIN)}).wrong == {2}


def test_uncertain_saving_above_the_limit_is_not_wrong_and_no_gain() -> None:
    score = table(NOTHING, MAYBE)

    assert (score.wrong, score.gains, score.uncertain) == (set(), set(), {2})


def test_sessions_that_disagree_are_uncertain() -> None:
    score = measured({1: (GAIN, NOTHING), 2: (GAIN, GAIN)}, NOT_PROMISED)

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


def test_knows_which_plans_use_a_sorted_index_and_which_switch() -> None:
    assert [steps.uses_sorted_index for steps in (HASHED, SORTED, SWITCHED)] == [False, True, True]
    assert [steps.is_switched for steps in (HASHED, SORTED, SWITCHED)] == [False, False, True]
    assert not steps_pair((HASH, INDEX), (INDEX,)).uses_sorted_index
    assert FOUND.switched == {2}


def test_parallel_workers_for_one_query_only_are_a_switch() -> None:
    assert not steps_pair((HASH, GATHER, HASH, SCAN), (GATHER, SCAN)).is_switched
    assert steps_pair((HASH, GATHER, SCAN), (SCAN,)).is_switched
    merged = (UNIQUE, Step("Gather Merge"), Step("Sort"), SCAN)
    assert not steps_pair(merged, (GATHER, SCAN)).is_switched


@pytest.mark.parametrize(
    ("kinds", "expected"),
    [
        ([HASHED] * 10 + [SORTED] * 5 + [SWITCHED] * 5, Outcome.PASSED),
        ([HASHED] * 11 + [SORTED] * 4 + [SWITCHED] * 5, Outcome.DOES_NOT_COUNT),
        ([HASHED] * 10 + [SORTED] * 6 + [SWITCHED] * 4, Outcome.DOES_NOT_COUNT),
    ],
)
def test_counts_only_with_enough_hard_tables(kinds: list[StepsPair], expected: Outcome) -> None:
    assert decide([replace(FOUND, steps={2: steps}) for steps in kinds]) is expected
