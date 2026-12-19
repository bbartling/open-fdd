-- VAV-1: Zone comfort band while occupied
WITH {{> textbook_vav1_operating}},
base AS (
  SELECT equipment_id, timestamp_utc, zt_known AS cov_known,
    CAST(CASE
{{> require_occupied_off_hold}}
      WHEN zt_known = 0 OR zone_air_temperature IS NULL THEN 0
      WHEN zone_air_temperature < {{ZONE_T_LO}} OR zone_air_temperature > {{ZONE_T_HI}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> textbook_zone_cov_confirm_tail}}
{{> output_simple_cov}}
