"""Connects each integration test to the disposable server in compose.test.yaml."""

from collections.abc import Iterator

import psycopg
import pytest
from psycopg.rows import TupleRow


@pytest.fixture
def connection() -> Iterator[psycopg.Connection[TupleRow]]:
    with psycopg.connect(
        host="127.0.0.1",
        hostaddr="127.0.0.1",  # otherwise PGHOSTADDR could redirect the tests
        port=5434,
        user="postgres",
        dbname="verisql_test",
        connect_timeout=5,
        options="-c statement_timeout=10s -c search_path=pg_catalog",
    ) as connection:
        connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        yield connection
        connection.rollback()
