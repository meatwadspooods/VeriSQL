"""The tables of the second honesty test. None of them was used to design the experiment.

Each one is unlike the experiment's own tables in at least one way that real tables often are. In
all of them PostgreSQL chooses by itself how to read the table and how to remove repeated rows.
"""

from dataclasses import dataclass, replace

from verisql.domain.binding import BoundColumnEquals, BoundQuery, BoundTable
from verisql.domain.experiment import Experiment, plan_experiment
from verisql.domain.query import Repeats, TableName
from verisql.domain.rewrite import CheckedPair


@dataclass(frozen=True)
class Shape:
    """The shape of a proven query. Columns are positions, starting at 0."""

    name: str
    width: int
    key: tuple[int, ...]
    returned: tuple[int, ...]
    filtered: int | None = None

    def plan(self) -> Experiment:
        if {*self.key, *self.returned, self.filtered} - {None} != set(range(self.width)):
            raise ValueError("A column of the shape is not used.")
        names = tuple(f"n{number}" for number in range(self.width))
        condition = None if self.filtered is None else BoundColumnEquals(self.filtered, 7)
        table = BoundTable(TableName("demo", "example"), names, self.key)
        original = BoundQuery(table, Repeats.REMOVE, self.returned, condition)
        candidate = replace(original, repeats=Repeats.KEEP)
        experiment = plan_experiment(CheckedPair(original, candidate, "not used", "not used"))
        if not isinstance(experiment, Experiment):
            raise ValueError("This shape has nothing to measure.")
        return experiment


CLEAN = "VACUUM (ANALYZE) lab.example;"
IN_ORDER = "i"
SHUFFLED = "md5(i::text)"
MORE_MEMORY = "SET work_mem = '64MB';\n"
FAST_DISK = "SET random_page_cost = 1.1;\n"


@dataclass(frozen=True)
class NewTable:
    name: str
    shape: Shape
    values: tuple[str, ...]
    """One expression per column. i is the row number, and the first {rows} rows are returned."""
    order: str = SHUFFLED
    one_in: int = 1
    """One of this many rows is returned."""
    fewest_rows: int = 0
    text: str = "''"
    """A column that the query does not use."""
    storage: str = ""
    afterwards: str = CLEAN
    settings: str = ""

    def to_sql(self, returned_rows: int) -> str:
        total = max(returned_rows * self.one_in, self.fewest_rows)
        names = [f"c{number}" for number in range(1, self.shape.width + 1)]
        columns = "".join(f"{name} integer NOT NULL, " for name in names)
        key = ", ".join(names[place] for place in self.shape.key)
        values = ", ".join(self.values).format(rows=returned_rows)
        return f"""
DROP SCHEMA IF EXISTS lab CASCADE;
CREATE SCHEMA lab;
CREATE TABLE lab.example ({columns}unused text, PRIMARY KEY ({key})) {self.storage};
INSERT INTO lab.example SELECT {values}, {self.text}
FROM generate_series(0, {total - 1}) AS i ORDER BY {self.order};
{self.afterwards.format(rows=returned_rows)}
"""


NO_AUTOVACUUM = "WITH (autovacuum_enabled = off)"
MATCH = "CASE WHEN i < {rows} THEN 0 ELSE 1 + i % 1000 END"
# Large positive and negative numbers in no order. No two rows get the same one.
RANDOM = "(i::bigint * 2654435761 % 4294967296 - 2147483648)::integer"
SIXTY_LETTERS = "repeat('y', 60)"
TWO_HUNDRED_LETTERS = "repeat(md5(i::text), 6)"


def with_index(columns: str) -> str:
    return f"CREATE INDEX ON lab.example ({columns});\n{CLEAN}"


THREE = Shape("three key columns", 3, key=(0, 1, 2), returned=(0, 1, 2), filtered=0)
WHOLE_THREE = Shape("whole table, three key columns", 3, key=(0, 1, 2), returned=(2, 0, 1))
EIGHT = Shape("eight key columns", 8, key=tuple(range(8)), returned=tuple(range(8)), filtered=0)
EVENT = Shape("one kind of event", 3, key=(0,), returned=(0, 1), filtered=2)
TEN = Shape("ten columns", 10, key=(0,), returned=tuple(range(10)))
ONE = Shape("one column", 1, key=(0,), returned=(0,))

