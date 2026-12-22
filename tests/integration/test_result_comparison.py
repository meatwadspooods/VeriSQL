"""Checks the comparison itself, so the examples that rely on it can be trusted."""

from typing import LiteralString

import pytest
from holdings import Holding, provision_holdings
from psycopg import Connection
from psycopg.rows import TupleRow
from result_comparison import compare_results


def test_reports_rows_missing_from_candidate(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    provision_holdings(provisioner, Holding(asset_id=11), Holding(asset_id=12))

    comparison = compare_results(
        connection,
        original="SELECT account_id, units FROM demo.holdings",
        candidate="SELECT DISTINCT account_id, units FROM demo.holdings",
    )

    assert comparison.rows_only_in_original == ((7, 5),)
    assert comparison.rows_only_in_candidate == ()


@pytest.mark.parametrize(
    "candidate",
    [
        pytest.param("SELECT account_id, units FROM demo.holdings", id="extra column"),
        pytest.param("SELECT account_id::bigint FROM demo.holdings", id="other type"),
    ],
)
def test_results_with_different_column_types_differ(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow], candidate: LiteralString
) -> None:
    provision_holdings(provisioner, Holding())

    comparison = compare_results(
        connection,
        original="SELECT account_id FROM demo.holdings",
        candidate=candidate,
    )

    assert not comparison.has_same_rows
    assert not comparison.is_same_answer
