-- CW plant + tower fan inputs and startup (textbook_cw_tower_operating).
{{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    supply_condenser_water_temperature, weather_service_air_wet_bulb_temperature,
    cooling_tower_fan_command AS fan,
    pump_operating_status,
    chiller_operating_status,
    chilled_water_volume_flow_rate,
    chilled_water_pump_command,
    CASE
      WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chilled_water_volume_flow_rate IS NOT NULL THEN CASE WHEN chilled_water_volume_flow_rate > 0.0630902 THEN 1 ELSE 0 END
      WHEN chilled_water_pump_command IS NOT NULL THEN CASE WHEN chilled_water_pump_command > 0.5 THEN 1 ELSE 0 END
      ELSE NULL
    END AS proof_on
  FROM history
),
started AS (
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(COALESCE(proof_on, CASE WHEN operating_status > 0.05 THEN 1 ELSE 0 END), 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
)
