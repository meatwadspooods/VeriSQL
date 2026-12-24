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
from verisql.adapters.throwaway_container import (
    ContainerError,
    ThrowawayContainer,
    find_local_docker,
)
from verisql.domain.binding import BoundColumnEquals, BoundQuery, BoundTable
from verisql.domain.experiment import (
    EVERY_SECOND_ROW,
    FEW_MATCHES,
    Experiment,
    Trial,
    plan_experiment,
)
from verisql.domain.query import ColumnEquals, Repeats, TableName
from verisql.domain.rewrite import CheckedPair
from verisql.domain.speed import NotMeasured, Observation


def experiment(
    key: tuple[int, ...], returned: tuple[int, ...], filtered: int | None = None
) -> Experiment:
    """A small experiment for a table with three columns, or more if the key needs them."""
    names = tuple("abcdef"[: max(3, len(key))])
    table = BoundTable(TableName("demo", "example"), names, key)
    condition = None if filtered is None else BoundColumnEquals(filtered, 7)
    original = BoundQuery(table, Repeats.REMOVE, returned, condition)
    pair = CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")
    whole = plan_experiment(pair)
    assert isinstance(whole, Experiment)
    trials = tuple(trial for trial in whole.trials if trial.returned_rows == 1_000)
    return replace(whole, trials=trials, warm_ups=1, pairs=2)


ORDINARY = experiment(key=(0, 1), returned=(0, 1, 2), filtered=0)


@pytest.fixture(scope="module")
def container() -> Iterator[ThrowawayContainer]:
    with ThrowawayContainer(find_local_docker()) as container:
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
    whole = plan_experiment(CheckedPair(*bound_pair(), certificate="text", checker="checker"))
    assert isinstance(whole, Experiment)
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
    """For this WHERE, the first table returns one row, and the last one returns repeated rows."""
    planned = without_key(matching(1, ORDINARY))
    first, last = (replace(planned, trials=(planned.trials[place],)) for place in (0, -1))
    laboratory = PostgresLaboratory(container)

    assert laboratory.run(first) is NotMeasured.WRONG_ROW_COUNT
    assert laboratory.run(last) is NotMeasured.ANSWERS_DIFFER
    both = replace(planned, trials=first.trials + last.trials)
    assert laboratory.run(both) is NotMeasured.ANSWERS_DIFFER


def test_other_number_of_columns_is_a_different_answer(container: ThrowawayContainer) -> None:
    planned = with_candidate(columns=("c1", "c2"))

    assert PostgresLaboratory(container).run(planned) is NotMeasured.ANSWERS_DIFFER


def test_table_has_the_planned_size_and_no_order(container: ThrowawayContainer) -> None:
    PostgresLaboratory(container).run(replace(ORDINARY, trials=(Trial(FEW_MATCHES, 1_000),)))

    printed = container.run_sql("SELECT c2 FROM lab.example ORDER BY ctid").split()

    assert len(printed) == 10_000
    assert printed != sorted(printed, key=int)


def test_free_choice_includes_the_switch_that_forced_steps_hide(
    container: ThrowawayContainer,
) -> None:
    """PostgreSQL leaves the sorted index as soon as nothing needs its order."""
    trial = Trial(EVERY_SECOND_ROW, 20_000)
    planned = replace(experiment(tuple(range(6)), tuple(range(6)), 0), trials=(trial,))
    laboratory = PostgresLaboratory(container)

    assert isinstance(laboratory.run(planned), tuple)

    original, candidate = container.run_sql(
        "".join(f"EXPLAIN {q.to_sql()};\\echo -\n" for q in (planned.original, planned.candidate))
    ).split("-\n")[:2]
    assert "Index Only Scan" in original
    assert "Seq Scan" in candidate


def test_failed_script_stops_at_the_first_error(container: ThrowawayContainer) -> None:
    with pytest.raises(ContainerError):
        container.run_sql("SELECT missing; SELECT 1;")


def test_container_is_closed_to_the_outside(container: ThrowawayContainer) -> None:
    details = inspect(
        container.name,
        "{{.HostConfig.NetworkMode}} {{len .HostConfig.PortBindings}} {{len .HostConfig.Binds}} "
        "{{.HostConfig.AutoRemove}} {{len .Mounts}}",
    )

    assert details == "none 0 0 true 0"


def test_container_is_gone_afterwards() -> None:
    with ThrowawayContainer(find_local_docker()) as container:
        assert inspect(container.name, "{{.State.Running}}") == "true"

    assert not exists(container.name)


def exists(name: str) -> bool:
    command = ["docker", "ps", "--all", "--quiet", "--filter", f"name={name}"]
    return bool(subprocess.run(command, capture_output=True, check=True).stdout)


def inspect(name: str, form: str) -> str:
    command = ["docker", "inspect", "--type", "container", "--format", form, name]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


WAIT_IN_CONTAINER = """
import signal, sys
from verisql.adapters.throwaway_container import ThrowawayContainer, find_local_docker
for number in (signal.SIGINT, signal.SIGTERM):
    signal.signal(number, lambda *_: sys.exit(1))
with ThrowawayContainer(find_local_docker()) as container:
    print(container.name, flush=True)
    container.run_sql("SELECT pg_sleep(60)")
"""


@pytest.mark.parametrize("stop", [signal.SIGINT, signal.SIGTERM])
def test_stopping_halfway_removes_the_container(stop: signal.Signals) -> None:
    """The program must turn both signals into an exit, as the command line does."""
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
    assert not exists(name)
