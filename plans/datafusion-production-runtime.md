# Production DataFusion runtime (#1835)

Contract version `1.0.0-draft.1` on `release/5.2.0`. Parity adapters stay in `open_fdd.parity`; this document defines the **supported runtime surface** for PyPI agents and offline replay.

## Non-negotiables

- **Unchanged pack SQL:** `sql/fdd/generated/pack-postgres.json` bytes are the source of truth. Adapter-only rewrites live in `open_fdd.parity.datafusion_sql` and `open_fdd.parity.datafusion_dialect`; `fdd.*` UDFs mirror `postgres_helpers.sql`.
- **SI scratch tables:** Same relations as `sql/fdd/input_contract.json` / pack `contract` (`history`, `weather`, …). Gate 0 `fdd.rdf_*` tables register as Arrow/Parquet in a follow-on slice (#2118 contract).
- **Three-engine parity:** pandas == DuckDB == DataFusion on all **114** computations remains CI-owned; the runtime must not introduce engine-specific rule forks.
- **Pin:** `datafusion==55.0.0` (see `pyproject.toml`).

## Python API

- `open_fdd.runtime.datafusion.DataFusionFddRuntime`
  - `load_dataset(dataset)` — parity `Dataset` / agent frames.
  - `load_parquet_tables({name: path})` — pilot Parquet ingest (deduped `history` / `sensor_history` views).
  - `run_fdd(rule_ids=None)` — execute pack rules; rows match the parity adapter contract.
  - `prove_pack_executes()` — 92/92 empty-schema execution gate.

## CLI

`open-fdd-datafusion` (requires `open-fdd[datafusion]`):

| Command | Purpose |
|---|---|
| `prove` | 92/92 pack statements plan+execute on empty schema |
| `bench --workloads W1,W2,…` | Wall time vs `duckdb-py` on synthetic workloads |
| `run --size 2x3@basic --rules …` | Pilot run; optional `--compare-pandas` |

## Benchmark workloads (W1–W7)

Defined in `open_fdd.runtime.datafusion.workloads`. Default CI smoke: **W1–W3**. W4–W7 are the large nightly / weekly shapes from the #1835 pre-Gate-0 spec; run locally or in scheduled workflows, not on every PR.

## Pilot rules

`FC1`, `ECON-1`, `SCHED-1`, `SV-RANGE`, `PID-HUNT-1`, `VAV-4` — helpers, EXISTS decorrelation, dialect shims, economizer, and sensor sweep coverage before full 114/114 rollout wiring.

## Track B qualification (synthetic, no NF)

- **Data:** parity `generate()` only; generic equipment ids (`AHU-*`, `VAV-*`, …); no site, customer, or infra names.
- **Canonical SQL:** production runtime delegates to the same pack preparation as `DataFusionAdapter` (unchanged Postgres SQL + adapter shims).
- **FP stability:** `open_fdd.runtime.datafusion.determinism.repeated_run_report` runs N executions on one dataset and records per-rule `max_abs_delta`. Equipment ids, assessment status, timestamps, and row membership must match exactly; only documented metric float columns may differ within `METRIC_FP_REPEAT_ABS_TOL` (default `1e-9`). CLI: `open-fdd-datafusion repeat`.
- **Sensor identity:** per-sensor sweep rules (pilot `SV-RANGE`) return one row per `(equipment_id, series_id, sensor_role)` on synthetic data.
