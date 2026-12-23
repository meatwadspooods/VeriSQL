"""Facts about the example table in fixtures/holdings.sql, for tests without a database."""

from dataclasses import replace

from verisql.domain.query import TableName
from verisql.domain.table import ColumnFacts, PrimaryKeyFacts, TableFacts

ACCOUNT = ColumnFacts(
    "account_id", is_integer=True, is_required=True, is_generated=False, works_unquoted=True
)
ASSET = replace(ACCOUNT, name="asset_id")
UNITS = replace(ACCOUNT, name="units")
KEY = PrimaryKeyFacts(
    ("account_id", "asset_id"),
    is_enforced=True,
    is_valid=True,
    can_be_postponed=False,
    uses_periods=False,
)
HOLDINGS = TableFacts(
    TableName("demo", "holdings"),
    is_ordinary=True,
    is_permanent=True,
    uses_standard_storage=True,
    has_parent=False,
    has_children=False,
    has_row_security=False,
    works_unquoted=True,
    columns=(ACCOUNT, ASSET, UNITS),
    primary_key=KEY,
)
