"""Decides whether two queries give the same answer, as defined in docs/contract.md."""

from collections import Counter
from dataclasses import dataclass
from typing import LiteralString

from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg.sql import SQL


@dataclass(frozen=True)
class ResultColumn:
    name: str
    type_oid: int


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[ResultColumn, ...]
    rows: tuple[TupleRow, ...]


@dataclass(frozen=True)
class ResultComparison:
    original: QueryResult
    candidate: QueryResult
    rows_only_in_original: tuple[TupleRow, ...]
    rows_only_in_candidate: tuple[TupleRow, ...]

    @property
    def has_same_columns(self) -> bool:
        return self.original.columns == self.candidate.columns

    @property
    def has_same_rows(self) -> bool:
        # Counting here as well means PostgreSQL is not the only judge of its own results.
        has_same_counts = Counter(self.original.rows) == Counter(self.candidate.rows)
        has_no_difference = self.rows_only_in_original == self.rows_only_in_candidate == ()
        return has_same_counts and has_no_difference

    @property
    def is_same_answer(self) -> bool:
        return self.has_same_columns and self.has_same_rows


def compare_results(
    connection: Connection[TupleRow], original: LiteralString, candidate: LiteralString
) -> ResultComparison:
    return ResultComparison(
        original=fetch_result(connection, original),
        candidate=fetch_result(connection, candidate),
        rows_only_in_original=subtract_rows(connection, original, candidate),
        rows_only_in_candidate=subtract_rows(connection, candidate, original),
    )


def fetch_result(connection: Connection[TupleRow], query: LiteralString) -> QueryResult:
    cursor = connection.execute(query)
    return QueryResult(
        columns=tuple(
            ResultColumn(column.name, column.type_code) for column in cursor.description or ()
        ),
        rows=tuple(cursor.fetchall()),
    )


def subtract_rows(
    connection: Connection[TupleRow], query: LiteralString, subtracted_query: LiteralString
) -> tuple[TupleRow, ...]:
    # ALL keeps repeated rows. Plain EXCEPT would hide a changed number of duplicates.
    difference = SQL("({}) EXCEPT ALL ({})").format(SQL(query), SQL(subtracted_query))
    return tuple(connection.execute(difference).fetchall())
