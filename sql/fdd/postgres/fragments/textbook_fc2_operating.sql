-- FC2 run-proof, inputs, operating gates.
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
    mixed_air_temperature,
    outdoor_air_intake_temperature,
    return_air_temperature,
    COALESCE(COALESCE(supply_fan_command, 0.0), 0.0) AS fan,
        {{> fan_on_else_null}} AS fan_on

  FROM history
),
staged AS (
  SELECT h.*,
    {{> mode_stable}} AS mode_stable
  FROM h
)
