-- ECON-1: Economizer stuck closed
WITH {{> textbook_econ1_operating}},
base AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN outdoor_air_intake_damper_position_command IS NOT NULL AND outdoor_air_intake_temperature IS NOT NULL
       AND CAST(outdoor_air_intake_damper_position_command AS DOUBLE PRECISION) < {{ECON1_DAMPER_MAX}}
       AND CAST(outdoor_air_intake_temperature AS DOUBLE PRECISION) > {{ECON1_OAT_MIN}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> textbook_confirm_tail}}
{{> output_gated}}
