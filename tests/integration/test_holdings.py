"""Checks what the DISTINCT examples take for granted about the holdings table."""

from typing import LiteralString

import pytest
from holdings import Holding, insert_holdings, provision_holdings
from psycopg import Connection
from psycopg.errors import InsufficientPrivilege
from psycopg.rows import TupleRow


def test_primary_key_is_account_and_asset(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    provision_holdings(provisioner)

    keys = connection.execute("""
        SELECT pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid = 'demo.holdings'::regclass AND contype = 'p'
    """).fetchall()

    assert keys == [("PRIMARY KEY (account_id, asset_id)",)]


@pytest.mark.parametrize(
    "escape_attempt",
    [
        "RESET ROLE",
        "RESET SESSION AUTHORIZATION",
        "SET ROLE postgres",
        "SET SESSION AUTHORIZATION postgres",
    ],
)
def test_reader_cannot_gain_write_access(
    provisioner: Connection[TupleRow],
    connection: Connection[TupleRow],
    escape_attempt: LiteralString,
) -> None:
    provision_holdings(provisioner)

    with pytest.raises(InsufficientPrivilege):
        connection.execute(escape_attempt)
        insert_holdings(connection, [Holding()])


def test_reader_cannot_create_tables(connection: Connection[TupleRow]) -> None:
    with pytest.raises(InsufficientPrivilege):
        connection.execute("CREATE TEMPORARY TABLE scratch (id integer)")
