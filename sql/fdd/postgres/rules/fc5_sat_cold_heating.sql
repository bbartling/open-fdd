-- FC5: SAT cold while heating
WITH {{> textbook_fc5_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN discharge_air_temperature IS NULL OR mixed_air_temperature IS NULL OR htg IS NULL THEN 0
      WHEN fan_on = 1 AND htg > {{HTG_ON_MIN}}
       AND (discharge_air_temperature + {{EPS_SAT}}) <= (mixed_air_temperature - {{EPS_MAT}} + {{DELTA_SUPPLY_FAN}}) THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> textbook_confirm_tail}},
{{> output_gated_cov}}
