"""Checks the laboratory's decisions with prepared answers in the place of PostgreSQL."""

import json
from dataclasses import dataclass, field, replace
from typing import Any

import pytest
from checked_pairs import pair_on

from verisql.adapters.laboratory_sql import SEPARATOR
from verisql.adapters.postgres_laboratory import PostgresLaboratory, Progress
from verisql.adapters.throwaway_container import ContainerError, LocalDocker, ThrowawayContainer
from verisql.domain.binding import BoundTable
from verisql.domain.experiment import (
    EVERY_ROW,
    IN_MEMORY,
    PRESORTED,
    SORTING,
    Experiment,
    Trial,
)
from verisql.domain.experiment import plan_experiment as plan
from verisql.domain.query import TableName
from verisql.domain.speed import NotMeasured, Observation

ROWS = 1_000
DISTINCT_MS = 5_000.0

Step = dict[str, Any]
SCAN: Step = {"Node Type": "Seq Scan"}
INDEX: Step = {"Node Type": "Index Only Scan", "Index Name": "one"}
INDEX_PART: Step = {**INDEX, "Index Cond": "(c1 = 0)"}
SCAN_PART: Step = {**SCAN, "Filter": "(c1 = 0)"}
UNIQUE: Step = {"Node Type": "Unique"}
SORT: Step = {"Node Type": "Sort"}
GATHER: Step = {"Node Type": "Gather"}
GATHER_MERGE: Step = {"Node Type": "Gather Merge"}
HASH: Step = {"Node Type": "Aggregate", "Strategy": "Hashed", "HashAgg Batches": 1}


@dataclass(frozen=True)
class Answers:
    """What PostgreSQL prints for one table."""

    columns: tuple[str, str] = ("a|integer", "a|integer")
    different: int | str = 0
    original: tuple[Step, ...] = (HASH, SCAN)
    candidate: tuple[Step, ...] = (SCAN,)
    rows: tuple[int, int] = (ROWS, ROWS)


class PreparedContainer(ThrowawayContainer):
    """Prints prepared answers. The n-th query takes n ms, and DISTINCT adds five seconds."""

    def __init__(self, *answers: Answers, lost_times: int = 0) -> None:
        super().__init__(LocalDocker("unix:///nowhere"))
        self.answers = list(answers)
        self.lost_times = lost_times
        self.scripts: list[str] = []

    def run_sql(self, script: str) -> str:
        if "CREATE TABLE" in script:
            return ""
        self.scripts.append(script)
        if "\\gdesc" in script:
            return SEPARATOR.join(self.answers[0].columns)
        if "EXCEPT ALL" in script:
            return str(self.answers[0].different)
        if "EXPLAIN" in script:
            return self.print_plans(self.answers.pop(0))
        return self.print_times(script.split("\\timing on\n")[1].splitlines())

    def print_plans(self, answers: Answers) -> str:
        return SEPARATOR.join(
            (
                print_plan(answers.original, answers.rows[0]),
                print_plan(answers.candidate, answers.rows[1]),
            )
        )

    def print_times(self, queries: list[str]) -> str:
        times = [
            number + DISTINCT_MS * ("DISTINCT" in query) for number, query in enumerate(queries)
        ]
        return "".join(f"Time: {time:.3f} ms\n" for time in times[self.lost_times :])


def print_plan(steps: tuple[Step, ...], rows: int) -> str:
    plan: Step = {}
    for step in reversed(steps):
        plan = {**step, "Plans": [plan]} if plan else dict(step)
    return json.dumps([{"Plan": {**plan, "Actual Rows": float(rows)}}])


@dataclass(frozen=True)
class Laboratory:
    container: PreparedContainer
    trials: tuple[Trial, ...] = field(default=(Trial(IN_MEMORY, ROWS),))
    progress: Progress = lambda _number, _total: None

    def run(self) -> tuple[Observation, ...] | NotMeasured:
        table = BoundTable(TableName("demo", "example"), ("a", "b"), (0,))
        experiment = plan(pair_on(table, (0, 1)))
        assert isinstance(experiment, Experiment)
        laboratory = PostgresLaboratory(self.container, self.progress)
        return laboratory.run(replace(experiment, trials=self.trials))


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param(Answers(columns=("a|integer", "a|bigint")), id="another type"),
        pytest.param(Answers(different=1), id="another row"),
        pytest.param(Answers(rows=(ROWS, ROWS + 1)), id="another number of rows"),
        pytest.param(Answers(rows=(ROWS + 1, ROWS)), id="also not the number we asked for"),
    ],
)
def test_any_difference_between_the_answers_counts(answers: Answers) -> None:
    assert Laboratory(PreparedContainer(answers)).run() is NotMeasured.ANSWERS_DIFFER


