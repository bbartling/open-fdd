-- FC1 run-proof, inputs, operating gates.
rp AS (
  SELECT equipment_id,
    CASE WHEN ({{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0)
           OR COUNT(supply_fan_operating_status) + COUNT(supply_fan_command) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_static_pressure,
    discharge_air_static_pressure_setpoint,
    supply_fan_command AS supply_fan_command,
    {{> fan_on_else_null}} AS fan_on,
    -- fan_on: pandas `_fan()` status-first gate. fan_for_hi: full-speed threshold on supply_fan_speed_command
    -- (status on with cmd below threshold does not satisfy fan_for_hi even when fan_on is true).
    supply_fan_speed_command AS fan_for_hi
  FROM history
),
staged AS (
  SELECT h.*,
    {{> mode_stable}} AS mode_stable
  FROM h
)
