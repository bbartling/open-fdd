---
title: Testing and parity
parent: Rules
nav_order: 8
---

# Testing and parity

## FDD rules

| What | Where |
|---|---|
| Runtime engines | Server-side Node DuckDB (`@duckdb/node-api` `2.0.1-r.1`) and Timescale. No other runtime engine and no fallback. |
| Three-way check | `pandas == SQL == SPARQL-client` in `parity.yml`. Known differences stay in `open_fdd/data/parity_known_differences.json`. |
| Third SQL engine (test) | `three-engine-parity.yml` (#1835): **92/92** FDD rule SQL execution with **duckdb-py** and **datafusion** row agreement (`OPENFDD_THREE_ENGINE_STRICT=1`), plus **22/22** analytics SQL == pandas on both engines. Pandas oracle coverage stays the main `parity.yml` contract (86 twins, six SQL-only utility rules, SV-RATE listed in `parity_known_differences.json` / `sql/fdd/KNOWN_DIFFERENCES.md` — full 92/92 pandas is P1 #1832, not this harness). Install `open-fdd[datafusion]` (`datafusion==55.0.0`). `scripts/parity/three_engine_stress_check.py` rejects hollow JSON (missing rule engines, per-rule pandas ids, or per-query analytics verdicts). |
| SPARQL pytest tier | PR: `tests/parity/test_sparql_parity.py` on 2×1 `basic` (`pytest-timeout`). `test_sparql_parity_slow.py` (11 cases) is not collected unless `OPENFDD_SPARQL_PARITY_SLOW=1` (`tests/parity/conftest.py`); `parity.yml` also ignores it in the main pytest job. `parity-stress.yml` enables the env var and asserts 11 collected. |
| PR tier | `parity.yml`: 2 equipment × 3 days, `basic` and `edge`. Standalone PostgreSQL image `postgres:17.12`. |
| Nightly and pre-release | `parity-stress.yml`: cron `41 7 * * *` on `master` and the newest-updated `release/*` branch on origin, and `workflow_dispatch` with input `ref`. 4×3 seeds 0–4 and 8×7 seed 0, `basic` and `edge`. |
| Analytics at scale | `stress.py --analytics` (`open_fdd/parity/analytics_leg.py`), in `parity-stress.yml` for seed 0 and the PostgreSQL job: every `sql/analytics/*.sql` query on the stress dataset on DuckDB, DataFusion (seed 0 three-way job) and PostgreSQL, SQL == pandas twin within the unit-test tolerance, with a verdict and wall time per query (slowest five in the job summary). A coverage test fails when a query is neither in the leg nor listed with a reason. The PR tier runs a 2×1 DuckDB smoke plus DataFusion in `three-engine-parity.yml`. |
| Rule speed | `sql-bench.yml` (`tests/parity/bench.py`): weekly cron `17 7 * * 1` and `workflow_dispatch` (not on pull requests). Time per rule on Python DuckDB, DuckDB over Parquet and PostgreSQL at 16×28 and 32×28; diffs against the previous successful weekly artifact (time ratio ≥ 1.15 or scaling Δ ≥ 0.15 warns in the summary, does not fail); flags a rule whose time grows faster than its data. Not a gate. |
| Portability | `sql-portability.yml` (`scripts/check_sql_portability.py`, sqlglot `30.33.0`): every rule transpiles from PostgreSQL to DuckDB, SQLite, Spark, Databricks, Snowflake, BigQuery, Trino, ClickHouse and SQL Server. Pack helpers (`try_double`, `mask_sweep_val`) and NOT NULL window keys are listed in the script; anything else fails. A per-target deny-list fails a rule that uses a function the target lacks (`BOOL_OR` on SQLite). For SQLite, the check also executes the transpiled SQL on empty scratch tables and fails on `no such function` / `no such aggregate` (#1896). A join whose `ON` has `OR`, or computes over both sides, fails too (it runs as a nested loop); this join check also covers `sql/analytics`. |
| Tuning keys | `sql-portability.yml` (`scripts/check_tuning_keys.py`): every tuning key in `sql/fdd/tuning_catalog.json` must change the rule's rendered SQL, or be listed as pandas-only (`controls_without_sql_effect`) or pending an issue (`controls_pending`). A key the SQL ignores fails. `tests/parity/test_tuning_keys.py` runs FC2, FC3, FC5 and FC8-FC13 with a non-default value for each key and compares SQL with pandas. |
| Timescale | `nf-app-ci.yml` job `TimescaleDB integration`: image `timescale/timescaledb:2.32.1-pg17`, 8 equipment × 7 days. |
| Notebooks | [One notebook per rule family and one for the analytics](https://github.com/bbartling/open-fdd/blob/notebooks/README.md): each rule has its equation, SQL, pandas code and a plot of both results on the same data. Rebuilt by `parity-notebooks.yml` on push to `master`. Each notebook installs `open-fdd[notebook]` and uses only `open_fdd.notebook`, so it runs without a checkout. `tests/test_notebooks.py` builds them on every PR, compiles every cell and runs one tiny notebook; a stale gating text or an invalid escape fails it. |
| Tutorial only | `duckdb-tutorial.yml` runs when the tutorial, the parity package or `pack-postgres.json` changes. It is not the rule-pack stress run. |
| Who calls the PR tier | `security.yml` calls `parity.yml` on every pull request, on push to `master`, weekly, and on `workflow_dispatch`. Topic PRs into `release/*` always run the DuckDB oracle job; PostgreSQL, SPARQL-client and Timescale run only when the diff touches `sql/fdd/**`, `open_fdd/parity/**`, `tests/parity/**`, or `nf-app/timescale/**`. |
| ZAP baseline | `security.yml` job `ZAP baseline (mock NF server)` runs on pull requests into `master`, on push to `master`, and on the weekly schedule. It is **skipped** on topic PRs into `release/*` (#1893 thin tier); ZAP is not dropped from `master` or from scheduled Security runs. |
| Stress dispatch proof | `gh workflow run parity-stress.yml --ref <branch> -f ref=release/5.1.1` (the `--ref` must contain the updated workflow file). Confirm job names include `release/5.1.1` and that **three-way**, **standalone PostgreSQL**, and **RDF parity** check out that ref (`actions/checkout` with `ref: ${{ matrix.ref }}` / `inputs.ref`). |

| Library | Pin in the repo | Used for |
|---|---|---|
| `@duckdb/node-api` | `2.0.1-r.1` | Server-side Node DuckDB. Not a WASM build. |
| `pg` | `8.23.1` | Node client for the Timescale build |
| Timescale image | `timescale/timescaledb:2.32.1-pg17` | The Timescale CI job |
| `pandas` | `>=3.1.1` (`oracle` extra) | Reference rules |
| `duckdb` (Python) | `>=2.0.0` (`duckdb` extra) | Python test extra. The browser tutorial pins `duckdb==2.0.0`. |
| `datafusion` (Python) | `55.0.0` (`datafusion` extra) | Third-engine parity harness only; not a shipped NF runtime. |

## RDF

| What | Where |
|---|---|
| OntoEnv closure and Shifty | `ontology-223p.yml` on push to `master` and `release/**`, on every pull request, and on `workflow_dispatch`. The closure is vendored (`223p.ttl` sha256 `08f80bd6…`, the file at `https://open223.info/223p.ttl`, plus QUDT 3.4.0, SHACL, SKOS and VAEM). The job does not download it. OntoEnv 0.6.4 resolves `owl:imports` offline. Shifty 0.6.0 `minimum_severity` `Violation` is the verdict. |
| Query parity | `rdf-parity.yml` on pull requests into `master`, on `workflow_dispatch`, and as a job of `parity-stress.yml` (nightly covers the release head). |
| Fixtures | `example_building.ttl`, the same graph plus a point with no `siteRef`, and `sql/fdd/roles-223p.ttl`. Queries are the panel set in `nf-app/static/sparql.js` plus role count, unit and `g36:ChilledWaterValve` binding queries. |
| Engines | rdflib evaluates those queries. Node uses `nf-app/static/sparql.js` through the vendored Oxigraph build, the same load and `store.query` path as `nf-app/hooks/sparql.js`. Sorted bindings, IRIs, and literal datatypes must match. A plain literal and `xsd:string` count as one term. |
| SHACL | Shifty's conforms flag and focus node on a small labeled/unlabeled fixture are the reference. The hook and the panel do not run SHACL. The test then checks that `nf-app` `roles-223p.ttl` matches `sql/fdd/roles-223p.ttl` byte for byte, and that its `role-binding.json` matches the generated binding. |
| App answers | The hook and the local Python helper `open_fdd.sparql_eval` use Oxigraph 0.5.13. rdflib in this job is the parity engine for the fixture queries, not the answer the app returns. |

| Library | Pin |
|---|---|
| `rdflib` | `7.6.0` |
| `pyoxigraph` / vendored `oxigraph` | `0.5.13` |
| `ontoenv` | `0.6.4` |
| `pyshifty` | `0.6.0` (`minimum_severity` `Violation`; the library default is `info`) |
| `pyshacl` | `0.40.2` (opt-in cross-check, `advanced=True`, `inference` `none`; it does not set `conforms`) |
