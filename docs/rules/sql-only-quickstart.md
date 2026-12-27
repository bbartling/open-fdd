---
title: SQL-only consumer quickstart
parent: Rules
nav_order: 2.8
---

# SQL-only consumer quickstart

Run Open-FDD fault rules on your historian without Normal Framework, RDF, SHACL, Shifty, or any `fdd.rdf_*` projection tables.
You need the distributed rules bundle (or wheel pack JSON), the published input contract, and DuckDB or PostgreSQL 14+.

## Artifacts

| Artifact | Where | Role |
|---|---|---|
| Rules bundle zip | Release `open-fdd-rules-<version>.zip` | `README.md` with a worked example, pre-rendered rule SQL, `helpers/duckdb.sql`, `schema/inputs.sql`, `rules-manifest.json` |
| Wheel pack | `open_fdd/data/pack-postgres.json` | Same SQL bytes as the bundle |
| Analytics SQL | `open_fdd/data/<query>.sql` | Twenty-two RCx templates (rendered by `open_fdd.analytics.sql_*`) |
| Input contract | [`sql/fdd/input_contract.json`](https://github.com/bbartling/open-fdd/blob/master/sql/fdd/input_contract.json) | Scratch tables (`history`, `weather`, `utility_*`, …) and SI units |

Build-time scripts (`scripts/nf/build_sql_pack.py`, `scripts/build_rules_bundle.py`) produce the zip; execution does not call in-repo `render_rule.py`.

## Standalone DuckDB quick start (bundle root)

**Do not** load `schema/core.duckdb.sql` or `schema/input_sample.sql` for the zero–permanent-table path. Load only the helper macros and scratch input DDL, insert SI rows into `history`, then run a shipped rule file.

Unpack the zip and `cd` to the bundle root (where `rules-manifest.json` lives). From the DuckDB CLI:

```sql
SET TimeZone = 'UTC';
```

```text
.read helpers/duckdb.sql
.read schema/inputs.sql
```

```sql
INSERT INTO history (
  equipment_id, timestamp_utc, operating_status,
  supply_fan_operating_status, supply_fan_speed_command,
  discharge_air_static_pressure, discharge_air_static_pressure_setpoint
)
SELECT 'AHU-1', TIMESTAMPTZ '2026-01-01 00:00:00+00' + i * INTERVAL '5 minutes',
  1, 1, 100, 80, 323
FROM range(25) AS t(i);
```

```text
.read rules/postgres/FC1.sql
```

For equipment `AHU-1` you should see **2.0** fault hours over **2.0** covered hours. CI runs the same INSERT and SQL through `scripts/check_sql_only_consumer.py` on every pull request.

## Standalone PostgreSQL quick start (bundle root)

The same rule file runs on PostgreSQL 14+ (and TimescaleDB). The helper file adds functions in an `fdd` schema; the input tables are temporary, so nothing permanent is created. Run everything in one `psql` session:

```sql
SET TimeZone = 'UTC';
\i helpers/postgres.sql
\i schema/inputs.sql

INSERT INTO history (
  equipment_id, timestamp_utc, operating_status,
  supply_fan_operating_status, supply_fan_speed_command,
  discharge_air_static_pressure, discharge_air_static_pressure_setpoint
)
SELECT 'AHU-1', TIMESTAMPTZ '2026-01-01 00:00:00+00' + i * INTERVAL '5 minutes',
  1, 1, 100, 80, 323
FROM generate_series(0, 24) AS t(i);

\i rules/postgres/FC1.sql
```

The answer is the same **2.0** of **2.0** hours. To run on your own data, replace the `INSERT` with one that selects SI values from your historian. Dampers, valves and fan speed are percent, 0 to 100. Without any `operating_status` value a gated rule does not assess the equipment: `fault_hours` is NULL, which is unknown, not healthy. CI runs this and all **92** rule files on an empty PostgreSQL database.

If your points come from more than one device, run `\i schema/align_history.sql` once after you fill `history`. Devices are polled at their own instants; without this step a rule that needs the fan status of another device reports a false healthy result.

The full synthetic inventory job loads parity `history`, `weather`, `sensor_history`, and `utility_*` rows the same way (helpers + `schema/inputs.sql` only) and executes all **92** rule SQL files from the manifest, with checks that no `fdd.*` optional core or projection tables appear before or after.

## Verify the full inventory

```bash
python3 scripts/check_sql_only_consumer.py --strict-packages --check --inventory
```

Reports all **92** fault rule ids and **22** analytics ids with row counts; exits nonzero on omissions. A separate job installs only `open-fdd[oracle]` for a minimal pandas reference on FC1.

Analytics use packaged `open_fdd/data/*.sql` (byte-identical to `sql/analytics/`). See [Using SQL rules outside Open-FDD](borrowing-sql.html) for optional `fdd.*` core tables on reference deployments.
