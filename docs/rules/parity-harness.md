---
title: Parity harness
parent: Rules
nav_order: 5
---

# Parity harness

The parity harness is a versioned part of the `open-fdd` package (`open_fdd.parity`). Any app that runs the Open-FDD rule SQL on its own
database can use it to prove that the SQL result equals the pandas reference on the same data. It is stdlib plus
pandas. `pip install open-fdd[oracle]` is all a third-party adapter needs. Values are SI.

```python
from open_fdd.parity import generate, reference, compare, Policy, run_adapter

ds = generate(seed=0, equips=8, days=7, profile="basic")   # SI samples + Haystack model + role map
ref = reference(ds)                                        # pandas results (needs pandas)
rows = run_adapter(MyAdapter(), ds)                        # your engine runs the pack SQL on ds
verdict = compare(rows, ref, Policy.default())
print(verdict.summary())      # parity: compared=77 matched=61 known-divergent=16 unexpected=0 -> OK
assert verdict.ok
```

## API

| Call | What it does |
|---|---|
| `generate(seed, equips, days, profile="basic")` | Returns a `Dataset`: `history` (wide engine-input rows), `samples()` (long format `(equipment_id, column, ts_ms, value)`), `weather`, `model` (site, equipment, points with role, scale and unit), `role_map`, `faults` (planted windows), `to_engine_input()`, `content_hash()`. |
| `reference(dataset)` | Runs the pandas twin of every SQL rule and returns `{rule_id: {equipment_id: {"pandas": hours or None, "status": ...}}}`. Unassessed paths (no run proof, missing evidence) keep `pandas` **None**, never `0.0`. |
| Fan-gated rules (`SKIPPED_EQUIPMENT_OFF`) | SQL must return **NULL** `fault_hours` / `fault_pct`, **0** `active_hours`, and nonzero `covered_hours` may remain. `compare` rejects finite SQL fault hours or nonzero `active_hours` when pandas skipped for a known-off fan. Disabling `require_run_proof` does not override measured fan-off proof. NF/Timescale consumers map NULL hours to `not-assessed` / `INCONCLUSIVE`. |
| `reference_from_frames(frames, weather, poll_seconds, ..., history=, utility_interval=, utility_monthly=)` | Same oracle for frames built elsewhere. Metric rules (`AVG-ZONE-TEMP`, `FAN-RUNTIME-HOURS`, `FAULT-ELAPSED-HOURS`, `ZONE-COMFORT-PCT`, `UTIL-INTERVAL`, `UTIL-MONTHLY`) take explicit history/utility lists. **Omitted** (`None`, no dataset to fill from) → `NOT_ASSESSED`. **Explicitly empty** (`[]`) → `NOT_ASSESSED_EMPTY` (not a measured zero). All-null, invalid, and no-overlap keep `pandas` `None` with an explicit `NOT_ASSESSED_*` reason. Valid measured zero remains `PASS`, 0 h. Do not coerce `None` to `[]`. **UTIL-MONTHLY** compares finite **signed** monthly kWh on utility bills (import, zero, or net export) to BAS monthly sums. Percent deviation uses `|utility|` with an absolute floor `UTIL_KWH_ZERO_TOL` (0.001 kWh in `runtime_defaults.json`) so overlapping zero bills are assessed (`PASS` when both sides are within that band, `FAULT` when BAS exceeds it) instead of `NOT_ASSESSED_NO_OVERLAP`. Nonfinite utility or BAS samples are dropped before aggregation (matching `_bas_kwh_series`; a bad `electric_energy` on a row does not fall back to `electric_power`). Other overlapping months still count. |
| `Policy.default(profile, stress)` | Tolerance (`abs_tol_h` 1e-6 h; per-sensor sweeps 0.0005 h plus 1e-6 relative), fail-on-zero-compared, fail-on-short-comparison, the shipped known-difference list, and **strict row-identity validation** (`strict=True`). Metric notebooks also compare SI numeric columns with floating bands (see below). |
| `compare(sql_rows, ref_rows, policy)` | Returns a `Verdict`. Identity follows the rule `output_columns` in `sql/fdd/tuning_catalog.json` (equipment-only rules reject extra `series_id`). Catalog skip rows are required. Assessed rules whose pandas twin supplies `active_hours`/`active_samples` reject a missing `active_hours` key (**column absent**), a present **NULL** cell, nonfinite values, or negative SQL `active_hours` before subtracting. Assessed full-release rows that declare `covered_hours` must include the column with a finite non-negative value except UTIL-* (null or omitted coverage is legitimate). Per-sensor rows are checked before role-max aggregation. Hours-only identity fixtures are compatibility, not full catalog output. `NOT_ASSESSED*` metric equipment may omit a SQL row; SQL `0.0` fault hours against pandas `NOT_ASSESSED*` is a proof mismatch (not a healthy zero). Fan-gated `SKIPPED_EQUIPMENT_OFF` is covered in the row above. `fault_hours` and `active_hours` must not exceed `covered_hours` within `abs_tol_h`. Optional `expected_identities` from the binding/fixture is compared before reduction; `timelines=` checks lane identities against the summary. Confirmed lanes reject nonfinite `held_seconds`. `to_dict()` includes row-set diagnostics. |
| `known_differences(*scopes)` | `{rule: reason}` from `open_fdd/data/parity_known_differences.json`; scope is `all`, `stress_only` or `edge`. |
| `to_imperial(ds)` / `from_imperial(ds)` | SI to degF, inH2O, CFM and percent (and back, exact within 1e-9). |
| `published_hashes()` | The content hashes shipped with this version. |

