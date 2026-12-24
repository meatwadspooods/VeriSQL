"""Checks how saved evidence is worked out again, without a database or Lean."""

from collections.abc import Callable
from dataclasses import replace

import pytest
from table_facts import HOLDINGS

from verisql.adapters.lean_checker import write_certificate
from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import AnalyzeQuery, Proven
from verisql.application.replay_evidence import Evidence, ReplayEvidence, evidence_of
from verisql.domain.binding import BoundQuery
from verisql.domain.query import TableName
from verisql.domain.refusal import Reason, Unsupported
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.table import TableFacts

SAFE_QUERY = "SELECT DISTINCT asset_id, account_id FROM demo.holdings WHERE account_id = 7"
WITHOUT_DISTINCT = "SELECT asset_id, account_id FROM demo.holdings WHERE account_id = 7"


def accept(original: BoundQuery, candidate: BoundQuery) -> CheckedPair:
    return CheckedPair(original, candidate, write_certificate(original, candidate), "fingerprint")


def replay_with(
    table: TableFacts | Unsupported = HOLDINGS,
    answer: Callable[[BoundQuery, BoundQuery], CheckedPair | NotProven] = accept,
) -> ReplayEvidence:
    return ReplayEvidence(read_query, lambda _name: table, answer)


@pytest.fixture
def proven() -> Proven:
    result = AnalyzeQuery(read_query, lambda _name: HOLDINGS, accept).analyze(SAFE_QUERY)
    assert isinstance(result, Proven)
    return result


@pytest.fixture
def evidence(proven: Proven) -> Evidence:
    return evidence_of(proven)


def test_evidence_holds_the_exact_queries(proven: Proven, evidence: Evidence) -> None:
    assert evidence == Evidence(
        original=SAFE_QUERY,
        candidate=WITHOUT_DISTINCT,
        table=HOLDINGS,
        certificate=proven.pair.certificate,
        checker="fingerprint",
    )


def test_unchanged_evidence_holds(proven: Proven, evidence: Evidence) -> None:
    def read_table(_name: TableName) -> TableFacts:
        raise AssertionError("Replay asked for the table.")

    assert ReplayEvidence(read_query, read_table, accept).replay(evidence) == proven.pair


def test_unchanged_evidence_holds_for_the_same_table(proven: Proven, evidence: Evidence) -> None:
    assert replay_with(HOLDINGS).replay_on_current_table(evidence) == proven


@pytest.mark.parametrize(
    "table",
    [
        pytest.param(replace(HOLDINGS, primary_key=None), id="Q05 key is gone"),
        pytest.param(replace(HOLDINGS, columns=HOLDINGS.columns[:2]), id="unused column is gone"),
        pytest.param(Unsupported(Reason.TABLE_NOT_FOUND, "demo.holdings"), id="table is gone"),
    ],
)
def test_evidence_is_stale_when_the_table_changed(
    evidence: Evidence, table: TableFacts | Unsupported
) -> None:
    assert replay_with(table).replay_on_current_table(evidence) is NotProven.STALE


def test_two_columns_cannot_share_a_name() -> None:
    """Otherwise one could be checked, and the proof could be about the other."""
    first = HOLDINGS.columns[0]

    with pytest.raises(ValueError, match="share a name"):
        replace(HOLDINGS, columns=(replace(first, is_required=False), *HOLDINGS.columns))


def test_evidence_is_stale_when_the_checker_changed(evidence: Evidence) -> None:
    def accept_with_another_checker(*pair: BoundQuery) -> CheckedPair:
        return replace(accept(*pair), certificate="another format", checker="another")

    assert replay_with(answer=accept_with_another_checker).replay(evidence) is NotProven.STALE


@pytest.mark.parametrize("answer", [NotProven.REJECTED, NotProven.INCONCLUSIVE])
def test_evidence_does_not_hold_without_the_checker(evidence: Evidence, answer: NotProven) -> None:
    replay = replay_with(replace(HOLDINGS, primary_key=None), lambda *_pair: answer)

    assert replay.replay(evidence) is answer
    assert replay.replay_on_current_table(evidence) is answer


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"original": "DROP TABLE demo.holdings"}, id="not a query"),
        pytest.param({"original": SAFE_QUERY.replace("7", "8")}, id="Q04 other number"),
        pytest.param({"original": f"{SAFE_QUERY} "}, id="not written by VeriSQL"),
        pytest.param({"candidate": WITHOUT_DISTINCT.replace("7", "8")}, id="other candidate"),
        pytest.param(
            {
                "original": SAFE_QUERY.replace("holdings", "other"),
                "candidate": WITHOUT_DISTINCT.replace("holdings", "other"),
            },
            id="Q04 other table",
        ),
        pytest.param({"certificate": "{}"}, id="other certificate"),
        pytest.param({"table": replace(HOLDINGS, primary_key=None)}, id="no key"),
        pytest.param({"table": replace(HOLDINGS, columns=())}, id="no columns"),
        pytest.param(
            {"table": replace(HOLDINGS, columns=HOLDINGS.columns[::-1])}, id="other positions"
        ),
    ],
)
def test_edited_evidence_is_rejected(evidence: Evidence, change: dict[str, object]) -> None:
    edited = replace(evidence, **change)  # type: ignore[arg-type] # one test for every field

    assert replay_with().replay(edited) is NotProven.REJECTED
