# Sample reports

These reports show what VeriSQL tells people. The rules behind them are in the [contract](contract.md).

Every report answers three questions: is the query supported, what was proven, and is the new query faster?

All samples use the table `demo.holdings`, whose primary key is `(account_id, asset_id)`.

## What `verisql analyze` says today

Tests compare these reports with what VeriSQL prints. After reports 1 to 4 the command ends with exit status 0. After reports 5 to 7, or when it cannot finish, it ends with 1.

### 1. No safe rewrite, because the answer leaves out part of the key

If account 7 holds 5 units each of assets 11 and 12, this query returns `(7, 5)` once with `DISTINCT` and twice without it.

```text
No safe rewrite found

Keep your original query. VeriSQL cannot show that its DISTINCT is unnecessary.

    SELECT DISTINCT account_id, units
    FROM demo.holdings

Why: the answer leaves out part of the primary key (asset_id).
Without the whole key, VeriSQL cannot rule out repeated rows, which DISTINCT would remove.

Supported: yes
Proven:    nothing, because there was no change to check
Faster:    not measured

Next: nothing to do. This does not mean that anything is wrong with your query.
```

### 2. No safe rewrite, because there is no `DISTINCT`

```text
No safe rewrite found

Keep your original query. It has no DISTINCT to remove.

    SELECT units
    FROM demo.holdings
    WHERE account_id = 7

Supported: yes
Proven:    nothing, because there was no change to check
Faster:    not measured

Next: nothing to do. This does not mean that anything is wrong with your query.
```

### 3. A query VeriSQL does not support

This one is `SELECT random() FROM demo.holdings`.

```text
Unsupported

VeriSQL cannot analyze this query, so it suggests nothing.

Where: character 14
Why:   This is not part of the supported form of a query.

Supported: no
Proven:    nothing
Faster:    not measured

Next: docs/contract.md lists the queries and tables that VeriSQL supports.
```

### 4. Proven the same, speed not measured

```text
Proven the same, speed not measured

This change gives the same answer, but VeriSQL does not know whether it is faster.

  - SELECT DISTINCT account_id, asset_id, units
  + SELECT account_id, asset_id, units
    FROM demo.holdings
    WHERE account_id = 7

Why: the answer has the whole primary key (account_id, asset_id).
No two rows share those values, so DISTINCT has no repeats to remove.

Supported: yes
Proven:    the Lean checker accepted exactly this change
Faster:    not measured

This relies on:
- the primary key staying in place
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.

Next: you decide. To see from how many rows it saves time, save the evidence with --save
and run `verisql measure` with that file.
```

### 5. The table changed

VeriSQL reads the table's details again after the check. This is the answer if anything about the table is different, or if it is gone.

```text
Stale

Do not remove DISTINCT because of this run. The table changed while VeriSQL checked it.

Supported: yes
Proven:    nothing that still holds
Faster:    not measured

Next: run the analysis again.
```

### 6. The checker gave no clear answer

The Lean checker crashed, took longer than 30 seconds or gave an answer that VeriSQL does not know.

```text
Inconclusive

Keep your original query. The Lean checker did not give a clear answer.

Supported: yes
Proven:    nothing, because the check did not finish
Faster:    not measured

Next: try again. If this happens again, please report it.
```

### 7. The suggestion was wrong

The Lean checker refused the change, or VeriSQL could not read back the SQL it wrote. Both point to a mistake in VeriSQL.

```text
Rejected

Keep your original query. VeriSQL's suggestion did not pass the checks.

Supported: yes
Proven:    nothing, because a check failed
Faster:    not measured

Next: please report this. It is a mistake in VeriSQL, not in your query.
```

### Saving the evidence

With `--save FILE`, one of these lines follows the report. VeriSQL never replaces a file that exists. If nothing was saved, the exit status is 1, so that a script does not go on with an older file. If the file exists already or cannot be written, an error says so instead, also with exit status 1.

```text
Evidence saved. It holds your query and table details, so keep it private.
Check it again with `verisql replay` and the name of the file.
```

```text
No evidence was saved, because nothing was proven.
```

## What `verisql replay` says

It works everything out again from a saved file and asks the Lean checker again. Report 6 is also possible here. After reports 8 and 9 the exit status is 0. After the others, or when VeriSQL cannot finish, it is 1.

### 8. The evidence holds, without looking at the table

```text
The evidence holds

Its parts belong together, and the change below gives the same answer.

  - SELECT DISTINCT account_id, asset_id, units
  + SELECT account_id, asset_id, units
    FROM demo.holdings
    WHERE account_id = 7

Supported: yes
Proven:    the Lean checker accepted exactly this change just now
Table:     not looked at
Faster:    not measured

This relies on:
- the table details in the file, which is not signed, so someone could have changed them.
  Add --check-table to compare them with your own table.
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.
```

### 9. The evidence holds, and the table is the same

```text
The evidence holds

Its parts belong together, and the change below gives the same answer.

  - SELECT DISTINCT account_id, asset_id, units
  + SELECT account_id, asset_id, units
    FROM demo.holdings
    WHERE account_id = 7

Supported: yes
Proven:    the Lean checker accepted exactly this change just now
Table:     has the same details now, on the server that VeriSQL is connected to
Faster:    not measured

This relies on:
- the primary key staying in place
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.
```

### 10. The table or the checker changed

