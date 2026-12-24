"""Runs small experiments in the real throwaway container."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import replace

import pytest

from verisql.adapters.postgres_laboratory import PostgresLaboratory
from verisql.adapters.throwaway_container import ThrowawayContainer
from verisql.domain.binding import BoundColumnEquals, BoundQuery, BoundTable
from verisql.domain.experiment import Experiment
from verisql.domain.query import ColumnEquals, Repeats, TableName
from verisql.domain.rewrite import CheckedPair
from verisql.domain.speed import NotMeasured, Observation


def experiment(
    key: tuple[int, ...], returned: tuple[int, ...], filtered: int | None = None
) -> Experiment:
    """A small experiment for a table with three columns."""
    table = BoundTable(TableName("demo", "example"), ("a", "b", "c"), key)
    condition = None if filtered is None else BoundColumnEquals(filtered, 7)
    original = BoundQuery(table, Repeats.REMOVE, returned, condition)
    pair = CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")
    whole = Experiment.of(pair)
    trials = tuple(trial for trial in whole.trials if trial.returned_rows == 1_000)
    return replace(whole, trials=trials, warm_ups=1, pairs=2)


ORDINARY = experiment(key=(0, 1), returned=(0, 1, 2), filtered=0)


@pytest.fixture(scope="module")
def container() -> Iterator[ThrowawayContainer]:
    with ThrowawayContainer() as container:
        yield container


@pytest.mark.parametrize(
    "planned",
    [
        pytest.param(experiment((0, 1), (0, 1)), id="key"),
        pytest.param(experiment((0, 1), (2, 1, 0)), id="key and more"),
        pytest.param(experiment((1, 0), (0, 1), 0), id="filter on the last key column"),
        pytest.param(ORDINARY, id="filter on the first key column"),
        pytest.param(experiment((0, 1), (0, 1), 2), id="filter on a column that is not returned"),
        pytest.param(experiment((0,), (0, 1), 1), id="one key column"),
        pytest.param(experiment((0, 1, 2), (0, 1, 2)), id="three key columns"),
    ],
)
def test_measures_every_shape_in_every_kind_of_table(
    container: ThrowawayContainer, planned: Experiment
) -> None:
    observations = PostgresLaboratory(container).run(planned)

    assert not isinstance(observations, NotMeasured)
    assert tuple(observation.trial for observation in observations) == planned.trials
    for observation in observations:
        assert [len(session) for session in observation.sessions] == [2, 2]
        assert all(pair.original_ms > 0 < pair.candidate_ms for pair in observation.pairs())


def test_largest_size_produces_every_way_to_remove_repeats(container: ThrowawayContainer) -> None:
    whole = Experiment.of(
        CheckedPair(*bound_pair(), certificate="text", checker="checker"),
    )
    largest = tuple(trial for trial in whole.trials if trial.returned_rows == 100_000)

    observations = PostgresLaboratory(container).run(
        replace(whole, trials=largest, warm_ups=1, pairs=2)
    )

    assert not isinstance(observations, NotMeasured)
    assert all(isinstance(observation, Observation) for observation in observations)


def bound_pair() -> tuple[BoundQuery, BoundQuery]:
    table = BoundTable(TableName("demo", "example"), ("a", "b", "c"), (0, 1))
    original = BoundQuery(table, Repeats.REMOVE, (0, 1, 2), BoundColumnEquals(0, 7))
    return original, replace(original, repeats=Repeats.KEEP)


def with_candidate(**change: object) -> Experiment:
    return replace(ORDINARY, candidate=replace(ORDINARY.candidate, **change))  # type: ignore[arg-type]


def matching(value: int, planned: Experiment) -> Experiment:
    condition = ColumnEquals("c1", value)
    return replace(
        planned,
        original=replace(planned.original, filter=condition),
        candidate=replace(planned.candidate, filter=condition),
    )


def without_key(planned: Experiment) -> Experiment:
    """Only the column c3, which repeats. DISTINCT is needed here."""
    return replace(
        planned,
        original=replace(planned.original, columns=("c3",)),
        candidate=replace(planned.candidate, columns=("c3",)),
    )


ONLY_ONE_KIND = replace(ORDINARY, trials=ORDINARY.trials[1:2])


@pytest.mark.parametrize(
    ("planned", "expected"),
    [
        pytest.param(
            without_key(replace(ONLY_ONE_KIND, key=("c1", "c2"))),
            NotMeasured.ANSWERS_DIFFER,
            id="repeated rows",
        ),
        pytest.param(
            with_candidate(columns=("c2", "c1", "c3")),
            NotMeasured.ANSWERS_DIFFER,
            id="swapped columns",
        ),
        pytest.param(
            with_candidate(filter=ColumnEquals("c1", 1)),
            NotMeasured.ANSWERS_DIFFER,
            id="other rows",
        ),
        pytest.param(matching(1, ORDINARY), NotMeasured.WRONG_ROW_COUNT, id="wrong number of rows"),
        pytest.param(
            with_candidate(repeats=Repeats.REMOVE), NotMeasured.OTHER_STEPS, id="nothing removed"
        ),
    ],
)
def test_never_measures_a_wrong_experiment(
    container: ThrowawayContainer, planned: Experiment, expected: NotMeasured
) -> None:
    assert PostgresLaboratory(container).run(planned) is expected


def test_different_answers_win_over_an_earlier_problem(container: ThrowawayContainer) -> None:
    """The first table has the wrong number of rows, and the last one gives different answers."""
    first, *_, last = ORDINARY.trials
    planned = replace(
        without_key(ORDINARY), trials=(replace(first, returned_rows=10), replace(last))
    )

    assert PostgresLaboratory(container).run(planned) is NotMeasured.ANSWERS_DIFFER


def test_container_is_closed_to_the_outside(container: ThrowawayContainer) -> None:
    details = inspect(
        container.name,
        "{{.HostConfig.NetworkMode}} {{len .HostConfig.PortBindings}} {{len .HostConfig.Binds}} "
        "{{.HostConfig.AutoRemove}} {{len .Mounts}}",
    )

    assert details == "none 0 0 true 0"


def test_container_is_gone_afterwards() -> None:
    with ThrowawayContainer() as container:
        assert inspect(container.name, "{{.State.Running}}") == "true"

    assert inspect(container.name, "{{.State.Running}}") == ""


def inspect(name: str, form: str) -> str:
    command = ["docker", "inspect", "--type", "container", "--format", form, name]
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


WAIT_IN_CONTAINER = """
import signal, sys
from verisql.adapters.throwaway_container import ThrowawayContainer
signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
with ThrowawayContainer() as container:
    print(container.name, flush=True)
    container.run_sql("SELECT pg_sleep(60)")
"""


@pytest.mark.parametrize("stop", [signal.SIGINT, signal.SIGTERM])
def test_stopping_halfway_removes_the_container(stop: signal.Signals) -> None:
    with subprocess.Popen(
        [sys.executable, "-c", WAIT_IN_CONTAINER],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=dict(os.environ),
    ) as running:
        assert running.stdout is not None
        name = running.stdout.readline().strip()
        time.sleep(0.5)  # so that the query has started
        running.send_signal(stop)
        running.wait(timeout=30)

    assert name
    assert inspect(name, "{{.State.Running}}") == ""
