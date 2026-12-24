"""Checks how a proven change becomes an anonymous experiment."""

from dataclasses import replace
from typing import Any

import pytest
from table_facts import HOLDINGS

from verisql.domain.binding import (
    BoundColumnEquals,
    BoundQuery,
    BoundTable,
    bind_query,
)
from verisql.domain.experiment import (
    EVERY_SECOND_ROW,
    FEW_MATCHES,
    KINDS,
    SIZES,
    Experiment,
    NoExperiment,
    Trial,
    plan_experiment,
)
from verisql.domain.query import ColumnEquals, Query, Repeats, TableName
from verisql.domain.rewrite import CheckedPair


def checked_pair(columns: tuple[str, ...], condition: ColumnEquals | None = None) -> CheckedPair:
    original = bound(Query(Repeats.REMOVE, columns, HOLDINGS.name, condition))
    return CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")


def bound(query: Query) -> BoundQuery:
    result = bind_query(query, HOLDINGS)
    assert isinstance(result, BoundQuery)
    return result


def test_keeps_the_shape_and_no_names() -> None:
    pair = checked_pair(("units", "account_id", "asset_id"), ColumnEquals("account_id", 7))

    experiment = plan(pair)

    assert (
        experiment.original.to_sql() == "SELECT DISTINCT c3, c1, c2 FROM lab.example WHERE c1 = 0"
    )
    assert experiment.candidate.to_sql() == "SELECT c3, c1, c2 FROM lab.example WHERE c1 = 0"
    assert (experiment.columns, experiment.key) == (("c1", "c2", "c3"), ("c1", "c2"))


def test_candidate_is_taken_from_the_pair() -> None:
    """Otherwise a wrong candidate would never be compared."""
    pair = checked_pair(("account_id", "asset_id"))
    swapped = replace(pair, candidate=replace(pair.candidate, columns=(1, 0)))

    assert plan(swapped).candidate.columns == ("c2", "c1")


def test_tries_every_kind_of_table_with_every_size() -> None:
    whole_table = plan(checked_pair(("account_id", "asset_id")))
    filtered = plan(checked_pair(("account_id", "asset_id"), ColumnEquals("units", 5)))

    assert filtered.trials == tuple(Trial(kind, size) for kind in KINDS for size in SIZES)
    assert set(filtered.trials) - set(whole_table.trials) == {
        Trial(kind, size) for kind in (EVERY_SECOND_ROW, FEW_MATCHES) for size in SIZES
    }


def plan(pair: CheckedPair) -> Experiment:
    experiment = plan_experiment(pair)
    assert isinstance(experiment, Experiment)
    return experiment


@pytest.mark.parametrize(
    "change",
    [
        {"filter": BoundColumnEquals(0, 8)},
        {"filter": None},
        {"table": BoundTable(TableName("demo", "other"), ("account_id", "asset_id"), (0, 1))},
    ],
)
def test_new_names_never_hide_a_wrong_candidate(change: dict[str, Any]) -> None:
    pair = checked_pair(("account_id", "asset_id"), ColumnEquals("account_id", 7))

    with pytest.raises(ValueError, match="same rows"):
        plan_experiment(replace(pair, candidate=replace(pair.candidate, **change)))


@pytest.mark.parametrize(("width", "expected"), [(32, None), (33, NoExperiment.TOO_MANY_COLUMNS)])
def test_measures_no_query_that_is_too_wide_for_an_index(
    width: int, expected: NoExperiment | None
) -> None:
    names = tuple(f"n{number}" for number in range(width))
    result = plan_experiment(pair_on(BoundTable(TableName("demo", "wide"), names, (0,)), None))

    assert (result if isinstance(result, NoExperiment) else None) is expected


@pytest.mark.parametrize(
    ("key", "filtered", "expected"),
    [
        ((0,), 0, NoExperiment.AT_MOST_ONE_ROW),
        ((0,), 1, None),
        ((0, 1), 0, None),
        ((0,), None, None),
    ],
)
def test_filter_on_the_whole_key_leaves_nothing_to_measure(
    key: tuple[int, ...], filtered: int | None, expected: NoExperiment | None
) -> None:
    condition = None if filtered is None else BoundColumnEquals(filtered, 7)
    result = plan_experiment(
        pair_on(BoundTable(TableName("demo", "example"), ("a", "b"), key), condition)
    )

    assert (result if isinstance(result, NoExperiment) else None) is expected


def pair_on(table: BoundTable, condition: BoundColumnEquals | None) -> CheckedPair:
    """A pair that returns every column of the table."""
    everything = tuple(range(len(table.columns)))
    original = BoundQuery(table, Repeats.REMOVE, everything, condition)
    return CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")
