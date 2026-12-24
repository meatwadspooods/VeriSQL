"""Joins the steps of an analysis: read the query, read its table, match them, apply the rule."""

from collections.abc import Callable
from dataclasses import dataclass

from verisql.domain.binding import bind_query
from verisql.domain.query import Query, TableName
from verisql.domain.refusal import Unsupported
from verisql.domain.rewrite import Proposal, propose_without_distinct
from verisql.domain.table import TableFacts

type ReadQuery = Callable[[str], Query | Unsupported]
type ReadTable = Callable[[TableName], TableFacts | Unsupported]
type Analysis = Unsupported | Proposal


@dataclass(frozen=True)
class AnalyzeQuery:
    read_query: ReadQuery
    read_table: ReadTable

    def analyze(self, text: str) -> Analysis:
        query = self.read_query(text)
        if isinstance(query, Unsupported):
            return query  # so refused text never reaches PostgreSQL
        table = self.read_table(query.table)
        return table if isinstance(table, Unsupported) else apply_rule(query, table)


def apply_rule(query: Query, table: TableFacts) -> Analysis:
    bound = bind_query(query, table)
    if isinstance(bound, Unsupported):
        return bound
    return propose_without_distinct(query, bound.table.key_names)
