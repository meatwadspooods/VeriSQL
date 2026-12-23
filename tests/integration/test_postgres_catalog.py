"""Checks the facts read from a real PostgreSQL server."""

from dataclasses import replace
from typing import LiteralString

import psycopg
import pytest
from psycopg import Connection
from psycopg.rows import TupleRow

from verisql.adapters.postgres_catalog import CatalogError, read_table
from verisql.domain.query import TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import ColumnFacts, PrimaryKeyFacts, TableFacts, find_table_refusal

HOLDINGS = TableName("demo", "holdings")
EXAMPLE = TableName("demo", "example")
INTEGER = ColumnFacts(
    "id", is_integer=True, is_required=True, is_generated=False, works_unquoted=True
)

# PostgreSQL has no command for some states, so the tests change its catalog by hand.
MARK_KEY_AS_NOT_ENFORCED = """
    CREATE TABLE demo.example (id integer PRIMARY KEY);
    UPDATE pg_constraint SET conenforced = false WHERE conname = 'example_pkey';
"""
MARK_KEY_AS_NOT_VALID = """
    CREATE TABLE demo.example (id integer PRIMARY KEY);
    UPDATE pg_constraint SET convalidated = false WHERE conname = 'example_pkey';
"""
MARK_KEY_INDEX_AS_NOT_VALID = """
    CREATE TABLE demo.example (id integer PRIMARY KEY);
    UPDATE pg_index SET indisvalid = false FROM pg_constraint
    WHERE indexrelid = conindid AND conname = 'example_pkey';
"""


def test_reads_every_fact_about_holdings(connection: Connection[TupleRow]) -> None:
    facts = read_table(connection, HOLDINGS)

    assert facts == TableFacts(
        HOLDINGS,
        is_ordinary=True,
        is_permanent=True,
        uses_standard_storage=True,
        has_parent=False,
        has_children=False,
        has_row_security=False,
        works_unquoted=True,
        columns=(
            replace(INTEGER, name="account_id"),
            replace(INTEGER, name="asset_id"),
            replace(INTEGER, name="units"),
        ),
        primary_key=PrimaryKeyFacts(
            ("account_id", "asset_id"),
            is_enforced=True,
            is_valid=True,
            can_be_postponed=False,
            uses_periods=False,
        ),
    )
    assert find_table_refusal(facts) is None


