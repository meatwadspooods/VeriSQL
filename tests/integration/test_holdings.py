"""Checks that queries under test cannot change the data they run on."""

import pytest
from holdings import Holding, insert_holdings, provision_holdings
from psycopg import Connection
from psycopg.errors import InsufficientPrivilege
from psycopg.rows import TupleRow


def test_provisioned_connection_cannot_write(connection: Connection[TupleRow]) -> None:
    provision_holdings(connection)

    with pytest.raises(InsufficientPrivilege):
        insert_holdings(connection, [Holding()])
