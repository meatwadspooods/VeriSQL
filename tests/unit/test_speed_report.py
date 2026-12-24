"""Compares what VeriSQL says about speed with docs/sample-reports.md."""

from dataclasses import replace

import pytest
from sample_reports import sample_line_about_saving_times, sample_report
from test_report import PAIR

from verisql.application.measure_speed import MeasuredChange, SpeedResult
from verisql.application.replay_speed import UnusableTimes
from verisql.cli.report import describe_replay
from verisql.cli.speed_report import (
    NO_TIMES_SAVED,
    TIMES_SAVED,
    describe_saved_speed,
    describe_speed,
)
from verisql.domain.experiment import NoExperiment
from verisql.domain.rewrite import NotProven
from verisql.domain.speed import (
    NoGain,
    NotMeasured,
    SavesTime,
    SizeResult,
    SomeSizesOnly,
    Unclear,
    Verdict,
)

SMALL = SizeResult(1_000, least_ms=-0.04, most_ms=0.13, saves_time=False)
SIZES = (
    SMALL,
    SizeResult(20_000, least_ms=0.82, most_ms=2.71, saves_time=False),
    SizeResult(50_000, least_ms=1.92, most_ms=7.06, saves_time=True),
    SizeResult(100_000, least_ms=3.86, most_ms=16.63, saves_time=True),
)
ALMOST = (SMALL, SizeResult(100_000, least_ms=1.29, most_ms=11.75, saves_time=False))
SOME = (SMALL, SIZES[2], ALMOST[1])
SLOWER = (replace(SMALL, least_ms=-0.8), *SIZES[1:])


def report_on(verdict: Verdict) -> str:
    return describe_speed(MeasuredChange(PAIR, verdict, observations=()))


@pytest.mark.parametrize(
    ("number", "result"),
    [
        (12, MeasuredChange(PAIR, SavesTime(SIZES, from_rows=50_000), observations=())),
        (16, NoExperiment.AT_MOST_ONE_ROW),
        (17, NoExperiment.TOO_MANY_COLUMNS),
        (18, NotMeasured.WRONG_ROW_COUNT),
        (18, NotMeasured.OTHER_STEPS),
        (19, NotMeasured.ANSWERS_DIFFER),
    ],
)
def test_report_matches_its_sample(number: int, result: SpeedResult) -> None:
    assert describe_speed(result) == sample_report(number)


@pytest.mark.parametrize(
    ("number", "verdict"),
    [(13, SomeSizesOnly(SOME)), (14, NoGain(ALMOST)), (15, Unclear(SLOWER))],
)
def test_report_starts_like_its_sample(number: int, verdict: Verdict) -> None:
    report = report_on(verdict)

    assert report.startswith(sample_report(number))
    assert "What this does not tell you:" in report


def test_unclear_speed_promises_no_size() -> None:
    report = report_on(Unclear(SLOWER))

    assert "not certain enough" in report
    assert "in every table" not in report


@pytest.mark.parametrize("reason", [*NoExperiment, *NotMeasured])
def test_every_reason_without_times_has_a_report(reason: NoExperiment | NotMeasured) -> None:
    assert describe_speed(reason)


def test_names_a_single_size_as_one() -> None:
    sizes = (*SIZES[:2], SIZES[3])

    report = report_on(SavesTime(sizes, from_rows=100_000))

    assert "\n\nAt 100,000 returned rows, the largest measured size, leaving out" in report


def test_compares_only_a_saving_that_is_certain() -> None:
    assert "1.9 ms is 10%" in report_on(SomeSizesOnly(SOME))
    assert "a lot for you" not in report_on(NoGain(ALMOST)) + report_on(Unclear(SLOWER))


def test_report_on_saved_times_names_its_source() -> None:
    change = MeasuredChange(PAIR, SavesTime(SIZES, from_rows=50_000), observations=())

    report = describe_saved_speed(change)

    assert sample_report(20) in report
    now, saved = (text.split("\n\nSupported: yes")[0] for text in (describe_speed(change), report))
    assert saved == now
    assert "on this computer" not in report


@pytest.mark.parametrize(
    ("number", "result"), [(21, UnusableTimes.OTHER_RULES), (22, UnusableTimes.DO_NOT_FIT)]
)
def test_unusable_times_match_their_samples(number: int, result: UnusableTimes) -> None:
    assert describe_saved_speed(result) == sample_report(number)


def test_lines_about_saving_match_their_samples() -> None:
    lines = [sample_line_about_saving_times(number) for number in (1, 2)]

    assert lines == [TIMES_SAVED, NO_TIMES_SAVED]


@pytest.mark.parametrize("result", NotProven)
def test_evidence_that_does_not_hold_has_the_report_of_replay(result: NotProven) -> None:
    assert describe_speed(result) == describe_replay(result) == describe_saved_speed(result)
