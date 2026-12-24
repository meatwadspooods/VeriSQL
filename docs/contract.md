# VeriSQL contract

These are the rules VeriSQL must follow. They summarize the [engineering plan](VeriSQL-Plan.md) for version 0.1. The tool is unfinished, so this page describes what the code must do, not what it does today.

## What VeriSQL does

VeriSQL reads one PostgreSQL query and looks for unnecessary work it can remove. It either suggests a simpler query with evidence, or declines and says why. **A justified refusal is a successful result.**

Version 0.1 knows one rule: remove `DISTINCT`, the step that drops duplicate rows, when duplicates are impossible.

## The original query decides what is correct

VeriSQL is an optimizer, not a query checker. It treats the answer to the original query as the right answer and looks for a way to get that same answer with less work.

It does not need to know why someone wrote the query. If they wrote `DISTINCT` and it affects the answer, VeriSQL keeps it. If `DISTINCT` can never affect the answer, removing it is safe whatever they had in mind.

VeriSQL does not:

- fix a query that asks for the wrong thing
- suggest a different way to find the information
- warn that a query may not match what its author meant

A query that gives the wrong answer for its author's needs will still give that answer after optimization.

## Key words

| Word | Meaning |
|---|---|
| Primary key | The columns that together identify each row. No two rows share the same values in all of them. |
| Projection | The columns a query returns. |
| Duplicate | A returned row that is identical to another returned row. |
| Same answer | The same column names, order and types, and the same rows, each appearing the same number of times. |
| Candidate | A suggested query that has not been checked yet. |
| Checked pair | An original query and a candidate that the Lean checker has accepted. |
| Measured gain | More than 1 ms saved in every test table, on this computer. It is not a promise about any real table. |

## Example

The `holdings` table has the primary key `(account_id, asset_id)` and these two rows:

| account_id | asset_id | units |
|---|---|---|
| 7 | 11 | 5 |
| 7 | 12 | 5 |

**Safe to remove `DISTINCT`:** the query returns `account_id`, `asset_id` and `units`. The whole primary key is there, so no two returned rows can match.

**Not safe:** the query returns only `account_id` and `units`. Both rows become `(7, 5)`. With `DISTINCT` the answer has one row. Without it, the answer has two.

## When VeriSQL must decline

| Situation | What it reports |
|---|---|
| The query uses anything outside the supported form below | Unsupported |
| The table does not exist or does not meet the requirements below | Unsupported |
| The query is supported, but it has no `DISTINCT` to remove | No safe rewrite found |
| The query is supported, but part of the primary key is missing from the returned columns | No safe rewrite found |
| The candidate is not exactly the original query with `DISTINCT` removed | Rejected |
| The checker takes too long, crashes or gives an unreadable answer | Inconclusive |
| The table changed during the check, or the table or the checker changed since the evidence was saved | Stale |
| The parts of saved evidence do not belong together | Rejected |
| PostgreSQL gives different answers in a test table | The answers differ: keep the original and report the mistake |
| The candidate is proven the same, but nobody has measured its speed | Proven the same, speed not measured |
| The candidate is proven the same, but no size surely saved time | No measured gain |
| The candidate was slower in a test table, or the test tables did not work as planned | Speed unclear |

Having no duplicates in today's data is never enough. PostgreSQL must guarantee that there can never be any, and the primary key is the only such guarantee VeriSQL uses.

### Supported queries

```sql
SELECT [DISTINCT] column [, column ...]
FROM schema_name.table_name
[WHERE column = whole_number]
```

Table and column names are lowercase, unquoted and at most 63 characters long, because PostgreSQL shortens longer ones. Names that PostgreSQL itself would put in quotes are declined, even where they would work without. Some of them mean something else: `SELECT user` returns the current database user, not a column. VeriSQL knows these words itself, so it declines them even without a database. No column is returned twice, and `*` and renaming are not supported. A returned column can be used again in `WHERE`.

The number is zero or greater, has no extra zeros in front and fits PostgreSQL's `integer` type.

Keywords can be in any case. Words are separated by spaces, tabs or line breaks, and one `;` may end the query. Comments are declined, because they can carry instructions for the planner. The text can be at most 65,536 characters long, also after VeriSQL rewrites it.

**Row order is not part of the answer.** VeriSQL sees only the query, not the program that uses it. If that program relies on the order in which rows arrive, a suggestion does not apply. The person who uses the suggestion must confirm this, and every report that suggests a change says so.

### Supported tables

One ordinary, permanent table, in PostgreSQL's standard storage (`heap`), whose primary key is enforced, valid and checked immediately, by an index that covers every row. The check must never be postponed, so a `DEFERRABLE` key is not supported, even one that starts as `INITIALLY IMMEDIATE`. A key that uses `WITHOUT OVERLAPS` is not supported either.

The key must already be there in the snapshot of the database that the query reads. A transaction that started before the key was added can still see old repeated rows, so a result does not apply to it.

Every column in the query or the primary key is a required (`NOT NULL`) `integer`. A `NOT NULL` rule marked `NOT VALID` is not enough, because older rows may still hold `NULL`. Views, partitions, inheritance, row-level security policies, generated columns and custom operators are not supported.

### Supported setup

