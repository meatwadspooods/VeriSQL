"""Checks how an analysis joins its steps, without a database or Lean."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace

import pytest
from table_facts import HOLDINGS, KEY

from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import AnalyzeQuery, Proven
from verisql.domain.binding import BoundQuery, bind_query
from verisql.domain.query import Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.rewrite import CheckedPair, KeyNotReturned, NotProven
from verisql.domain.table import TableFacts

COLUMNS = ("account_id", "asset_id")
SAFE_QUERY = "SELECT DISTINCT account_id, asset_id FROM demo.holdings"
MISSING = Unsupported(Reason.TABLE_NOT_FOUND, "demo.holdings")


def accept(original: BoundQuery, candidate: BoundQuery) -> CheckedPair:
    return CheckedPair(original, candidate, certificate="text", checker="fingerprint")


@dataclass
class FakeWorld:
    """A table and a checker that write down in which order they are used."""

    tables: list[TableFacts | Unsupported]
    """What each reading of the table finds. The last one is repeated."""
    answer: Callable[[BoundQuery, BoundQuery], CheckedPair | NotProven] = accept
    steps: list[object] = field(default_factory=list)

    def read_table(self, name: TableName) -> TableFacts | Unsupported:
        self.steps.append(name)
        return self.tables.pop(0) if len(self.tables) > 1 else self.tables[0]

    def check_change(self, original: BoundQuery, candidate: BoundQuery) -> CheckedPair | NotProven:
        self.steps.append((original, candidate))
        return self.answer(original, candidate)

    def analyze(self, text: str) -> object:
        return AnalyzeQuery(read_query, self.read_table, self.check_change).analyze(text)


def bound(repeats: Repeats, table: TableFacts = HOLDINGS) -> BoundQuery:
    query = bind_query(Query(repeats, COLUMNS, HOLDINGS.name), table)
    assert isinstance(query, BoundQuery)
    return query


def test_change_is_proven_when_the_checker_accepts_it_and_the_table_stays_the_same() -> None:
    world = FakeWorld([HOLDINGS])
    pair = (bound(Repeats.REMOVE), bound(Repeats.KEEP))

    assert world.analyze(SAFE_QUERY) == Proven(accept(*pair), HOLDINGS)
    assert world.steps == [HOLDINGS.name, pair, HOLDINGS.name]


@pytest.mark.parametrize("answer", [NotProven.REJECTED, NotProven.INCONCLUSIVE])
def test_change_is_not_proven_without_the_checker(answer: NotProven) -> None:
    """The table changes too, but the checker's answer is what people should hear about."""
    world = FakeWorld([HOLDINGS, MISSING], lambda *_pair: answer)

    assert world.analyze(SAFE_QUERY) is answer


@pytest.mark.parametrize(
    "later",
    [
        pytest.param(replace(HOLDINGS, primary_key=None), id="Q05 key is gone"),
        pytest.param(replace(HOLDINGS, columns=HOLDINGS.columns[:2]), id="unused column is gone"),
        pytest.param(MISSING, id="table is gone"),
    ],
)
def test_change_is_stale_when_the_table_changes_during_the_check(
    later: TableFacts | Unsupported,
) -> None:
    assert FakeWorld([HOLDINGS, later]).analyze(SAFE_QUERY) is NotProven.STALE


@pytest.mark.parametrize("changed", [Repeats.REMOVE, Repeats.KEEP])
def test_sql_that_does_not_mean_the_same_query_is_rejected(changed: Repeats) -> None:
    """If VeriSQL wrote one query wrongly, the proof would be about another one than people see."""
    world = FakeWorld([HOLDINGS])
    texts: list[str] = []

    def read_wrongly(text: str) -> Query | Unsupported:
        query = read_query(text)
        assert isinstance(query, Query)
        texts.append(text)
        is_written_by_verisql = len(texts) > 1
        return (
            replace(query, filter=None)
            if is_written_by_verisql and query.repeats is changed
            else query
        )

    analysis = AnalyzeQuery(read_wrongly, world.read_table, world.check_change)

    assert analysis.analyze(f"{SAFE_QUERY} WHERE units = 5") is NotProven.REJECTED
    assert world.steps == [HOLDINGS.name]


def test_finds_a_key_that_is_not_made_of_the_first_columns() -> None:
    table = replace(HOLDINGS, primary_key=replace(KEY, columns=("units", "asset_id")))

    result = FakeWorld([table]).analyze(
        "SELECT DISTINCT account_id, asset_id, units FROM demo.holdings"
    )

    assert isinstance(result, Proven)
    assert result.pair.original.table.key_names == ("units", "asset_id")


def test_without_a_suggestion_nothing_is_checked() -> None:
    world = FakeWorld([HOLDINGS])

    result = world.analyze("SELECT DISTINCT asset_id, units FROM demo.holdings")

    assert world.steps == [TableName("demo", "holdings")]
    assert result == KeyNotReturned(
        Query(Repeats.REMOVE, ("asset_id", "units"), HOLDINGS.name), ("account_id",)
    )


def test_q06_refused_text_never_reaches_the_database() -> None:
    world = FakeWorld([HOLDINGS])

    result = world.analyze("SELECT random() FROM demo.holdings")

    assert result == Unsupported(Reason.NOT_IN_SUPPORTED_FORM, 14)
    assert world.steps == []


def test_passes_on_that_the_table_is_missing() -> None:
    assert FakeWorld([MISSING]).analyze("SELECT units FROM demo.holdings") == MISSING


def test_refuses_table_without_a_key() -> None:
    world = FakeWorld([replace(HOLDINGS, primary_key=None)])

    assert world.analyze("SELECT units FROM demo.holdings") == Unsupported(
        Reason.NO_PRIMARY_KEY, "demo.holdings"
    )
