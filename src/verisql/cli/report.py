"""Writes the result of an analysis for people. docs/sample-reports.md shows each kind."""

from collections.abc import Iterable

from verisql.application.analyze_query import Analysis
from verisql.domain.query import Query
from verisql.domain.refusal import Unsupported
from verisql.domain.rewrite import Candidate, KeyNotReturned, NoDistinct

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

PROPOSED = """\
Proposed, not verified

Do not use this change yet. It looks safe, but nothing has proven it.

{change}

Why: the answer has the whole primary key ({key}).
No two rows share those values, so DISTINCT should have no repeats to remove.

Supported: yes
Proven:    nothing yet, because this version cannot run the Lean checker
Faster:    not measured

This relies on:
- the primary key staying in place
- nothing depending on the order of the rows, which VeriSQL cannot see

Next: keep your original query. VeriSQL has not changed it or your database.
"""


def describe(analysis: Analysis) -> str:
    match analysis:
        case Unsupported(reason, place):
            return UNSUPPORTED.format(reason=reason.value, place=describe_place(place))
        case NoDistinct(query):
            return describe_no_rewrite(query, "It has no DISTINCT to remove.")
        case KeyNotReturned(query, missing):
            return describe_no_rewrite(
                query,
                "VeriSQL cannot show that its DISTINCT is unnecessary.",
                KEY_NOT_RETURNED.format(missing=", ".join(missing)),
            )
        case Candidate():
            return PROPOSED.format(change=describe_change(analysis), key=", ".join(analysis.key))


def describe_place(place: int | str) -> str:
    if isinstance(place, int):
        return f"character {place}"
    # A name from the catalog can hold characters that would change what the terminal shows.
    return place if place.isprintable() else ascii(place)


def describe_no_rewrite(query: Query, finding: str, explanation: str = "") -> str:
    return NO_REWRITE.format(
        finding=finding, query=indent("    ", lines_of(query)), explanation=explanation
    )


def describe_change(candidate: Candidate) -> str:
    original, *rest = lines_of(candidate.original)
    suggested = lines_of(candidate.suggested)[0]
    return "\n".join([f"  - {original}", f"  + {suggested}", indent("    ", rest)])


def lines_of(query: Query) -> list[str]:
    # Names are lowercase, so the keywords cannot be part of one.
    return query.to_sql().replace(" FROM ", "\nFROM ").replace(" WHERE ", "\nWHERE ").split("\n")


def indent(spaces: str, lines: Iterable[str]) -> str:
    return "\n".join(spaces + line for line in lines)
