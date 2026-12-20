# Upgrading to 5.1.3

Host and integrator notes for **5.1.2 → 5.1.3** on `release/5.1.3`. This file is in-repo only (the GitHub Pages
build excludes `docs/migration/`). The published [Integration contract](../integration-contract.md) and ledger
[#2119](https://github.com/bbartling/open-fdd/issues/2119) forward-port these topics into milestone 5.2.0
([#2118](https://github.com/bbartling/open-fdd/issues/2118) Gate 0).

## Install steps

1. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env doctor`
2. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env install nf-app/app.json` (keeps your options).
3. Verify: `doctor`, one `fdd` hook run and the Overview. Reload static assets with `?v=N`.

Timescale sites: no new schema version in 5.1.3; apply only when `doctor` or the schema probe reports drift.

## What changes on the box

| Topic | Issue | Host impact |
| --- | --- | --- |
| Timescale history timestamps | [#2122](https://github.com/bbartling/open-fdd/issues/2122) / [#2129](https://github.com/bbartling/open-fdd/pull/2129) **(shipped on `release/5.1.3`)** | Sensor and equipment history use **raw source timestamps** instead of `time_bucket` averages. Fault hours and sweeps on irregular, jittered, COV, or async samples align with DuckDB. Same-instant duplicates follow a deterministic policy (`history_grain` / `max_per_column`). |
| Strict parity qualification | [#2123](https://github.com/bbartling/open-fdd/issues/2123) **(pending)** | Release tests will reject missing, duplicate, or invented SQL rows; integrators should compare **full row sets** (equipment + sensor identity for sweeps), not only equipment-level fault hours. |
| Missing vs empty inputs | [#2124](https://github.com/bbartling/open-fdd/issues/2124) **(pending)** | Missing utility or history inputs → `NOT_ASSESSED` and NULL fault hours. Explicitly **empty** lists → `PASS` with 0 h where the contract allows. Never treat missing evidence as healthy operation. |
| SQL renderer / tuning | [#2125](https://github.com/bbartling/open-fdd/issues/2125) **(pending)** | Pack rendering stays portable; SV-SPIKE tuning bounds and fragment edge cases tightened. Rebuild packs only from shipped releases (do not hand-edit `sql/fdd/generated/*`). |
| Textbook SQL prose | [#2126](https://github.com/bbartling/open-fdd/issues/2126) | **Numerical equivalence** (fault hours, analytics) is what parity guarantees; expanded SQL **text** may differ from 5.1.x after authoring refactors while hours stay matched. |

### Sensor sweeps (SV-RANGE, SV-SPIKE, SV-RATE)

- **SV-RANGE / SV-SPIKE tuning:** `range_scale_temperature`, `range_scale_humidity`, `range_scale_pressure`, and
  `spike_scale` with per-quantity `spike_scale_*` keys scale the rendered bands in SQL and pandas. Changing them changes
  fault hours; keep site and equipment overrides in `fdd.rule_config` revision order.
- **SV-RATE identity:** Each assessed sensor is one output row (`equipment_id`, `series_id`, `sensor_role`). Downstream
  rollups must not merge distinct sensors; strict parity ([#2123](https://github.com/bbartling/open-fdd/issues/2123))
  treats duplicate identities as failures.

### DuckDB backend hardware

The NF app uses Node `@duckdb/node-api` **2.0.1-r.1** (DuckDB 2.0.1). Native builds ship for linux x64/arm64 (glibc and
musl), Windows x64/arm64, and macOS. If the package does not load, `engine_error` names the failure and the run **does
not** fall back to Timescale on the DuckDB install recipe (`nf-app/hooks/lib/engine-build.js`). Install app dependencies
with `nf_app_sync.py install` or the NF dependencies API, then restart. Small hosts may set optional `duckdbMemoryLimit`
and `duckdbThreads` (see [DuckDB vs Timescale](../editions.md)); there are no caps by default.

PyPI tooling (`open-fdd[duckdb]`, `open-fdd[notebook]`) uses Python `duckdb>=2.0.1`. A PEP 420 `duckdb` directory on
`PYTHONPATH` without the wheel is not treated as installed (`open_fdd.duckdb_extra.duckdb_available`).

### nf-open-fdd pin

Timescale loader behavior ([#2122](https://github.com/bbartling/open-fdd/issues/2122)) must match in
[normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd) via `core-pin.json`; do not maintain a
divergent fork in this repo long-term.

## What does **not** move in 5.1.3

NF plugin footprint shrink and `nf-app/` removal stay on [#2073](https://github.com/bbartling/open-fdd/issues/2073)
(milestone **5.2.0**, stages S1–S8). This release keeps the full `nf-app/` tree in core; see
[plans/nf-core-footprint.md](../../plans/nf-core-footprint.md) and the obsolete-deps inventory in the same PR as
[#2126](https://github.com/bbartling/open-fdd/issues/2126).

## PyPI `open-fdd`

Bump the wheel when the app tags `v5.1.3` (separate `open-fdd-v5.1.3` tag line). Reinstall extras you use
(`oracle`, `notebook`, `duckdb`, `datafusion`, `nf`) after upgrade.