`sql_rows` is `{rule_id: [row, ...]}` in the contract shape: the rule's output columns from
`sql/fdd/tuning_catalog.json` (`equipment_id` and `fault_hours`; the per-sensor sweep rules also return `series_id`,
`sensor_role` and `covered_hours`). A rule is compared when the reference has a twin and the engine returned a non-null
`fault_hours`.

## Profiles

- `basic`: the dataset the in-repo suite has always used (a healthy unit, a sick unit with fault windows, a 5-minute
  grid, Monday 2026-01-05 00:00 UTC).
- `edge`: `basic` plus null runs, a 3 hour gap on every even unit, timestamp jitter of +-60 s, duplicate rows,
  out-of-order rows, a DST-transition week, and planted faults whose nominal windows are in `dataset.faults`.

`Policy.default("edge")` includes the edge-scope rows of `parity_known_differences.json`.
`generate(..., edge_features=[...])` turns on `nulls`, `planted`, `gap`, `jitter`, `duplicates` or `out_of_order`.
`reference(ds)` sorts by time and drops duplicate timestamps (a no-op on `basic`); `ingest="as_is"` keeps them.

## Third leg: the SPARQL data client

The `pandas == SQL == SPARQL-client` job (`tests/parity/sparql_leg.py`) runs the shipped `sparql-data` hook over a
synthetic NF, fetches with `open_fdd.nf.sparql_data`, and runs the oracle's pandas rules on the client's frames. It requires:

- the client's frames to equal the oracle's frames;
- the client's results to equal the oracle's (status, fault hours, and the samples that pass the gate);
- the same verdict against the SQL pack, under the same pinned known differences.

Sweep membership and units come from fetched metadata (`sensor` markers). `test_sparql_motor_gate.py` pins that a
fault while the fan is OFF never counts in any leg.

## CI tiers

Each tier fails on unexpected disagreement under the pinned known-difference policy, a skipped leg, or an error.

