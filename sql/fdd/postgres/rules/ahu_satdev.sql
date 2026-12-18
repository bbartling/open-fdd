-- AHU-SATDEV: Supply-air temperature deviation
WITH {{> run_proof_rp_fan}},
{{> textbook_ahu_satdev_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 OR startup_ok = 0 THEN 0
      WHEN discharge_air_temperature IS NULL OR discharge_air_temperature_setpoint IS NULL THEN 0
      WHEN ABS(discharge_air_temperature - discharge_air_temperature_setpoint) > {{SAT_DEV_ERR}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
