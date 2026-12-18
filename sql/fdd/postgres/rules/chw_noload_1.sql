-- CHW-NOLOAD-1: Chiller running with no building load
WITH {{> textbook_chw_noload_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    sat_present,
    CAST(CASE
      WHEN sat_present = 0 THEN 0
      WHEN running IS NULL OR load_sat IS NULL THEN 0
      WHEN running = 1 AND load_sat > 0.5 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM proof
),
{{> textbook_chw_noload_confirm}}
{{> output_chw_noload}}
