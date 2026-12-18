-- FC14 run-proof, inputs, operating gates.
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
    cooling_coil_inlet_air_temperature AS enter_t,
    cooling_coil_outlet_air_temperature AS leave_t,
    COALESCE(cooling_valve_position_command, 0.0) AS clg,
    COALESCE(outdoor_air_intake_damper_position_command, 0.0) AS oa_d,
    COALESCE(heating_valve_position_command, 0.0) AS htg,
    {{> fan_on_else_null}} AS fan_on
  FROM history
),
staged AS (
  SELECT h.*,
    {{> mode_stable}} AS mode_stable
  FROM h
)
