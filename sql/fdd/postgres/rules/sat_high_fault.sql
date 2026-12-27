-- FC13-SAT-HIGH: SAT above SP at full cooling
WITH {{> textbook_fc13_sat_high_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN discharge_air_temperature_setpoint IS NULL THEN NULL
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN discharge_air_temperature IS NOT NULL AND discharge_air_temperature_setpoint IS NOT NULL
       AND cooling_valve_position_command >= {{CLG_FULL_MIN}}
       AND discharge_air_temperature > discharge_air_temperature_setpoint + {{EPS_SAT}}
       AND (outdoor_air_intake_damper_position_command <= {{ECON_MIN_POS}} OR outdoor_air_intake_damper_position_command > {{ECON_FULL_OPEN}})
      THEN 1 ELSE 0     END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM staged
),
{{> textbook_confirm_tail}},
{{> output_gated_cov}}
