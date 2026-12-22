"""Connects integration tests to the server started by tests/disposable_server.py."""

import os
from collections.abc import Iterator

import psycopg
import pytest
from psycopg.rows import TupleRow


@pytest.fixture
def provisioner() -> Iterator[psycopg.Connection[TupleRow]]:
    """Log in as the owner, only to prepare tables."""
    with connect_as("postgres") as connection:
        connection.autocommit = True
        yield connection


@pytest.fixture
def connection() -> Iterator[psycopg.Connection[TupleRow]]:
    """Log in as a user that can only read, to run the queries under test."""
    with connect_as("verisql_reader") as connection:
        connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        yield connection
        connection.rollback()


def connect_as(user: str) -> psycopg.Connection[TupleRow]:
    if "VERISQL_TEST_DATABASE" not in os.environ:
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
