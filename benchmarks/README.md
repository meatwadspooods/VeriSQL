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

## What changed after it
- Two more kinds of tables in the experiment, in which PostgreSQL chooses by itself. It then makes the switch above in the experiment too.
- The experiment must save 1.25 ms before VeriSQL promises 1 ms.
- The second test has 24 new tables and new query shapes. It counts only if at least 10 tables remove repeats from a sorted index and at least 5 switch. Their plans were looked at while choosing them, but no times.

## Second run: passed
2026-12-24, 24 tables, same computer. The tables, rules and scoring are in commit `a79d665`, all numbers in `honesty_results_2.json`.

| | |
|---|---|
| Promised sizes that were wrong | **0 of 36** |
| Tables with a real gain that VeriSQL found | 19 of 23 (at least three quarters are needed) |
| Tables that remove repeats from a sorted index | 15 (at least 10) |
| Tables that PostgreSQL reads in another way without `DISTINCT` | 10 (at least 5) |
| Sizes with an uncertain saving | 8 of 168 |

**It was close once.** The table "eight keys, half returned" saved 1.14 ms at 50,000 rows and 1.16 ms at 100,000, although the experiment never saved less than 2.1 and 4.3 ms there. The slower way of reading used up most of the saving.

**What a pass does not show.** These tables were chosen by hand, on one computer, with the data in memory. No wrong promise in 24 tables does not mean that there never will be one: only 19 of the tables got a promise at all, and even if they had been chosen at random, up to about 1 in 7 such promises could still be wrong. So a promise is a measurement on made-up tables, not a guarantee for a real one.

**Missed gains:** four tables with three key columns saved over 1 ms, and VeriSQL promised nothing for them.
