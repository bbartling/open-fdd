-- ZONE-CO2-HI: Zone CO2 above indicator while occupied
WITH {{> textbook_zone_co2_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    co2_known,
    CAST(CASE
{{> require_occupied_off}}
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> output_zone_co2}}
