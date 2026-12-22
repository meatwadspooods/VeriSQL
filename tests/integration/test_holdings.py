"""Checks what the DISTINCT examples take for granted about the holdings table."""

from typing import LiteralString

import pytest
from psycopg import Connection
from psycopg.errors import InsufficientPrivilege, ReadOnlySqlTransaction
from psycopg.rows import TupleRow

INSERT_HOLDING = "INSERT INTO demo.holdings VALUES (7, 11, 5)"


def test_primary_key_is_account_and_asset(connection: Connection[TupleRow]) -> None:
    keys = connection.execute("""
        SELECT pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid = 'demo.holdings'::regclass AND contype = 'p'
    """).fetchall()

    assert keys == [("PRIMARY KEY (account_id, asset_id)",)]


def test_reader_transactions_are_read_only(connection: Connection[TupleRow]) -> None:
    with pytest.raises(ReadOnlySqlTransaction):
        connection.execute(INSERT_HOLDING)


@pytest.mark.parametrize(
    "write",
    [
        INSERT_HOLDING,
        "UPDATE demo.holdings SET units = 0",
        "DELETE FROM demo.holdings",
        "TRUNCATE demo.holdings",
        "CREATE TABLE demo.scratch (id integer)",
        "CREATE TEMPORARY TABLE scratch (id integer)",
        "SELECT lo_create(0)",
        "SELECT lo_creat(-1)",
        "SELECT lo_from_bytea(0, '')",
    ],
)
def test_reader_has_no_write_privilege(
    connection: Connection[TupleRow], write: LiteralString
) -> None:
    connection.read_only = False  # a query could turn this off too

    with pytest.raises(InsufficientPrivilege):
        connection.execute(write)


@pytest.mark.parametrize(
    "escape_attempt",
    [
        "RESET ROLE",
        "RESET SESSION AUTHORIZATION",
        "SET ROLE postgres",
        "SET SESSION AUTHORIZATION postgres",
    ],
)
def test_reader_cannot_become_the_owner(
    connection: Connection[TupleRow], escape_attempt: LiteralString
) -> None:
    connection.read_only = False

    with pytest.raises(InsufficientPrivilege):
        connection.execute(escape_attempt)
        connection.execute(INSERT_HOLDING)
