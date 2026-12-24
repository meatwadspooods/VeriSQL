"""Writes the result of an analysis for people. docs/sample-reports.md shows each kind."""

from collections.abc import Iterable

from verisql.application.analyze_query import Analysis
from verisql.domain.query import Query
from verisql.domain.refusal import Unsupported
from verisql.domain.rewrite import CheckedPair, KeyNotReturned, NoDistinct, NotProven

UNSUPPORTED = """\
Unsupported

VeriSQL cannot analyze this query, so it suggests nothing.

Where: {place}
Why:   {reason}

Supported: no
Proven:    nothing
Faster:    not measured

Next: docs/contract.md lists the queries and tables that VeriSQL supports.
"""

NO_REWRITE = """\
No safe rewrite found

Keep your original query. {finding}

{query}
{explanation}
Supported: yes
Proven:    nothing, because there was no change to check
Faster:    not measured

Next: nothing to do. This does not mean that anything is wrong with your query.
"""

KEY_NOT_RETURNED = """
Why: the answer leaves out part of the primary key ({missing}).
Without the whole key, VeriSQL cannot rule out repeated rows, which DISTINCT would remove.
"""

PROVEN = """\
Proven the same, speed not measured

This change gives the same answer, but VeriSQL does not know whether it is faster.

{change}

Why: the answer has the whole primary key ({key}).
No two rows share those values, so DISTINCT has no repeats to remove.

Supported: yes
Proven:    the Lean checker accepted exactly this change
Faster:    not measured

This relies on:
- the primary key staying in place
- nothing depending on the order of the rows, which VeriSQL cannot see

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.

Next: you decide. VeriSQL recommends a change only after it is measured to be faster.
"""

NOT_PROVEN = {
    NotProven.STALE: """\
Stale

Do not remove DISTINCT because of this run. The table changed while VeriSQL checked it.

Supported: yes
Proven:    nothing that still holds
Faster:    not measured

Next: run the analysis again.
""",
    NotProven.INCONCLUSIVE: """\
Inconclusive

Keep your original query. The Lean checker did not give a clear answer.

Supported: yes
Proven:    nothing, because the check did not finish
Faster:    not measured

Next: run the analysis again. If this happens again, please report it.
""",
    NotProven.REJECTED: """\
Rejected

Keep your original query. The Lean checker refused the change that VeriSQL suggested.

Supported: yes
Proven:    nothing, because the change was refused
Faster:    not measured

Next: please report this. It is a mistake in VeriSQL, not in your query.
""",
}


def describe(analysis: Analysis) -> str:
    match analysis:
        case Unsupported(reason, place):
            return UNSUPPORTED.format(reason=reason.value, place=describe_place(place))
        case NoDistinct() | KeyNotReturned():
            return describe_no_rewrite(analysis)
        case CheckedPair(original):
            key = ", ".join(original.table.key_names)
            return PROVEN.format(change=describe_change(analysis), key=key)
        case NotProven():
            return NOT_PROVEN[analysis]


def describe_place(place: int | str) -> str:
    if isinstance(place, int):
        return f"character {place}"
    # A name from the catalog can hold characters that would change what the terminal shows.
    return place if place.isprintable() else ascii(place)


def describe_no_rewrite(analysis: NoDistinct | KeyNotReturned) -> str:
    finding, explanation = "It has no DISTINCT to remove.", ""
    if isinstance(analysis, KeyNotReturned):
        finding = "VeriSQL cannot show that its DISTINCT is unnecessary."
        explanation = KEY_NOT_RETURNED.format(missing=", ".join(analysis.missing))
    query = indent("    ", lines_of(analysis.query))
    return NO_REWRITE.format(finding=finding, query=query, explanation=explanation)


def describe_change(pair: CheckedPair) -> str:
    """Show the change from the pair itself, so that people see exactly what was checked."""
    original, *rest = lines_of(pair.original.to_query())
    suggested = lines_of(pair.candidate.to_query())[0]
    return "\n".join([f"  - {original}", f"  + {suggested}", indent("    ", rest)])


def lines_of(query: Query) -> list[str]:
    # Names are lowercase, so the keywords cannot be part of one.
    return query.to_sql().replace(" FROM ", "\nFROM ").replace(" WHERE ", "\nWHERE ").split("\n")


def indent(spaces: str, lines: Iterable[str]) -> str:
    return "\n".join(spaces + line for line in lines)
