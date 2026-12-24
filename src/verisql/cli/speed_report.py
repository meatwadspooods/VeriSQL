"""Writes what the measurements say for people. docs/sample-reports.md shows each kind."""

from collections.abc import Iterable
from dataclasses import dataclass

from verisql.application.measure_speed import MeasuredChange, SpeedResult
from verisql.application.replay_speed import UnusableTimes
from verisql.cli.report import PROOF_LIMIT, describe_change, describe_replay
from verisql.domain.experiment import NoExperiment
from verisql.domain.rewrite import NotProven
from verisql.domain.speed import (
    PROMISED_GAIN_MS,
    NoGain,
    NotMeasured,
    SavesTime,
    SizeResult,
    SomeSizesOnly,
    Unclear,
    Verdict,
    promised_sizes,
)

MEASURED = (
    """\
{headline}

{change}

Rows returned   Time saved
{sizes}

{comparison}Supported: yes
Proven:    the Lean checker accepted exactly this change just now
Table:     not looked at
Faster:    {source.description}

What this does not tell you:
{source.limit}\
- whether it is faster for you. The tables were made up and in memory, with one user and
  without parallel workers. Your computer and data are different.
- whether PostgreSQL reads your own table in another way without DISTINCT. That can cost
  more than we measured, above all if a large table returns few rows. EXPLAIN shows the
  way for both queries.

The change relies on:
- the primary key staying in place, as described in the evidence file, which is not signed
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md
"""
    + PROOF_LIMIT
    + """\

Next: you decide. Look up how many rows your query returns.
"""
)


@dataclass(frozen=True)
class TimesSource:
    """Where the times in a report come from."""

    description: str
    limit: str = ""


JUST_MEASURED = TimesSource("measured only in made-up tables on this computer")
SAVED_TIMES = TimesSource(
    "worked out again from saved times, in made-up tables on some computer",
    limit="""\
- whether the saved times are real. The file is not signed, so nobody can check who
  measured them, or when and where.
""",
)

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

NOT_AS_PLANNED = """\
Speed unclear

PostgreSQL did not run the queries in the test tables as planned, so the times would mean
nothing.

Next: try again. If this happens again, please report it.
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
    NotMeasured.WRONG_ROW_COUNT: NOT_AS_PLANNED,
    NotMeasured.OTHER_STEPS: NOT_AS_PLANNED,
}

UNUSABLE_TIMES = {
    UnusableTimes.OTHER_RULES: """\
Stale

This version of VeriSQL cannot use these times. The file says that they were measured by
other rules. That says nothing against the change itself.

Next: run `verisql measure` again. To check only the change, use `verisql replay` without
--speed.
""",
    UnusableTimes.DO_NOT_FIT: """\
Rejected

Do not rely on these times. They do not belong to this evidence, or someone edited the
file. That says nothing against the change itself.

Next: run `verisql measure` again. To check only the change, use `verisql replay` without
--speed.
""",
}

TIMES_SAVED = """\
Measurements saved. Keep the file private: it can confirm a guess about your query.
Check it again with `verisql replay`, the evidence file, --speed and this file.
"""

NO_TIMES_SAVED = """\
No measurements were saved, because there is no complete result.
"""


def describe_speed(result: SpeedResult) -> str:
    if isinstance(result, NotProven):
        return describe_replay(result)
    if isinstance(result, NoExperiment | NotMeasured):
        return WITHOUT_TIMES[result]
    return describe_times(result, JUST_MEASURED)


def describe_saved_speed(result: MeasuredChange | NotProven | UnusableTimes) -> str:
    if isinstance(result, UnusableTimes):
        return UNUSABLE_TIMES[result]
    if isinstance(result, NotProven):
        return describe_replay(result)
    return describe_times(result, SAVED_TIMES)


def describe_times(measured: MeasuredChange, source: TimesSource) -> str:
    verdict, promised = measured.verdict, promised_sizes(measured.verdict)
    return MEASURED.format(
        headline=describe_verdict(verdict),
        change=describe_change(measured.pair),
        sizes="\n".join(describe_size(size, promised) for size in verdict.sizes),
        comparison=describe_comparison(verdict),
        source=source,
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


def describe_size(size: SizeResult, promised: set[int]) -> str:
    saved = f"{one_decimal(size.least_ms)} to {one_decimal(size.most_ms)} ms"
    return (
        f"{size.returned_rows:>13,}   {saved:<14}   {describe_certainty(size, promised)}".rstrip()
    )


def one_decimal(milliseconds: float) -> str:
    return f"{milliseconds:z.1f}"  # z writes 0.0 instead of -0.0


def describe_certainty(size: SizeResult, promised: set[int]) -> str:
    if size.returned_rows in promised:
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
