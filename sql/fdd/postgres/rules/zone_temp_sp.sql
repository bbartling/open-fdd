-- ZONE-TEMP-SP: Zone temperature away from setpoint while occupied
WITH {{> textbook_zone_temp_sp_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    temp_known,
    CAST(CASE
{{> require_occupied_off}}
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> output_zone_temp_known}}
