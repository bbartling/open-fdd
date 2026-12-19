-- CW-FAN-1: excess tower fan energy vs wet-bulb approach
WITH {{> textbook_cw_tower_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN proof_on = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN supply_condenser_water_temperature IS NULL OR weather_service_air_wet_bulb_temperature IS NULL OR fan IS NULL THEN 0
      WHEN fan >= 0.5
       AND supply_condenser_water_temperature > weather_service_air_wet_bulb_temperature + {{CW_APPROACH}} + {{EXCESS_BEYOND_APPROACH}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> textbook_gated_output}}