def test_reads_columns_as_they_are_now(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    provisioner.execute("""
        CREATE DOMAIN demo.positive AS integer;
        CREATE TABLE demo.example (
            gone integer, b integer, "user" integer NOT NULL, a integer, big bigint NOT NULL,
            positive demo.positive NOT NULL, many integer[] NOT NULL, optional integer,
            unchecked integer, included integer NOT NULL, doubled integer
                GENERATED ALWAYS AS (b * 2) STORED,
            PRIMARY KEY (a, b) INCLUDE (included)
        );
        ALTER TABLE demo.example DROP COLUMN gone;
        ALTER TABLE demo.example ADD CONSTRAINT late NOT NULL unchecked NOT VALID;
    """)

    facts = read_table(connection, EXAMPLE)

    assert isinstance(facts, TableFacts)
    assert facts.primary_key is not None
    assert facts.primary_key.columns == ("a", "b")
    assert facts.columns == (
        replace(INTEGER, name="b"),
        replace(INTEGER, name="user", works_unquoted=False),
        replace(INTEGER, name="a"),
        replace(INTEGER, name="big", is_integer=False),
        replace(INTEGER, name="positive", is_integer=False),
        replace(INTEGER, name="many", is_integer=False),
        replace(INTEGER, name="optional", is_required=False),
        replace(INTEGER, name="unchecked", is_required=False),
        replace(INTEGER, name="included"),
        replace(INTEGER, name="doubled", is_required=False, is_generated=True),
    )


@pytest.mark.parametrize(
    "definition",
    [
        pytest.param("CREATE TABLE demo.example (id integer)", id="no rule"),
        pytest.param(
            """
            CREATE TABLE demo.example (id integer);
            ALTER TABLE demo.example ADD CONSTRAINT late NOT NULL id NOT VALID;
            """,
            id="rule not checked for older rows",
        ),
        pytest.param(
            """
            CREATE TABLE demo.example (id integer CHECK (id > 0));
            ALTER TABLE demo.example ADD CONSTRAINT late NOT NULL id NOT VALID;
            """,
            id="only another rule was checked, and it allows NULL",
        ),
        pytest.param(
            """
            CREATE TABLE demo.example (id integer NOT NULL);
            UPDATE pg_constraint SET conenforced = false WHERE conname = 'example_id_not_null';
            """,
            id="rule not enforced",
        ),
        pytest.param(
            """
            CREATE TABLE demo.example (id integer NOT NULL);
            UPDATE pg_attribute SET attnotnull = false
            WHERE attrelid = 'demo.example'::regclass AND attname = 'id';
            """,
            id="rule listed but switched off for the column",
        ),
    ],
)
def test_notices_column_that_could_hold_null(
    provisioner: Connection[TupleRow], definition: LiteralString
) -> None:
    provisioner.execute(definition)

    facts = read_table(provisioner, EXAMPLE)

    assert isinstance(facts, TableFacts)
    assert facts.columns == (replace(INTEGER, is_required=False),)


@pytest.mark.parametrize("name", [TableName("user", "example"), TableName("demo", "user")])
def test_notices_table_name_that_needs_quotes(
    provisioner: Connection[TupleRow], name: TableName
) -> None:
    with provisioner.transaction(force_rollback=True):
        provisioner.execute("""
            CREATE SCHEMA "user";
            CREATE TABLE "user".example (id integer PRIMARY KEY);
            CREATE TABLE demo."user" (id integer PRIMARY KEY);
        """)
        facts = read_table(provisioner, name)

    assert isinstance(facts, TableFacts)
    assert not facts.works_unquoted


@pytest.mark.parametrize(
    ("definition", "reason"),
    [
        pytest.param(
            "CREATE VIEW demo.example AS SELECT * FROM demo.holdings",
            Reason.NOT_AN_ORDINARY_TABLE,
            id="view",
        ),
        pytest.param(
            "CREATE MATERIALIZED VIEW demo.example AS SELECT * FROM demo.holdings",
            Reason.NOT_AN_ORDINARY_TABLE,
            id="materialized view",
        ),
        pytest.param(
            "CREATE TABLE demo.example (id integer PRIMARY KEY) PARTITION BY RANGE (id) USING heap",
            Reason.NOT_AN_ORDINARY_TABLE,
            id="partitioned table",
        ),
        pytest.param(
            "CREATE UNLOGGED TABLE demo.example (id integer PRIMARY KEY)",
            Reason.NOT_AN_ORDINARY_TABLE,
            id="table that is emptied after a crash",
        ),
        pytest.param(
            """
            CREATE TABLE demo.whole (id integer PRIMARY KEY) PARTITION BY RANGE (id);
            CREATE TABLE demo.example PARTITION OF demo.whole DEFAULT;
            """,
            Reason.HAS_RELATED_TABLES,
            id="partition",
        ),
        pytest.param(
            "CREATE TABLE demo.example (PRIMARY KEY (account_id)) INHERITS (demo.holdings)",
            Reason.HAS_RELATED_TABLES,
            id="child table",
        ),
        pytest.param(
            """
            CREATE TABLE demo.example (id integer PRIMARY KEY);
            CREATE TABLE demo.child () INHERITS (demo.example);
            """,
            Reason.HAS_RELATED_TABLES,
            id="parent table",
        ),
        pytest.param(
            """
            CREATE TABLE demo.example (id integer PRIMARY KEY);
            ALTER TABLE demo.example ENABLE ROW LEVEL SECURITY;
            """,
            Reason.HAS_ROW_SECURITY,
            id="row security without a policy",
        ),
        pytest.param(
            """
            CREATE TABLE demo.example (id integer PRIMARY KEY);
            CREATE POLICY everyone ON demo.example USING (true);
            """,
            Reason.HAS_ROW_SECURITY,
            id="policy while row security is off",
        ),
        pytest.param(
            "CREATE TABLE demo.example (id integer NOT NULL UNIQUE)",
            Reason.NO_PRIMARY_KEY,
            id="unique column without a primary key",
        ),
        pytest.param(
            "CREATE TABLE demo.example (id integer PRIMARY KEY DEFERRABLE)",
            Reason.KEY_CAN_BE_POSTPONED,
            id="key that a transaction can postpone",
        ),
        pytest.param(
            """
            CREATE TABLE demo.example (
                id int4range, during daterange, PRIMARY KEY (id, during WITHOUT OVERLAPS)
            )
            """,
            Reason.KEY_USES_PERIODS,
            id="key over periods",
        ),
        pytest.param(MARK_KEY_AS_NOT_ENFORCED, Reason.KEY_NOT_CHECKED, id="key not enforced"),
        pytest.param(MARK_KEY_AS_NOT_VALID, Reason.KEY_NOT_CHECKED, id="key not valid"),
        pytest.param(MARK_KEY_INDEX_AS_NOT_VALID, Reason.KEY_NOT_CHECKED, id="key index not valid"),
    ],
)
def test_refuses_unsupported_table(
    provisioner: Connection[TupleRow], definition: LiteralString, reason: Reason
) -> None:
    provisioner.execute(definition)

    assert refusal_of(provisioner, EXAMPLE) == Unsupported(reason, "demo.example")


@pytest.mark.parametrize("kind", ["STORED", "VIRTUAL"])
def test_refuses_table_with_generated_column(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow], kind: LiteralString
) -> None:
    provisioner.execute(
        "CREATE TABLE demo.example"
        f" (id integer PRIMARY KEY, doubled integer GENERATED ALWAYS AS (id * 2) {kind})"
    )

    assert refusal_of(connection, EXAMPLE) == Unsupported(Reason.COLUMN_IS_GENERATED, "doubled")


