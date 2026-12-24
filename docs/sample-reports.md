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

Next: you decide. VeriSQL recommends a change only after it is measured to be faster.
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