VeriSQL works only with PostgreSQL 19.0, because the evidence covers no other version. It connects with the same settings as `psql`, except that it replaces `PGOPTIONS`: its session can only read and has time limits. The session's `search_path` must be `pg_catalog` alone, so that a custom operator cannot replace the built-in `=`. Its `quote_all_identifiers` must be off, because PostgreSQL would otherwise put every name in quotes. Any other setup is an error, not a refusal, because the query is not the problem. The same goes for a lost connection or table details that cannot be read.

The suggestion is for sessions that use PostgreSQL's own `=`, too. That is the normal case. A session differs only if its `search_path` puts another schema before `pg_catalog`, and that schema has its own `=` for `integer`.

VeriSQL reads the table's details at the start of a new transaction. PostgreSQL finds the tables and columns of a query by their newest names, even in an older transaction, so older details could describe the wrong column.

It reads them again after the check, in another new transaction on the same server, and compares every detail that it reads. A table that changed and then changed back in between is not noticed, and neither is a change after the second reading. A table that was replaced by another one with the same details counts as the same, because the proof holds for it too.

**Nobody else may change the test database while VeriSQL works.** A snapshot does not freeze everything. PostgreSQL shows a new child table even to a transaction that started earlier. VeriSQL reads the table's details again afterwards, in another new transaction, and reports `Stale` if they differ, but that is only an extra check. It cannot notice a change that was undone in between.

### Saved evidence

VeriSQL can save the evidence for a proven change in one JSON file: both queries, the table's details, the exact text that Lean accepted and the SHA-256 fingerprint of the checker's source. Only the owner of the file can read it, because it holds the query and table details. VeriSQL never replaces a file, and a file is either complete or not there.

Replaying the evidence trusts none of these parts. VeriSQL reads both queries again, matches them with the saved table details, asks the Lean checker again and compares everything with the file. It accepts only a file that it would have written itself, character for character.

**The file is not signed.** Someone who edits the table's details in a consistent way can make a file that holds together but describes no real table. So the report says whether VeriSQL looked at the real table. With `--check-table` it compares every detail with the table that has this name now, on the server it is connected to now. It cannot tell whether that is the same server as before.

### Measuring speed

`verisql measure` first replays the saved evidence, so it only measures a proven change. Then it says from how many returned rows the change saves time.

**It never touches a real server or a real row.** It starts a PostgreSQL server in a container on this computer, without a network, and removes it afterwards. That server gets a copy of the query with new names and another number, and made-up tables. If it may still be there afterwards, VeriSQL shows the command that removes it. A server that has started also ends by itself within 15 minutes.

VeriSQL compares both answers in each test table before it times them there. If they differ in any table, it reports that and no times at all.

A size **saves time** only if the change saved over 1 ms in every kind of test table and in two separate sessions, with 95% certainty and a margin: VeriSQL asks for 1.25 ms. If the change was clearly slower anywhere, the speed is unclear, and no size counts. Close to these limits, two runs of the same measurement can give different results.

**This is not a promise about a real table.** The test tables are in memory, with one user and no parallel workers. Without `DISTINCT`, PostgreSQL may also read a real table in another way, which can cost more than VeriSQL measured, above all if a large table returns few rows. Every report says so. The [honesty test](../benchmarks/README.md) shows how often such a result was wrong for tables that VeriSQL had not seen.

VeriSQL does not recommend a change. It reports what it proved and what it measured. The person decides, because only they know how long their query takes and how many rows it returns.

A query that returns at most one row is not measured, because there are no repeated rows to look for. A query that uses more than 32 columns is not measured either.

### Saving measurements

`verisql measure --save FILE` keeps the measured times, and `verisql replay --speed FILE` works out the result from them again. The evidence file does not change.

Only the times themselves are taken from the file. VeriSQL checks the proof again first, then plans the experiment again from it, and applies its own rules to the times. It rejects times that belong to other evidence, and a file with a missing, additional or different table. If another version of VeriSQL measured by other rules, the times are stale.

**The file proves nothing about where the times come from.** It is not signed, so someone can invent times that fit together. The report says so.

The file holds no name and no SQL, but it is private like the evidence file: it holds a fingerprint of the evidence, which can confirm a guess about the query.

## Decisions

### 1. Duplicate rows count

Two answers are the same only if each row appears the same number of times in both.

**Why:** ignoring repeats would hide the exact mistake in the example above.

### 2. Suggestions are not trusted until checked

A candidate becomes a checked pair only when the Lean checker accepts that exact change. Matching test results, however many, never replace the proof.

We do trust some parts without proving them: PostgreSQL, Lean, and the VeriSQL code that reads queries and table details and runs the checker. A mistake there could produce a wrong result, so that code stays small and is tested against a real PostgreSQL server.

Trusting PostgreSQL includes its built-in functions and system tables. An administrator who replaces or edits them can mislead VeriSQL, and no check that runs inside PostgreSQL can prevent that.

**Why:** the proof covers a simplified model of SQL. Reports must say so and never claim that a live database has been certified.

### 3. People make every change

VeriSQL never edits a live database, changes source code or merges anything. It runs queries only against disposable test data, and only queries it has rebuilt itself from the supported form.

**Why:** the person who owns the system knows things VeriSQL cannot see.
