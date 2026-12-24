# VeriSQL

VeriSQL will find unnecessary work in PostgreSQL queries, suggest a simpler query, and use [Lean 4](https://lean-lang.org) to prove that the answer stays the same. If it cannot be sure, it says no.

> **Status: early development.** VeriSQL can suggest removing an unnecessary `DISTINCT` or say why not, and a [checker with a proof in Lean](lean/README.md) confirms each suggestion. The proof covers a simplified model of SQL, and it is experimental until someone outside the project reviews it. VeriSQL can also measure on made-up tables from how many rows a suggestion saves time. This repository also holds the rules VeriSQL must follow, tests that show when the first rewrite is safe, and the checks that guard the code.

## The first rewrite

`DISTINCT` removes repeated rows. When a query reads one table and returns its whole primary key, repeats are impossible, so PostgreSQL looks for them in vain:

```sql
-- The primary key is (account_id, asset_id).
SELECT DISTINCT account_id, asset_id, units FROM demo.holdings;  -- DISTINCT can go
SELECT DISTINCT account_id, units FROM demo.holdings;            -- DISTINCT must stay
```

VeriSQL only suggests changes. It never edits a query or a live database itself.

## Try it

After `make bootstrap` and `make build` (see below), put one query in a file and run:

```sh
.venv/bin/verisql analyze query.sql
```

VeriSQL connects to the server that `psql` would use, for example with `PGHOST`, `PGDATABASE` and `PGUSER`. It needs PostgreSQL 19.0. It reads only what PostgreSQL knows about the table, never its rows, and it never runs your query there. [Sample reports](docs/sample-reports.md) shows what it can answer. The exit status is 0 for an answer, 1 if VeriSQL could not finish or could not prove its suggestion, and 2 for a wrong command.

To keep the evidence for a proven change, and to check it again later:

```sh
.venv/bin/verisql analyze query.sql --save evidence.json
.venv/bin/verisql replay evidence.json                # needs no database
.venv/bin/verisql replay evidence.json --check-table  # also compares the real table
```

The file holds your query and table details, so keep it private. If there is nothing to save, the exit status is 1.

To see from how many returned rows a proven change saves time:

```sh
.venv/bin/verisql measure evidence.json  # needs Docker, takes one to two minutes
```

This times both queries on made-up tables in a throwaway PostgreSQL server on your computer. It never touches your real server. The result says what was saved in those tables, not what you will save. A [test with new tables](benchmarks/README.md) shows how far you can trust it.

Add `--save speed.json` to keep the times. `verisql replay evidence.json --speed speed.json` then works out the result from them again, without Docker. Keep this file private too. If the speed is unclear, or nothing could be saved, the exit status is 1.

## Run the checks

You need Python 3.15, Make, [elan](https://github.com/leanprover/elan) for Lean, and Docker with Compose. Docker must be running.

```sh
git clone https://github.com/meatwadspooods/VeriSQL.git
cd VeriSQL
make bootstrap  # creates .venv and installs the tools and the verisql command
make build      # builds the Lean proof and the checker
make check      # runs the code checks and all tests
```

`make lint` runs only the code checks, and `make test` only the tests, after `make build`. The tests start their own temporary PostgreSQL 19 server and stop it afterwards. The first run also downloads Lean and PostgreSQL.

`make build` fails if the proof is unfinished or an example is wrong. [About the proof](lean/README.md) explains what it covers and what it does not.

## Read more

- [Contract](docs/contract.md): what VeriSQL must do, and when it must decline
- [About the proof](lean/README.md): what is proven, and what it relies on
- [Sample reports](docs/sample-reports.md): what VeriSQL tells people
- [Honesty test](benchmarks/README.md): how often a measured gain was wrong for new tables
- [Engineering plan](docs/VeriSQL-Plan.md): the full design

## License

[MIT](LICENSE)
