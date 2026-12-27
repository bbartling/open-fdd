-- FC1: duct static low at full fan
-- supply_fan_speed_command AS fan_for_hi (in textbook_fc1_operating staged chain)
WITH {{> textbook_fc1_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN discharge_air_static_pressure_setpoint IS NULL THEN NULL
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN discharge_air_static_pressure IS NOT NULL AND discharge_air_static_pressure_setpoint IS NOT NULL
       AND discharge_air_static_pressure < discharge_air_static_pressure_setpoint - {{EPS_DSP}}
       AND fan_for_hi >= 100.0 - {{EPS_VFD_SPD}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM staged
),
{{> textbook_confirm_tail}},
{{> output_gated_cov}}
