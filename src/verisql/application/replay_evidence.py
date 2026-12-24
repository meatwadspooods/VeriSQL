"""Checks saved evidence again. Nothing in it is trusted: everything is worked out once more."""

from dataclasses import dataclass

from verisql.application.analyze_query import CheckChange, Proven, ReadQuery, ReadTable
from verisql.domain.binding import BoundQuery, bind_query
from verisql.domain.query import Query
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.table import TableFacts


@dataclass(frozen=True)
class Evidence:
    """What someone needs to check a proven change again. It can have been edited since."""

    original: str
    candidate: str
    table: TableFacts
    certificate: str
    """The exact text that the Lean checker accepted."""
    checker: str
    """The fingerprint of the checker's source."""


def evidence_of(proven: Proven) -> Evidence:
    return describe_pair(proven.pair, proven.table)


def describe_pair(pair: CheckedPair, table: TableFacts) -> Evidence:
    return Evidence(
        original=pair.original.to_query().to_sql(),
        candidate=pair.candidate.to_query().to_sql(),
        table=table,
        certificate=pair.certificate,
        checker=pair.checker,
    )


@dataclass(frozen=True)
class ReplayEvidence:
    read_query: ReadQuery
    read_table: ReadTable
    check_change: CheckChange

    def replay(self, evidence: Evidence) -> CheckedPair | NotProven:
        """Check the change again, for a table with the saved details."""
        original = self.bind(evidence.original, evidence.table)
        candidate = self.bind(evidence.candidate, evidence.table)
        if original is None or candidate is None:
            return NotProven.REJECTED
        result = self.check_change(original, candidate)
        if isinstance(result, NotProven):
            return result
        if result.checker != evidence.checker:
            return NotProven.STALE
        is_same = describe_pair(result, evidence.table) == evidence
        return result if is_same else NotProven.REJECTED

    def replay_on_current_table(self, evidence: Evidence) -> Proven | NotProven:
        """Also require that the real table still has the saved details."""
        result = self.replay(evidence)
        if isinstance(result, NotProven):
            return result
        table = self.read_table(evidence.table.name)
        return Proven(result, evidence.table) if table == evidence.table else NotProven.STALE

    def bind(self, text: str, table: TableFacts) -> BoundQuery | None:
        query = self.read_query(text)
        if not isinstance(query, Query) or query.table != table.name:
            return None
        bound = bind_query(query, table)
        return bound if isinstance(bound, BoundQuery) else None
