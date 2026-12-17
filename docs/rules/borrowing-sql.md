---
title: Using SQL rules outside Open-FDD
parent: Rules
nav_order: 3
---

# Using SQL rules outside Open-FDD

Every rule SQL file is ordinary PostgreSQL 14+ with no `time_bucket`, hypertables or continuous aggregates. Timescale is
only the runtime that builds the wide `history` input, so any database that can build that table can run them. Pins and the DuckDB
option are in the [SQL cookbook](sql-cookbook.html#engines).

The RCx analytics are portable SQL too: [Using the SQL analytics in your own database](borrowing-analytics.html).

## Quick start (DuckDB, no server)

Checked on `generate(seed=0, equips=2, days=3, profile="basic")`: FC1 matches the pandas reference within 1e-6 h (a test runs both snippets).
Run from a repo checkout (`pip install duckdb pandas numpy pyyaml`).

```python
import json, duckdb, pandas as pd
from open_fdd.parity import generate, reference

ds = generate(seed=0, equips=2, days=3, profile="basic")
data = ds.to_engine_input()
pack = json.load(open("sql/fdd/generated/pack-postgres.json"))   # rule SQL rendered at default parameters

hist = pd.DataFrame(data["history"])
hist["timestamp_utc"] = pd.to_datetime(hist.pop("ts"), unit="ms", utc=True)
con = duckdb.connect()
con.execute("SET TimeZone = 'UTC'")
con.register("hist_df", hist)
con.execute("CREATE TABLE history AS SELECT * FROM hist_df")

ref = reference(ds)
rows = con.execute(pack["rules"]["FC1"]["sql"]).fetchall()   # (equipment_id, fault_hours, covered_hours, active_hours, fault_pct)
print(rows, {e: v["pandas"] for e, v in ref["FC1"].items()})
```

`open_fdd.parity` is missing from the older PyPI releases (4.5.4 and earlier). Until a later release is published, install from git: `pip install "open-fdd[oracle] @ git+https://github.com/bbartling/open-fdd"`.

## Parquet replay (DuckDB)

`open-fdd nf pull --out history.parquet` exports NF history directly to Parquet (with `pyarrow`), and DuckDB queries `.parquet` files natively via `read_parquet(...)` with no database server:

```python
import json, duckdb, pandas as pd
from open_fdd.parity import generate, reference

ds = generate(seed=0, equips=2, days=3, profile="basic")
pack = json.load(open("sql/fdd/generated/pack-postgres.json"))
hist = pd.DataFrame(ds.to_engine_input()["history"])
hist["timestamp_utc"] = pd.to_datetime(hist.pop("ts"), unit="ms", utc=True)

con = duckdb.connect()
con.execute("SET TimeZone = 'UTC'")
con.register("hist_df", hist)
con.execute("COPY hist_df TO '/tmp/history.parquet' (FORMAT PARQUET)")
con.execute("CREATE TABLE history AS SELECT * FROM read_parquet('/tmp/history.parquet')")

ref = reference(ds)
for eq, fh, *_rest in con.execute(pack["rules"]["FC1"]["sql"]).fetchall():
    assert abs(fh - ref["FC1"][eq]["pandas"]) < 1e-6  # deliberately shifting fh raises AssertionError
```

## Published SI fixture sizes

`open_fdd.parity.generate(seed=0, equips, days, profile)` produces deterministic SI tables on a 5-minute grid:

| Profile | Size (`equips x days`) | `history` rows | `sensor_history` rows | `weather` rows | Content hash prefix |
|---|---|---:|---:|---:|---|
| `basic` | `2 x 3` | 1,728 | 25,920 | 216 | `c75a43e4dc93` |
| `basic` | `4 x 3` | 3,456 | 51,840 | 216 | `608fd164bfa0` |
| `basic` | `8 x 7` | 16,128 | 241,920 | 504 | `7e2801387b73` |
| `edge` | `2 x 3` | 1,705 | 25,575 | 216 | `60ed33ab47d3` |
| `edge` | `4 x 3` | 3,403 | 51,045 | 216 | `998f2b5c0d4e` |
| `edge` | `8 x 7` | 16,069 | 241,035 | 504 | `ed82a649d58e` |

## Runnable DuckDB and SPARQL tutorial

The [beginner DuckDB browser tutorial](https://github.com/bbartling/open-fdd/tree/master/tutorials/duckdb_browser_afdd) loads fake AHU readings, explains tables and views, and runs a small SQL temperature rule. Change one threshold and see the assessment update on the same data.

The [standalone DuckDB tutorial](https://github.com/bbartling/open-fdd/tree/master/tutorials/duckdb_sql_parity) includes executable pandas-versus-SQL assertions for FC1, FC2 and CMD-1, plus SPARQL point discovery joined to a DuckDB long-form historian. Both scripts run locally without an NF server. Follow its README for PowerShell or Linux setup.

## Pinned rules bundle

Each release tag attaches `open-fdd-rules-<version>.zip` and its `.zip.sha256`. Build one locally with
`python scripts/build_rules_bundle.py`.

| Entry | Content |
|---|---|
| `rules-manifest.json` | Per rule: id, title, equipment kinds, inputs (`roles/openfdd-roles.json` role and unit, input column, required), `confirm_min`, dialects, parity; sha256 of every entry |
| `rules/postgres/<ID>.sql` | Rendered at the shipped defaults; PostgreSQL, TimescaleDB and DuckDB |
| `rules/sqlite/<ID>.sql` | SQLite translation; register the UDFs in `sqlite_udfs` |
| `helpers/postgres.sql`, `helpers/duckdb.sql` | The `fdd.*` helpers |
| `schema/core.sql`, `schema/core.duckdb.sql` | `fdd.point`, `fdd.rule_result`, `fdd.rule_config` |
| `schema/fault_correlation.sql` | Post-rule overlap links. Not a rule. |
| `schema/input_sample.sql`, `schema/inputs.sql` | `fdd.input_sample` and the input tables below |
| `templates/` | Unrendered templates and `render_rule.py`, to re-render with other parameters |

## Setup by database

| Database | Rule SQL | Shims |
|---|---|---|
| PostgreSQL 14+ | `sql/fdd/generated/pack-postgres.json` (shipped defaults) | Run `sql/fdd/postgres/postgres_helpers.sql` once (`fdd.try_double`, `fdd.mask_sweep_val` and the unit gates); `SET TimeZone = 'UTC'` |
| Timescale | same as PostgreSQL | same; Timescale only supplies `history` |
| DuckDB | the PostgreSQL pack | In-process (`duckdb>=2.0.1`). Run `sql/fdd/duckdb/duckdb_helpers.sql` (macros; plpgsql does not parse) and `SET TimeZone = 'UTC'`. |

Authored templates in `sql/fdd/postgres/rules/` use {% raw %}`{{TOKEN}}` and `{{> fragment}}`{% endraw %} markers; render with `python sql/fdd/render_rule.py FC1` or run `pack-postgres.json`.

`DATE_TRUNC('hour', timestamp_utc)` follows the session time zone, so always set UTC.

## Input contract

Create the tables from `sql/fdd/input_contract.sql` (scratch DDL generated from `sql/fdd/input_contract.json`) and fill them yourself.

| Table | Content |
|---|---|
| `history` | One row per `equipment_id` and `timestamp_utc` (UTC), one `DOUBLE PRECISION` column per role |
| `weather` | As-of weather: `timestamp_utc`, `outdoor_air_intake_temperature`, `weather_service_air_temperature`, `weather_service_air_dew_point_temperature`. ECON-3 and ECON-7 pair dry-bulb and dew point from one source row per sample (ADR-017 in repo `docs/architecture/`). |
| `sensor_history` | Long form for the sensor sweeps: `equipment_id`, `series_id`, `sensor_role`, `unit`, `timestamp_utc`, `value` |
| `utility_interval`, `utility_monthly` | Only for the `UTIL-*` rules |
| `input_point` | Site-wide role bindings: `(equipment_id, role, point_id)` point uuids. Required for **OAT-METEO** (#1949) so `shared_point` reflects every unit that binds the same physical outdoor-air sensor, even when `history` holds one equipment at a time. Populate it for the whole site before you run the rule. |

Values are SI: °C, Δ°C, Pa, L/s, kW, kWh; positions and speeds 0-100 %; on/off commands and statuses 0/1; relative humidity 0-100 %RH. Rules never convert units
(see the [units convention](sql-cookbook.html#units-convention)).

### Point binding precedence

`sql/fdd/input_contract.json` names three binding decisions every loader must apply before rules run (#2076). Wording is engine-neutral (no integrator-specific schema).

| Topic | Rule |
|---|---|
| Own vs site-level point | Per equipment and role, the equipment's own point wins. A site-level point binds only when the equipment has no own point for that role. A role never binds two points; shared physical sensors follow `input_point` and the OAT-METEO shared-point rollup. |
| Weather sidecar | The `weather` relation holds **site-level** weather points only (no equipment owns them). Equipment-owned weather-role samples stay in `history` columns. When a history weather column is NULL, required-input checks count a sidecar value joined as-of as present; the sidecar never substitutes another equipment's sensor. |
| Zone satisfied fraction | `zone_satisfied_fraction` is derived (`sql/analytics/zone_satisfied_fraction.sql`), never a point. For an air handler: zones linked by `feeds` if any; else the air handler's own `zone_air_temperature` points; else NOT ASSESSED (not PASS). Plant motors use a site-wide zone set only. |

Each role's `scale` maps to wire unit tokens in `unit_tokens` (spellings accepted on `sensor_history.unit` and other long-form unit fields). Tokens are filtered to match the SQL sensor-sweep gates (`fdd.unit_declares_quantity` in `postgres_helpers.sql`), e.g. `degC` and `°C` for `DEG_C`, not `degrees-celsius`. Wide `history` columns carry SI values implied by the role scale; rules never convert. `fraction` is 0-1 only; `PERCENT` is 0-100 (`%` is not a fraction alias). Ingest/display conversion stays in `units.json` and the UI. #2016 / #2032 should treat this contract as normative for `qualifiedMaxCount 1`, own-before-site, `feeds`-scoped zones, and NOT ASSESSED vs PASS.

The Open-FDD NF app (`nf-app` hooks) should converge on this portable contract (#1834); until then it may differ on own-before-site point pick order, weather sidecar population, and AHU zone scope when VAVs are missing from the model. Parity tests cover the borrower/`generate()` path, not NF tagging edge cases.

## Fault correlation

Each rule still runs on the raw readings and keeps its own fault hours. After the timelines exist,
`sql/fdd/fault_correlation.sql` (the same text on PostgreSQL, Timescale and DuckDB) links a downstream
fault to an overlapping `SV-RANGE`, `SV-FLATLINE` or `SV-SPIKE` fault on a role that rule reads. The
join is `(equipment_id, role, half-open window)`. The downstream fault stays in the results and is
marked a secondary symptom of that sensor fault. Fill `corr_timeline` from confirmed timeline rows
(`[ts_epoch, ts_epoch + held_seconds)`) and `corr_rule_role` from the catalog inputs. The statement
does not follow an equipment `feeds` link.

## If the numbers do not match pandas

| # | Check | Fix |
|---|---|---|
| 1 | Imperial instead of SI; percent roles not 0-100, boolean roles not 0/1 | Convert to SI before loading |
| 2 | Naive timestamps or a non-UTC session zone | Store `timestamptz` in UTC; `SET TimeZone = 'UTC'` |
| 3 | Role names (`discharge_air_static_pressure`) vs Haystack names (`duct-static-pressure`) on the pandas side | Map with `open_fdd/data/legacy_pandas_columns.json` |
| 4 | `resample().mean()` instead of forward sample-and-hold | Hold each sample forward; a gap over 1 h is unknown |
| 5 | pandas startup holdoff of 600 s; SQL `startup_delay_min` defaults to 0 | Set the same delay on both sides |
| 6 | NULL handling vs `fillna(False)` | Keep unknown as unknown; compare on covered time |
| 7 | `fault_hours` denominator | It is eligible hold time, not calendar hours or a row count |
| 8 | Weather as-of window, duplicate timestamps, gate order | De-duplicate and sort first; `SV-RATE` uses a different algorithm (known divergence) |

Rules that differ on purpose are listed on the [parity](parity.html) page.

## Seeded data and pandas twins

`open_fdd.parity` generates the same SI dataset every time and runs the pandas twin of every rule. Use it as the oracle for your database.

| Call | Use |
|---|---|
| `generate(seed, equips, days, profile)` | Seeded SI history, weather and model; `content_hash()` is stable |
| `reference(ds)` | pandas fault hours per rule and equipment |
| `compare(rows, ref, Policy.default())` | Tolerance 1e-6 h plus the known-difference list |

Full API, profiles and the adapter interface: [parity harness](parity-harness.html). The [pandas cookbook](pandas-cookbook.html) lists every twin.
