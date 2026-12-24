# Honesty test

Does VeriSQL promise a saving that a table it has never seen does not have? `honesty_test.py` compares its promises with new tables, in which PostgreSQL chooses by itself how to run each query. The tables (`new_tables.py`) and the scoring (`honesty_score.py`) were committed before the first run.

## First run: failed
2026-12-24, 26 tables, PostgreSQL 19.0 in Docker on an Apple computer. All numbers are in `honesty_results_1.json`. The tables and rules of this run are in commit `2c466ca`.

| | |
|---|---|
| Promised sizes that were wrong | **1 of 52** (none is allowed) |
| Tables with a real gain that VeriSQL found | 26 of 26 |
| Sizes with an uncertain saving | 17 of 182 |

**The wrong promise:** for a key of six columns, VeriSQL promised more than 1 ms from 20,000 returned rows. The table "long key, differs at the end" saved 0.8 and 0.6 ms there.

**Why:** the experiment assumes that both queries read the table in the same way. In this table PostgreSQL reads an index for the query with `DISTINCT`, because the index keeps the rows sorted. Without `DISTINCT` it reads the whole table instead, which was slower here and used up part of the saving. The experiment refuses to measure such a case, so it never saw one.

No command uses these measurements.

## What changed after it
- Two more kinds of tables in the experiment, in which PostgreSQL chooses by itself. It then makes the switch above in the experiment too.
- The experiment must save 1.25 ms before VeriSQL promises 1 ms.
- The second test has 24 new tables and new query shapes. It counts only if at least 10 tables remove repeats from a sorted index and at least 5 switch. Their plans were looked at while choosing them, but no times.
