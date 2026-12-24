"""Checks the facts read from a real PostgreSQL server."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import LiteralString

import psycopg
import pytest
from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg.types.json import set_json_loads

from verisql.adapters.postgres_catalog import CatalogError, read_table_facts
from verisql.domain import query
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
MARK_KEY_WITHOUT_ITS_SECOND_COLUMN = """
    CREATE TABLE demo.example (id integer, part integer, PRIMARY KEY (id, part));
    UPDATE pg_constraint SET conkey = '{1}' WHERE conname = 'example_pkey';
"""
USE_THE_KEY_OF_ANOTHER_TABLE = """
    CREATE TABLE demo.example (id integer NOT NULL);
    CREATE TABLE demo.source (id integer, part integer, PRIMARY KEY (id, part));
    UPDATE pg_constraint SET conrelid = 'demo.example'::regclass WHERE conname = 'source_pkey';
"""
USE_AN_EXPRESSION_IN_THE_KEY = """
    CREATE TABLE demo.example (id integer, part integer, PRIMARY KEY (id, part));
    CREATE UNIQUE INDEX with_expression ON demo.example (id, (part + 0));
    UPDATE pg_index SET indisprimary = true
    WHERE indexrelid = 'demo.with_expression'::regclass;
    UPDATE pg_constraint SET conkey = '{1,0}', conindid = 'demo.with_expression'::regclass
    WHERE conname = 'example_pkey';
"""
USE_AN_INDEX_THAT_SKIPS_ROWS = """
    CREATE TABLE demo.example (id integer PRIMARY KEY);
    CREATE UNIQUE INDEX partial ON demo.example (id) WHERE id > 0;
    UPDATE pg_index SET indisprimary = true WHERE indexrelid = 'demo.partial'::regclass;
    UPDATE pg_constraint SET conindid = 'demo.partial'::regclass WHERE conname = 'example_pkey';
"""
MARK_KEY_INDEX_AS_NOT_VALID = """
    CREATE TABLE demo.example (id integer PRIMARY KEY);
    CREATE UNIQUE INDEX another_index ON demo.example (id);
    UPDATE pg_index SET indisvalid = false FROM pg_constraint
    WHERE indexrelid = conindid AND conname = 'example_pkey';
