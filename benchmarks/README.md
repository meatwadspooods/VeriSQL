# Honesty test

Does VeriSQL promise a saving that a table it has never seen does not have? `honesty_test.py` compares its promises with 26 new tables, in which PostgreSQL chooses by itself how to run each query. The tables (`new_tables.py`) and the scoring (`honesty_score.py`) were committed before the first run.

## First run: failed
2026-12-24, PostgreSQL 19.0 in Docker on an Apple computer. All numbers are in `honesty_results.json`.

| | |
|---|---|
| Promised sizes that were wrong | **1 of 52** (none is allowed) |
| Tables with a real gain that VeriSQL found | 26 of 26 |
| Sizes with an uncertain saving | 17 of 182 |

**The wrong promise:** for a key of six columns, VeriSQL promised more than 1 ms from 20,000 returned rows. The table "long key, differs at the end" saved 0.8 and 0.6 ms there.

**Why:** the experiment assumes that both queries read the table in the same way. In this table PostgreSQL reads an index for the query with `DISTINCT`, because the index keeps the rows sorted. Without `DISTINCT` it reads the whole table instead, which was slower here and used up part of the saving. The experiment refuses to measure such a case, so it never saw one.

No command uses these measurements.
