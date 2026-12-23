"""Checks which PostgreSQL sessions the catalog reader trusts, without a database."""

import pytest

from verisql.adapters.postgres_catalog import CatalogError, require_trusted_session


def test_accepts_supported_version_with_built_in_names_only() -> None:
    require_trusted_session(190_000, "pg_catalog")


@pytest.mark.parametrize("version", [180_006, 189_999, 190_001, 200_000])
def test_rejects_any_other_version(version: int) -> None:
    with pytest.raises(CatalogError, match=r"PostgreSQL 19\.0"):
        require_trusted_session(version, "pg_catalog")


@pytest.mark.parametrize("search_path", [None, "", "public", "public, pg_catalog", "pg_catalog, x"])
def test_rejects_session_that_could_use_custom_operators(search_path: str | None) -> None:
    with pytest.raises(CatalogError, match="search_path"):
        require_trusted_session(190_000, search_path)
