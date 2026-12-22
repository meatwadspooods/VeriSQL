"""Decides whether two queries give the same answer, as defined in docs/contract.md."""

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
class ResultComparison:
    original_columns: list[ResultColumn]
    candidate_columns: list[ResultColumn]
    rows_only_in_original: list[TupleRow]
    rows_only_in_candidate: list[TupleRow]

    @property
    def has_same_columns(self) -> bool:
        return self.original_columns == self.candidate_columns

    @property
    def has_same_rows(self) -> bool:
        return not self.rows_only_in_original and not self.rows_only_in_candidate

    @property
    def is_same_answer(self) -> bool:
        return self.has_same_columns and self.has_same_rows


def compare_results(
    connection: Connection[TupleRow], original: LiteralString, candidate: LiteralString
) -> ResultComparison:
    return ResultComparison(
        original_columns=describe_columns(connection, original),
        candidate_columns=describe_columns(connection, candidate),
        rows_only_in_original=subtract_rows(connection, original, candidate),
        rows_only_in_candidate=subtract_rows(connection, candidate, original),
    )


def describe_columns(connection: Connection[TupleRow], query: LiteralString) -> list[ResultColumn]:
    description = connection.execute(query).description or []
    return [ResultColumn(column.name, column.type_code) for column in description]


def subtract_rows(
    connection: Connection[TupleRow], query: LiteralString, subtracted_query: LiteralString
) -> list[TupleRow]:
    # ALL keeps repeated rows. Plain EXCEPT would hide a changed number of duplicates.
    difference = SQL("({}) EXCEPT ALL ({})").format(SQL(query), SQL(subtracted_query))
    return connection.execute(difference).fetchall()
