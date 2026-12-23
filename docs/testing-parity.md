---
title: Testing and parity
parent: Rules
nav_order: 8
---

# Testing and parity

## FDD rules

| What | Where |
|---|---|
| Runtime engines | DuckDB, PostgreSQL, TimescaleDB and DataFusion, all from Python in this repository. A host may use any client. |
| Parity check | `parity.yml`: pandas == SQL on DuckDB and PostgreSQL. Known differences stay in `open_fdd/data/parity_known_differences.json`. |
| Third SQL engine (test) | `three-engine-parity.yml` (#1835): **92/92** FDD SQL rows on **duckdb** + **datafusion** (`OPENFDD_THREE_ENGINE_STRICT=1`) and **22/22** analytics; pandas oracle **92/92** on the same datasets. `open-fdd[datafusion]` (`datafusion==55.0.0`). `three_engine_stress_check.py` rejects hollow stress JSON. |
| PR tier | `parity.yml`: 2 equipment × 3 days, `basic` and `edge`. Standalone PostgreSQL image `postgres:17.12`. |
| Nightly and pre-release | `parity-stress.yml`: cron `41 7 * * *` on `master` and the newest-updated `release/*` branch on origin, and `workflow_dispatch` with input `ref`. 4×3 seeds 0–4 and 8×7 seed 0, profiles `basic`, `edge`, and `inject`. |
| Analytics at scale | `stress.py --analytics` (`open_fdd/parity/analytics_leg.py`), in `parity-stress.yml` for seed 0 and the PostgreSQL job: every `sql/analytics/*.sql` query on the stress dataset on DuckDB, DataFusion (seed 0 three-way job) and PostgreSQL, SQL == pandas twin within the unit-test tolerance, with a verdict and wall time per query (slowest five in the job summary). A coverage test fails when a query is neither in the leg nor listed with a reason. The PR tier runs a 2×1 DuckDB smoke plus DataFusion in `three-engine-parity.yml`. |
| Rule speed | `sql-bench.yml` (`tests/parity/bench.py`): weekly cron `17 7 * * 1` and `workflow_dispatch` (not on pull requests). Time per rule on Python DuckDB, DuckDB over Parquet and PostgreSQL at 16×28 and 32×28; diffs against the previous successful weekly artifact (time ratio ≥ 1.15 or scaling Δ ≥ 0.15 warns in the summary, does not fail); flags a rule whose time grows faster than its data. Not a gate. |
| Portability | `sql-portability.yml` (`scripts/check_sql_portability.py`, sqlglot `30.33.0`): every rule transpiles from PostgreSQL to DuckDB, SQLite, Spark, Databricks, Snowflake, BigQuery, Trino, ClickHouse and SQL Server. Pack helpers (`try_double`, `mask_sweep_val`) and NOT NULL window keys are listed in the script; anything else fails. A per-target deny-list fails a rule that uses a function the target lacks (`BOOL_OR` on SQLite). For SQLite, the check also executes the transpiled SQL on empty scratch tables and fails on `no such function` / `no such aggregate` (#1896). A join whose `ON` has `OR`, or computes over both sides, fails too (it runs as a nested loop); this join check also covers `sql/analytics`. |
| Tuning keys | `sql-portability.yml` (`scripts/check_tuning_keys.py`): every tuning key in `sql/fdd/tuning_catalog.json` must change the rule's rendered SQL, or be listed as pandas-only (`controls_without_sql_effect`) or pending an issue (`controls_pending`). A key the SQL ignores fails. `tests/parity/test_tuning_keys.py` runs FC2, FC3, FC5 and FC8-FC13 with a non-default value for each key and compares SQL with pandas. |
| Timescale | `core-checks.yml` job `pandas == SQL on TimescaleDB`: image `timescale/timescaledb:2.32.1-pg17`, 8 equipment × 7 days. |
| Notebooks | [One notebook per rule family and one for the analytics](https://github.com/bbartling/open-fdd/tree/master/examples/notebooks): each rule has its equation, authored SQL and pandas algorithm in markdown cells, then a plot of both results on the same data. Regenerated per release with `scripts/gen_parity_notebooks.py --out examples/notebooks --jobs 3`; `parity-notebooks.yml` executes them on push. Each notebook installs `open-fdd[notebook]` and uses only `open_fdd.notebook`. `tests/test_notebooks.py` checks drift, forbidden links, compiles every code cell, and runs one tiny notebook. |
| Tutorial only | `duckdb-tutorial.yml` runs when the tutorial, the parity package or `pack-postgres.json` changes. It is not the rule-pack stress run. |
| Who calls the PR tier | `security.yml` calls `parity.yml` on every pull request, on push to `master`, weekly, and on `workflow_dispatch`. Topic PRs into `release/*` always run the DuckDB oracle job; PostgreSQL runs only when the diff touches `sql/fdd/**`, `open_fdd/parity/**` or `tests/parity/**`. |
| Normal Framework plugin | UI, hook, install-zip, front-door and ZAP checks run in [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd). |
| Stress dispatch proof | `gh workflow run parity-stress.yml --ref <branch> -f ref=release/5.1.1` (the `--ref` must contain the updated workflow file). Confirm job names include `release/5.1.1` and that **three-way**, **standalone PostgreSQL**, and **RDF parity** check out that ref (`actions/checkout` with `ref: ${{ matrix.ref }}` / `inputs.ref`). |

| Library | Pin in the repo | Used for |
|---|---|---|
| Timescale image | `timescale/timescaledb:2.32.1-pg17` | The Timescale CI job |
| `pandas` | `>=3.1.1` (`oracle` extra) | Reference rules |
| `duckdb` (Python) | `>=2.0.0` (`duckdb` extra) | Python test extra. The browser tutorial pins `duckdb==2.0.0`. |
| `datafusion` (Python) | `55.0.0` (`datafusion` extra) | Parity harness and the in-process runtime. |

## RDF

| What | Where |
|---|---|
| OntoEnv closure and Shifty | `ontology-223p.yml` on push to `master` and `release/**`, on every pull request, and on `workflow_dispatch`. The closure is vendored (`223p.ttl` sha256 `08f80bd6…`, the file at `https://open223.info/223p.ttl`, plus QUDT 3.4.0, SHACL, SKOS and VAEM). The job does not download it. OntoEnv 0.6.4 resolves `owl:imports` offline. Shifty 0.7.0 `minimum_severity` `Violation` is the verdict. The same job runs the #2016 shape-map spike tests (`tests/test_shifty_shape_maps.py`) against the experimental `ResultDatabase`. |
| Query parity | `rdf-parity.yml` on pull requests into `master`, on `workflow_dispatch`, and as a job of `parity-stress.yml` (nightly covers the release head). |
| Fixtures | `example_building.ttl`, the same graph plus a point with no `siteRef`, and `sql/fdd/roles-223p.ttl` |
| Engines | rdflib and Oxigraph must return the same rows (`tests/test_rdf_parity.py`). Known engine differences are pinned in `tests/test_sparql_engines.py` |
| SHACL | Shifty's conforms flag and focus node on a small labeled/unlabeled fixture are the reference |
| Answers | `open_fdd.sparql_eval` uses Oxigraph 0.5.13. rdflib parses |

| Library | Pin |
|---|---|
| `rdflib` | `7.6.0` |
| `pyoxigraph` / vendored `oxigraph` | `0.5.13` |
| `ontoenv` | `0.6.4` |
| `pyshifty` | `0.7.0` (`minimum_severity` `Violation`; the library default is `info`; 0.7 adds the experimental SQLite `ResultDatabase`) |
| `pyshacl` | `0.40.2` (opt-in cross-check, `advanced=True`, `inference` `none`; it does not set `conforms`) |
