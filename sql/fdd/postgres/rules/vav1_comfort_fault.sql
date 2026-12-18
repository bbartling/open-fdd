-- VAV-1: Zone comfort band while occupied
WITH {{> textbook_vav1_operating}},
base AS (
  SELECT equipment_id, timestamp_utc, zt_known AS cov_known,
    CAST(CASE
{{> require_occupied_off_hold}}
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
{{> textbook_zone_cov_confirm_tail}}
{{> output_simple_cov}}
