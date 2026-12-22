"""Gives each integration test an empty holdings table on the disposable server."""

from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import TupleRow

HOLDINGS_SCHEMA = Path(__file__).parents[2] / "fixtures" / "holdings.sql"


@pytest.fixture
def connection() -> Iterator[psycopg.Connection[TupleRow]]:
    with psycopg.connect(
        host="127.0.0.1",
        port=5434,
        user="postgres",
        dbname="postgres",
        connect_timeout=5,
        options="-c statement_timeout=10s -c search_path=pg_catalog",
    ) as connection:
        connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        connection.execute(HOLDINGS_SCHEMA.read_text())
        yield connection
        connection.rollback()