def test_different_columns_are_found_before_comparing_rows() -> None:
    """PostgreSQL cannot compare the rows of answers with another number of columns."""
    container = PreparedContainer(Answers(columns=("a|integer", "a|integer\nb|integer")))

    assert Laboratory(container).run() is NotMeasured.ANSWERS_DIFFER
    assert not any("EXCEPT ALL" in script for script in container.scripts)


def test_different_answers_end_the_experiment() -> None:
    """A later problem with Docker or PostgreSQL could otherwise hide them."""
    container = PreparedContainer(Answers(different=1))
    laboratory = Laboratory(container, trials=(Trial(IN_MEMORY, ROWS), Trial(SORTING, ROWS)))

    assert laboratory.run() is NotMeasured.ANSWERS_DIFFER
    assert "EXCEPT ALL" in container.scripts[-1]
    assert "EXPLAIN" not in container.scripts[-1]


def test_different_answers_win_over_an_earlier_problem() -> None:
    container = PreparedContainer(Answers(rows=(1, 1)), Answers(different=1))
    laboratory = Laboratory(container, trials=(Trial(IN_MEMORY, ROWS), Trial(IN_MEMORY, ROWS)))

    assert laboratory.run() is NotMeasured.ANSWERS_DIFFER


def test_later_table_without_a_problem_does_not_hide_an_earlier_one() -> None:
    container = PreparedContainer(Answers(rows=(1, 1)), Answers())
    laboratory = Laboratory(container, trials=(Trial(IN_MEMORY, ROWS), Trial(IN_MEMORY, ROWS)))

    assert laboratory.run() is NotMeasured.WRONG_ROW_COUNT


def test_wrong_number_of_rows_is_not_measured() -> None:
    answers = Answers(rows=(ROWS - 1, ROWS - 1))

    assert Laboratory(PreparedContainer(answers)).run() is NotMeasured.WRONG_ROW_COUNT


@pytest.mark.parametrize(
    ("trial", "original", "candidate"),
    [
        (PRESORTED, (UNIQUE, INDEX), (INDEX,)),
        (IN_MEMORY, (HASH, SCAN), (SCAN,)),
        (SORTING, (UNIQUE, SORT, SCAN), (SCAN,)),
    ],
)
def test_accepts_the_steps_that_the_table_is_for(
    trial: Any, original: tuple[Step, ...], candidate: tuple[Step, ...]
) -> None:
    container = PreparedContainer(Answers(original=original, candidate=candidate))

    observations = Laboratory(container, trials=(Trial(trial, ROWS),)).run()

    assert isinstance(observations, tuple)


@pytest.mark.parametrize(
    ("original", "candidate"),
    [
        pytest.param((UNIQUE, SORT, SCAN), (SCAN,), id="another way to remove repeats"),
        pytest.param((SCAN,), (SCAN,), id="nothing removed"),
        pytest.param((HASH, SCAN), (HASH, SCAN), id="both remove"),
        pytest.param((SCAN,), (HASH, SCAN), id="only the candidate removes"),
        pytest.param((HASH, SCAN), (INDEX,), id="another way to read the table"),
        pytest.param((HASH, INDEX), ({**INDEX, "Index Name": "two"},), id="another index"),
        pytest.param(
            (HASH, {**INDEX, "Index Cond": "(c1 = 0)"}),
            ({**INDEX, "Filter": "(c1 = 0)"},),
            id="another use of the index",
        ),
        pytest.param((HASH, GATHER, SCAN), (SCAN,), id="parallel"),
        pytest.param(({**HASH, "HashAgg Batches": 5}, SCAN), (SCAN,), id="not in memory"),
    ],
)
def test_other_steps_are_not_measured(
    original: tuple[Step, ...], candidate: tuple[Step, ...]
) -> None:
    container = PreparedContainer(Answers(original=original, candidate=candidate))

    assert Laboratory(container).run() is NotMeasured.OTHER_STEPS


@pytest.mark.parametrize(
    ("original", "candidate"),
    [
        pytest.param((UNIQUE, INDEX), (INDEX,), id="both read the index"),
        pytest.param((HASH, SCAN), (SCAN,), id="both read the table"),
        pytest.param(({**HASH, "HashAgg Batches": 5}, SCAN), (SCAN,), id="not in memory"),
        pytest.param((UNIQUE, SORT, SCAN), (SCAN,), id="sorting"),
        pytest.param((UNIQUE, INDEX), (SCAN,), id="leaves the index"),
        pytest.param((UNIQUE, INDEX_PART), (SCAN_PART,), id="leaves the index with a condition"),
    ],
)
def test_free_choice_accepts_the_same_reading_and_the_known_switch(
    original: tuple[Step, ...], candidate: tuple[Step, ...]
) -> None:
    assert isinstance(run_free_choice(original, candidate), tuple)