| Tier | Data | When | Workflow / job |
| --- | --- | --- | --- |
| PR | unit-level parity tests (Node DuckDB, Parquet through DuckDB) | every PR | `parity.yml` / `pandas oracle vs SQL pack` (required on `master`) |
| PR | 2x3 `basic`/`edge` with `--sparql`, 4x3 `inject` (SQL only; SPARQL pytest 2×1 `basic`) | PRs into `master`/`release/*` when parity paths change | `parity.yml` / `pandas == SQL == SPARQL-client` |
| Large | SPARQL pytest slow tier (`test_sparql_parity_slow.py`, 11 cases; `OPENFDD_SPARQL_PARITY_SLOW=1`) | `parity-stress.yml`, 4×3 basic seed 0 (beside `test_inject_profile.py`) | `parity-stress.yml` |
| PR | 2x3, standalone PostgreSQL | same as SPARQL-client | `parity.yml` / `standalone PostgreSQL parity (no Timescale)` |
| Large | 4x3 and 8x7, `basic`/`edge`/`inject` (inject: SQL three-way, no `--sparql`); standalone PostgreSQL | nightly on `master` and newest `release/*` on origin; PRs into `master`; pre-release dispatch | `parity-stress.yml` |
| Speed | per-rule time at 16x28 and 32x28 on Python DuckDB, Parquet and PostgreSQL (`tests/parity/bench.py`); regression diff vs last weekly artifact | weekly; on demand | `sql-bench.yml` (report, not a gate) |

Before release, run `gh workflow run parity-stress.yml -f ref=<branch>` and link the green run.

### Each device scores from its own first row

Edge jitter can put a device's first row before `meta["t0_ms"]`. Build harness windows from
`Dataset.history_window_ms()` (earliest actual row to one step past the last); `Dataset.first_row_ms()` gives each
device's first row. A window that starts at `t0` drops early rows from one leg.

## Hash stability

`dataset.content_hash()` is the sha256 of a canonical serialization (sorted keys, compact, floats by repr, `-0.0` as
`0.0`; `sensor_history` is derived and not hashed). For a given `(profile, seed, equips, days)` it is stable for a given
package version, and it only changes when `GENERATOR_VERSION` is bumped (changelog entry required). The sine function is
a pure-Python port of the fdlibm `sin` JavaScript engines use, so the hash does not depend on the platform's libm.
`open_fdd/data/parity_hashes.json` publishes the hashes for 2x3 and 8x7 on both profiles; a test pins them.

## Adapter interface

An adapter implements three methods (`open_fdd.parity.EngineAdapter`): `load(dataset)`, `run(rule_ids) -> rows`,
`close()`.

```python
class SqliteAdapter:
    name = "my-sqlite"

    def load(self, dataset):
        self.db = sqlite3.connect(":memory:")
        data = dataset.to_engine_input()          # history, weather, authorizedSeries, sensorHistory, equipment, ...
        create_tables_and_insert(self.db, data)   # your ingest; ts is epoch milliseconds, values are SI

    def run(self, rule_ids=None):
        ids = rule_ids or ALL_RULE_IDS
        return {rid: [dict(r) for r in self.db.execute(rule_sql(rid))] for rid in ids}

    def close(self):
        self.db.close()

assert conformance_errors(SqliteAdapter(), generate(0, 2, 1), ["FC1"]) == []
```

The in-repo adapters (`tests/parity/adapters.py`) run the pack on Python DuckDB (`duckdb-py`, the default) and, for the
NF plugin's runtime, on Node DuckDB through `nf-app/hooks/lib/engines.js` (`duckdb`).

`DataFusionAdapter` runs the same Postgres pack when `open-fdd[datafusion]` is installed. Pack bytes are unchanged;
`datafusion_helpers` registers `fdd.*` UDFs and `datafusion_sql` applies adapter-only rewrites before planning.

## Adapter contract for apps that store data in the core tables

An application that keeps its data in the shared core schema (`sql/fdd/schema/core.sql`) proves its own database with
the same dataset and the same pinned verdict:

1. Apply the vendored `core.sql` (compare its bytes with `open_fdd/data/core.sql` from the installed wheel) and define
   your `fdd.input_sample` view with the signature under `sources` in `input_contract.json`.
