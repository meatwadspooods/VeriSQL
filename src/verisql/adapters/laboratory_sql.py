"""Writes the SQL scripts for one trial: make its table, check it, and time both queries."""

from collections.abc import Iterable, Iterator

from verisql.domain.experiment import LAB_TABLE, MATCHING_VALUE, Experiment, Method, Trial
from verisql.domain.query import Query

SEPARATOR = "-- next part --"

# PostgreSQL would choose one method by itself. These settings make it use the one to measure, for
# both queries alike. So the difference is only the work that removes repeated rows. A free choice
# shows what else changes when PostgreSQL does not have to remove them.
CHOOSE_METHOD = {
    Method.PRESORTED: ("hashagg", "sort", "incremental_sort", "seqscan", "bitmapscan"),
    Method.HASHING: ("sort", "incremental_sort", "indexscan", "indexonlyscan"),
    Method.SORTING: ("hashagg", "incremental_sort", "indexscan", "indexonlyscan"),
    Method.FREE_CHOICE: (),
}
NORMAL_MEMORY = "4MB"
MORE_MEMORY = {Method.HASHING: "256MB"}
HAS_SORTED_INDEX = (Method.PRESORTED, Method.FREE_CHOICE)


def write_table(experiment: Experiment, trial: Trial) -> str:
    """Make the table again. Row number i decides every value in it."""
    condition = experiment.original.filter
    table = LAB_TABLE.to_sql()
    total = trial.returned_rows * (trial.kind.rows_per_match if condition else 1)
    columns = "".join(f"{name} integer NOT NULL, " for name in experiment.columns)
    values = ", ".join(write_value(experiment, trial, name) for name in experiment.columns)
    # The index comes before the rows, as in most real tables. Later it would be more compact.
    return f"""
DROP SCHEMA IF EXISTS {LAB_TABLE.schema} CASCADE;
CREATE SCHEMA {LAB_TABLE.schema};
CREATE TABLE {table} ({columns}unused text, PRIMARY KEY ({", ".join(experiment.key)}));
{write_sorted_index(experiment, trial)}
INSERT INTO {table} SELECT {values}, repeat('x', {trial.kind.unused_characters})
FROM generate_series(0, {total - 1}) AS i ORDER BY md5(i::text);
VACUUM (ANALYZE) {table};
"""


def write_sorted_index(experiment: Experiment, trial: Trial) -> str:
    if trial.kind.method not in HAS_SORTED_INDEX:
        return ""
    return f"CREATE INDEX ON {LAB_TABLE.to_sql()} ({', '.join(filter_first(experiment))});"


def write_value(experiment: Experiment, trial: Trial, name: str) -> str:
    condition = experiment.original.filter
    filtered = condition.column if condition else None
    if name == filtered:
        return f"CASE WHEN i < {trial.returned_rows} THEN {MATCHING_VALUE} ELSE 1 + i % 1000 END"
    # One key column is different in every row, so the whole key is unique.
    if name == next(column for column in experiment.key if column != filtered):
        return "i"
    return "i / 100" if name in experiment.key else "i % 100"


def filter_first(experiment: Experiment) -> Iterable[str]:
    """Sort by the column in WHERE first. All matching rows are then together, and still sorted."""
    condition = experiment.original.filter
    names = ((condition.column,) if condition else ()) + experiment.original.columns
    return dict.fromkeys(names)


def write_descriptions(experiment: Experiment) -> str:
    """Print the names and types of the columns of both answers."""
    return join_parts(
        f"{experiment.original.to_sql()} \\gdesc", f"{experiment.candidate.to_sql()} \\gdesc"
    )


def write_comparison(experiment: Experiment, settings: str) -> str:
    """Print how many rows only one of the answers has, in one statement that cannot half fail."""
    original, candidate = experiment.original.to_sql(), experiment.candidate.to_sql()
    return f"""{settings}SELECT count(*) FROM (
    (({original}) EXCEPT ALL ({candidate})) UNION ALL (({candidate}) EXCEPT ALL ({original}))
) AS different;
"""


def write_plans(experiment: Experiment, settings: str) -> str:
    """Run both queries and print the steps that PostgreSQL took."""
    explain = "EXPLAIN (ANALYZE, TIMING OFF, FORMAT JSON)"
    return settings + join_parts(
        f"{explain} {experiment.original.to_sql()};", f"{explain} {experiment.candidate.to_sql()};"
    )


def join_parts(*parts: str) -> str:
    return f"\n\\echo '{SEPARATOR}'\n".join(parts) + "\n"


def write_settings(method: Method) -> str:
    choices = "".join(f"SET enable_{step} = off;\n" for step in CHOOSE_METHOD[method])
    memory = MORE_MEMORY.get(method, NORMAL_MEMORY)
    # Parallel workers could help only one of the queries.
    return f"{choices}SET work_mem = '{memory}';\nSET max_parallel_workers_per_gather = 0;\n"


def write_timing(queries: Iterator[Query], settings: str) -> str:
    """Let psql print how long each query took until its last row arrived, and no rows."""
    runs = "".join(f"{query.to_sql()};\n" for query in queries)
    return f"{settings}\\o /dev/null\n\\timing on\n{runs}"
