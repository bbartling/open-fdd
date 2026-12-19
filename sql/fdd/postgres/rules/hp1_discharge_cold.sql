-- HP-1: discharge air cold while heating zone
WITH {{> textbook_hp1_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(proof_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN discharge_air_temperature IS NULL OR zone_air_temperature IS NULL THEN 0
      WHEN fan_on = 1 AND zone_air_temperature < {{ZONE_COLD}} AND discharge_air_temperature < {{MIN_SAT}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> textbook_gated_output}}
