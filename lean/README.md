# The Lean proof

This folder proves that VeriSQL's first rule is safe: removing `DISTINCT` never changes the answer when the query returns the whole primary key. It also holds the checker, a small program that says whether one suggested change follows that rule.

> **Experimental.** Nobody outside the project has reviewed this proof yet. Do not rely on it alone.

## What is proven

For **every** supported query and **every** set of rows that a table's primary key allows:

> If the rule accepts the query, the query with and without `DISTINCT` returns the same rows, each the same number of times, and the same output columns.

The proof is `Query.CanDropDistinct.sameAnswer` in [`DistinctRemoval.lean`](VeriSQL/DistinctRemoval.lean).

The rule accepts a query only when all of these are true:

- the query has a `DISTINCT` to remove
- the table has a primary key
- the query returns every primary key column, in any order

## The checker

`verisql-check` reads one certificate: the original query and the candidate, each with its table. Certificates come from Python code that nobody has proven correct, so the checker trusts nothing in them. A certificate cannot hold a proof or any other Lean code.

| It prints | Exit status | Meaning |
|---|---|---|
| `accepted` | 0 | the candidate is exactly the original without `DISTINCT`, and the rule allows it |
| `rejected` | 3 | the certificate is written correctly, but the change is not allowed |
| `unreadable` | 4 | the text is not exactly what Lean would write for a certificate |

Anything else, such as exit status 1 after a crash, is not an answer. VeriSQL runs the checker for every suggestion and reports it as proven only after `accepted` with exit status 0.

A second proof covers this check:

> If the check accepts a text, that text describes a query with `DISTINCT` and the same query without it, the rule allows that change, and both give the same answer for **every** set of rows that the primary key allows.

That proof is `sameAnswer_of_check` in [`Certificate.lean`](VeriSQL/Certificate.lean). It does not say that the names and the primary key in a certificate match a real table. VeriSQL has to read those correctly.

[`CertificateExamples.lean`](VeriSQL/CertificateExamples.lean) shows a complete certificate and what the checker says when any part of it changes.

## What the proof relies on

- **The table's primary key holds for the rows the query reads.** No two of them share it. If they did, removing `DISTINCT` could change the answer. The [contract](../docs/contract.md#supported-tables) lists the keys that VeriSQL must refuse for this reason.
- **Every column in the query or the primary key holds whole numbers and never `NULL`.** The model has no other values.
- **The model describes PostgreSQL correctly.** Lean cannot check this. We compared it with the PostgreSQL 19 manual:

| In the model | In the manual |
|---|---|
| `DISTINCT` keeps one copy of each repeated row | "one row is kept from each group of duplicates" ([SELECT](https://www.postgresql.org/docs/19/sql-select.html)) |
| Without `DISTINCT`, repeated rows stay | "all rows are kept; that is the default" ([SELECT](https://www.postgresql.org/docs/19/sql-select.html)) |
| `WHERE` only drops rows | a row that does not satisfy the condition "will be eliminated from the output" ([SELECT](https://www.postgresql.org/docs/19/sql-select.html)) |
| Row order is not part of the answer | without `ORDER BY`, rows come "in whatever order the system finds fastest to produce" ([SELECT](https://www.postgresql.org/docs/19/sql-select.html)) |
| No two rows share a primary key | "only unique (non-duplicate), nonnull values" ([CREATE TABLE](https://www.postgresql.org/docs/19/sql-createtable.html)) |

  Queries Q01 to Q03 in [`HoldingsExamples.lean`](VeriSQL/HoldingsExamples.lean) are also tested on a real PostgreSQL server.

- **`TableQuery.sent` describes a certificate correctly.** It says which part of the text is which part of the query.
- **The compiled checker does what its source says.** The proof is about the source. Lean's compiler, the Lean code that writes JSON and the few lines in [`Main.lean`](Main.lean) are trusted.
- **Lean itself**, and its three standard assumptions: `propext`, `Classical.choice` and `Quot.sound`.

## What is not covered

- reading SQL text or table details from a database
- whether PostgreSQL runs a query correctly
- whether the shorter query is faster

## Files

| File | What it holds |
|---|---|
| [`Table.lean`](VeriSQL/Table.lean) | columns, rows and the primary key |
| [`Query.lean`](VeriSQL/Query.lean) | the supported query, and when two answers are the same |
| [`DistinctRemoval.lean`](VeriSQL/DistinctRemoval.lean) | the rule and its proof |
| [`HoldingsExamples.lean`](VeriSQL/HoldingsExamples.lean) | worked examples, including what the rule refuses |
| [`Certificate.lean`](VeriSQL/Certificate.lean) | the format of a certificate, the check and its proof |
| [`CertificateExamples.lean`](VeriSQL/CertificateExamples.lean) | certificates that are accepted, rejected or unreadable |
| [`Main.lean`](Main.lean) | the checker program: reads a certificate, prints the answer |

## Check it yourself

Install [elan](https://github.com/leanprover/elan), then run this in the `lean` folder:

```sh
lake build
```

The build fails if a proof in `VeriSQL/` is unfinished, if an example is wrong, or if one of the two main proofs starts to rely on anything new. It also builds the checker, `.lake/build/bin/verisql-check`. GitHub also runs `lake check`, which checks the finished proofs a second time and rejects any assumption outside the three above. `lake check` needs Linux.
