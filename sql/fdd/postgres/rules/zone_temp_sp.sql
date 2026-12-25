-- ZONE-TEMP-SP: Zone temperature away from setpoint while occupied
WITH {{> textbook_zone_temp_sp_operating}},
base AS (
  SELECT
    equipment_id, timestamp_utc, temp_known,
    CAST(CASE
{{> require_occupied_off}}
      WHEN temp_known = 0 THEN 0
      WHEN zone_air_temperature > COALESCE(zone_cooling_air_temperature_setpoint, zone_air_temperature_setpoint) + {{TEMP_TOL}}
        OR zone_air_temperature < COALESCE(zone_heating_air_temperature_setpoint, zone_air_temperature_setpoint) - {{TEMP_TOL}} THEN 1
      WHEN setpoint_unknown = 1 THEN NULL
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> output_zone_temp_known}}
