"""Connects integration tests to the server started by tests/disposable_server.py."""

import os
import signal
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import TupleRow

HOLDINGS_SCHEMA = Path(__file__).parents[2] / "fixtures" / "holdings.sql"


@pytest.fixture(autouse=True)
def heeded_interrupts() -> Iterator[None]:
    """A shell lets its background jobs ignore SIGINT, and programs started by the tests too."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


@pytest.fixture
def provisioner() -> Iterator[psycopg.Connection[TupleRow]]:
    """Log in as the owner, only to prepare the empty holdings table and its rows."""
    with connect_as("postgres") as connection:
        connection.autocommit = True
        # Fails if the schema exists, so the cleanup below only removes what this created.
        connection.execute(HOLDINGS_SCHEMA.read_text())
        yield connection
        connection.execute("DROP SCHEMA demo CASCADE")


@pytest.fixture
def connection(
    provisioner: psycopg.Connection[TupleRow],
) -> Iterator[psycopg.Connection[TupleRow]]:
    """Log in as a user that can only read, to run the queries under test."""
    with connect_as("verisql_reader") as connection:
        connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        connection.read_only = True
        yield connection
        if not connection.closed:
            connection.rollback()


def connect_as(user: str) -> psycopg.Connection[TupleRow]:
    if not os.environ.get("VERISQL_TEST_DATABASE", "").startswith("verisql_test_"):
        pytest.fail("Run these tests with `make test`, which starts their server.")
    return psycopg.connect(
        host="127.0.0.1",
        hostaddr="127.0.0.1",  # otherwise PGHOSTADDR could redirect the tests
        port=os.environ["VERISQL_TEST_PORT"],
        dbname=os.environ["VERISQL_TEST_DATABASE"],
        user=user,
        require_auth="none",  # never send a password from PGPASSWORD or ~/.pgpass
        connect_timeout=5,
        options="-c statement_timeout=10s -c search_path=pg_catalog",
    )
