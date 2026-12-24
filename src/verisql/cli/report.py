"""Writes the result of an analysis for people. docs/sample-reports.md shows each kind."""

from collections.abc import Iterable

from verisql.application.analyze_query import Analysis, Proven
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
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.

Next: you decide. To see from how many rows it saves time, save the evidence with --save
and run `verisql measure` with that file.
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

Next: try again. If this happens again, please report it.
""",
    NotProven.REJECTED: """\
Rejected

Keep your original query. VeriSQL's suggestion did not pass the checks.

Supported: yes
Proven:    nothing, because a check failed
Faster:    not measured

Next: please report this. It is a mistake in VeriSQL, not in your query.
""",
}


SAVED = """\
Evidence saved. It holds your query and table details, so keep it private.
Check it again with `verisql replay` and the name of the file.
"""

NOTHING_SAVED = """\
No evidence was saved, because nothing was proven.
"""

HOLDS = """\
The evidence holds

Its parts belong together, and the change below gives the same answer.

{change}

Supported: yes
Proven:    the Lean checker accepted exactly this change just now
Table:     not looked at
Faster:    not measured

This relies on:
- the table details in the file, which is not signed, so someone could have changed them.
  Add --check-table to compare them with your own table.
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.
"""

HOLDS_FOR_CURRENT_TABLE = """\
The evidence holds

Its parts belong together, and the change below gives the same answer.

{change}

Supported: yes
Proven:    the Lean checker accepted exactly this change just now
Table:     has the same details now, on the server that VeriSQL is connected to
Faster:    not measured

This relies on:
- the primary key staying in place
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.
"""

DOES_NOT_HOLD = {
    NotProven.INCONCLUSIVE: NOT_PROVEN[NotProven.INCONCLUSIVE],
    NotProven.STALE: """\
Stale

Do not rely on this evidence any more. The table or the Lean checker is not the same as
in the file.

Next: run `verisql analyze` again.
""",
    NotProven.REJECTED: """\
Rejected

Do not rely on this evidence. Its parts do not belong together, so someone may have edited
the file.

Next: run `verisql analyze` again.
""",
}


def describe(analysis: Analysis) -> str:
    match analysis:
        case Unsupported(reason, place):
            return UNSUPPORTED.format(reason=reason.value, place=describe_place(place))
        case NoDistinct() | KeyNotReturned():
            return describe_no_rewrite(analysis)
        case Proven(pair):
            key = ", ".join(pair.original.table.key_names)
            return PROVEN.format(change=describe_change(pair), key=key)
        case NotProven():
            return NOT_PROVEN[analysis]


def describe_replay(result: CheckedPair | Proven | NotProven) -> str:
    match result:
        case CheckedPair():
            return HOLDS.format(change=describe_change(result))
        case Proven(pair):
            return HOLDS_FOR_CURRENT_TABLE.format(change=describe_change(pair))
        case NotProven():
            return DOES_NOT_HOLD[result]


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
