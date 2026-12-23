"""Checks which PostgreSQL sessions the catalog reader trusts, without a database."""

from types import SimpleNamespace
from typing import Any

import pytest
from psycopg.pq import TransactionStatus

from verisql.adapters.postgres_catalog import (
    CatalogError,
    read_table_facts,
    require_trusted_session,
)
from verisql.domain.query import TableName


def connection_with(**changed: object) -> Any:
    """Stand in for a connection. It has no cursor, so running any SQL would fail the test."""
    settings = {"server_version": "19.0", "search_path": "pg_catalog", **changed}
    return SimpleNamespace(
        info=SimpleNamespace(
            transaction_status=changed.get("transaction_status", TransactionStatus.IDLE),
            parameter_status=settings.get,
        )
    )


@pytest.mark.parametrize("version", ["19.0", "19.0 (Debian 19.0-2.pgdg13+1)"])
def test_accepts_supported_version_with_built_in_names_only(version: str) -> None:
    require_trusted_session(version, "pg_catalog")


@pytest.mark.parametrize(
    "version",
    [None, "", "18.6", "19.1", "19.0.1", "20.0", "19", "19beta1", "19rc1", "19devel", "9.0"],
)
def test_rejects_any_other_version_before_running_sql(version: str | None) -> None:
    with pytest.raises(CatalogError, match=r"PostgreSQL 19\.0"):
        read_table_facts(connection_with(server_version=version), TableName("demo", "holdings"))


@pytest.mark.parametrize("search_path", [None, "", "public", "public, pg_catalog", "pg_catalog, x"])
def test_rejects_custom_operators_before_running_sql(search_path: str | None) -> None:
    with pytest.raises(CatalogError, match="search_path"):
        read_table_facts(connection_with(search_path=search_path), TableName("demo", "holdings"))


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (TransactionStatus.ACTIVE, "new transaction"),
        (TransactionStatus.INTRANS, "new transaction"),
        (TransactionStatus.INERROR, "new transaction"),
        (TransactionStatus.UNKNOWN, "connection to PostgreSQL is lost"),
    ],
)
def test_rejects_connection_that_cannot_start_fresh(
    status: TransactionStatus, message: str
) -> None:
    with pytest.raises(CatalogError, match=message):
        read_table_facts(connection_with(transaction_status=status), TableName("demo", "holdings"))
