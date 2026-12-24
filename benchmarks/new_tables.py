"""The tables of the honesty test. None of them was used to design the experiment.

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
CHANGE_EVERY_ROW = "UPDATE lab.example SET unused = unused || 'x';\n"
LOAD_MATCHES_AFTER_ANALYZE = """
CREATE TEMPORARY TABLE kept AS SELECT * FROM lab.example WHERE c1 = 0;
DELETE FROM lab.example WHERE c1 = 0;
VACUUM (ANALYZE) lab.example;
INSERT INTO lab.example SELECT * FROM kept;
"""

ACCOUNT = Shape("one account", 3, key=(0, 1), returned=(0, 1, 2), filtered=0)
WHOLE = Shape("whole table", 2, key=(0,), returned=(0, 1))
LONG_KEY = Shape(
    "six key columns", 6, key=(0, 1, 2, 3, 4, 5), returned=(0, 1, 2, 3, 4, 5), filtered=0
)
ONLY_KEY = Shape("only the key", 2, key=(0,), returned=(0,), filtered=1)
REVERSED = Shape("key in reverse", 2, key=(0, 1), returned=(1, 0))
STATUS = Shape("one status", 5, key=(0, 1, 2), returned=(2, 4, 0, 1), filtered=3)

ACCOUNT_VALUES = (MATCH, "i", "i % 100")
LONG_VALUES = (MATCH, "i / 100000", "i / 10000", "i / 1000", "i / 100", "i")
STATUS_VALUES = ("i % 50", "i", "i % 7", MATCH, RANDOM)

NEW_TABLES = (
    NewTable("3 million rows, in order", ACCOUNT, ACCOUNT_VALUES, IN_ORDER, fewest_rows=3_000_000),
    NewTable("3 million rows, shuffled", ACCOUNT, ACCOUNT_VALUES, fewest_rows=3_000_000),
    NewTable("one account owns all", ACCOUNT, ACCOUNT_VALUES, IN_ORDER),
    NewTable("large random numbers", ACCOUNT, (MATCH, RANDOM, RANDOM), one_in=5),
    NewTable(
        "every row changed 3 times",
        ACCOUNT,
        ACCOUNT_VALUES,
        one_in=3,
        storage=NO_AUTOVACUUM,
        afterwards=CLEAN + CHANGE_EVERY_ROW * 3,
    ),
    NewTable(
        "three more indexes",
        ACCOUNT,
        ACCOUNT_VALUES,
        one_in=3,
        afterwards="CREATE INDEX ON lab.example (c1); CREATE INDEX ON lab.example (c3);"
        " CREATE INDEX ON lab.example (c2, c1);\n" + CLEAN,
    ),
    NewTable("very wide rows", ACCOUNT, ACCOUNT_VALUES, one_in=2, text="repeat(md5(i::text), 50)"),
    NewTable(
        "more memory, fast disk",
        ACCOUNT,
        ACCOUNT_VALUES,
        one_in=20,
        settings=MORE_MEMORY + FAST_DISK,
    ),
    NewTable(
        "statistics from before the load",
        ACCOUNT,
        ACCOUNT_VALUES,
        one_in=4,
        storage=NO_AUTOVACUUM,
        afterwards=LOAD_MATCHES_AFTER_ANALYZE,
    ),
    NewTable("whole table in order", WHOLE, ("i", "i % 100"), IN_ORDER),
    NewTable("whole table, more memory", WHOLE, ("i", RANDOM), settings=MORE_MEMORY),
    NewTable(
        "index holds the answer",
        WHOLE,
        ("i", "i % 100"),
        afterwards="CREATE INDEX ON lab.example (c1, c2);\n" + CLEAN,
        settings=FAST_DISK,
    ),
    NewTable(
        "half of the rows deleted",
        WHOLE,
        ("i", "i % 10"),
        one_in=2,
        storage=NO_AUTOVACUUM,
        afterwards=CLEAN + "DELETE FROM lab.example WHERE c1 >= {rows};",
    ),
    NewTable("whole table, very wide", WHOLE, ("i", "1"), text="repeat(md5(i::text), 50)"),
    NewTable("never analyzed", WHOLE, (RANDOM, "i"), storage=NO_AUTOVACUUM, afterwards=""),
    NewTable("long key, differs at the end", LONG_KEY, LONG_VALUES, IN_ORDER, one_in=2),
    NewTable("long key, shuffled", LONG_KEY, LONG_VALUES, fewest_rows=1_000_000),
    NewTable(
        "long key, random numbers",
        LONG_KEY,
        (MATCH, RANDOM, RANDOM, RANDOM, RANDOM, RANDOM),
        one_in=3,
        settings=MORE_MEMORY,
    ),
    NewTable(
        "key and index on the filter",
        ONLY_KEY,
        ("i", MATCH),
        one_in=10,
        afterwards="CREATE INDEX ON lab.example (c2);\n" + CLEAN,
    ),
    NewTable(
        "key read from an index alone",
        ONLY_KEY,
        ("i", MATCH),
        one_in=10,
        afterwards="CREATE INDEX ON lab.example (c2, c1);\n" + CLEAN,
        settings=FAST_DISK,
    ),
    NewTable("key without a useful index", ONLY_KEY, (RANDOM, MATCH), one_in=10),
    NewTable("reversed, in order", REVERSED, ("i / 1000", "i"), IN_ORDER),
    NewTable("reversed, most rows alike", REVERSED, ("(i % 100 = 0)::integer * i", "i")),
    NewTable("status without an index", STATUS, STATUS_VALUES, one_in=8),
    NewTable(
        "status with an index",
        STATUS,
        STATUS_VALUES,
        fewest_rows=1_000_000,
        afterwards="CREATE INDEX ON lab.example (c4);\n" + CLEAN,
    ),
    NewTable(
        "half-empty pages",
        STATUS,
        STATUS_VALUES,
        one_in=3,
        storage="WITH (fillfactor = 50)",
        settings=MORE_MEMORY,
    ),
)
