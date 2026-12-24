"""Joins the steps of an analysis: read the query and its table, apply the rule, check it."""

from collections.abc import Callable
from dataclasses import dataclass

from verisql.domain.binding import BoundQuery, bind_query
from verisql.domain.query import Query, TableName
from verisql.domain.refusal import Unsupported
from verisql.domain.rewrite import (
    Candidate,
    CheckedPair,
    KeyNotReturned,
    NoDistinct,
    NotProven,
    Proposal,
    propose_without_distinct,
)
from verisql.domain.table import TableFacts

type ReadQuery = Callable[[str], Query | Unsupported]
type ReadTable = Callable[[TableName], TableFacts | Unsupported]
type CheckChange = Callable[[BoundQuery, BoundQuery], CheckedPair | NotProven]


@dataclass(frozen=True)
class Proven:
    """A checked pair, and the real table that it is proven for."""

    pair: CheckedPair
    table: TableFacts


type Analysis = Unsupported | NoDistinct | KeyNotReturned | Proven | NotProven


@dataclass(frozen=True)
class AnalyzeQuery:
    read_query: ReadQuery
    read_table: ReadTable
    """Reads the table as it is at that moment, each time it is called."""
    check_change: CheckChange

    def analyze(self, text: str) -> Analysis:
        query = self.read_query(text)
        if isinstance(query, Unsupported):
            return query  # so refused text never reaches PostgreSQL
        table = self.read_table(query.table)
        if isinstance(table, Unsupported):
            return table
        proposal = apply_rule(query, table)
        return self.verify(proposal, table) if isinstance(proposal, Candidate) else proposal

    def verify(self, change: Candidate, table: TableFacts) -> Proven | NotProven:
        original = self.read_again(change.original, table)
        candidate = self.read_again(change.suggested, table)
        if original is None or candidate is None:
            return NotProven.REJECTED
        result = self.check_change(original, candidate)
        if isinstance(result, NotProven):
            return result
        # The proof is about the table as it was read, and it may have changed since.
        return Proven(result, table) if self.read_table(table.name) == table else NotProven.STALE

    def read_again(self, query: Query, table: TableFacts) -> BoundQuery | None:
        """Make sure that the SQL people will see means this query. Otherwise return nothing."""
        bound = bind_query(query, table)
        is_same = self.read_query(query.to_sql()) == query
        return bound if is_same and isinstance(bound, BoundQuery) else None


def apply_rule(query: Query, table: TableFacts) -> Proposal | Unsupported:
    bound = bind_query(query, table)
    if isinstance(bound, Unsupported):
        return bound
    return propose_without_distinct(query, bound.table.key_names)
