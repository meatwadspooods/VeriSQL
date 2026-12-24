"""Asks whether VeriSQL ever promises a saving that a table it has never seen does not have.

Run it from the repository root. It needs Docker and takes about 15 minutes:

    .venv/bin/python benchmarks/honesty_test.py benchmarks/honesty_results.json
"""

import json
import random
import sys
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from honesty_score import TableScore, decide
from new_tables import NEW_TABLES, NewTable, Shape

from verisql.adapters.laboratory_sql import write_comparison, write_plans
from verisql.adapters.postgres_laboratory import Plan, PostgresLaboratory
from verisql.adapters.throwaway_container import ThrowawayContainer, find_local_docker
from verisql.domain.experiment import SIZES, Experiment
from verisql.domain.speed import Estimate, NotMeasured, SpeedPolicy, Verdict, estimate_saving


@dataclass(frozen=True)
class NewTableTrial:
    """Measures one new table with the experiment's queries and clock, but its own settings."""

    table: NewTable
    experiment: Experiment
    laboratory: PostgresLaboratory

    def measure(self, returned_rows: int) -> tuple[Estimate, ...]:
        self.laboratory.container.run_sql(self.table.to_sql(returned_rows))
        self.require_same_answers(returned_rows)
        order = random.Random(self.experiment.seed)
        return tuple(
            estimate_saving(
                self.laboratory.measure_session(self.experiment, self.table.settings, order),
                self.experiment.seed,
            )
            for _ in range(self.experiment.sessions)
        )

    def require_same_answers(self, returned_rows: int) -> None:
        comparison = write_comparison(self.experiment, self.table.settings)
        rows = {plan.rows for plan in self.read_plans()}
        if self.laboratory.ask(comparison) != ["0"] or rows != {returned_rows}:
            raise RuntimeError(f"The answers are not as expected: {self.table.name}")

    def read_plans(self) -> tuple[Plan, ...]:
        plans = self.laboratory.ask(write_plans(self.experiment, self.table.settings))
        return tuple(Plan.read(plan) for plan in plans)


@dataclass(frozen=True)
class MeasuredTable:
    score: TableScore
    steps: tuple[str, ...]
    """What PostgreSQL chose to do for the original query with the most rows."""


def measure_table(table: NewTable, verdict: Verdict | NotMeasured) -> MeasuredTable:
    with ThrowawayContainer(find_local_docker()) as container:
        trial = NewTableTrial(table, table.shape.plan(), PostgresLaboratory(container))
        actual = {size: trial.measure(size) for size in SIZES}
        original, _ = trial.read_plans()
    return MeasuredTable(TableScore(table.name, verdict, actual), original.steps)


def ask_verisql(shape: Shape) -> Verdict | NotMeasured:
    experiment = shape.plan()
    with ThrowawayContainer(find_local_docker()) as container:
        observations = PostgresLaboratory(container).run(experiment)
    if isinstance(observations, NotMeasured):
        return observations
    return SpeedPolicy().judge(experiment, observations)


def measure_all() -> Iterator[MeasuredTable]:
    verdicts: dict[Shape, Verdict | NotMeasured] = {}
    for table in NEW_TABLES:
        if table.shape not in verdicts:
            verdicts[table.shape] = ask_verisql(table.shape)
        measured = measure_table(table, verdicts[table.shape])
        print(describe(measured.score), flush=True)
        yield measured


def describe(score: TableScore) -> str:
    return (
        f"{score.name:<34} promised {format_sizes(score.promised)}, gains"
        f" {format_sizes(score.gains)}, wrong {format_sizes(score.wrong)},"
        f" uncertain {format_sizes(score.uncertain)}"
    )


def format_sizes(sizes: set[int]) -> str:
    return "/".join(f"{size // 1_000}k" for size in sorted(sizes)) or "-"


def to_record(measured: MeasuredTable) -> dict[str, Any]:
    score = measured.score
    return {
        "table": score.name,
        "verdict": score.verdict.name
        if isinstance(score.verdict, NotMeasured)
        else {"kind": type(score.verdict).__name__, **asdict(score.verdict)},
        "actual": {
            size: [asdict(estimate) for estimate in estimates]
            for size, estimates in score.actual.items()
        },
        "steps": measured.steps,
        "wrong": sorted(score.wrong),
        "gains": sorted(score.gains),
        "uncertain": sorted(score.uncertain),
        "found": score.is_found,
    }


def main(target: Path) -> None:
    measured = list(measure_all())
    outcome = decide([one.score for one in measured])
    records = {"outcome": outcome.value, "tables": [to_record(one) for one in measured]}
    target.write_text(json.dumps(records, indent=1) + "\n")
    print(f"\n{len(measured)} new tables: {outcome.value}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
