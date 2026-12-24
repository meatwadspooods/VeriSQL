"""Compares what VeriSQL says about speed with docs/sample-reports.md."""

from dataclasses import replace

import pytest
from sample_reports import sample_report
from test_report import PAIR

from verisql.application.measure_speed import Finding, MeasuredChange
from verisql.cli.report import describe_replay
from verisql.cli.speed_report import describe_speed
from verisql.domain.experiment import NoExperiment
from verisql.domain.rewrite import NotProven
from verisql.domain.speed import (
    NoGain,
    NotMeasured,
    SavesTime,
    SizeResult,
    SomeSizesOnly,
    Unclear,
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


def report_on(finding: Finding) -> str:
    return describe_speed(MeasuredChange(PAIR, finding))


@pytest.mark.parametrize(
    ("number", "finding"),
    [
        (12, SavesTime(SIZES, from_rows=50_000)),
        (16, NoExperiment.AT_MOST_ONE_ROW),
        (17, NoExperiment.TOO_MANY_COLUMNS),
        (18, NotMeasured.WRONG_ROW_COUNT),
        (18, NotMeasured.OTHER_STEPS),
        (19, NotMeasured.ANSWERS_DIFFER),
    ],
)
def test_report_matches_its_sample(number: int, finding: Finding) -> None:
    assert report_on(finding) == sample_report(number)


@pytest.mark.parametrize(
    ("number", "finding"),
    [(13, SomeSizesOnly(SOME)), (14, NoGain(ALMOST)), (15, Unclear(SLOWER))],
)
def test_report_starts_like_its_sample(number: int, finding: Finding) -> None:
    report = report_on(finding)

    assert report.startswith(sample_report(number))
    assert "What this does not tell you:" in report


def test_names_a_single_size_as_one() -> None:
    sizes = (*SIZES[:2], SIZES[3])

    report = report_on(SavesTime(sizes, from_rows=100_000))

    assert "\n\nAt 100,000 returned rows, the largest measured size, leaving out" in report


def test_compares_only_a_saving_that_is_certain() -> None:
    assert "1.9 ms is 10%" in report_on(SomeSizesOnly(SOME))
    assert "a lot for you" not in report_on(NoGain(ALMOST)) + report_on(Unclear(SLOWER))


@pytest.mark.parametrize("result", NotProven)
def test_evidence_that_does_not_hold_has_the_report_of_replay(result: NotProven) -> None:
    assert describe_speed(result) == describe_replay(result)
