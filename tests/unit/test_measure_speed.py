"""Checks the order of the steps, without Lean, Docker or a clock."""

from dataclasses import replace

import pytest
from table_facts import HOLDINGS

from verisql.adapters.sql_reader import read_query
from verisql.application.measure_speed import Finding, MeasuredChange, MeasureSpeed
from verisql.application.replay_evidence import Evidence
from verisql.domain.binding import BoundQuery, bind_query
from verisql.domain.experiment import Experiment, NoExperiment
from verisql.domain.query import Repeats
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.speed import (
    NotMeasured,
    Observation,
    PairedTimes,
    SavesTime,
    SpeedPolicy,
)

EVIDENCE = Evidence("SELECT", "SELECT", HOLDINGS, "text", "checker")


def pair_for(text: str) -> CheckedPair:
    query = read_query(text)
    original = bind_query(query, HOLDINGS)  # type: ignore[arg-type]
    assert isinstance(original, BoundQuery)
    return CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")


PAIR = pair_for("SELECT DISTINCT account_id, asset_id FROM demo.holdings")


def always_saves(experiment: Experiment) -> tuple[Observation, ...]:
    session = (PairedTimes(5, 1),) * experiment.pairs
    return tuple(
        Observation(trial, (session,) * experiment.sessions) for trial in experiment.trials
    )


def never_run(_experiment: Experiment) -> NotMeasured:
    raise AssertionError("The laboratory was used.")


def test_measures_an_anonymous_copy_of_a_change_that_still_holds() -> None:
    seen = []

    def run(experiment: Experiment) -> tuple[Observation, ...]:
        seen.append(experiment)
        return always_saves(experiment)

    result = MeasureSpeed(lambda _evidence: PAIR, run, SpeedPolicy()).measure(EVIDENCE)

    assert isinstance(result, MeasuredChange)
    assert result.pair == PAIR
    assert isinstance(result.finding, SavesTime)
    assert seen[0].candidate.to_sql() == "SELECT c1, c2 FROM lab.example"


@pytest.mark.parametrize("answer", NotProven)
def test_measures_nothing_without_a_proof(answer: NotProven) -> None:
    use_case = MeasureSpeed(lambda _evidence: answer, never_run, SpeedPolicy())

    assert use_case.measure(EVIDENCE) is answer


def test_says_when_there_is_nothing_to_measure() -> None:
    one_key = replace(PAIR.original.table, primary_key=(0,))
    original = replace(
        pair_for(
            "SELECT DISTINCT account_id, asset_id FROM demo.holdings WHERE account_id = 7"
        ).original,
        table=one_key,
    )
    pair = replace(PAIR, original=original, candidate=replace(original, repeats=Repeats.KEEP))

    assert finding_of(pair, never_run) is NoExperiment.AT_MOST_ONE_ROW


@pytest.mark.parametrize("problem", NotMeasured)
def test_passes_on_why_nothing_was_measured(problem: NotMeasured) -> None:
    assert finding_of(PAIR, lambda _experiment: problem) is problem


def finding_of(pair: CheckedPair, run: object) -> Finding:
    use_case = MeasureSpeed(lambda _evidence: pair, run, SpeedPolicy())  # type: ignore[arg-type]
    result = use_case.measure(EVIDENCE)
    assert isinstance(result, MeasuredChange)
    return result.finding
