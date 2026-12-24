# Sample reports

These reports show what VeriSQL tells people. The rules behind them are in the [contract](contract.md).

Every report answers three questions: is the query supported, what was proven, and is the new query faster?

All samples use the table `demo.holdings`, whose primary key is `(account_id, asset_id)`.

## What `verisql analyze` says today

A test compares these four reports with what the command prints.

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

### 4. A suggestion that has not been checked

```text
Proposed, not verified

Do not use this change yet. It looks safe, but nothing has proven it.

  - SELECT DISTINCT account_id, asset_id, units
  + SELECT account_id, asset_id, units
    FROM demo.holdings
    WHERE account_id = 7

Why: the answer has the whole primary key (account_id, asset_id).
No two rows share those values, so DISTINCT should have no repeats to remove.

Supported: yes
Proven:    nothing yet, because this version cannot run the Lean checker
Faster:    not measured

This relies on:
- the primary key staying in place
- nothing depending on the order of the rows, which VeriSQL cannot see

Next: keep your original query. VeriSQL has not changed it or your database.
```

## What it will say later

These are written by hand, so the wording can be agreed before the code exists.

### 5. Proven the same, speed not measured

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

### 6. The table changed

```text
Stale

Do not use this change. The table is not the same as when the change was checked.

Next: run the analysis again.
```

### 7. Saved evidence that still holds

```text
Still proven the same

VeriSQL worked everything out again from the saved evidence, and the Lean checker
accepted the same change.

Table: not looked at. Add --check-table to compare it with the table as it is now.
```
