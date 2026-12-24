"""Asks whether VeriSQL ever promises a saving that a table it has never seen does not have.

Run it from the repository root. It needs Docker and takes about 20 minutes:

    .venv/bin/python benchmarks/honesty_test.py results.json
"""

import json
import random
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from honesty_score import StepsPair, TableScore, decide
from new_tables import NEW_TABLES, NewTable, Shape

from verisql.adapters.postgres_laboratory import PostgresLaboratory
from verisql.adapters.private_file import require_free_place
from verisql.adapters.throwaway_container import ThrowawayContainer, find_local_docker
from verisql.cli.signals import predictable_signals
from verisql.cli.terminal import tell
from verisql.domain.experiment import SIZES, Experiment
from verisql.domain.speed import Estimate, NotMeasured, SpeedPolicy, Verdict, estimate_saving


@dataclass(frozen=True)
class NewTableTrial:
    """Measures one new table with the experiment's queries and clock, but its own settings."""

    table: NewTable
    experiment: Experiment
    laboratory: PostgresLaboratory

    def measure(self, returned_rows: int) -> tuple[tuple[Estimate, ...], StepsPair]:
        self.laboratory.container.run_sql(self.table.to_sql(returned_rows))
        steps = self.check_answers(returned_rows)
        order = random.Random(self.experiment.seed)
        estimates = tuple(
            estimate_saving(
                self.laboratory.measure_session(self.experiment, self.table.settings, order),
                self.experiment.seed,
            )
            for _ in range(self.experiment.sessions)
        )
        return estimates, steps

    def check_answers(self, returned_rows: int) -> StepsPair:
        steps = StepsPair(*self.laboratory.read_plans(self.experiment, self.table.settings))
        rows = {steps.original.rows, steps.candidate.rows}
        is_same = self.laboratory.has_same_rows(self.experiment, self.table.settings)
        if not is_same or rows != {returned_rows}:
            raise RuntimeError(f"The answers are not as expected: {self.table.name}")
        return steps


@contextmanager
def open_laboratory() -> Iterator[PostgresLaboratory]:
    container = ThrowawayContainer(find_local_docker())
    try:
        with container:
            yield PostgresLaboratory(container)
    finally:
        if container.stayed_behind:
            tell(f"Remove the container with `{container.removal_command}`.\n")


def measure_table(table: NewTable, verdict: Verdict | NotMeasured) -> TableScore:
    with open_laboratory() as laboratory:
        trial = NewTableTrial(table, table.shape.plan(), laboratory)
        found = {size: trial.measure(size) for size in SIZES}
    return TableScore(
        table.name,
        verdict,
        actual=frozendict({size: estimates for size, (estimates, _) in found.items()}),
        steps=frozendict({size: steps for size, (_, steps) in found.items()}),
    )


def ask_verisql(shape: Shape) -> Verdict | NotMeasured:
    experiment = shape.plan()
    with open_laboratory() as laboratory:
        observations = laboratory.run(experiment)
    if observations is NotMeasured.ANSWERS_DIFFER:
        raise RuntimeError(f"The answers differ: {shape.name}")  # nothing else matters then
    if isinstance(observations, NotMeasured):
        return observations
    return SpeedPolicy().judge(experiment, observations)


def measure_all() -> Iterator[TableScore]:
    verdicts: dict[Shape, Verdict | NotMeasured] = {}
    for table in NEW_TABLES:
        if table.shape not in verdicts:
            verdicts[table.shape] = ask_verisql(table.shape)
        score = measure_table(table, verdicts[table.shape])
        print(describe(score), flush=True)
        yield score


def describe(score: TableScore) -> str:
    return (
        f"{score.name:<34} promised {format_sizes(score.promised)}, gains"
        f" {format_sizes(score.gains)}, wrong {format_sizes(score.wrong)},"
        f" uncertain {format_sizes(score.uncertain)}, switched {format_sizes(score.switched)}"
    )


def format_sizes(sizes: set[int]) -> str:
    return "/".join(f"{size // 1_000}k" for size in sorted(sizes)) or "-"


def to_record(score: TableScore) -> dict[str, Any]:
    return {
        "table": score.name,
        "verdict": score.verdict.name
        if isinstance(score.verdict, NotMeasured)
        else {"kind": type(score.verdict).__name__, **asdict(score.verdict)},
        "actual": {
            size: [asdict(estimate) for estimate in estimates]
            for size, estimates in score.actual.items()
        },
        "steps": {size: asdict(steps) for size, steps in score.steps.items()},
        "wrong": sorted(score.wrong),
        "gains": sorted(score.gains),
        "uncertain": sorted(score.uncertain),
        "switched": sorted(score.switched),
        "found": score.is_found,
    }


def main(target: Path) -> None:
    require_free_place(target)
    scores = list(measure_all())
    outcome = decide(scores)
    records = {"outcome": outcome.value, "tables": [to_record(score) for score in scores]}
    target.write_text(json.dumps(records, indent=1) + "\n")
    print(f"\n{len(scores)} new tables: {outcome.value}")


if __name__ == "__main__":
    with predictable_signals():
        main(Path(sys.argv[1]))
