"""Shows when removing DISTINCT keeps the answer and when it changes it."""

import pytest
from holdings import (
    WHOLE_KEY_WITH_DISTINCT,
    WHOLE_KEY_WITHOUT_DISTINCT,
    Holding,
    insert_holdings,
)
from psycopg import Connection
from psycopg.rows import TupleRow
from result_comparison import compare_results


@pytest.mark.parametrize(
    "holdings",
    [
        pytest.param([], id="empty table"),
        pytest.param([Holding()], id="one matching row"),
        pytest.param([Holding(asset_id=11), Holding(asset_id=12)], id="same units twice"),
    ],
)
def test_q01_answer_is_unchanged_when_whole_key_is_returned(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow], holdings: list[Holding]
) -> None:
    insert_holdings(provisioner, *holdings)

    comparison = compare_results(connection, WHOLE_KEY_WITH_DISTINCT, WHOLE_KEY_WITHOUT_DISTINCT)

    assert len(comparison.original.rows) == len(holdings)
    assert comparison.is_same_answer


def test_q01_leaves_out_other_accounts(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    insert_holdings(provisioner, Holding(account_id=6), Holding(), Holding(account_id=8))

    comparison = compare_results(connection, WHOLE_KEY_WITH_DISTINCT, WHOLE_KEY_WITHOUT_DISTINCT)

    assert comparison.original.rows == ((7, 11, 5),)
    assert comparison.is_same_answer


def test_q02_row_is_repeated_when_part_of_key_is_missing(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    insert_holdings(provisioner, Holding(asset_id=11), Holding(asset_id=12))

    comparison = compare_results(
        connection,
        original="SELECT DISTINCT account_id, units FROM demo.holdings",
        candidate="SELECT account_id, units FROM demo.holdings",
    )

    assert not comparison.is_same_answer
    assert comparison.original.rows == ((7, 5),)
    assert comparison.candidate.rows == ((7, 5), (7, 5))
    assert comparison.rows_only_in_original == ()
    assert comparison.rows_only_in_candidate == ((7, 5),)


def test_q03_swapped_columns_differ_even_when_values_match(
    provisioner: Connection[TupleRow],
    connection: Connection[TupleRow],
) -> None:
    insert_holdings(provisioner, Holding(account_id=7, asset_id=7))

    comparison = compare_results(
        connection,
        original="SELECT DISTINCT account_id, asset_id FROM demo.holdings",
        candidate="SELECT asset_id, account_id FROM demo.holdings",
    )

    assert comparison.original.rows == comparison.candidate.rows == ((7, 7),)
    assert comparison.has_same_rows
    assert not comparison.is_same_answer
