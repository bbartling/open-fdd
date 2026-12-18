-- ECON-5: Preheat discharge above outdoor-air or SAT target
WITH {{> textbook_econ5_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN startup_ok = 0 OR COALESCE(fan_on, 0) = 0 THEN 0
      WHEN preheat_heating_coil_outlet_air_temperature IS NULL OR discharge_air_temperature_setpoint IS NULL OR outdoor_air_intake_temperature IS NULL THEN 0
      WHEN htg > {{HTG_OPEN_MIN}} AND (
        (outdoor_air_intake_temperature > discharge_air_temperature_setpoint AND preheat_heating_coil_outlet_air_temperature - outdoor_air_intake_temperature > {{PREHEAT_OVER}})
        OR (outdoor_air_intake_temperature < discharge_air_temperature_setpoint AND preheat_heating_coil_outlet_air_temperature - discharge_air_temperature_setpoint > {{PREHEAT_OVER}})
      ) THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
