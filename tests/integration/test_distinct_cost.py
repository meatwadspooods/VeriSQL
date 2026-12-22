"""Shows that PostgreSQL does the work the first VeriSQL rule would remove.

A failure after a PostgreSQL upgrade may mean the planner now skips it by itself.
"""

from collections.abc import Iterator
from typing import Any, LiteralString

from holdings import WHOLE_KEY_WITH_DISTINCT, WHOLE_KEY_WITHOUT_DISTINCT, provision_holdings
from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg.sql import SQL

DUPLICATE_REMOVAL_STEPS = frozenset({"Aggregate", "Unique"})


def test_distinct_adds_a_duplicate_removal_step(
    provisioner: Connection[TupleRow], connection: Connection[TupleRow]
) -> None:
    provision_holdings(provisioner)

    assert explain_steps(connection, WHOLE_KEY_WITH_DISTINCT) & DUPLICATE_REMOVAL_STEPS


def test_query_without_distinct_has_no_duplicate_removal_step(
    provisioner: Connection[TupleRow],
    connection: Connection[TupleRow],
) -> None:
    provision_holdings(provisioner)

    assert not explain_steps(connection, WHOLE_KEY_WITHOUT_DISTINCT) & DUPLICATE_REMOVAL_STEPS


def explain_steps(connection: Connection[TupleRow], query: LiteralString) -> set[str]:
    explanation = connection.execute(SQL("EXPLAIN (FORMAT JSON) {}").format(SQL(query)))
    [(plans,)] = explanation.fetchall()
    return set(walk_steps(plans[0]["Plan"]))


def walk_steps(plan: dict[str, Any]) -> Iterator[str]:
    yield plan["Node Type"]
    for child in plan.get("Plans", []):
        yield from walk_steps(child)