```text
Stale

Do not rely on this evidence any more. The table or the Lean checker is not the same as
in the file.

Next: run `verisql analyze` again.
```

### 11. The evidence does not add up

```text
Rejected

Do not rely on this evidence. Its parts do not belong together, so someone may have edited
the file.

Next: run `verisql analyze` again.
```

## What `verisql measure` says

It checks the saved evidence again, as `verisql replay` does, and gives the same answers if the evidence does not hold. Then it times both queries on made-up tables in a throwaway PostgreSQL server on this computer. That server gets no name and no number from the query. All times below are examples.

After reports 12 to 14, 16 and 17 the exit status is 0. After the others, or when VeriSQL cannot finish, it is 1.

### 12. The change saves time in the test tables

```text
Saves time in the test tables

At every measured size from 50,000 to 100,000 returned rows, leaving out DISTINCT saved
over 1 ms in every test table.

  - SELECT DISTINCT account_id, asset_id, units
  + SELECT account_id, asset_id, units
    FROM demo.holdings
    WHERE account_id = 7

Rows returned   Time saved
        1,000   0.0 to 0.1 ms
       20,000   0.8 to 2.7 ms
       50,000   1.9 to 7.1 ms    over 1 ms in every table
      100,000   3.9 to 16.6 ms   over 1 ms in every table

Is that a lot for you? 1.9 ms is 10% if your query takes 19 ms today,
and 1% if it takes 190 ms.

Supported: yes
Proven:    the Lean checker accepted exactly this change just now
Table:     not looked at
Faster:    measured only in made-up tables on this computer

What this does not tell you:
- whether it is faster for you. The tables were made up and in memory, with one user and
  without parallel workers. Your computer and data are different.
- whether PostgreSQL reads your own table in another way without DISTINCT. That can cost
  more than we measured, above all if a large table returns few rows. EXPLAIN shows the
  way for both queries.

The change relies on:
- the primary key staying in place, as described in the evidence file, which is not signed
- nothing depending on the order of the rows, which VeriSQL cannot see
- the other conditions in docs/contract.md

The proof covers a simplified model of SQL, not PostgreSQL itself. It is
experimental until someone outside the project reviews it.

Next: you decide. Look up how many rows your query returns.
```

### Saving the measurements

With `--save FILE`, one of these lines follows the report. As with evidence, VeriSQL never replaces a file, and the exit status is 1 if nothing was saved. If the file exists already, VeriSQL says so before it starts to measure.

```text
Measurements saved. Keep the file private: it can confirm a guess about your query.
Check it again with `verisql replay`, the evidence file, --speed and this file.
```

```text
No measurements were saved, because there is no complete result.
```

### 13. Only some sizes save time

The rest of the report is like report 12.

```text
Saves time at some sizes only

At some sizes, leaving out DISTINCT saved over 1 ms in every test table. The largest size
was not certain enough.
```

### 14. No measured gain

The rest of the report is like report 12, without the question whether it is a lot. A size where every table saved over 1 ms, but too close to be sure, says so.

```text
No measured gain

Up to 100,000 returned rows, no size surely saved over 1 ms in every test table.

  - SELECT DISTINCT account_id, asset_id, units
  + SELECT account_id, asset_id, units
    FROM demo.holdings
    WHERE account_id = 7

Rows returned   Time saved
        1,000   0.0 to 0.1 ms
      100,000   1.3 to 11.8 ms   not certain enough
```

### 15. Slower in a test table

The rest of the report is like report 14.

```text
Speed unclear

Leaving out DISTINCT was slower in at least one test table.
```

### 16. At most one row

```text
Nothing to measure

By the primary key in the evidence file, the query returns at most one row. There are no
repeated rows to look for, so VeriSQL did not measure its speed or look at your table.
```

### 17. Too many columns

```text
Speed not measured

The query uses more than 32 columns. VeriSQL cannot build one of its test tables for that,
and without it the result could look too good.
```

### 18. The test tables did not work as planned

```text
Speed unclear

PostgreSQL did not run the queries in the test tables as planned, so the times would mean
nothing.

Next: try again. If this happens again, please report it.
```

### 19. The answers differ

```text
The answers differ

Keep your original query. In a test table, the two queries gave different answers, although
the Lean checker accepted the change.

Next: please report this. It is a mistake in VeriSQL, not in your query.
```

## What `verisql replay --speed` says

With `--speed FILE`, replay also works out the result again from saved measurements. If a file cannot be read, that is an error, as usual. If the evidence does not hold, it gives the same answers as without `--speed`. Otherwise it gives one of the reports 12 to 15, with the two differences shown in report 20, or report 21 or 22. The exit status is 1 after reports 15, 21 and 22.

### 20. The result follows from the saved times

These parts differ from report 12.

```text
Faster:    worked out again from saved times, in made-up tables on some computer

What this does not tell you:
- whether the saved times are real. The file is not signed, so nobody can check who
  measured them, or when and where.
```

### 21. Measured with other rules

```text
Stale

This version of VeriSQL cannot use these times. The file says that they were measured by
other rules. That says nothing against the change itself.

Next: run `verisql measure` again. To check only the change, use `verisql replay` without
--speed.
```

### 22. The times do not belong to the evidence

```text
Rejected

Do not rely on these times. They do not belong to this evidence, or someone edited the
file. That says nothing against the change itself.

Next: run `verisql measure` again. To check only the change, use `verisql replay` without
--speed.
```