THREE_VALUES = (MATCH, "i / 50", "i")
WHOLE_THREE_VALUES = ("i / 10000", "i / 100", "i")
EIGHT_VALUES = (MATCH, "1", "2", "i / 5000", "i / 500", "i / 50", "i / 5", "i")
EVENT_VALUES = ("i", "i % 500", MATCH)
TEN_VALUES = ("i", "i % 2", "i % 3", "i % 5", "1", "i / 7", RANDOM, "0", "i % 1000", "-i")

NEW_TABLES = (
    NewTable("three keys, all returned", THREE, THREE_VALUES, IN_ORDER, settings=FAST_DISK),
    NewTable("three keys, half returned", THREE, THREE_VALUES, one_in=2),
    NewTable("three keys, some text", THREE, THREE_VALUES, text=SIXTY_LETTERS),
    NewTable("three keys, a third returned", THREE, THREE_VALUES, IN_ORDER, one_in=3),
    NewTable(
        "2 million rows, no column unique",
        THREE,
        (MATCH, "i % 1700", "i / 1700"),
        fewest_rows=2_000_000,
    ),
    NewTable("three keys, whole, in order", WHOLE_THREE, WHOLE_THREE_VALUES, IN_ORDER),
    NewTable("three keys, whole, fast disk", WHOLE_THREE, WHOLE_THREE_VALUES, settings=FAST_DISK),
    NewTable("three keys, whole, wide", WHOLE_THREE, WHOLE_THREE_VALUES, text=TWO_HUNDRED_LETTERS),
    NewTable("eight keys, all returned", EIGHT, EIGHT_VALUES, IN_ORDER),
    NewTable("eight keys, half returned", EIGHT, EIGHT_VALUES, one_in=2),
    NewTable("eight keys, fast disk", EIGHT, EIGHT_VALUES, settings=FAST_DISK),
    NewTable(
        "eight keys, random numbers",
        EIGHT,
        (MATCH, RANDOM, "i % 2", "i % 3", RANDOM, "7", "i", "-i"),
        one_in=2,
        text=SIXTY_LETTERS,
    ),
    NewTable("events, 3 million, no index", EVENT, EVENT_VALUES, fewest_rows=3_000_000),
    NewTable(
        "events, index on the kind",
        EVENT,
        EVENT_VALUES,
        IN_ORDER,
        fewest_rows=1_000_000,
        afterwards=with_index("c3"),
    ),
    NewTable(
        "events, index holds the answer",
        EVENT,
        EVENT_VALUES,
        one_in=2,
        afterwards=with_index("c3, c1, c2"),
    ),
    NewTable(
        "events, same index, all returned",
        EVENT,
        EVENT_VALUES,
        afterwards=with_index("c3, c1, c2"),
        settings=FAST_DISK,
    ),
    NewTable(
        "events, index in another order",
        EVENT,
        EVENT_VALUES,
        one_in=25,
        afterwards=with_index("c3, c2, c1"),
    ),
    NewTable("ten columns, hashed", TEN, TEN_VALUES),
    NewTable(
        "ten columns in one index",
        TEN,
        TEN_VALUES,
        text=TWO_HUNDRED_LETTERS,
        afterwards=with_index("c1, c2, c3, c4, c5, c6, c7, c8, c9, c10"),
        settings=FAST_DISK,
    ),
    NewTable("ten columns, more memory", TEN, TEN_VALUES, IN_ORDER, settings=MORE_MEMORY),
    NewTable("one column, in order", ONE, ("i",), IN_ORDER),
    NewTable("one column, fast disk", ONE, ("i",), settings=FAST_DISK),
    NewTable("one column, wide rows", ONE, (RANDOM,), text=TWO_HUNDRED_LETTERS),
    NewTable("one column, never cleaned", ONE, ("i",), storage=NO_AUTOVACUUM, afterwards=""),
)