"""


def test_reads_every_fact_about_holdings(connection: Connection[TupleRow]) -> None:
    facts = read_table_facts(connection, HOLDINGS)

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
            gone integer, a integer, "user" integer NOT NULL, b integer, big bigint NOT NULL,
            small smallint NOT NULL, object oid NOT NULL, day date NOT NULL,
            positive demo.positive NOT NULL, many integer[] NOT NULL, optional integer,
            unchecked integer, included integer NOT NULL, doubled integer
                GENERATED ALWAYS AS (b * 2) STORED,
            PRIMARY KEY (b, a) INCLUDE (included)
        );
        ALTER TABLE demo.example DROP COLUMN gone;
        ALTER TABLE demo.example ADD CONSTRAINT late NOT NULL unchecked NOT VALID;
    """)

    facts = read_table_facts(connection, EXAMPLE)

    assert isinstance(facts, TableFacts)
    assert facts.primary_key == PrimaryKeyFacts(
        ("b", "a"), is_enforced=True, is_valid=True, can_be_postponed=False, uses_periods=False
    )
    assert facts.columns == (
        replace(INTEGER, name="a"),
        replace(INTEGER, name="user", works_unquoted=False),
        replace(INTEGER, name="b"),
        replace(INTEGER, name="big", is_integer=False),
        replace(INTEGER, name="small", is_integer=False),
        replace(INTEGER, name="object", is_integer=False),
        replace(INTEGER, name="day", is_integer=False),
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
            CREATE TABLE demo.example (id integer UNIQUE);
            ALTER TABLE demo.example ADD CONSTRAINT late NOT NULL id NOT VALID;
            """,
            id="only uniqueness was checked, and it allows NULL",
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

    facts = read_table_facts(provisioner, EXAMPLE)

    assert isinstance(facts, TableFacts)
    assert facts.columns == (replace(INTEGER, is_required=False),)


@pytest.mark.parametrize("name", [("user", "example"), ("demo", "user")])
def test_notices_table_name_that_needs_quotes(
    provisioner: Connection[TupleRow], monkeypatch: pytest.MonkeyPatch, name: tuple[str, str]
) -> None:
    # VeriSQL refuses these names by itself. PostgreSQL still decides if a word is ever missing.
    monkeypatch.setattr(query, "SPECIAL_WORDS", frozenset())
    create = """
        CREATE SCHEMA "user";
        CREATE TABLE "user".example (id integer PRIMARY KEY);
        CREATE TABLE demo."user" (id integer PRIMARY KEY);
    """
    with set_up(provisioner, create, 'DROP SCHEMA "user" CASCADE'):
        facts = read_table_facts(provisioner, TableName(*name))

    assert isinstance(facts, TableFacts)
    assert not facts.works_unquoted


def test_tells_apart_tables_with_the_same_name(provisioner: Connection[TupleRow]) -> None:
    create = """
        CREATE SCHEMA other;
        CREATE TABLE other.example (id integer PRIMARY KEY);
        CREATE TABLE demo.example (id integer NOT NULL);
    """
    with set_up(provisioner, create, "DROP SCHEMA other CASCADE"):
        assert refusal_of(provisioner, TableName("other", "example")) is None
        assert refusal_of(provisioner, EXAMPLE) == Unsupported(
            Reason.NO_PRIMARY_KEY, "demo.example"
        )


def test_accepts_table_despite_other_tables(provisioner: Connection[TupleRow]) -> None:
    provisioner.execute("""
        CREATE TABLE demo.example (id integer PRIMARY KEY);
        CREATE TABLE demo.child () INHERITS (demo.example);
        DROP TABLE demo.child;
        CREATE POLICY everyone ON demo.holdings USING (true);
    """)

    assert refusal_of(provisioner, EXAMPLE) is None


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
        pytest.param(
            MARK_KEY_WITHOUT_ITS_SECOND_COLUMN, Reason.KEY_NOT_CHECKED, id="key unlike its index"
        ),
        pytest.param(
            USE_THE_KEY_OF_ANOTHER_TABLE, Reason.KEY_NOT_CHECKED, id="key of another table"
        ),
        pytest.param(
            USE_AN_EXPRESSION_IN_THE_KEY, Reason.KEY_NOT_CHECKED, id="key with an expression"
        ),
        pytest.param(MARK_KEY_INDEX_AS_NOT_VALID, Reason.KEY_NOT_CHECKED, id="key index not valid"),
        pytest.param(
            USE_AN_INDEX_THAT_SKIPS_ROWS, Reason.KEY_NOT_CHECKED, id="key index skips rows"
        ),
    ],
)
def test_refuses_unsupported_table(
    provisioner: Connection[TupleRow], definition: LiteralString, reason: Reason
) -> None:
    provisioner.execute(definition)

    assert refusal_of(provisioner, EXAMPLE) == Unsupported(reason, "demo.example")


@pytest.mark.parametrize(
    "property", ["indisunique", "indisprimary", "indimmediate", "indisready", "indislive"]
)
def test_refuses_key_whose_index_does_not_enforce_it(
    provisioner: Connection[TupleRow], property: LiteralString
) -> None:
    provisioner.execute(f"""
        CREATE TABLE demo.example (id integer PRIMARY KEY);
        UPDATE pg_index SET {property} = false WHERE indexrelid = 'demo.example_pkey'::regclass;
    """)

    assert refusal_of(provisioner, EXAMPLE) == Unsupported(Reason.KEY_NOT_CHECKED, "demo.example")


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
    # Storage methods belong to no schema, so the usual cleanup would leave this one behind.
    create = """
        CREATE ACCESS METHOD custom TYPE TABLE HANDLER heap_tableam_handler;
        CREATE TABLE demo.example (id integer PRIMARY KEY) USING custom;
    """
    with set_up(provisioner, create, "DROP ACCESS METHOD custom CASCADE"):
        refusal = refusal_of(provisioner, EXAMPLE)

    assert refusal == Unsupported(Reason.NOT_AN_ORDINARY_TABLE, "demo.example")


def test_refuses_temporary_table(provisioner: Connection[TupleRow]) -> None:
    provisioner.execute("CREATE TEMPORARY TABLE example (id integer PRIMARY KEY)")
    schema = provisioner.execute(
        "SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema()"
    ).fetchone()
    assert schema is not None
    name = TableName(schema[0], "example")

    assert refusal_of(provisioner, name) == Unsupported(Reason.NOT_AN_ORDINARY_TABLE, name.to_sql())


@pytest.mark.parametrize("name", [TableName("demo", "missing"), TableName("missing", "holdings")])
def test_refuses_missing_table(connection: Connection[TupleRow], name: TableName) -> None:
    assert read_table_facts(connection, name) == Unsupported(Reason.TABLE_NOT_FOUND, name.to_sql())


def test_requires_new_transaction(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    # An older transaction reads the old column names, but a query in it uses the new ones.
    connection.execute("SELECT")
    provisioner.execute("""
        ALTER TABLE demo.holdings RENAME asset_id TO old_asset_id;
        ALTER TABLE demo.holdings RENAME units TO asset_id;
    """)

    with pytest.raises(CatalogError, match="new transaction"):
        read_table_facts(connection, HOLDINGS)
    connection.rollback()
    facts = read_table_facts(connection, HOLDINGS)

    assert isinstance(facts, TableFacts)
    assert facts.primary_key is not None
    assert facts.primary_key.columns == ("account_id", "old_asset_id")


def test_rejects_pipeline_with_waiting_commands(provisioner: Connection[TupleRow]) -> None:
    with provisioner.pipeline():
        provisioner.execute("SET search_path = public, pg_catalog")

        with pytest.raises(CatalogError, match="new transaction"):
            read_table_facts(provisioner, HOLDINGS)


def test_temporary_table_cannot_hide_the_catalog(provisioner: Connection[TupleRow]) -> None:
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


def test_rejects_session_with_another_search_path(provisioner: Connection[TupleRow]) -> None:
    provisioner.execute("SET search_path = public, pg_catalog")

    with pytest.raises(CatalogError, match="search_path"):
        read_table_facts(provisioner, HOLDINGS)


def test_rejects_session_that_quotes_every_name(provisioner: Connection[TupleRow]) -> None:
    provisioner.execute("SET quote_all_identifiers = on")

    with pytest.raises(CatalogError, match="quote_all_identifiers"):
        read_table_facts(provisioner, HOLDINGS)


def test_ignores_how_the_connection_reads_json(connection: Connection[TupleRow]) -> None:
    set_json_loads(lambda _: None, connection)

    assert refusal_of(connection, HOLDINGS) is None


def test_reports_lost_connection_with_its_cause(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    provisioner.execute("SELECT pg_terminate_backend(%s, 5000)", (connection.info.backend_pid,))

    with pytest.raises(CatalogError, match="could not be read") as failure:
        read_table_facts(connection, HOLDINGS)
    assert isinstance(failure.value.__cause__, psycopg.OperationalError)

    with pytest.raises(CatalogError, match="lost"):
        read_table_facts(connection, HOLDINGS)


def test_reports_names_that_cannot_be_decoded(provisioner: Connection[TupleRow]) -> None:
    create = """
        CREATE DATABASE verisql_test_bytes TEMPLATE template0
            ENCODING 'SQL_ASCII' LC_COLLATE 'C' LC_CTYPE 'C'
    """
    with (
        set_up(provisioner, create, "DROP DATABASE verisql_test_bytes"),
        psycopg.connect(
            provisioner.info.dsn, dbname="verisql_test_bytes", autocommit=True
        ) as connection,
    ):
        connection.execute(b"""
            CREATE SCHEMA demo;
            CREATE TABLE demo.holdings (id integer PRIMARY KEY);
            CREATE TABLE demo.example (id integer PRIMARY KEY, "\xe9" integer);
        """)

        assert refusal_of(connection, HOLDINGS) is None
        with pytest.raises(CatalogError, match="could not be read"):
            read_table_facts(connection, EXAMPLE)
        connection.execute(b'SET search_path = "\xe9"')
        with pytest.raises(CatalogError, match="could not be read"):
            read_table_facts(connection, HOLDINGS)


@contextmanager
def set_up(
    provisioner: Connection[TupleRow], create: LiteralString, clean_up: LiteralString
) -> Iterator[None]:
    """Clean up only what was really created, so nothing older is ever removed."""
    provisioner.execute(create)
    try:
        yield
    finally:
        provisioner.execute(clean_up)


def refusal_of(connection: Connection[TupleRow], name: TableName) -> Unsupported | None:
    facts = read_table_facts(connection, name)
    return facts if isinstance(facts, Unsupported) else find_table_refusal(facts)
