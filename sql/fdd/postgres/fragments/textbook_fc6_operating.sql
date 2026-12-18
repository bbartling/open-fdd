-- FC6 run-proof, inputs, operating gates.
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
    mixed_air_temperature, return_air_temperature, outdoor_air_intake_temperature, terminal_unit_discharge_air_total_volume_flow_rate,
    supply_fan_command AS fan,
        {{> fan_on_else_null}} AS fan_on

  FROM history
),
staged AS (
  SELECT h.*,
    CASE
      WHEN COALESCE(fan_on, 0) = 0 THEN 0

      -- samples in a row, this one included, and the first samples of the series count as a start.
      WHEN SUM(CASE WHEN COALESCE(fan_on, 0) = 0 THEN 1 ELSE 0 END) OVER (
        PARTITION BY equipment_id ORDER BY timestamp_utc
        ROWS BETWEEN {{MODE_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
      ) = 0
       AND COUNT(*) OVER (
        PARTITION BY equipment_id ORDER BY timestamp_utc
        ROWS BETWEEN {{MODE_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
      ) > {{MODE_DELAY_ROWS_PRECEDING}} THEN 1
      ELSE 0
    END AS mode_stable
  FROM h
)
