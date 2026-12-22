"""Provides rows for the holdings table and the queries that several tests share."""

from dataclasses import astuple, dataclass

from psycopg import Connection
from psycopg.rows import TupleRow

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


def insert_holdings(connection: Connection[TupleRow], *holdings: Holding) -> None:
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO demo.holdings (account_id, asset_id, units) VALUES (%s, %s, %s)",
            [astuple(holding) for holding in holdings],
        )
