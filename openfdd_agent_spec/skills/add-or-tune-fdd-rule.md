---
name: add-or-tune-fdd-rule
description: Add or tune an FDD rule in sql/fdd and rebuild the catalog, SQL packs and rule docs.
---
# Add or tune an FDD rule

Read `AGENTS.md` and `openfdd_agent_spec/DATA_CONTRACT.md` first.

## Authored SQL acceptance (mandatory)

Supersedes softer 20–40 line bands. Applies to **all 114** computations: fault templates in
`sql/fdd/postgres/rules/` and analytics in `sql/analytics/` (count every physical line, comments included).

| Requirement | Fault rules | Analytics |
|---|---|---|
| Authored SQL | **10–20 lines, mandatory** | **10–20 lines, mandatory** |
| Core math | Mechanical equations inline | Metric definition inline |
| Shared plumbing | Named fragments | Named fragments where shared |
| Notebook SQL | Short authored template with `{{> fragment}}` beside inline pandas—not expanded engine SQL in the primary cell | Same for analytics |
| Expanded executable SQL | Unrestricted (renderer output) | Unrestricted |
| Three-engine parity | Mandatory | Mandatory (`open_fdd/analytics/sql_*.py`) |
| Artificial compression or truncation | Rejected | Rejected |

**Inline in the authored file:** engineering logic only (fault equation or analytic definition, thresholds, conditions).

**Named fragments** (documented, shared): timestamp alignment, missing sensors, equipment run proof,
holdoffs, weather as-of, `confirm_fault`, `calculate_fault_hours`, `confirmed_fault_output`, and other DB plumbing.
(Unit conversion happens at ingest only; rules stay in SI.)
The pack renderer emits **full standalone SQL** for engines and for appendix cells. Notebook element 3 shows the
**complete short authored file** beside the inline pandas equation; standalone expansions and fragment definitions live in
an expandable appendix. Include mechanical explanation, equation, inputs/units, three-engine results, and plots; target
10–20 lines with engineering justification for exceptions, and verify the rendered notebook display.

**Analytics edits:** change `sql/analytics/<name>.sql`, keep the pandas twin in `open_fdd/analytics/sql_<name>.py` in
sync, and run portability plus three-engine parity for that metric. No separate line-count exemption for aggregate
`SELECT`s. **DataFusion analytics parity** is tracked on **#2098**. **Timescale analytics parity** is likewise not in the
stress runner (`tests/parity/stress.py` omits analytics on Timescale); DuckDB analytics parity runs in CI today.

**CI:** `sql-portability.yml` runs **`--inventory`** on all **114** templates (manifest validated against the PR base;
anti–line-cramming, anti-truncation, dev/PR reference guards). **`--check`** on contract pilots runs on the contract
PR stack; run both flags locally before merge. Grandfathered ids live in `sql/authored_sql_manifest.json`
(`fdd.pending_lines`, `analytics.pending_lines`); counts **must not increase** until refactored.

**Pandas:** same split as SQL—explicit function args, no `DataFrame.attrs`; helpers may wrap confirmation and hours
math but must leave the fault equation visible in the rule body.

## Contract-first refactor sequence

For library-wide template work (not a one-line tuning change):

1. Open **one** PR with the fragment library, pandas plumbing pattern, and **pilot fault + analytics templates** at
   **10–20 authored lines** (ECON-1, FC7, CHW-1; `zone_satisfied_fraction`, `motor_weekly_runtime`,
   `mech_cooling_oat_bins`).
2. Stop until **CODEX APPROVED** on that fragment architecture (from `bbartling`).
3. Only then parallelize the remaining **111** computations, shrink `sql/authored_sql_manifest.json` as each complies,
   and regenerate parity notebooks.

Do not land incremental per-family refactors that bypass the shared contract.

## Rule edit steps

1. Edit the rule SQL in `sql/fdd/postgres/rules/` and its entry in `sql/fdd/registry.yaml` (roles, parameters with
   SI units and defaults, `confirm_seconds`). New legacy role keys: `sql/fdd/role_map.json`; role bindings (NF classes,
   markers) come from the `haystack` section of `roles/openfdd-roles.json`; equipment kinds are in
   `sql/fdd/equipment_kinds.json`. Thresholds are SI and the unit is shown; never convert in SQL. One user-facing timer:
   `confirm_min` or the single window length. Other delays are `internal_constants`. Shipped numbers are SI starters.
   Cite Guideline 36 from `docs/rules/defaults-g36.md`; do not copy a G36 table value in as the default unless the
   registry already says so.
2. Sensor sweeps (`SV-RANGE`, `SV-SPIKE`, `SV-FLATLINE`, `SV-STALE`, `SV-RATE`) return one row per sensor.
   `SV-STALE` is missing data only. A stuck but polled value is `SV-FLATLINE`.
3. Saved site and equipment tuning must keep applying. Renaming or retiring a rule id needs a tested migration of
   saved overrides (`nf-app/static/rule-tuning.js` migrates parameter keys, not rule ids).
4. Rebuild (generated files, never hand-edit):
   `python3 scripts/nf/build_rule_catalog.py` then `python3 scripts/nf/build_sql_pack.py` then
   `python3 scripts/nf/gen_rule_docs.py`. After authored edits run `python3 scripts/nf/sync_pypi_data.py` so
   `open_fdd/data/rule_authored_sql.json` matches notebooks. DuckDB helpers, when the SQL needs them, stay in
   `sql/fdd/duckdb/duckdb_helpers.sql` (`duckdb>=2.0.1`).
5. **Three-engine parity:** `node --test nf-app/tests/engines.test.mjs` (DuckDB runs the Postgres pack);
   `python -m pytest tests/parity -q` (pandas vs Node DuckDB and Timescale when configured); with
   `pip install -e ".[datafusion]"`, DataFusion runs the same pack via `open_fdd.parity.datafusion_adapter`
   (`prepare_rule_sql_for_datafusion` for adapter-only rewrites). Fix mismatches at the root—do not add rows to
   `open_fdd/data/parity_known_differences.json` for new work (grandfathered rows only).
6. **Nine-dialect portability:** `python3 scripts/check_sql_portability.py` (CI `sql-portability.yml`) transpiles
   every rule from Postgres to DuckDB, SQLite, Spark, Databricks, Snowflake, BigQuery, Trino, ClickHouse and SQL
   Server. A rule that needs a fork for one target is rewritten in portable SQL both NF engines run.
7. Full check: `node --test nf-app/tests/*.test.mjs`, then `python3 scripts/nf/build_rule_catalog.py --check`,
   `python3 scripts/nf/build_sql_pack.py --check`, `python3 scripts/nf/gen_rule_docs.py --check`, and
   `python3 scripts/check_authored_sql_lines.py --check --inventory`.

## Parity notebooks (8 elements per rule)

After rule changes that affect algorithm text, regen notebooks with `python3 scripts/gen_parity_notebooks.py`
(`tests/test_notebooks.py` on every PR). Each rule block must include all eight parts listed in `AGENTS.md`
(heading/equation; **authored SQL template** (not expanded pack SQL); DataFusion + fragments in appendix; inline pandas;
`compare()`; verdict; plot or analytics table;
within a notebook that already has title, install, contents and scoreboard).

Do not add name, suffix or key-syntax matching to find points. Binding is NF class, else Haystack markers, onto a
223P role (`DATA_CONTRACT.md`). Do not edit `sql/fdd` while another change to it is in flight.
