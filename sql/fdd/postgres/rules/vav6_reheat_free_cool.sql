-- VAV-6: Reheat open while OA allows free cooling
WITH {{> textbook_vav6_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN outdoor_air_intake_temperature IS NULL OR rh IS NULL THEN 0
      WHEN COALESCE(cooling_operating_mode_status, 1) > 0.05
       AND outdoor_air_intake_temperature < {{FREE_COOL_OAT}} AND rh > {{REHEAT_PCT}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> textbook_vav6_confirm_output}}
