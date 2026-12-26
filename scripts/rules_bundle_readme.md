# Open-FDD rules bundle

Fault rules as plain SQL for PostgreSQL 14+, TimescaleDB and DuckDB. Every file in `rules/postgres/` is one complete query
with the default settings filled in. `rules-manifest.json` lists the inputs, units and output columns of each rule.

## Try one rule

Save this as `fc1.sql` in the unzipped folder and run `psql -d yourdb -f fc1.sql`. FC1 reports low duct static pressure while
the supply fan is at full speed.

```sql
SET TimeZone = 'UTC';
\i helpers/postgres.sql
\i schema/inputs.sql

-- Two hours of 5-minute samples. The setpoint is 323 Pa and the fan is at 100 %.
INSERT INTO history (equipment_id, timestamp_utc, operating_status, supply_fan_operating_status, supply_fan_speed_command,
                     discharge_air_static_pressure, discharge_air_static_pressure_setpoint)
SELECT 'AHU-1', TIMESTAMPTZ '2026-01-01 00:00:00+00' + i * INTERVAL '5 minutes', 1, 1, 100, 80, 323     -- pressure too low
FROM generate_series(0, 24) AS t(i);

INSERT INTO history (equipment_id, timestamp_utc, operating_status, supply_fan_operating_status, supply_fan_speed_command,
                     discharge_air_static_pressure, discharge_air_static_pressure_setpoint)
SELECT 'AHU-2', TIMESTAMPTZ '2026-01-01 00:00:00+00' + i * INTERVAL '5 minutes', 1, 1, 100, 320, 323    -- healthy
FROM generate_series(0, 24) AS t(i);

INSERT INTO history (equipment_id, timestamp_utc, operating_status, supply_fan_operating_status, supply_fan_speed_command,
                     discharge_air_static_pressure, discharge_air_static_pressure_setpoint)
SELECT 'AHU-3', TIMESTAMPTZ '2026-01-01 00:00:00+00' + i * INTERVAL '5 minutes', NULL, 1, 100, 80, 323  -- no operating_status
FROM generate_series(0, 24) AS t(i);

\i rules/postgres/FC1.sql
```

Expected answer:

| equipment_id | fault_hours | covered_hours |
|---|---|---|
| AHU-1 | 2.0 | 2.0 |
| AHU-2 | 0.0 | 2.0 |
| AHU-3 | NULL | 0.0 |

In the DuckDB shell, use `.read` instead of `\i` and `helpers/duckdb.sql` instead of `helpers/postgres.sql`.

## Use one session

`schema/inputs.sql` creates **temporary** tables. They disappear when the connection closes, so load the helpers, the tables, your
data and the rules in the same session. Separate `psql` calls fail with `relation "history" does not exist`. The bundle leaves
no permanent table behind. `helpers/postgres.sql` adds a few functions in the schema `fdd`.

## Fill `history` with your data

- One row per equipment and time. Leave a column NULL when you have no point for it.
- Values are SI: °C, Pa, L/s, kW, kWh, ppm. Rules never convert units.
- Dampers, valves and fan speed are percent, 0 to 100. Write 95, not 0.95: a fan at 0.95 % never looks like full speed, so
  FC1 would report a false healthy result.
- Statuses and start/stop commands are 0 or 1.

## Points from different devices

Devices are polled at their own instants, so a VAV box and the air handler that feeds it never share a timestamp. Rules read one
row at a time and would see the box or the fan, never both, and report a false healthy result. After you fill `history`, run
this once, in the same session and before any rule:

```text
\i schema/align_history.sql
```

It keeps the equipment's own timestamps, gives each row the latest earlier value of the other devices (at most one hour old, weather 25
minutes) and drops rows that only another device wrote. If all your points already share timestamps, nothing changes.

## `operating_status` means "is it running"

Rules with `"run_proof": "gated"` in the manifest only count time while `operating_status` is above 0.05. Fill it with the
fan or pump status (0 or 1), or the start/stop command when there is no status. For a VAV box use the air handler that feeds it.

The manifest marks this input `"required": false` because the query runs without it. But without any value the equipment is
**not assessed**: `fault_hours` is NULL and `covered_hours` is 0, like AHU-3 above. Read that as unknown, never as healthy.

## More

- Run on a schedule and keep results: `schema/core.sql` has optional permanent tables.
- Other settings: `python templates/sql/fdd/render_rule.py FC1 --params '{"confirm_min": 10}'` prints the SQL. `templates/sql/fdd/tuning_catalog.json` lists every setting with its range.
- Documentation: https://bbartling.github.io/open-fdd/rules/
