-- VLV-1: cooling valve leak with valve closed (SAT_ERR, MAT_LEAK_DELTA SI).
WITH {{> textbook_vlv1_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 OR clg IS NULL OR sat IS NULL THEN 0
      WHEN clg <= 5.0 AND ((sat_sp IS NOT NULL AND sat < sat_sp - {{SAT_ERR}})
        OR (mat IS NOT NULL AND sat < mat - {{MAT_LEAK_DELTA}})) THEN 1
      WHEN sat_sp IS NULL OR mat IS NULL THEN NULL
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> textbook_confirm_tail}}
{{> output_gated}}
