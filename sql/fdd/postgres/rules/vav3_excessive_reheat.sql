-- VAV-3: Excessive reheat during warm weather
WITH {{> textbook_vav3_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN outdoor_air_intake_temperature IS NULL OR rh IS NULL THEN 0
      WHEN COALESCE(discharge_air_volume_flow_rate, 0) > {{FLOW_ON_MIN}}
       AND outdoor_air_intake_temperature > {{REHEAT_OAT}} AND rh > {{REHEAT_PCT}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> textbook_gated_output}}
