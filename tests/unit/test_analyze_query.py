"""Checks how an analysis joins its steps, without a database."""

from dataclasses import replace

from table_facts import HOLDINGS, KEY

from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import AnalyzeQuery
from verisql.domain.query import Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.rewrite import Candidate, KeyNotReturned
from verisql.domain.table import TableFacts

COLUMNS = ("account_id", "asset_id")


def analysis_of(table: TableFacts | Unsupported) -> AnalyzeQuery:
    return AnalyzeQuery(read_query, lambda _name: table)


def test_proposes_a_change() -> None:
    result = analysis_of(HOLDINGS).analyze(
        "SELECT DISTINCT account_id, asset_id FROM demo.holdings"
    )

    assert result == Candidate(
        original=Query(Repeats.REMOVE, COLUMNS, HOLDINGS.name),
        suggested=Query(Repeats.KEEP, COLUMNS, HOLDINGS.name),
        key=COLUMNS,
    )


def test_finds_a_key_that_is_not_made_of_the_first_columns() -> None:
    table = replace(HOLDINGS, primary_key=replace(KEY, columns=("units", "asset_id")))

    result = analysis_of(table).analyze(
        "SELECT DISTINCT account_id, asset_id, units FROM demo.holdings"
    )

    assert isinstance(result, Candidate)
    assert result.key == ("units", "asset_id")


def test_uses_the_key_of_the_table_that_the_query_names() -> None:
    asked: list[TableName] = []

    def read_table(name: TableName) -> TableFacts:
        asked.append(name)
        return HOLDINGS

    result = AnalyzeQuery(read_query, read_table).analyze(
        "SELECT DISTINCT asset_id, units FROM demo.holdings"
    )

    assert asked == [TableName("demo", "holdings")]
    assert result == KeyNotReturned(
        Query(Repeats.REMOVE, ("asset_id", "units"), HOLDINGS.name), ("account_id",)
    )


def test_q06_refused_text_never_reaches_the_database() -> None:
    def read_table(_name: TableName) -> TableFacts:
        raise AssertionError("The database was asked about a refused query.")

    result = AnalyzeQuery(read_query, read_table).analyze("SELECT random() FROM demo.holdings")

    assert result == Unsupported(Reason.NOT_IN_SUPPORTED_FORM, 14)


def test_passes_on_that_the_table_is_missing() -> None:
    missing = Unsupported(Reason.TABLE_NOT_FOUND, "demo.holdings")

    assert analysis_of(missing).analyze("SELECT units FROM demo.holdings") == missing


def test_refuses_table_without_a_key() -> None:
    table = replace(HOLDINGS, primary_key=None)

    assert analysis_of(table).analyze("SELECT units FROM demo.holdings") == Unsupported(
        Reason.NO_PRIMARY_KEY, "demo.holdings"
    )
