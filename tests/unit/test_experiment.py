"""Checks how a proven change becomes an anonymous experiment."""

from dataclasses import replace

import pytest
from table_facts import HOLDINGS

from verisql.domain.binding import BoundQuery, bind_query
from verisql.domain.experiment import (
    FEW_MATCHES,
    KINDS,
    PRESORTED,
    SIZES,
    Experiment,
    Trial,
    returns_at_most_one_row,
)
from verisql.domain.query import ColumnEquals, Query, Repeats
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

    experiment = Experiment.of(pair)

    assert (
        experiment.original.to_sql() == "SELECT DISTINCT c3, c1, c2 FROM lab.example WHERE c1 = 0"
    )
    assert experiment.candidate.to_sql() == "SELECT c3, c1, c2 FROM lab.example WHERE c1 = 0"
    assert (experiment.columns, experiment.key) == (("c1", "c2", "c3"), ("c1", "c2"))


def test_candidate_is_taken_from_the_pair() -> None:
    """Otherwise a wrong candidate would never be compared."""
    pair = checked_pair(("account_id", "asset_id"))
    swapped = replace(pair, candidate=replace(pair.candidate, columns=(1, 0)))

    assert Experiment.of(swapped).candidate.columns == ("c2", "c1")


def test_tries_every_kind_of_table_with_every_size() -> None:
    whole_table = Experiment.of(checked_pair(("account_id", "asset_id")))
    filtered = Experiment.of(checked_pair(("account_id", "asset_id"), ColumnEquals("units", 5)))

    assert filtered.trials == tuple(Trial(kind, size) for kind in KINDS for size in SIZES)
    assert set(filtered.trials) - set(whole_table.trials) == {
        Trial(FEW_MATCHES, size) for size in SIZES
    }


def test_too_many_columns_for_an_index_never_arrive_sorted() -> None:
    names = tuple(f"n{number}" for number in range(33))
    column = HOLDINGS.columns[0]
    table = replace(HOLDINGS, columns=tuple(replace(column, name=name) for name in names))
    assert table.primary_key is not None
    table = replace(table, primary_key=replace(table.primary_key, columns=("n0",)))
    original = bind_query(Query(Repeats.REMOVE, names, table.name), table)
    assert isinstance(original, BoundQuery)
    pair = CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")

    kinds = {trial.kind for trial in Experiment.of(pair).trials}

    assert PRESORTED not in kinds
    assert len(kinds) == 3


@pytest.mark.parametrize(
    ("key", "filtered", "expected"),
    [
        (("account_id",), "account_id", True),
        (("account_id",), "asset_id", False),
        (("account_id", "asset_id"), "account_id", False),
        (("account_id",), None, False),
    ],
)
def test_filter_on_the_whole_key_returns_at_most_one_row(
    key: tuple[str, ...], filtered: str | None, *, expected: bool
) -> None:
    assert HOLDINGS.primary_key is not None
    table = replace(HOLDINGS, primary_key=replace(HOLDINGS.primary_key, columns=key))
    condition = ColumnEquals(filtered, 7) if filtered else None
    query = Query(Repeats.REMOVE, ("account_id", "asset_id"), table.name, condition)
    original = bind_query(query, table)
    assert isinstance(original, BoundQuery)

    assert returns_at_most_one_row(original) is expected
    if expected:
        pair = CheckedPair(original, replace(original, repeats=Repeats.KEEP), "text", "checker")
        with pytest.raises(ValueError, match="at most one row"):
            Experiment.of(pair)
