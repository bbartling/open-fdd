-- FC9: OAT vs SAT SP while economizing
WITH {{> textbook_fc9_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN discharge_air_temperature_setpoint IS NULL THEN NULL
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN outdoor_air_intake_temperature IS NOT NULL AND discharge_air_temperature_setpoint IS NOT NULL
       AND outdoor_air_intake_damper_position_command > {{ECON_MIN_POS}} AND cooling_valve_position_command < {{CLG_INACTIVE_MAX}}
       AND (outdoor_air_intake_temperature - {{EPS_OAT}}) > (discharge_air_temperature_setpoint - {{DELTA_SUPPLY_FAN}} + {{EPS_SAT}})
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> textbook_confirm_tail}},
{{> output_gated_cov}}
