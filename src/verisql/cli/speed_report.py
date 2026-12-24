"""Writes what the measurements say for people. docs/sample-reports.md shows each kind."""

from collections.abc import Iterable

from verisql.application.measure_speed import Finding, MeasuredChange
from verisql.cli.report import describe_change, describe_replay
from verisql.domain.experiment import NoExperiment
from verisql.domain.rewrite import CheckedPair, NotProven
from verisql.domain.speed import (
    PROMISED_GAIN_MS,
    NoGain,
    NotMeasured,
    SavesTime,
    SizeResult,
    SomeSizesOnly,
    Unclear,
    Verdict,
)

MEASURED = """\
{headline}

{change}

Rows returned   Time saved
{sizes}

{comparison}Supported: yes
Proven:    the Lean checker accepted exactly this change just now
Table:     not looked at
Faster:    measured only in made-up tables on this computer

What this does not tell you:
- whether it is faster for you. The tables were made up and in memory, with one user and
  without parallel workers. Your computer and data are different.
- whether PostgreSQL reads your own table in another way without DISTINCT. That can cost
  more than we measured, above all if a large table returns few rows. EXPLAIN shows the
  way for both queries.

The change relies on:
- the primary key staying in place, as described in the evidence file, which is not signed
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.

Next: you decide. Look up how many rows your query returns.
"""

SAVES_TIME = """\
Saves time in the test tables

{sizes}, leaving out DISTINCT saved
over 1 ms in every test table."""

SOME_SIZES_ONLY = """\
Saves time at some sizes only

At some sizes, leaving out DISTINCT saved over 1 ms in every test table. The largest size
was not certain enough."""

NO_GAIN = """\
No measured gain

Up to {rows:,} returned rows, no size surely saved over 1 ms in every test table."""

SLOWER = """\
Speed unclear

Leaving out DISTINCT was slower in at least one test table."""

COMPARISON = """\
Is that a lot for you? {saved:.1f} ms is 10% if your query takes {tenfold:.0f} ms today,
and 1% if it takes {hundredfold:.0f} ms.

"""

WITHOUT_TIMES = {
    NoExperiment.AT_MOST_ONE_ROW: """\
Nothing to measure

By the primary key in the evidence file, the query returns at most one row. There are no
repeated rows to look for, so VeriSQL did not measure its speed or look at your table.
""",
    NoExperiment.TOO_MANY_COLUMNS: """\
Speed not measured

The query uses more than 32 columns. VeriSQL cannot build one of its test tables for that,
and without it the result could look too good.
""",
    NotMeasured.ANSWERS_DIFFER: """\
The answers differ

Keep your original query. In a test table, the two queries gave different answers, although
the Lean checker accepted the change.

Next: please report this. It is a mistake in VeriSQL, not in your query.
""",
}

NOT_AS_PLANNED = """\
Speed unclear

PostgreSQL did not run the queries in the test tables as planned, so the times would mean
nothing.

Next: try again. If this happens again, please report it.
"""


def describe_speed(result: MeasuredChange | NotProven) -> str:
    if isinstance(result, NotProven):
        return describe_replay(result)
    return describe_finding(result.pair, result.finding)


def describe_finding(pair: CheckedPair, finding: Finding) -> str:
    if isinstance(finding, NoExperiment | NotMeasured):
        return WITHOUT_TIMES.get(finding, NOT_AS_PLANNED)
    return MEASURED.format(
        headline=describe_verdict(finding),
        change=describe_change(pair),
        sizes="\n".join(describe_size(size) for size in finding.sizes),
        comparison=describe_comparison(finding),
    )


def describe_verdict(verdict: Verdict) -> str:
    match verdict:
        case SavesTime(sizes, from_rows):
            return SAVES_TIME.format(sizes=describe_range(from_rows, sizes[-1].returned_rows))
        case SomeSizesOnly():
            return SOME_SIZES_ONLY
        case NoGain(sizes):
            return NO_GAIN.format(rows=sizes[-1].returned_rows)
        case Unclear():
            return SLOWER


def describe_range(first: int, last: int) -> str:
    if first == last:
        return f"At {last:,} returned rows, the largest measured size"
    return f"At every measured size from {first:,} to {last:,} returned rows"


def describe_size(size: SizeResult) -> str:
    saved = f"{one_decimal(size.least_ms)} to {one_decimal(size.most_ms)} ms"
    return f"{size.returned_rows:>13,}   {saved:<14}   {describe_certainty(size)}".rstrip()


def one_decimal(milliseconds: float) -> str:
    return f"{milliseconds:z.1f}"  # z writes 0.0 instead of -0.0


def describe_certainty(size: SizeResult) -> str:
    if size.saves_time:
        return "over 1 ms in every table"
    return "not certain enough" if size.least_ms > PROMISED_GAIN_MS else ""


def describe_comparison(verdict: Verdict) -> str:
    """People know how long their query takes, and VeriSQL does not."""
    if not isinstance(verdict, SavesTime | SomeSizesOnly):
        return ""
    saved = round(smallest_certain_saving(verdict.sizes), 1)
    return COMPARISON.format(saved=saved, tenfold=saved * 10, hundredfold=saved * 100)


def smallest_certain_saving(sizes: Iterable[SizeResult]) -> float:
    return min(size.least_ms for size in sizes if size.saves_time)