@pytest.mark.parametrize(
    ("original", "candidate"),
    [
        pytest.param((SCAN,), (SCAN,), id="nothing removed"),
        pytest.param((INDEX,), (SCAN,), id="nothing removed, but a switch"),
        pytest.param((HASH, INDEX), (SCAN,), id="switch without a need for order"),
        pytest.param((UNIQUE, SCAN), (INDEX,), id="switch to the index"),
        pytest.param((UNIQUE, INDEX_PART), (SCAN,), id="condition lost"),
        pytest.param((UNIQUE, INDEX), (SCAN_PART,), id="condition added"),
        pytest.param(
            (UNIQUE, INDEX_PART), ({**SCAN, "Filter": "(c1 = 1)"},), id="another condition"
        ),
        pytest.param((UNIQUE, INDEX), (HASH, SCAN), id="candidate also removes"),
        pytest.param((HASH, GATHER, SCAN), (GATHER, SCAN), id="both parallel"),
        pytest.param((UNIQUE, GATHER_MERGE, INDEX), (GATHER_MERGE, INDEX), id="both merged"),
        pytest.param((HASH, UNIQUE, INDEX), (UNIQUE, INDEX), id="both remove"),
        pytest.param(
            (UNIQUE, {**INDEX, "Filter": "(c1 = 0)"}), (SCAN,), id="condition outside the index"
        ),
        pytest.param((UNIQUE, INDEX), ({"Node Type": "Bitmap Heap Scan"},), id="unknown switch"),
        pytest.param(
            (UNIQUE, {**INDEX, "Node Type": "Index Scan"}), (SCAN,), id="index with the table"
        ),
    ],
)
def test_free_choice_refuses_every_other_switch(
    original: tuple[Step, ...], candidate: tuple[Step, ...]
) -> None:
    assert run_free_choice(original, candidate) is NotMeasured.OTHER_STEPS


def run_free_choice(
    original: tuple[Step, ...], candidate: tuple[Step, ...]
) -> tuple[Observation, ...] | NotMeasured:
    container = PreparedContainer(Answers(original=original, candidate=candidate))
    return Laboratory(container, trials=(Trial(EVERY_ROW, ROWS),)).run()


def test_known_switch_is_refused_where_postgresql_has_no_choice() -> None:
    container = PreparedContainer(Answers(original=(UNIQUE, INDEX), candidate=(SCAN,)))

    assert Laboratory(container, trials=(Trial(PRESORTED, ROWS),)).run() is NotMeasured.OTHER_STEPS


def test_pairs_the_times_of_neighbours_in_a_balanced_random_order() -> None:
    observations = Laboratory(PreparedContainer(Answers())).run()

    assert isinstance(observations, tuple)
    orders = []
    for session in observations[0].sessions:
        gaps = [pair.original_ms - DISTINCT_MS - pair.candidate_ms for pair in session]
        starts = [min(pair.original_ms - DISTINCT_MS, pair.candidate_ms) for pair in session]
        assert starts == [10 + 2 * number for number in range(30)]  # 5 warm-ups of each query
        assert sorted(gaps) == [-1.0] * 15 + [1.0] * 15
        orders.append(gaps)
    assert len(orders) == 2
    assert orders[0] != orders[1] != sorted(orders[1])


def test_same_experiment_uses_the_same_order() -> None:
    first, second = (Laboratory(PreparedContainer(Answers())).run() for _ in range(2))

    assert first == second


def test_checks_and_times_under_the_same_settings() -> None:
    container = PreparedContainer(Answers())

    Laboratory(container).run()

    _, *checks = container.scripts
    settings = [line for line in checks[0].splitlines() if line.startswith("SET ")]
    assert "SET max_parallel_workers_per_gather = 0;" in settings
    assert len(checks) == 4  # rows, steps and two sessions of timing
    for script in checks:
        assert [line for line in script.splitlines() if line.startswith("SET ")] == settings


def test_tells_which_table_it_works_on() -> None:
    seen: list[tuple[int, int]] = []
    laboratory = Laboratory(
        PreparedContainer(Answers(), Answers(rows=(1, 1))),
        trials=(Trial(IN_MEMORY, ROWS), Trial(IN_MEMORY, ROWS)),
        progress=lambda number, total: seen.append((number, total)),
    )

    laboratory.run()

    assert seen == [(1, 2), (2, 2)]


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param(Answers(columns=("", "")), id="no columns"),
        pytest.param(Answers(columns=("a|integer", "")), id="one description"),
        pytest.param(Answers(different=""), id="no number of different rows"),
    ],
)
def test_missing_answer_is_an_error_and_no_result(answers: Answers) -> None:
    with pytest.raises(ContainerError, match="did not answer completely"):
        Laboratory(PreparedContainer(answers)).run()


def test_missing_time_is_an_error() -> None:
    with pytest.raises(ContainerError, match="every time"):
        Laboratory(PreparedContainer(Answers(), lost_times=1)).run()
