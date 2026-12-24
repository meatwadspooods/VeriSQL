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

Next: run the analysis again. If this happens again, please report it.
```

### 7. The checker refused the change

VeriSQL suggests only changes that the checker should accept, so this points to a mistake in VeriSQL.

```text
Rejected

Keep your original query. The Lean checker refused the change that VeriSQL suggested.

Supported: yes
Proven:    nothing, because the change was refused
Faster:    not measured

Next: please report this. It is a mistake in VeriSQL, not in your query.
```

## What it will say later

This is written by hand, so the wording can be agreed before the code exists.

### 8. Saved evidence that still holds

```text
Still proven the same

VeriSQL worked everything out again from the saved evidence, and the Lean checker
accepted the same change.

Table: not looked at. Add --check-table to compare it with the table as it is now.
```
