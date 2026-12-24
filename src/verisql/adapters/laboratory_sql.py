"""Writes the SQL scripts for one trial: make its table, check it, and time both queries."""

from collections.abc import Iterable, Iterator

from verisql.domain.experiment import LAB_TABLE, MATCHING_VALUE, Experiment, Method, Trial
from verisql.domain.query import Query

SEPARATOR = "-- next part --"

# PostgreSQL would choose one method by itself. These settings make it use the one to measure, for
# both queries alike. So the difference is only the work that removes repeated rows.
CHOOSE_METHOD = {
    Method.PRESORTED: ("hashagg", "sort", "incremental_sort", "seqscan", "bitmapscan"),
    Method.HASHING: ("sort", "incremental_sort", "indexscan", "indexonlyscan"),
    Method.SORTING: ("hashagg", "incremental_sort", "indexscan", "indexonlyscan"),
}
MEMORY = {Method.PRESORTED: "4MB", Method.HASHING: "256MB", Method.SORTING: "4MB"}  # 4MB is normal


def write_table(experiment: Experiment, trial: Trial) -> str:
    """Make the table again. Row number i decides every value in it."""
    condition = experiment.original.filter
    table = LAB_TABLE.to_sql()
    total = trial.returned_rows * (trial.kind.rows_per_match if condition else 1)
    columns = "".join(f"{name} integer NOT NULL, " for name in experiment.columns)
    values = ", ".join(write_value(experiment, trial, name) for name in experiment.columns)
    script = f"""
DROP SCHEMA IF EXISTS {LAB_TABLE.schema} CASCADE;
CREATE SCHEMA {LAB_TABLE.schema};
CREATE TABLE {table} ({columns}unused text, PRIMARY KEY ({", ".join(experiment.key)}));
INSERT INTO {table} SELECT {values}, repeat('x', {trial.kind.unused_characters})
FROM generate_series(0, {total - 1}) AS i ORDER BY md5(i::text);
"""
    if trial.kind.method is Method.PRESORTED:
        script += f"CREATE INDEX ON {table} ({', '.join(filter_first(experiment))});\n"
    return f"{script}VACUUM (ANALYZE) {table};\n"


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


def write_comparison(experiment: Experiment, method: Method) -> str:
    """Print how many rows only one of the answers has, in one statement that cannot half fail."""
    original, candidate = experiment.original.to_sql(), experiment.candidate.to_sql()
    return f"""{write_settings(method)}SELECT count(*) FROM (
    (({original}) EXCEPT ALL ({candidate})) UNION ALL (({candidate}) EXCEPT ALL ({original}))
) AS different;
"""


def write_plans(experiment: Experiment, method: Method) -> str:
    """Run both queries and print the steps that PostgreSQL took."""
    explain = "EXPLAIN (ANALYZE, TIMING OFF, FORMAT JSON)"
    return write_settings(method) + join_parts(
        f"{explain} {experiment.original.to_sql()};", f"{explain} {experiment.candidate.to_sql()};"
    )


def join_parts(*parts: str) -> str:
    return f"\n\\echo '{SEPARATOR}'\n".join(parts) + "\n"


def write_settings(method: Method) -> str:
    choices = "".join(f"SET enable_{step} = off;\n" for step in CHOOSE_METHOD[method])
    # Parallel workers could help only one of the queries.
    return (
        f"{choices}SET work_mem = '{MEMORY[method]}';\nSET max_parallel_workers_per_gather = 0;\n"
    )


def write_timing(queries: Iterator[Query], method: Method) -> str:
    """Let psql print how long each query took until its last row arrived, and no rows."""
    runs = "".join(f"{query.to_sql()};\n" for query in queries)
    return f"{write_settings(method)}\\o /dev/null\n\\timing on\n{runs}"
