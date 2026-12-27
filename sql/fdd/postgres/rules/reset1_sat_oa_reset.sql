-- RESET-1: SAT setpoint off outdoor-air reset curve
WITH {{> textbook_reset1_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN sat_sp IS NULL THEN NULL
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN oat IS NULL THEN 0
      WHEN sat_sp_span IS NULL OR sat_sp_span <= {{RESET_ERR}} THEN 0
      WHEN abs(sat_sp - ({{RESET_SAT_AT_REF}}
        + ({{RESET_SLOPE}} / 100.0) * (oat - {{RESET_OAT_REF}}))) > {{RESET_ERR}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> textbook_gated_output}}
