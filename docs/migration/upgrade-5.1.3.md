# Upgrading to 5.1.3

> Historical record of 5.1.3, the last release that carried the Normal Framework app. The `nf-app/` paths below exist only at tag
> `v5.1.3`; the app now lives in [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd).

Host and integrator notes for **5.1.2 → 5.1.3** on `release/5.1.3`. This file is in-repo only (the GitHub Pages
build excludes `docs/migration/`). The published [Integration contract](../integration-contract.md) and ledger
[#2119](https://github.com/bbartling/open-fdd/issues/2119) forward-port these topics into milestone 5.2.0
([#2118](https://github.com/bbartling/open-fdd/issues/2118) Gate 0).

## Integrator expectations (5.1.3)

| Topic | On `release/5.1.3` today |
| --- | --- |
| **App vs PyPI versions** | NF app (`VERSION`, `nf-app/package.json`, tag `vX.Y.Z`) and wheel (`pyproject.toml`, tag `open-fdd-vX.Y.Z`) are independent. |
| **Host migration** | Same `doctor` → `install` → verify flow as 5.1.2; see install steps and table below. |
| **Historian timestamps** | Timescale and DuckDB scratch history use **raw source sample times** ([#2129](https://github.com/bbartling/open-fdd/pull/2129)); duplicate instants use `history_grain` / `max_per_column`. |
| **Sensor sweep identity** | One row per assessed sensor (`equipment_id`, `series_id`, `sensor_role`); release qualification ([#2131](https://github.com/bbartling/open-fdd/pull/2131)) rejects missing, extra, or duplicate identities — compare full row sets. |
| **Utility / missing evidence** | Omitted utility/history **after** optional `dataset` fill → `NOT_ASSESSED`; explicit `[]` → `NOT_ASSESSED_EMPTY`; nonempty frames with all-null utility energy → `NOT_ASSESSED_ALL_NULL`; no bill/BAS overlap → `NOT_ASSESSED_NO_OVERLAP` ([#2132](https://github.com/bbartling/open-fdd/pull/2132)). Pandas twins **omit** `fault_hours` for these; SQL uses `NULL`. Measured agreement → `PASS` with `0.0` h. |
| **DuckDB backend** | Node `@duckdb/node-api` 2.0.1-r.1 on supported platforms; load failure stops the run (no silent engine swap). PyPI `notebook` extra installs `duckdb>=2.0.1`. |
| **SQL pack rendering** | Portable PostgreSQL pack ([#2130](https://github.com/bbartling/open-fdd/pull/2130)): include scanner respects comments/literals; nested fragments; SV-SPIKE tuning bounds. **114/114** authored 10–20 line templates unchanged. |
| **Metric FP (DataFusion)** | Zone °C aggregates only ([#2145](https://github.com/bbartling/open-fdd/pull/2145)): documented abs/rel bands for `AVG-ZONE-TEMP`; not used for fault hours, identities, or timestamps. |
| **Rule output contract** | `output_columns` in `sql/fdd/tuning_catalog.json` is the integrator persistence shape; strict parity ([#2131](https://github.com/bbartling/open-fdd/pull/2131)) requires assessed pandas rows to have SQL rows, rejects duplicate/conflicting identities, and checks `covered_hours` / conditional `active_hours` — **missing vs invented fixture identities** (for example a sweep sensor with no SQL row while siblings exist) only when `expected_identities` is passed to `compare` (release harness supplies bindings). Parity does not enforce every declared field (for example `fault_pct` may be omitted on compared rows). |
| **`fault_pct` denominator** | Varies by output fragment (held time vs run-proof `active_hours` vs UTIL metrics); see **Rule output contract** below. |
| **Strict hour diagnostics** | `compare()` reports **column absent** vs **NULL** for required `active_hours` / `covered_hours` cells (not the same failure mode). |
| **Fan-off run proof** | [#2149](https://github.com/bbartling/open-fdd/pull/2149) **(shipped):** fan-gated rules return NULL fault metrics and **0** `active_hours` when pandas is `SKIPPED_EQUIPMENT_OFF`; charts must not treat NULL as a measured zero. |
| **SCHED-MOTOR-OFFHRS coverage** | [#2150](https://github.com/bbartling/open-fdd/pull/2150) **(shipped):** zero summed forward hold → SQL **NULL** `fault_hours` / `fault_pct` with `covered_hours` 0; pandas `NOT_ASSESSED_NO_COVERED_TIME` (omitted hours). Measured motor-off with positive covered time → **`0.0` h PASS**. Strict parity flags non-NULL SQL hours vs pandas `SKIPPED_MISSING_ROLES` on this rule only. |

## Install steps

1. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env doctor nf-app/app.json`
2. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env install nf-app/app.json` (keeps your options).
3. Verify: `doctor nf-app/app.json`, one `fdd` hook run and the Overview. Reload static assets with `?v=N`.

Timescale sites: no new schema version in 5.1.3; apply only when `doctor` or the schema probe reports drift.

## What changes on the box

| Topic | Issue | Host impact |
| --- | --- | --- |
| Timescale history timestamps | [#2122](https://github.com/bbartling/open-fdd/issues/2122) / [#2129](https://github.com/bbartling/open-fdd/pull/2129) **(shipped on `release/5.1.3`)** | Sensor and equipment history use **raw source timestamps** instead of `time_bucket` averages. Fault hours and sweeps on irregular, jittered, COV, or async samples align with DuckDB. Same-instant duplicates follow a deterministic policy (`history_grain` / `max_per_column`). |
| Strict parity qualification | [#2123](https://github.com/bbartling/open-fdd/issues/2123) / [#2131](https://github.com/bbartling/open-fdd/pull/2131) **(shipped)** | Release tests reject missing, duplicate, or invented SQL rows; integrators should compare **full row sets** (equipment + sensor identity for sweeps), not only equipment-level fault hours. |
| Missing vs empty inputs | [#2124](https://github.com/bbartling/open-fdd/issues/2124) / [#2132](https://github.com/bbartling/open-fdd/pull/2132) **(shipped)** | See **Utility rules** below. Omitted utility tables are not measured-zero PASS. |
| SQL renderer / tuning | [#2125](https://github.com/bbartling/open-fdd/issues/2125) / [#2130](https://github.com/bbartling/open-fdd/pull/2130) **(shipped)** | Include/comment/literal handling and fragment expansion aligned across renderers; SV-SPIKE tuning bounds validated. Rebuild packs only from shipped releases (do not hand-edit `sql/fdd/generated/*`). |
| Textbook SQL prose | [#2126](https://github.com/bbartling/open-fdd/issues/2126) | **Numerical equivalence** (fault hours, analytics) is what parity guarantees; expanded SQL **text** may differ from 5.1.x after authoring refactors while hours stay matched. |
| Engineering notebook library | [#2137](https://github.com/bbartling/open-fdd/pull/2137) / [#2146](https://github.com/bbartling/open-fdd/pull/2146) **(shipped)** | **114** computation notebooks under `examples/notebooks/` with category READMEs; generator `scripts/gen_engineering_notebooks.py` and `tests/test_engineering_notebooks.py`. |
| SCHED-MOTOR zero coverage | [#2150](https://github.com/bbartling/open-fdd/pull/2150) **(shipped)** | Unassessed when hold sum is zero (NULL / omitted hours); distinct from measured **`0.0` h** when motor is off but covered time is positive. |
| Fan-proof SQL vs pandas | [#2123](https://github.com/bbartling/open-fdd/issues/2123) / [#2149](https://github.com/bbartling/open-fdd/pull/2149) **(shipped)** | `AHU-SATDEV`, `PID-HUNT-1`, `TRIM-1`, and related fan-gated SQL: NULL `fault_hours` / `fault_pct` with **0** `active_hours` when fan proof is off; NF maps NULL to not-assessed. |

### Rule output contract (consumers and parity)

`sql/fdd/tuning_catalog.json` lists **`output_columns`** per rule — the columns SQL engines return and integrators should
persist. Typical FDD equipment rows include `equipment_id`, `fault_hours`, `covered_hours`, and often `fault_pct`; run-proof
gated rules also emit **`active_hours`** (the `fault_pct` denominator). Sensor sweeps add **`series_id`** and
**`sensor_role`**; one row per assessed sensor identity.

| Consumer check | Behavior on `release/5.1.3` |
| --- | --- |
| Row identity | Equipment-only rules key on `equipment_id` only; sweeps use `(equipment_id, series_id, sensor_role)`. |
| Skip contracts | `SKIPPED_NO_RUN_PROOF` and similar still require a physical SQL row with `fault_hours` **NULL** and `covered_hours` **0** — not a missing row. |
| Metric `NOT_ASSESSED*` | Pandas twins omit `fault_hours`; SQL uses **NULL**; equipment may omit a SQL row. **`0.0` h with zero covered time is not a measured PASS.** |
| Release qualification | `Policy.strict` (default) compares full row sets; partial/hours-only fixtures are harness compatibility only. |

Authoritative column lists: `python3 -c "import json; c=json.load(open('sql/fdd/tuning_catalog.json')); print({r['rule_id']: r.get('output_columns') for r in c['rules'] if r.get('output_columns')})"` (or read the catalog in-repo).

### `fault_pct` denominator by rule class

| Output pattern | `fault_pct` divides confirmed fault time by | Rules (examples) |
| --- | --- | --- |
| `output_simple` / `output_simple_rp_fan` | Sum of forward **held** seconds in the window (`covered_hours`) | Many FC/ECON rules without separate run-proof denominator |
| `output_gated` / `output_gated_cov` | Sum of **held** seconds while **run proof is active** (`active_hours`) | FC1, FC4, VAV-4, PID-HUNT-1, … |
| Sensor sweeps | Per-series `covered_hours` (elapsed silence caps); **no `fault_pct` column** in catalog output | SV-RANGE, SV-SPIKE, SV-FLATLINE, SV-STALE, SV-RATE |
| UTIL-* | **720 h per faulty month or interval** (`faults × 720` monthly; interval **720.0** h on fault, **0.0** h on `PASS`); SQL **`fault_pct` is often NULL** (not a time denominator) | UTIL-INTERVAL, UTIL-MONTHLY |
| Zone comfort metric | Returns **`equipment_id`** and **`comfort_pct`** only (hold logic is internal; no `covered_hours` / `fault_pct` column) | ZONE-COMFORT-PCT |
| Zone elapsed metrics | Held zone-temperature seconds (`covered_hours`) | FAULT-ELAPSED-HOURS |

Parity compares SQL `active_hours` to pandas `active_hours` / gate samples when the twin supplies a denominator
(`Policy.active_tol_h`, default 1 h). See `sql/fdd/KNOWN_DIFFERENCES.md` § fault_pct denominators and
[parity harness](../rules/parity-harness.md).

### `SCHED-MOTOR-OFFHRS` and zero covered time

When occupancy, motor proof, or zone-satisfaction inputs exist but **no interval contributes positive
forward hold** within the max-gap limit, there is no time base to assess motor-off faults. SQL returns
**`fault_hours` NULL**, **`fault_pct` NULL**, and **`covered_hours` 0**; pandas uses
`NOT_ASSESSED_NO_COVERED_TIME` and omits hours. That is **not** a measured **`0.0` h PASS** (which requires
positive covered time while the motor stays on during unoccupied satisfied periods). Strict release parity
([#2150](https://github.com/bbartling/open-fdd/pull/2150)) also rejects non-NULL SQL `fault_hours` when pandas
reports `SKIPPED_MISSING_ROLES` for equipment on this rule only.

### `FAULT-ELAPSED-HOURS` and zero covered time

When forward hold sums to **zero** (single sample, gap longer than `MAX_GAP_HOURS`, or stale tail), there is no measurement
evidence for comfort fault hours. Pandas reports **`NOT_ASSESSED`** with no hours; SQL returns **`fault_hours` NULL**,
**`covered_hours` 0**, and parity must not treat the equipment as healthy. Directed coverage:
`tests/parity/test_metric_twins.py` (`test_fault_elapsed_zero_covered_hours_sql_null_not_healthy`).

### Utility rules (`UTIL-INTERVAL`, `UTIL-MONTHLY`)

Shipped with [#2132](https://github.com/bbartling/open-fdd/pull/2132) (`reference_from_frames` / parity twins):

| Input | Assessment | pandas twin `fault_hours` | SQL `fault_hours` |
| --- | --- | --- | --- |
| Utility **and** `history` omitted (`None`, no `dataset` fill) | `NOT_ASSESSED` | **omitted** | `NULL` |
| Utility key omitted but `dataset` supplies sidecars | assessed from filled frames | per rule | per rule |
| Utility `[]` **or** `history` `[]` (explicit empty lists) | `NOT_ASSESSED_EMPTY` | **omitted** | `NULL` |
| Valid rows, comparison under threshold | `PASS` | **`0.0`** | **`0.0`** (measured zero) |
| Valid rows, comparison over threshold | `FAULT` | positive hours | positive hours |

**`reference_from_frames`:** omitted keyword arguments can be filled from an optional `dataset` (`history`, `utility_interval`, `utility_monthly`); only when the argument stays `None` after that fill is the utility/history path `NOT_ASSESSED`. Status depends on **both** utility and history sidecars, not the utility argument alone.

**Measured-zero example:** `utility_interval` carries interval kWh that align with BAS-integrated energy and mean absolute error is below `util_interval_mae` → `PASS` with **`0.0`** fault hours on both engines. That is not the same as omitted sidecars (`NOT_ASSESSED`, twin omits `fault_hours`) or explicit `[]` on either sidecar (`NOT_ASSESSED_EMPTY`).

### Sensor sweeps (SV-RANGE, SV-SPIKE, SV-RATE)

- **SV-RANGE / SV-SPIKE tuning:** `range_scale_temperature`, `range_scale_humidity`, `range_scale_pressure`, and
  `spike_scale` with per-quantity `spike_scale_*` keys scale the rendered bands in SQL and pandas. Changing them changes
  fault hours; keep site and equipment overrides in `fdd.rule_config` revision order.
- **SV-RATE identity:** Each assessed sensor is one output row (`equipment_id`, `series_id`, `sensor_role`). Downstream
  rollups must not merge distinct sensors; strict parity ([#2131](https://github.com/bbartling/open-fdd/pull/2131))
  treats duplicate identities as failures.

### DuckDB backend hardware

The NF app uses Node `@duckdb/node-api` **2.0.1-r.1** (DuckDB 2.0.1). Native builds ship for linux x64/arm64 (glibc and
musl), Windows x64/arm64, and macOS. If the package does not load, `engine_error` names the failure and the run **does
not** fall back to Timescale on the DuckDB install recipe (`nf-app/hooks/lib/engine-build.js`). Install app dependencies
with `nf_app_sync.py install` or the NF dependencies API, then restart. Small hosts may set optional `duckdbMemoryLimit`
and `duckdbThreads` (see [DuckDB vs Timescale](../editions.md)); there are no caps by default.

PyPI tooling (`open-fdd[duckdb]`, `open-fdd[notebook]`) uses Python `duckdb>=2.0.1` from the wheel; do not shadow the
package with a bare `duckdb` directory on `PYTHONPATH`.

### nf-open-fdd pin

Timescale loader behavior ([#2122](https://github.com/bbartling/open-fdd/issues/2122)) must match in
[normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd) via `core-pin.json`; do not maintain a
divergent fork in this repo long-term.

## What does **not** move in 5.1.3

NF plugin footprint shrink and `nf-app/` removal stay on [#2073](https://github.com/bbartling/open-fdd/issues/2073)
(milestone **5.2.0**, stages S1–S8). This release keeps the full `nf-app/` tree in core; see
[plans/nf-core-footprint.md](https://github.com/bbartling/open-fdd/blob/v5.1.3/plans/nf-core-footprint.md) and
[https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/migration/obsolete-deps-inventory-5.1.3.md](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/migration/obsolete-deps-inventory-5.1.3.md) (read-only; remaining work tracked under #2073).

## PyPI `open-fdd`

The NF app and PyPI wheel use **independent** version lines (`VERSION` / tag `vX.Y.Z` vs `pyproject.toml` / tag
`open-fdd-vX.Y.Z`; publish workflow requires exact package-tag equality).

**App release (owner):** on the release commit, set **`VERSION`** and **`nf-app/package.json`** `version` to **`5.1.3`**, run
`doctor` and confirm installed `version.json` / zip stamps match, then push tag **`v5.1.3`**. Tagging while those files still
read `5.1.2` builds mis-stamped artifacts.

**Wheel release:** tag **`open-fdd-v<project.version>`** only after you choose and validate the package version in
`pyproject.toml` separately (for example `4.6.2` on the current line — do **not** infer PyPI version from the app tag).

Reinstall extras you use (`oracle`, `notebook`, `duckdb`, `datafusion`, `nf`) after any wheel upgrade.