2. `points, samples = ds.to_core_rows()` gives `fdd.point` rows and long `(site_id, point_key, ts_ms, value)` samples in SI.
   `to_imperial(ds).to_core_rows()` gives the same in native units (`unit` per point, `si_unit` the SI unit):
   seed those to prove a read-time conversion (`si_scale` / `si_offset`). `to_imperial(ds)` converts with the one canonical table (`open_fdd/data/unit_factors.json`: 249.0889 Pa per inH2O,
   0.4719474 L/s per CFM, the NF ingest values), so an ingest that uses NF's table returns the SI dataset exactly.
3. Load through your real ingest path, build the `history` scratch table from `fdd.point` + `fdd.input_sample`, run the pack,
   write `fdd.rule_result` through your product code and read the rows BACK from it as the adapter's result.
4. Assert: the loaded `history` equals `ds.history` cell for cell (1e-9 relative); the verdict equals
   `tests/parity/baseline.json` (`compared=77 matched=61 known-divergent=16 unexpected=0` for 8 equipment x 7 days, 64/13 for 4 x 3; see the file); a second run writes zero new rows (the upsert key is the primary key).

The in-repo reference is `TimescaleAdapter` (`tests/parity/adapters.py`, runner `nf-app/timescale/test/parity_run.mjs`);
`python tests/parity/stress.py --engines duckdb,timescale` runs it against a disposable TimescaleDB
(`PGURL`, `OPENFDD_TS_TEST_DISPOSABLE=1`).

## Metric floating-point bands

Fault rules use `Policy.abs_tol_h` on assessed hours. Metric notebooks compare SI **numeric** columns only:

| Field | Band |
| --- | --- |
| Zone °C (`avg_zone_temp`, `min`, `max`) | abs Δ ≤ max(1e-9 °C, 1e-12 × max(abs(a), abs(b))) |
| `comfort_pct` | ±0.08 pp |
| `fault_hours` (utility / elapsed) | abs Δ ≤ max(0.09 h, 1e-4 × max(1, abs(a), abs(b))) |
| `fan_runtime_hours` | legacy notebook relative: abs Δ ≤ 1e-4 × max(1, abs(a), abs(b)) h |

Bands cover FP noise in aggregates, not equipment sets, `NOT_ASSESSED*` vs `PASS`, missing rows, or timestamps.
`AVG-ZONE-TEMP` DataFusion aggregates are deterministic on generator fixtures (cross-engine |Δ| < 1e-13 °C;
`tests/parity/test_avg_zone_temp_datafusion_fp.py`). `compare()` still gates the mapped `avg_zone_temp` scalar at 1e-6 h.

## DataFusion dialect adapter and production runtime (#1835)

Apache DataFusion runs the same PostgreSQL pack in-process without changing pack bytes on disk. Some statements need
adapter-time shims before `SessionContext.sql` runs them: a `mod` scalar UDF (Postgres `MOD` in `PID-HUNT-1`), wrapping
correlated `rp.no_run_proof` scalar subqueries with `MAX(...)` (`PID-HUNT-1`, `VAV-4`, `VAV-6`), and a `SHORT-CYCLE`
`held_s` CASE inversion for DataFusion nullability planning. See `open_fdd.parity.datafusion_dialect` and
`tests/parity/test_datafusion_dialect.py`.

**Parity:** `DataFusionAdapter` matches the other `EngineAdapter` implementations. **Production runtime (5.2.0):**
`DataFusionFddRuntime` and `open-fdd-datafusion` (`prove`, `bench`, `run`); see `plans/datafusion-production-runtime.md`.
Install with `open-fdd[datafusion]`.

## How a downstream app uses it

Add `open-fdd[oracle]` to the test dependencies, write an adapter, and in CI `generate` both profiles, `run_adapter`,
`reference`, `compare`, failing on `not verdict.ok`. Push `to_imperial(ds)` through your ingest to test unit handling.
Put differences you cannot fix in your own `Policy(known={...})` with a reason, never in a silent tolerance.
