"""Reads SQL text as a query, or refuses it at the first part that does not belong.

Everything is refused unless it is in the supported form of docs/contract.md. PostgreSQL's own
special words, such as `user`, can still pass as names here. Matching the query with its table
refuses those.
"""

import re
from dataclasses import dataclass

from verisql.domain.query import (
    LARGEST_INTEGER,
    LONGEST_NAME,
    ColumnEquals,
    Query,
    Repeats,
    TableName,
    is_plain_name,
)
from verisql.domain.refusal import Reason, Unsupported

LONGEST_TEXT = 64 * 1024  # characters

# A word, a number or any other single character. Only these four characters separate tokens:
# PostgreSQL reads others, such as a non-breaking space, as part of a name.
TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[^ \t\r\n]")
NUMBER = re.compile(r"0|[1-9][0-9]*")
END = ""


def read_query(text: str) -> Query | Unsupported:
    if len(text) > LONGEST_TEXT:
        return Unsupported(Reason.TEXT_TOO_LONG, LONGEST_TEXT + 1)
    try:
        query = _SqlReader(text).read_query()
    except _RefusedTokenError as refused:
        return Unsupported(refused.reason, refused.token.position)
    if len(query.to_sql()) > LONGEST_TEXT:  # VeriSQL must be able to read what it writes
        return Unsupported(Reason.TEXT_TOO_LONG, len(text) + 1)
    return query


@dataclass(frozen=True)
class _Token:
    text: str
    position: int


class _RefusedTokenError(Exception):
    """Ends the reading. It never leaves this module."""

    def __init__(self, token: _Token, reason: Reason = Reason.NOT_IN_SUPPORTED_FORM) -> None:
        super().__init__(reason)
        self.token = token
        self.reason = reason


class _SqlReader:
    """Reads one text from start to end. Each method takes the tokens of the part it names."""

    def __init__(self, text: str) -> None:
        tokens = [_Token(match.group(), match.start() + 1) for match in TOKEN.finditer(text)]
        self._tokens = iter([*tokens, _Token(END, len(text) + 1)])
        self._next = next(self._tokens)

    def read_query(self) -> Query:
        self._require("select")
        repeats = Repeats.REMOVE if self._take_if("distinct") else Repeats.KEEP
        columns = self._read_columns()
        self._require("from")
        table = self._read_table()
        condition = self._read_condition() if self._take_if("where") else None
        self._take_if(";")
        self._require_end()
        return Query(repeats, columns, table, condition)

    def _read_columns(self) -> tuple[str, ...]:
        columns = {self._read_name(): None}  # a dictionary keeps the order and finds repeats fast
        while self._take_if(","):
            if self._next.text in columns:
                raise _RefusedTokenError(self._next, Reason.COLUMN_RETURNED_TWICE)
            columns[self._read_name()] = None
        return tuple(columns)

    def _read_table(self) -> TableName:
        schema = self._read_name()
        self._require(".")
        return TableName(schema, self._read_name())

    def _read_condition(self) -> ColumnEquals:
        column = self._read_name()
        self._require("=")
        return ColumnEquals(column, self._read_number())

    def _read_name(self) -> str:
        name = self._next.text
        if name.isidentifier() and len(name) > LONGEST_NAME:
            raise _RefusedTokenError(self._next, Reason.NAME_TOO_LONG)
        if not is_plain_name(name):
            raise _RefusedTokenError(self._next)
        self._advance()
        return name

    def _read_number(self) -> int:
        digits = self._next.text
        if not NUMBER.fullmatch(digits):
            raise _RefusedTokenError(self._next)
        # Python refuses to convert thousands of digits, so the length is checked first.
        if len(digits) > len(str(LARGEST_INTEGER)) or int(digits) > LARGEST_INTEGER:
            raise _RefusedTokenError(self._next, Reason.NUMBER_TOO_LARGE)
        self._advance()
        return int(digits)

    def _require(self, expected: str) -> None:
        if not self._take_if(expected):
            raise _RefusedTokenError(self._next)

    def _require_end(self) -> None:
        if self._next.text != END:
            raise _RefusedTokenError(self._next)

    def _take_if(self, expected: str) -> bool:
        """Take the next token if it is this keyword, in any case, or this character."""
        if self._next.text.lower() != expected:
            return False
        self._advance()
        return True

    def _advance(self) -> None:
        self._next = next(self._tokens)
