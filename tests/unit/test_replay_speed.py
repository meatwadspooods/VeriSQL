"""Checks how a result is worked out again from saved times, without Lean, Docker or a clock."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from made_up_times import always_loses, uneven_times
from test_measure_speed import EVIDENCE, PAIR

from verisql.adapters.private_file import PrivateFileError
from verisql.adapters.speed_file import load_speed, save_speed
from verisql.application.measure_speed import MeasuredChange, MeasureSpeed, RunExperiment
from verisql.application.replay_speed import (
    ReplaySpeed,
    SpeedEvidence,
    UnusableTimes,
    speed_evidence_of,
)
from verisql.domain.binding import BoundColumnEquals, BoundQuery
from verisql.domain.experiment import RULES
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.speed import NoGain, PairedTimes, SavesTime, SpeedPolicy, Unclear

FINGERPRINT = "fingerprint of the evidence"


def measure(run: RunExperiment) -> MeasuredChange:
    result = MeasureSpeed(lambda _evidence: PAIR, run, SpeedPolicy()).measure(EVIDENCE)
    assert isinstance(result, MeasuredChange)
    return result


MEASURED = measure(uneven_times)
SPEED = speed_evidence_of(MEASURED, FINGERPRINT)


def replay(
    speed: SpeedEvidence, answer: CheckedPair | NotProven = PAIR
) -> MeasuredChange | NotProven | UnusableTimes:
    use_case = ReplaySpeed(lambda _: answer, lambda _: FINGERPRINT, SpeedPolicy())
    return use_case.replay_times(EVIDENCE, speed)


def test_saved_times_lead_to_the_same_result() -> None:
    assert isinstance(MEASURED.verdict, SavesTime)
    assert replay(SPEED) == MEASURED


def test_slower_result_is_the_same_again() -> None:
    measured = measure(always_loses)

    result = replay(speed_evidence_of(measured, FINGERPRINT))

    assert result == measured
    assert isinstance(measured.verdict, Unclear)


def test_result_comes_from_the_times_and_not_from_the_file() -> None:
    no_gain = ((PairedTimes(5, 5),) * 30,) * 2
    tables = tuple(replace(table, sessions=no_gain) for table in SPEED.tables)

    result = replay(replace(SPEED, tables=tables))

    assert isinstance(result, MeasuredChange)
    assert isinstance(result.verdict, NoGain)


@pytest.mark.parametrize("answer", NotProven)
def test_times_mean_nothing_without_a_proof(answer: NotProven) -> None:
    assert replay(SPEED, answer) is answer


@pytest.mark.parametrize("difference", [-1, 1])
def test_older_and_newer_rules_make_the_times_stale(difference: int) -> None:
    speed = replace(SPEED, rules=SPEED.rules + difference)

    assert replay(speed) is UnusableTimes.OTHER_RULES


FIRST, *REST = SPEED.tables


def with_first(**change: object) -> SpeedEvidence:
    return replace(SPEED, tables=(replace(FIRST, **change), *REST))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "speed",
    [
        pytest.param(replace(SPEED, evidence_fingerprint="another"), id="other evidence"),
        pytest.param(
            replace(SPEED, evidence_fingerprint="another", rules=99), id="other evidence and rules"
        ),
        pytest.param(replace(SPEED, tables=()), id="no tables"),
        pytest.param(replace(SPEED, tables=tuple(REST)), id="first table missing"),
        pytest.param(replace(SPEED, tables=SPEED.tables[:-1]), id="last table missing"),
        pytest.param(replace(SPEED, tables=(*SPEED.tables, FIRST)), id="one table more"),
        pytest.param(replace(SPEED, tables=(*REST, FIRST)), id="other order"),
        pytest.param(with_first(kind="another"), id="other kind of table"),
        pytest.param(with_first(returned_rows=100_000), id="other size"),
        pytest.param(with_first(sessions=FIRST.sessions[:1]), id="missing session"),
        pytest.param(
            with_first(sessions=(FIRST.sessions[0], FIRST.sessions[1][1:])), id="missing pair"
        ),
        pytest.param(
            with_first(sessions=(FIRST.sessions[0], FIRST.sessions[1] * 2)), id="more pairs"
        ),
    ],
)
def test_times_that_do_not_belong_to_the_evidence_are_rejected(speed: SpeedEvidence) -> None:
    assert replay(speed) is UnusableTimes.DO_NOT_FIT


def test_query_with_nothing_to_measure_has_no_times() -> None:
    def one_row(query: BoundQuery) -> BoundQuery:
        table = replace(query.table, primary_key=(0,))
        return replace(query, table=table, filter=BoundColumnEquals(0, 7))

    pair = replace(PAIR, original=one_row(PAIR.original), candidate=one_row(PAIR.candidate))

    assert replay(SPEED, pair) is UnusableTimes.DO_NOT_FIT


RULES_LINE = f'"rules": {RULES}'
FIRST_TIME = f"{FIRST.sessions[0][0].original_ms},"


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    path = tmp_path / "speed.json"
    save_speed(path, SPEED)
    return path


def test_file_brings_back_every_time(saved: Path) -> None:
    assert load_speed(saved) == SPEED


def test_file_holds_no_name_and_no_query(saved: Path) -> None:
    text = saved.read_text()

    for private in ("demo", "holdings", "account_id", "SELECT"):
        assert private not in text


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(lambda text: text.replace(RULES_LINE, '"rules": "1"'), id="text"),
        pytest.param(lambda text: text.replace(RULES_LINE, f'{RULES_LINE}, "note": 1'), id="more"),
        pytest.param(lambda text: text.replace(FIRST_TIME, "NaN,", 1), id="not a number"),
        pytest.param(lambda text: text.replace(FIRST_TIME, "-5.0,", 1), id="negative time"),
        pytest.param(lambda text: text.replace(FIRST_TIME, "5,", 1), id="other spelling"),
        pytest.param(lambda text: text.replace(FIRST_TIME, "1e+306,", 1), id="huge time"),
        pytest.param(lambda text: text.replace(FIRST_TIME, "0.0001,", 1), id="tiny time"),
        pytest.param(lambda text: text.replace(RULES_LINE, f'"rules": {"1" * 5_000}'), id="long"),
        pytest.param(lambda text: text[:-1], id="cut off"),
        pytest.param(lambda _text: "{}", id="another file"),
    ],
)
def test_refuses_text_that_it_would_not_write(saved: Path, edit: Callable[[str], str]) -> None:
    before = saved.read_text()
    saved.write_text(edit(before))
    assert saved.read_text() != before

    with pytest.raises(PrivateFileError, match="The speed file is damaged"):
        load_speed(saved)
