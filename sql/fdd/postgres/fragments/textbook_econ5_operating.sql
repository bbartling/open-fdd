-- Operating chain ({{> textbook_econ5_operating}}).
{{> run_proof_rp_fan}},
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    preheat_heating_coil_outlet_air_temperature AS preheat,
    outdoor_air_intake_temperature AS oat,
    discharge_air_temperature_setpoint AS sat_sp,
    COALESCE(heating_valve_position_command, 0.0) AS htg,
    supply_fan_command, supply_fan_operating_status,
    {{> fan_on_else_null}} AS fan_on
  FROM history
),
{{> textbook_startup_fan}},
row_ready AS (
  SELECT *,
    CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN startup_ok = 0 OR COALESCE(fan_on, 0) = 0 THEN 0
      WHEN preheat IS NULL OR sat_sp IS NULL OR oat IS NULL THEN 0
      ELSE 1
    END AS eligible,
    {{> textbook_proof_active_fan}}
  FROM started
)
