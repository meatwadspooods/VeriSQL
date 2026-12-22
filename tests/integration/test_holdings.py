"""Checks what the DISTINCT examples take for granted about the holdings table."""

import pytest
from holdings import Holding, insert_holdings, provision_holdings
from psycopg import Connection
from psycopg.errors import InsufficientPrivilege
from psycopg.rows import TupleRow


def test_primary_key_is_account_and_asset(connection: Connection[TupleRow]) -> None:
    provision_holdings(connection)

    keys = connection.execute("""
        SELECT pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid = 'demo.holdings'::regclass AND contype = 'p'
    """).fetchall()

    assert keys == [("PRIMARY KEY (account_id, asset_id)",)]


def test_provisioned_connection_cannot_write(connection: Connection[TupleRow]) -> None:
    provision_holdings(connection)

    with pytest.raises(InsufficientPrivilege):
        insert_holdings(connection, [Holding()])
