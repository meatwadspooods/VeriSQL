"""Reads what PostgreSQL guarantees about a table from its catalog. It never reads the table."""

from typing import Any

import psycopg
from psycopg import Connection
from psycopg.rows import TupleRow, dict_row

from verisql.domain.query import TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.table import ColumnFacts, PrimaryKeyFacts, TableFacts

SUPPORTED_VERSION = 190_000  # PostgreSQL 19.0, the only version the evidence covers
BUILT_IN_NAMES_ONLY = "pg_catalog"

# One statement, so that all facts come from the same snapshot. It avoids `::regclass`, `pg_get_*`
# and `has_*_privilege`, which look at the newest catalog instead. Every catalog table is written
# with its schema, because a temporary table with the same name would come first.
#
# In pg_constraint, contype is 'p' for a primary key and 'n' for NOT NULL. The type with the fixed
# number 23 is integer.
READ_TABLE = """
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
            'is_valid', key.convalidated AND EXISTS (
                SELECT FROM pg_catalog.pg_index AS index
                WHERE index.indexrelid = key.conindid AND index.indisvalid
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


def read_table(connection: Connection[TupleRow], name: TableName) -> TableFacts | Unsupported:
    """Read the facts in the connection's current transaction, or refuse a missing table.

    They hold only while nobody changes the table. PostgreSQL shows a new child table even to a
    transaction that started before it was added.
    """
    try:
        # Checked before any SQL runs, because a custom operator could falsify the answer.
        require_trusted_session(
            connection.info.server_version, connection.info.parameter_status("search_path")
        )
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(READ_TABLE, (name.schema, name.name)).fetchone()
    except psycopg.Error as error:
        raise CatalogError("PostgreSQL's catalog could not be read.") from error
    return (
        Unsupported(Reason.TABLE_NOT_FOUND, name.to_sql()) if row is None else to_facts(name, row)
    )


def require_trusted_session(server_version: int, search_path: str | None) -> None:
    if server_version != SUPPORTED_VERSION:
        raise CatalogError("VeriSQL supports only PostgreSQL 19.0.")
    if search_path != BUILT_IN_NAMES_ONLY:
        raise CatalogError(
            f"The session's search_path must be {BUILT_IN_NAMES_ONLY} alone, "
            "so that it cannot use custom operators."
        )


def to_facts(name: TableName, row: dict[str, Any]) -> TableFacts:
    columns = tuple(ColumnFacts(**column) for column in row.pop("columns"))
    key = row.pop("primary_key")
    return TableFacts(name, **row, columns=columns, primary_key=key and to_key_facts(key))


def to_key_facts(key: dict[str, Any]) -> PrimaryKeyFacts:
    return PrimaryKeyFacts(**{**key, "columns": tuple(key["columns"])})
