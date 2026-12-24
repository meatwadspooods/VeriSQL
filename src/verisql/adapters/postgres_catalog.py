"""Reads what PostgreSQL guarantees about a table from its catalog. It never reads the table."""

import json
from functools import cached_property
from typing import Any

import psycopg
from psycopg import Connection, Cursor
from psycopg.conninfo import make_conninfo
from psycopg.pq import Conninfo, TransactionStatus
from psycopg.rows import TupleRow, dict_row
from psycopg.types.json import set_json_loads

from verisql.domain.query import TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import ColumnFacts, PrimaryKeyFacts, TableFacts

SUPPORTED_VERSION = "19.0"  # the only version the evidence covers
TRUSTED_SEARCH_PATH = "pg_catalog"

CONNECT_SECONDS = "5"
# These replace the user's own settings, also those stored in the database for a login.
SESSION_OPTIONS = " ".join(
    f"-c {setting}"
    for setting in (
        f"search_path={TRUSTED_SEARCH_PATH}",
        "quote_all_identifiers=off",
        "default_transaction_read_only=on",
        "statement_timeout=60s",
        "lock_timeout=5s",
    )
)

# One statement, so that all facts come from the same snapshot. It avoids `::regclass`, `pg_get_*`
# and `has_*_privilege`, which look at the newest catalog instead. Every catalog table is written
# with its schema, because a temporary table with the same name would come first.
#
# In pg_constraint, contype is 'p' for a primary key and 'n' for NOT NULL. The type with the fixed
# number 23 is integer. The names of the results are the fields of the records in table.py.
READ_TABLE_FACTS = """
SELECT
    class.relkind = 'r' AS is_ordinary,
    class.relpersistence = 'p' AS is_permanent,
    EXISTS (
        SELECT FROM pg_catalog.pg_am AS storage
        WHERE storage.oid = class.relam AND storage.amname = 'heap'
    ) AS uses_standard_storage,
    EXISTS (
        SELECT FROM pg_catalog.pg_inherits AS link WHERE link.inhrelid = class.oid
    ) AS has_parent,
    EXISTS (
        SELECT FROM pg_catalog.pg_inherits AS link WHERE link.inhparent = class.oid
    ) AS has_children,
    class.relrowsecurity OR EXISTS (
        SELECT FROM pg_catalog.pg_policy AS policy WHERE policy.polrelid = class.oid
    ) AS has_row_security,
    quote_ident(namespace.nspname) = namespace.nspname
        AND quote_ident(class.relname) = class.relname AS works_unquoted,
    ARRAY(
        SELECT json_build_object(
            'name', attribute.attname,
            'is_integer', attribute.atttypid = 23,
            'is_required', attribute.attnotnull AND EXISTS (
                SELECT FROM pg_catalog.pg_constraint AS required
                WHERE required.conrelid = class.oid
                    AND required.contype = 'n'
                    AND required.conkey = ARRAY[attribute.attnum]
                    AND required.conenforced
                    AND required.convalidated
            ),
            'is_generated', attribute.attgenerated <> '',
            'works_unquoted', quote_ident(attribute.attname) = attribute.attname
        )
        FROM pg_catalog.pg_attribute AS attribute
        WHERE attribute.attrelid = class.oid
            AND attribute.attnum > 0  -- the others are PostgreSQL's own hidden columns
            AND NOT attribute.attisdropped
        ORDER BY attribute.attnum
    ) AS columns,
    (
        SELECT json_build_object(
            'columns', ARRAY(
                SELECT attribute.attname
                FROM unnest(key.conkey) WITH ORDINALITY AS part (attnum, place)
                JOIN pg_catalog.pg_attribute AS attribute
                    ON attribute.attrelid = class.oid AND attribute.attnum = part.attnum
                ORDER BY part.place
            ),
            'is_enforced', key.conenforced,
            -- 0 stands for an expression, which is not a column
            'is_valid', key.convalidated AND 0 <> ALL (key.conkey) AND EXISTS (
                SELECT FROM pg_catalog.pg_index AS index
                WHERE index.indexrelid = key.conindid
                    AND index.indrelid = key.conrelid
                    AND index.indisvalid
                    AND index.indisunique
                    AND index.indisprimary
                    AND index.indimmediate
                    AND index.indisready
                    AND index.indislive
                    AND index.indpred IS NULL  -- a condition would leave rows out
                    -- the index counts from 0 and lists its INCLUDE columns last
                    AND (index.indkey::int2[])[0:index.indnkeyatts - 1] = key.conkey
            ),
            'can_be_postponed', key.condeferrable,
            'uses_periods', key.conperiod
        )
        FROM pg_catalog.pg_constraint AS key
        WHERE key.conrelid = class.oid AND key.contype = 'p'
    ) AS primary_key
FROM pg_catalog.pg_class AS class
JOIN pg_catalog.pg_namespace AS namespace ON namespace.oid = class.relnamespace
WHERE namespace.nspname = %s AND class.relname = %s
"""


