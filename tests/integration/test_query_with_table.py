"""Follows queries from SQL text to bound terms on a real PostgreSQL server."""

from typing import LiteralString

import pytest
from holdings import Holding, insert_holdings
from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg.sql import SQL, Identifier
from result_comparison import compare_results, fetch_result

from verisql.adapters.postgres_catalog import read_table_facts
from verisql.adapters.sql_reader import read_query
from verisql.domain.binding import BoundColumnEquals, BoundQuery, BoundTable, bind_query
from verisql.domain.query import SPECIAL_WORDS, Query, Repeats, TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import TableFacts

WHOLE_KEY = "SELECT DISTINCT account_id, asset_id FROM demo.holdings"


@pytest.mark.parametrize(
    "text",
    [
        "SELECT DISTINCT account_id, asset_id, units FROM demo.holdings WHERE account_id = 7",
        "SELECT DISTINCT account_id, units FROM demo.holdings",
        "SELECT units FROM demo.holdings",
        "SELECT asset_id, account_id FROM demo.holdings WHERE units = 0",
        "select distinct\n\tunits,asset_id\r\nfrom demo . holdings\nwhere units=2147483647",
    ],
)
def test_rewritten_text_gives_the_same_answer(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow], text: LiteralString
) -> None:
    insert_holdings(
        provisioner,
        Holding(asset_id=11),
        Holding(asset_id=12),
        Holding(account_id=8, units=0),
        Holding(account_id=9, units=2_147_483_647),
    )
    query = read_query(text)

    assert isinstance(query, Query)
    assert isinstance(bind_query_to_its_table(connection, query), BoundQuery)
    comparison = compare_results(connection, text, query.to_sql())
    assert comparison.original.rows
    assert comparison.is_same_answer


def test_binds_real_columns_to_the_right_positions(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    # Dropping a column leaves a gap in PostgreSQL's own column numbers.
    provisioner.execute("""
        CREATE TABLE demo.example (
            gone integer, b integer, note text, extra integer NOT NULL, a integer,
            PRIMARY KEY (a, b) INCLUDE (extra)
        );
        ALTER TABLE demo.example DROP COLUMN gone;
    """)

    assert bind_text(
        connection, "SELECT DISTINCT extra, b FROM demo.example WHERE a = 7;"
    ) == BoundQuery(
        BoundTable(TableName("demo", "example"), ("b", "extra", "a"), primary_key=(2, 0)),
        Repeats.REMOVE,
        columns=(1, 0),
        filter=BoundColumnEquals(2, 7),
    )


def test_special_words_are_the_ones_postgresql_puts_in_quotes(
    connection: Connection[TupleRow],
) -> None:
    quoted = connection.execute(
        "SELECT word FROM pg_get_keywords() WHERE quote_ident(word) <> word"
    ).fetchall()

    assert {word for (word,) in quoted} == SPECIAL_WORDS


def test_every_special_word_is_refused_or_names_its_column(
    provisioner: Connection[TupleRow],
) -> None:
    words = [word for (word,) in provisioner.execute("SELECT word FROM pg_get_keywords()")]
    columns = SQL(", ").join(
        SQL("{} integer NOT NULL DEFAULT {}").format(Identifier(word), number)
        for number, word in enumerate(words)
    )
    provisioner.execute(
        SQL("CREATE TABLE demo.example (id integer PRIMARY KEY, {})").format(columns)
    )
    provisioner.execute("INSERT INTO demo.example (id) VALUES (0)")

    table = read_table_facts(provisioner, TableName("demo", "example"))
    assert isinstance(table, TableFacts)
    accepted = {
        word: fetch_result(provisioner, query.to_sql()).rows
        for word in words
        if isinstance(query := read_query(f"SELECT {word} FROM demo.example"), Query)
        and isinstance(bind_query(query, table), BoundQuery)
    }

    assert accepted == {word: ((words.index(word),),) for word in accepted}
    assert "name" in accepted
    assert accepted.keys().isdisjoint({"user", "all", "current_date", "null", "true"})


@pytest.mark.parametrize(
    ("text", "refusal"),
    [
        ("SELECT random() FROM demo.holdings", Unsupported(Reason.NOT_IN_SUPPORTED_FORM, 14)),
        ("SELECT units FROM demo.missing", Unsupported(Reason.TABLE_NOT_FOUND, "demo.missing")),
        ("SELECT missing FROM demo.holdings", Unsupported(Reason.COLUMN_NOT_FOUND, "missing")),
        ("SELECT ctid FROM demo.holdings", Unsupported(Reason.COLUMN_NOT_FOUND, "ctid")),
        # In PostgreSQL this returns whole rows.
        ("SELECT holdings FROM demo.holdings", Unsupported(Reason.COLUMN_NOT_FOUND, "holdings")),
    ],
)
def test_refuses_unsupported_query(
    connection: Connection[TupleRow], text: str, refusal: Unsupported
) -> None:
    assert bind_text(connection, text) == refusal


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        pytest.param(
            "ALTER TABLE demo.holdings DROP CONSTRAINT holdings_pkey",
            Reason.NO_PRIMARY_KEY,
            id="key dropped",
        ),
        pytest.param(
            """
            ALTER TABLE demo.holdings DROP CONSTRAINT holdings_pkey;
            ALTER TABLE demo.holdings ADD PRIMARY KEY (account_id, asset_id) DEFERRABLE;
            """,
            Reason.KEY_CAN_BE_POSTPONED,
            id="key made deferrable",
        ),
        pytest.param(
            "CREATE TABLE demo.child () INHERITS (demo.holdings)",
            Reason.HAS_RELATED_TABLES,
            id="child table added",
        ),
    ],
)
def test_q05_binding_again_notices_changed_table(
    provisioner: Connection[TupleRow], change: LiteralString, reason: Reason
) -> None:
    # This connection starts a new transaction for every statement, so it sees each change.
    before = bind_text(provisioner, WHOLE_KEY)
    provisioner.execute(change)

    assert isinstance(before, BoundQuery)
    assert bind_text(provisioner, WHOLE_KEY) == Unsupported(reason, "demo.holdings")


def bind_text(connection: Connection[TupleRow], text: str) -> BoundQuery | Unsupported:
    query = read_query(text)
    if isinstance(query, Unsupported):
        return query
    return bind_query_to_its_table(connection, query)


def bind_query_to_its_table(
    connection: Connection[TupleRow], query: Query
) -> BoundQuery | Unsupported:
    table = read_table_facts(connection, query.table)
    return table if isinstance(table, Unsupported) else bind_query(query, table)
