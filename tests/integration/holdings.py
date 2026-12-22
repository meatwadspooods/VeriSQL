"""Provides the holdings table, its rows and the queries that several tests share."""

from collections.abc import Iterable
from dataclasses import astuple, dataclass
from pathlib import Path

from psycopg import Connection
from psycopg.rows import TupleRow

HOLDINGS_SCHEMA = Path(__file__).parents[2] / "fixtures" / "holdings.sql"

WHOLE_KEY_WITH_DISTINCT = """
    SELECT DISTINCT account_id, asset_id, units FROM demo.holdings WHERE account_id = 7
"""
WHOLE_KEY_WITHOUT_DISTINCT = """
    SELECT account_id, asset_id, units FROM demo.holdings WHERE account_id = 7
"""


@dataclass(frozen=True)
class Holding:
    account_id: int = 7
    asset_id: int = 11
    units: int = 5


def provision_holdings(provisioner: Connection[TupleRow], *holdings: Holding) -> None:
    """Replace the table left by an earlier test with a new one holding these rows."""
    with provisioner.transaction():
        provisioner.execute("DROP SCHEMA IF EXISTS demo CASCADE")
        provisioner.execute(HOLDINGS_SCHEMA.read_text())
        insert_holdings(provisioner, holdings)


def insert_holdings(connection: Connection[TupleRow], holdings: Iterable[Holding]) -> None:
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO demo.holdings (account_id, asset_id, units) VALUES (%s, %s, %s)",
            [astuple(holding) for holding in holdings],
        )