def test_refuses_table_with_custom_storage(provisioner: Connection[TupleRow]) -> None:
    # Storage methods belong to no schema, so this is undone instead of dropped.
    with provisioner.transaction(force_rollback=True):
        provisioner.execute("""
            CREATE ACCESS METHOD custom TYPE TABLE HANDLER heap_tableam_handler;
            CREATE TABLE demo.example (id integer PRIMARY KEY) USING custom;
        """)
        refusal = refusal_of(provisioner, EXAMPLE)

    assert refusal == Unsupported(Reason.NOT_AN_ORDINARY_TABLE, "demo.example")


@pytest.mark.parametrize("name", [TableName("demo", "missing"), TableName("missing", "holdings")])
def test_refuses_missing_table(connection: Connection[TupleRow], name: TableName) -> None:
    assert read_table(connection, name) == Unsupported(Reason.TABLE_NOT_FOUND, name.to_sql())


def test_ignores_key_that_is_newer_than_the_snapshot(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    provisioner.execute("CREATE TABLE demo.example (id integer NOT NULL)")
    connection.execute("SELECT")  # takes the snapshot
    provisioner.execute("ALTER TABLE demo.example ADD PRIMARY KEY (id)")

    assert refusal_of(connection, EXAMPLE) == Unsupported(Reason.NO_PRIMARY_KEY, "demo.example")
    connection.rollback()
    assert refusal_of(connection, EXAMPLE) is None


def test_next_reading_notices_new_child_table(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    assert refusal_of(connection, HOLDINGS) is None
    connection.rollback()
    provisioner.execute("CREATE TABLE demo.child () INHERITS (demo.holdings)")

    assert refusal_of(connection, HOLDINGS) == Unsupported(
        Reason.HAS_RELATED_TABLES, "demo.holdings"
    )


def test_temporary_table_cannot_hide_the_catalog(provisioner: Connection[TupleRow]) -> None:
    with provisioner.transaction(force_rollback=True):
        provisioner.execute("""
            CREATE TEMPORARY TABLE pg_class ();
            CREATE TEMPORARY TABLE pg_constraint ();
            CREATE TEMPORARY TABLE pg_attribute ();
            CREATE TEMPORARY TABLE pg_index ();
            CREATE TEMPORARY TABLE pg_inherits ();
            CREATE TEMPORARY TABLE pg_policy ();
            CREATE TEMPORARY TABLE pg_namespace ();
            CREATE TEMPORARY TABLE pg_am ();
        """)

        assert refusal_of(provisioner, HOLDINGS) is None


def test_rejects_session_with_another_search_path(connection: Connection[TupleRow]) -> None:
    connection.execute("SET LOCAL search_path = public, pg_catalog")

    with pytest.raises(CatalogError, match="search_path"):
        read_table(connection, HOLDINGS)


def test_reports_database_failure_with_its_cause(connection: Connection[TupleRow]) -> None:
    with pytest.raises(psycopg.errors.DivisionByZero):
        connection.execute("SELECT 1 / 0")  # PostgreSQL refuses more work in this transaction

    with pytest.raises(CatalogError) as failure:
        read_table(connection, HOLDINGS)

    assert isinstance(failure.value.__cause__, psycopg.errors.InFailedSqlTransaction)


def refusal_of(connection: Connection[TupleRow], name: TableName) -> Unsupported | None:
    facts = read_table(connection, name)
    return facts if isinstance(facts, Unsupported) else find_table_refusal(facts)
