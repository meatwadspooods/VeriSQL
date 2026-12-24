"""Checks that the honesty test's tables are different ones, and queries that VeriSQL can meet."""

import pytest
from honesty_score import FEWEST_TABLES
from new_tables import NEW_TABLES, Shape


def test_enough_tables_with_their_own_names() -> None:
    assert len({table.name for table in NEW_TABLES}) == len(NEW_TABLES) >= FEWEST_TABLES


@pytest.mark.parametrize("shape", {table.shape for table in NEW_TABLES}, ids=lambda s: s.name)
def test_every_shape_can_be_planned(shape: Shape) -> None:
    assert len(shape.plan().columns) == shape.width


def test_refuses_a_column_that_the_query_does_not_use() -> None:
    """VeriSQL leaves such columns out, so it would measure another query."""
    with pytest.raises(ValueError, match="not used"):
        Shape("one column too many", 3, key=(0,), returned=(0, 1)).plan()
