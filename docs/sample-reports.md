# Sample reports

These two reports were written by hand. They show what VeriSQL should tell people, so the wording can be agreed before the code exists. The rules behind them are in the [contract](contract.md).

Every report answers three questions: is the query supported, what was proven, and is the new query faster?

Both samples use the table `demo.holdings`, whose primary key is `(account_id, asset_id)`.

## 1. A refusal

> ### No safe rewrite found
>
> **Keep your original query.** Removing `DISTINCT` could change its answer.
>
> ```sql
> SELECT DISTINCT account_id, units
> FROM demo.holdings
> ```
>
> **Why:** the query does not return `asset_id`, which is part of the primary key. Two different rows can therefore look the same in the result, and `DISTINCT` is what removes the repeat.
>
> **For example**, if account 7 holds 5 units each of assets 11 and 12:
>
> | Query | Rows returned |
> |---|---|
> | With `DISTINCT` | `(7, 5)` |
> | Without `DISTINCT` | `(7, 5)` and `(7, 5)` |
>
> | Question | Answer |
> |---|---|
> | Is the query supported? | Yes |
> | What was proven? | Nothing. There was no change to check. |
> | Is a new query faster? | Not measured |
>
> **What to do next:** nothing. This does not mean anything is wrong with your query.

## 2. A suggestion that has not been checked

> ### Proposed, not verified
>
> **Do not use this change yet.** It looks safe, but the proof has not been checked.
>
> ```diff
> -SELECT DISTINCT account_id, asset_id, units
> +SELECT account_id, asset_id, units
>  FROM demo.holdings
>  WHERE account_id = 7
> ```
>
> **Why it was suggested:** the query returns the whole primary key, `account_id` and `asset_id`. No two rows in the table share both values, so `DISTINCT` should have no repeats to remove.
>
> | Question | Answer |
> |---|---|
> | Is the query supported? | Yes |
> | What was proven? | Nothing yet. The Lean checker has not accepted this change. |
> | Is the new query faster? | Not measured |
>
> **This relies on:** the primary key staying in place, and nothing depending on the order of the rows. If the table changes, this report no longer applies. VeriSQL cannot see whether row order matters to you, so please check.
>
> **What a proof would cover:** a simplified model of SQL, not PostgreSQL itself.
>
> **What to do next:** keep your original query unless a later report recommends the change. VeriSQL recommends one only after it is proven to give the same answer and measured to be faster.
>
> VeriSQL has not changed your query or your database.
