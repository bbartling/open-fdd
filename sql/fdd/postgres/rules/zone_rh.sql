-- ZONE-RH: Relative humidity outside band while occupied
WITH {{> textbook_zone_rh_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    assessed,
    CAST(CASE
{{> require_occupied_off}}
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> output_zone_assessed}}