class CatalogError(Exception):
    """The catalog cannot be read or trusted. This is a problem with the setup, not the query."""


class PostgresCatalog:
    """Reads tables as they are now, always from the same server, even if the settings list several.

    It connects when the first table is needed, so a refused query never needs a server.
    """

    @cached_property
    def connection(self) -> Connection[TupleRow]:
        return connect()

    def read_table(self, name: TableName) -> TableFacts | Unsupported:
        return read_table_facts(self.connection, name)

    def close(self) -> None:
        if "connection" in vars(self):
            self.connection.close()


def connect() -> Connection[TupleRow]:
    """Connect to the server that psql would use. Every statement is its own transaction."""
    try:
        settings = find_psql_settings()
        settings.update(connect_timeout=CONNECT_SECONDS, options=SESSION_OPTIONS)
        return psycopg.connect(make_conninfo("", **settings), autocommit=True)
    except (psycopg.Error, UnicodeError) as error:  # an impossible host name is a UnicodeError
        raise CatalogError(
            "PostgreSQL could not be reached. Check that psql can connect with the same settings."
        ) from error


def find_psql_settings() -> dict[str, str]:
    """Ask PostgreSQL's own library, because psycopg overlooks a service when it picks the hosts."""
    return {
        setting.keyword.decode(): setting.val.decode()
        for setting in Conninfo.get_defaults()
        if setting.val is not None
    }


def read_table_facts(connection: Connection[TupleRow], name: TableName) -> TableFacts | Unsupported:
    """Read the facts, or refuse a missing table. This must be the first use of a new transaction.

    PostgreSQL finds the tables and columns of a query by their newest names, even in an older
    transaction. The facts would still have the old names there, and could describe other columns.

    The facts hold only while nobody changes the table. PostgreSQL shows a new child table even to
    a transaction that started before it was added.
    """
    session = connection.info
    require_new_transaction(session.transaction_status)
    try:
        # Checked before any SQL runs, because a custom operator could falsify the answer.
        require_trusted_session(
            session.parameter_status("server_version"), session.parameter_status("search_path")
        )
        with connection.cursor(row_factory=dict_row) as cursor:
            require_standard_quoting(cursor)
            set_json_loads(json.loads, cursor)  # the connection could use another decoder
            row = cursor.execute(READ_TABLE_FACTS, (name.schema, name.name)).fetchone()
    except (psycopg.Error, UnicodeDecodeError) as error:
        raise CatalogError("PostgreSQL's catalog could not be read.") from error
    return (
        Unsupported(Reason.TABLE_NOT_FOUND, name.to_sql()) if row is None else to_facts(name, row)
    )


def require_new_transaction(status: TransactionStatus) -> None:
    if status is TransactionStatus.UNKNOWN:
        raise CatalogError("The connection to PostgreSQL is lost.")
    if status is not TransactionStatus.IDLE:
        raise CatalogError("The table's details must be read at the start of a new transaction.")


def require_trusted_session(server_version: str | None, search_path: str | None) -> None:
    # Packages add their own details, as in "19.0 (Debian 19.0-2.pgdg13+1)". The version number
    # cannot replace this text, because it is the same for 19beta1 and 19.0.
    if (server_version or "").split(" ")[0] != SUPPORTED_VERSION:
        raise CatalogError(f"VeriSQL supports only PostgreSQL {SUPPORTED_VERSION}.")
    if search_path != TRUSTED_SEARCH_PATH:
        raise CatalogError(
            f"The session's search_path must be {TRUSTED_SEARCH_PATH} alone, "
            "so that it cannot use custom operators."
        )


def require_standard_quoting(cursor: Cursor[dict[str, Any]]) -> None:
    # Read as true or false, because some databases send text as bytes.
    row = cursor.execute("SELECT current_setting('quote_all_identifiers')::bool AS on").fetchone()
    if row != {"on": False}:
        raise CatalogError(
            "The session's quote_all_identifiers must be off, "
            "so that PostgreSQL can tell which names work without quotes."
        )


def to_facts(name: TableName, row: dict[str, Any]) -> TableFacts:
    columns = tuple(ColumnFacts(**column) for column in row["columns"])
    key = row["primary_key"] and to_key_facts(row["primary_key"])
    return TableFacts(name, **{**row, "columns": columns, "primary_key": key})


def to_key_facts(key: dict[str, Any]) -> PrimaryKeyFacts:
    return PrimaryKeyFacts(**{**key, "columns": tuple(key["columns"])})
