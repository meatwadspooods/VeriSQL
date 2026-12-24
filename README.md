# VeriSQL

VeriSQL will find unnecessary work in PostgreSQL queries, suggest a simpler query, and use [Lean 4](https://lean-lang.org) to prove that the answer stays the same. If it cannot be sure, it says no.

> **Status: early development.** VeriSQL can suggest removing an unnecessary `DISTINCT` or say why not, but it cannot verify a suggestion yet, so do not use one. The first rule is [proven in Lean](lean/README.md), for a simplified model of SQL. That proof is experimental until someone outside the project reviews it. This repository also holds the rules VeriSQL must follow, tests that show when the first rewrite is safe, and the checks that guard the code.

## The first rewrite

`DISTINCT` removes repeated rows. When a query reads one table and returns its whole primary key, repeats are impossible, so PostgreSQL looks for them in vain:

```sql
-- The primary key is (account_id, asset_id).
SELECT DISTINCT account_id, asset_id, units FROM demo.holdings;  -- DISTINCT can go
SELECT DISTINCT account_id, units FROM demo.holdings;            -- DISTINCT must stay
```

VeriSQL only suggests changes. It never edits a query or a live database itself.

## Try it

After `make bootstrap` (see below), put one query in a file and run:

```sh
.venv/bin/verisql analyze query.sql
```

VeriSQL connects to the server that `psql` would use, for example with `PGHOST`, `PGDATABASE` and `PGUSER`. It needs PostgreSQL 19.0. It reads only what PostgreSQL knows about the table, never its rows, and it never runs your query. [Sample reports](docs/sample-reports.md) shows what it can answer.

## Run the checks

You need Python 3.15, Make, and Docker with Compose. Docker must be running.

```sh
git clone https://github.com/meatwadspooods/VeriSQL.git
cd VeriSQL
make bootstrap  # creates .venv and installs the tools and the verisql command
make check      # runs the code checks and all tests
```

`make lint` runs only the code checks, and `make test` only the tests. The tests start their own temporary PostgreSQL 19 server and stop it afterwards. The first run also downloads PostgreSQL.

To check the Lean proof, install [elan](https://github.com/leanprover/elan), then:

```sh
cd lean
lake build
```

The build fails if the proof is unfinished or an example is wrong. [About the proof](lean/README.md) explains what it covers and what it does not.

## Read more

- [Contract](docs/contract.md): what VeriSQL must do, and when it must decline
- [About the proof](lean/README.md): what is proven, and what it relies on
- [Sample reports](docs/sample-reports.md): what VeriSQL will tell people
- [Engineering plan](docs/VeriSQL-Plan.md): the full design

## License

[MIT](LICENSE)
