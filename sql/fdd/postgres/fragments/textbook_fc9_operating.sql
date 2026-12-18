-- FC9 run-proof, inputs, operating gates.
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
    outdoor_air_intake_temperature,
    discharge_air_temperature_setpoint,
    COALESCE(outdoor_air_intake_damper_position_command, 0.0) AS outdoor_air_intake_damper_position_command,
    COALESCE(cooling_valve_position_command, 0.0) AS cooling_valve_position_command,
    supply_fan_command,
    supply_fan_operating_status,
        {{> fan_on_else_null}} AS fan_on

  FROM history
),
enriched AS (
  SELECT h.*,
    {{> mode_stable}} AS mode_stable
  FROM h
),
started AS (
  SELECT enriched.*,
    CASE
      WHEN MIN(COALESCE(fan_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM enriched
)
