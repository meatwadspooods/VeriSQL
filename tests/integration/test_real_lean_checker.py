"""Asks the real Lean checker. `make test` builds it first."""

import shutil
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import combinations, permutations
from pathlib import Path

import pytest
from table_facts import HOLDINGS, KEY

from verisql.adapters.lean_checker import CheckerError, LeanChecker
from verisql.domain.binding import BoundQuery, bind_query
from verisql.domain.query import ColumnEquals, Query, Repeats
from verisql.domain.rewrite import Candidate, CheckedPair, NotProven, propose_without_distinct
from verisql.domain.table import TableFacts

COLUMNS = ("account_id", "asset_id", "units")
CONDITIONS = (None, ColumnEquals("account_id", 7), ColumnEquals("units", 0))
ORIGINAL = Query(Repeats.REMOVE, COLUMNS, HOLDINGS.name, ColumnEquals("account_id", 7))


def bind(query: Query, table: TableFacts = HOLDINGS) -> BoundQuery:
    bound = bind_query(query, table)
    assert isinstance(bound, BoundQuery)
    return bound


def without_distinct(query: Query) -> Query:
    return replace(query, repeats=Repeats.KEEP)


def test_accepts_a_safe_change() -> None:
    pair = (bind(ORIGINAL), bind(without_distinct(ORIGINAL)))

    assert isinstance(LeanChecker().check(*pair), CheckedPair)


@pytest.mark.parametrize(
    "candidate",
    [
        pytest.param(ORIGINAL, id="still has DISTINCT"),
        pytest.param(
            replace(ORIGINAL, repeats=Repeats.KEEP, filter=ColumnEquals("account_id", 8)),
            id="Q04 other number",
        ),
        pytest.param(
            replace(ORIGINAL, repeats=Repeats.KEEP, columns=("asset_id", "account_id", "units")),
            id="Q03 other order",
        ),
    ],
)
def test_rejects_any_other_change(candidate: Query) -> None:
    assert LeanChecker().check(bind(ORIGINAL), bind(candidate)) is NotProven.REJECTED


def test_text_that_lean_cannot_read_is_inconclusive() -> None:
    original = bind(ORIGINAL)
    unreadable = replace(original, columns=(-1,))

    assert LeanChecker().check(unreadable, unreadable) is NotProven.INCONCLUSIVE


def test_python_and_lean_agree_on_every_small_query() -> None:
    cases = list(small_queries())
    with ThreadPoolExecutor(4) as pool:
        accepted = list(pool.map(lambda case: lean_accepts(*case), cases))

    assert accepted == [python_accepts(*case) for case in cases]
    assert accepted.count(True) == 189
    assert len(accepted) == 315


def small_queries() -> Iterator[tuple[Query, TableFacts]]:
    keys = [key for size in (1, 2, 3) for key in combinations(COLUMNS, size)]
    returned = [columns for size in (1, 2, 3) for columns in permutations(COLUMNS, size)]
    for key in keys:
        table = replace(HOLDINGS, primary_key=replace(KEY, columns=key))
        for columns in returned:
            for condition in CONDITIONS:
                yield Query(Repeats.REMOVE, columns, HOLDINGS.name, condition), table


def lean_accepts(query: Query, table: TableFacts) -> bool:
    pair = (bind(query, table), bind(without_distinct(query), table))
    answer = LeanChecker().ask(*pair)  # asking Lake 315 times would be slow
    if isinstance(answer, CheckedPair):
        assert (answer.original, answer.candidate) == pair
        return True
    assert answer is NotProven.REJECTED
    return False


def python_accepts(query: Query, table: TableFacts) -> bool:
    key = bind(query, table).table.key_names
    return isinstance(propose_without_distinct(query, key), Candidate)


@pytest.fixture
def copied_project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(LeanChecker().project, tmp_path / "lean"))


def test_changed_source_is_noticed(copied_project: Path) -> None:
    pair = (bind(ORIGINAL), bind(without_distinct(ORIGINAL)))
    assert isinstance(LeanChecker(copied_project).check(*pair), CheckedPair)

    with (copied_project / "VeriSQL" / "Query.lean").open("a") as source:
        source.write("-- changed\n")

    with pytest.raises(CheckerError, match="make build"):
        LeanChecker(copied_project).check(*pair)
