"""Checks which texts VeriSQL reads as a query, and where it finds the problem in others."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from verisql.adapters.sql_reader import read_query
from verisql.domain.query import (
    LARGEST_INTEGER,
    LONGEST_TEXT,
    SPECIAL_WORDS,
    ColumnEquals,
    Query,
    Repeats,
    TableName,
)
from verisql.domain.refusal import Reason, Unsupported

ONE_COLUMN = Query(Repeats.KEEP, ("a",), TableName("demo", "t"))
EVERY_PART = Query(Repeats.REMOVE, ("a", "b"), TableName("demo", "t"), ColumnEquals("c", 7))
LONG_NAME = "a" * 64

# The same examples on every run, so a failure can always be repeated.
repeatable = settings(derandomize=True, deadline=None)


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("SELECT a FROM demo.t", ONE_COLUMN),
        ("select a from demo.t", ONE_COLUMN),
        ("SELECT a FROM demo.t;", ONE_COLUMN),
        ("\n\tSELECT a\r\nFROM demo . t ; \n", ONE_COLUMN),
        ("SELECT DISTINCT a, b FROM demo.t WHERE c = 7", EVERY_PART),
        ("sElEcT dIsTiNcT a,b FrOm demo.t wHeRe c=7;", EVERY_PART),
        (
            "SELECT a FROM demo.t WHERE a = 0",
            Query(Repeats.KEEP, ("a",), TableName("demo", "t"), ColumnEquals("a", 0)),
        ),
        (
            "SELECT a FROM demo.t WHERE a = 2147483647",
            Query(Repeats.KEEP, ("a",), TableName("demo", "t"), ColumnEquals("a", 2_147_483_647)),
        ),
        (
            "SELECT distinct_id FROM demo.t",
            Query(Repeats.KEEP, ("distinct_id",), TableName("demo", "t")),
        ),
        ("SELECT _1 FROM a.a", Query(Repeats.KEEP, ("_1",), TableName("a", "a"))),
    ],
)
def test_reads_supported_query(text: str, query: Query) -> None:
    assert read_query(text) == query


@pytest.mark.parametrize(
    ("text", "position"),
    [
        # Incomplete text is refused just after its end.
        ("", 1),
        ("   ", 4),
        ("SELECT", 7),
        ("SELECT a", 9),
        ("SELECT a FROM demo", 19),
        ("SELECT a FROM demo.t WHERE c =", 31),
        # Parts that are missing, repeated or in the wrong place.
        (";", 1),
        ("SELECT FROM demo.t", 8),
        ("SELECT DISTINCT FROM demo.t", 17),
        ("SELECT a, FROM demo.t", 11),
        ("SELECT , a FROM demo.t", 8),
        ("SELECT a FROM t", 16),
        ("SELECT a FROM demo t", 20),
        ("SELECT a FROM db.demo.t", 22),
        ("FROM demo.t SELECT a", 1),
        ("SELECT a FROM demo.t WHERE", 27),
        ("SELECT a FROM demo.t WHERE c 7", 30),
        ("SELECT a FROM demo.t;;", 22),
        ("SELECT a FROM demo.t; SELECT a FROM demo.t", 23),
        # Real SQL that VeriSQL does not support.
        ("SELECT * FROM demo.t", 8),
        ("SELECT a.b FROM demo.t", 9),
        ("SELECT a b FROM demo.t", 10),
        ("SELECT a AS b FROM demo.t", 10),
        ("SELECT f(a) FROM demo.t", 9),
        ("SELECT 1 FROM demo.t", 8),
        (f"SELECT {'1' * 64} FROM demo.t", 8),
        ("SELECT ALL a FROM demo.t", 8),
        ("SELECT a, user FROM demo.t", 11),  # the current login, not a column
        ("SELECT a FROM demo.order", 20),
        ("SELECT DISTINCT ON (a) a FROM demo.t", 17),
        ("SELECT a FROM ONLY demo.t", 15),
        ("SELECT a FROM demo.t x", 22),
        ("SELECT a FROM demo.t, demo.u", 21),
        ("SELECT a FROM demo.t ORDER BY a", 22),
        ("SELECT a FROM demo.t LIMIT 1", 22),
        ("SELECT a FROM demo.t FOR UPDATE", 22),
        ("SELECT a FROM demo.t WHERE c = 7 AND a = 1", 34),
        ("SELECT a FROM demo.t WHERE c > 7", 30),
        ("SELECT a FROM demo.t WHERE c == 7", 31),
        ("SELECT a FROM demo.t WHERE 7 = c", 28),
        ("SELECT a FROM demo.t WHERE c = a", 32),
        ("SELECT a FROM demo.t WHERE c = NULL", 32),
        ("DELETE FROM demo.t", 1),
        # Comments can carry instructions for the planner.
        ("/*+ SeqScan(t) */ SELECT a FROM demo.t", 1),
        ("SELECT a -- note\nFROM demo.t", 10),
        # Numbers PostgreSQL may accept but VeriSQL does not.
        ("SELECT a FROM demo.t WHERE c = 007", 32),
        ("SELECT a FROM demo.t WHERE c = -7", 32),
        ("SELECT a FROM demo.t WHERE c = +7", 32),
        ("SELECT a FROM demo.t WHERE c = 7.0", 33),
        ("SELECT a FROM demo.t WHERE c = 1_000", 33),
        ("SELECT a FROM demo.t WHERE c = 1e3", 33),
        ("SELECT a FROM demo.t WHERE c = 0x1F", 33),
        ("SELECT a FROM demo.t WHERE c = '7'", 32),
        ("SELECT a FROM demo.t WHERE c = $1", 32),
        # Names and characters that could look like something else.
        ('SELECT "a" FROM demo.t', 8),
        ("SELECT a, Units FROM demo.t", 11),
        ("SELECT a FROM Demo.t", 15),
        ("SELECT 1a FROM demo.t", 8),
        ("SELECT a$ FROM demo.t", 9),
        ("SELECT a\u00a0FROM demo.t", 9),
        ("SELECT gr\u00f6\u00dfe FROM demo.t", 10),
        ("SELECT a FROM demo.t WHERE c = \u0667", 32),
        ("\u017felect a FROM demo.t", 1),
        ("\ufeffSELECT a FROM demo.t", 1),
        ("SELECT a\x00 FROM demo.t", 9),
        ("SELECT\x0ba FROM demo.t", 7),
        ("SELECT a FROM demo.t\udc80", 21),
    ],
)
def test_refuses_text_outside_the_supported_form(text: str, position: int) -> None:
    assert read_query(text) == Unsupported(Reason.NOT_IN_SUPPORTED_FORM, position)


@pytest.mark.parametrize(
    ("text", "reason", "position"),
    [
        (f"SELECT {LONG_NAME} FROM demo.t", Reason.NAME_TOO_LONG, 8),
        (f"SELECT a FROM demo.{LONG_NAME}", Reason.NAME_TOO_LONG, 20),
        ("SELECT a, b, a FROM demo.t", Reason.COLUMN_RETURNED_TWICE, 14),
        ("SELECT a, b, b FROM demo.t", Reason.COLUMN_RETURNED_TWICE, 14),
        ("SELECT a FROM demo.t WHERE a = 2147483648", Reason.NUMBER_TOO_LARGE, 32),
        # Python refuses to convert a number this long.
        (f"SELECT a FROM demo.t WHERE a = {'9' * 5000}", Reason.NUMBER_TOO_LARGE, 32),
    ],
)
def test_explains_common_refusals(text: str, reason: Reason, position: int) -> None:
    assert read_query(text) == Unsupported(reason, position)


def test_ignores_no_character_except_spaces_and_line_breaks() -> None:
    ignored = [
        character
        for character in map(chr, range(256))
        if read_query(f"SELECT a {character} FROM demo.t") == ONE_COLUMN
    ]

    assert ignored == ["\t", "\n", "\r", " "]


def test_accepts_longest_text_and_refuses_longer() -> None:
    longest = "SELECT a FROM demo.t".ljust(LONGEST_TEXT)

    assert read_query(longest) == ONE_COLUMN
    assert read_query(longest + " ") == Unsupported(Reason.TEXT_TOO_LONG, LONGEST_TEXT + 1)


def test_refuses_query_that_is_too_long_once_rewritten() -> None:
    # Rewriting adds a space after every comma.
    columns = ",".join(f"c{number:062}" for number in range(1007))
    longest = f"SELECT {columns},{'a' * 62} FROM demo.t"
    longer = f"SELECT {columns},{'a' * 63} FROM demo.t"

    assert isinstance(read_query(longest), Query)
    assert read_query(longer) == Unsupported(Reason.TEXT_TOO_LONG, len(longer) + 1)


names = st.from_regex(r"[a-z_][a-z0-9_]{0,62}", fullmatch=True).filter(
    lambda name: name not in SPECIAL_WORDS
)
queries = st.builds(
    Query,
    repeats=st.sampled_from(Repeats),
    columns=st.lists(names, min_size=1, max_size=5, unique=True).map(tuple),
    table=st.builds(TableName, names, names),
    filter=st.none() | st.builds(ColumnEquals, names, st.integers(0, LARGEST_INTEGER)),
)
spaces = st.text(" \t\r\n", min_size=1, max_size=3)


@repeatable
@given(query=queries, data=st.data())
def test_layout_does_not_change_the_query(query: Query, data: st.DataObject) -> None:
    words = query.to_sql().replace(",", " ,").replace(".", " . ").split() + [""]
    text = "".join(change_case(word, data) + data.draw(spaces) for word in words) + data.draw(
        st.sampled_from(["", ";", " ; "])
    )

    assert read_query(text) == query


def change_case(word: str, data: st.DataObject) -> str:
    if word.lower() not in SPECIAL_WORDS:
        return word
    return "".join(data.draw(st.sampled_from([letter, letter.lower()])) for letter in word)


fragments = st.sampled_from(
    ["SELECT", "distinct", "FROM", "where", "a", "b", "demo", "t", "A", "7", "007", "1a"]
    + [",", ".", "=", ";", "*", "-", "'", '"', "\u00a0", " ", " ", " ", " "]
)


@st.composite
def edited_queries(draw: st.DrawFn) -> str:
    """Replace up to two words of a valid query, so that some results are still valid."""
    words = EVERY_PART.to_sql().replace(",", " ,").replace(".", " . ").split() + [";"]
    start = draw(st.integers(0, len(words)))
    end = draw(st.integers(start, min(start + 2, len(words))))
    return " ".join(words[:start] + draw(st.lists(fragments, max_size=2)) + words[end:])


@repeatable
@given(st.text() | edited_queries())
def test_any_text_gets_an_answer(text: str) -> None:
    result = read_query(text)

    if isinstance(result, Query):
        assert read_query(result.to_sql()) == result
    else:
        assert result.place in range(1, len(text) + 2)
