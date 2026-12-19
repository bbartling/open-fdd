-- ZONE-CO2-HI: Zone CO2 above indicator while occupied
WITH {{> textbook_zone_co2_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    co2_known,
    CAST(CASE
{{> require_occupied_off}}
      WHEN co2_known = 0 THEN 0
      WHEN zone_air_co2 > {{CO2_HIGH_PPM}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> output_zone_co2}}
