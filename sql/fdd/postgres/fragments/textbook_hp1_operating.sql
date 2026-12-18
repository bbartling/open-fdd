-- HP-1 compressor proof and startup holdoff (textbook_hp1_operating).
{{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature, zone_air_temperature,
    {{> fan_on_else_null}} AS fan_on,
    compressor_operating_status,
    supply_fan_operating_status,
    CASE
      WHEN compressor_operating_status IS NOT NULL THEN CASE WHEN compressor_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS proof_on
  FROM history
),
started AS (
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(proof_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
)
